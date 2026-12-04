#!/usr/bin/env bash
# =============================================================================
# CODEX: offline knowledge server setup for Raspberry Pi (64-bit Raspberry Pi OS)
#
# Run on the Pi from inside the unzipped kit folder:
#     sudo bash setup.sh
#
# Safe to run again: steps that are already done are skipped or refreshed.
# Needs internet the first time (downloads software and map assets).
# =============================================================================
set -euo pipefail

KIT_DIR="$(cd "$(dirname "$0")" && pwd)"   # folder this script lives in
DATA=/srv/codex                            # where the SSD is mounted
OWNER="${SUDO_USER:-pi}"                   # your login user; services run as this user
FB_DIR=/var/lib/filebrowser                # File Browser's settings database
FB_DB="$FB_DIR/filebrowser.db"

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31mError: %s\033[0m\n' "$*" >&2; exit 1; }

# --- 0. Safety checks --------------------------------------------------------
[[ $EUID -eq 0 ]] || die "Run this with sudo:  sudo bash setup.sh"
[[ "$(uname -m)" == "aarch64" ]] || die "This needs 64-bit Raspberry Pi OS (found $(uname -m))."
id "$OWNER" >/dev/null 2>&1 || die "User '$OWNER' not found."
[[ -f "$KIT_DIR/www/index.html" && -f "$KIT_DIR/maps/index.html" && -f "$KIT_DIR/nginx/codex.conf" ]] \
  || die "Run this from inside the unzipped codex-kit folder."

# --- 1. Packages -------------------------------------------------------------
say "1/7  Installing packages: nginx, kiwix-tools, curl, unzip"
apt-get update
if ! apt-get install -y nginx kiwix-tools curl unzip ca-certificates; then
  # Nginx's default site listens on IPv6 too. On a Pi with IPv6 turned off,
  # that makes the install fail. Remove the IPv6 line and finish the install.
  if [[ ! -e /proc/net/if_inet6 && -f /etc/nginx/sites-available/default ]]; then
    sed -i '/listen \[::\]/d' /etc/nginx/sites-available/default
    dpkg --configure -a
  else
    die "Package install failed. See the messages above."
  fi
fi

# --- 2. Mount the SSD --------------------------------------------------------
say "2/7  Mounting the SSD (label CODEX) at $DATA"
blkid -L CODEX >/dev/null || die "No drive labelled CODEX. Run  sudo bash install.sh  (it prepares the drive)."
mkdir -p "$DATA"
if ! grep -q '^LABEL=CODEX' /etc/fstab; then
  # noatime: don't write on every read  |  nofail: still boot if the SSD is unplugged
  echo "LABEL=CODEX  $DATA  ext4  defaults,noatime,nofail,x-systemd.device-timeout=15s  0  2" >> /etc/fstab
fi
systemctl daemon-reload
mountpoint -q "$DATA" || mount "$DATA"
mountpoint -q "$DATA" || die "Could not mount the SSD at $DATA."

mkdir -p "$DATA"/{files,zim,maps,www,osm,index}
# The home page is only added once, so your own changes to it survive re-running this.
[[ -f "$DATA/www/index.html" ]] || install -m 644 "$KIT_DIR/www/index.html" "$DATA/www/index.html"
install -m 644 "$KIT_DIR/www/browse.html" "$DATA/www/browse.html"
install -m 644 "$KIT_DIR/www/theme.css" "$DATA/www/theme.css"
install -m 644 "$KIT_DIR/maps/index.html" "$DATA/maps/index.html"
# The home page shows this Pi's address for people whose phones can't use names.
sed -i -e "s#@IP@#$(hostname -I | awk '{print $1}')#g" -e "s#@HOST@#$(hostname)#g" "$DATA/www/index.html"
# Your user owns the content folders, so updates never need sudo.
chown -R "$OWNER:$OWNER" "$DATA/files" "$DATA/zim" "$DATA/maps" "$DATA/www" "$DATA/osm" "$DATA/index"

# --- 3. File Browser (your files) --------------------------------------------
say "3/7  Installing File Browser"
if ! command -v filebrowser >/dev/null; then
  curl -fsSL https://raw.githubusercontent.com/filebrowser/get/master/get.sh | bash
fi
FB_BIN="$(command -v filebrowser)"

mkdir -p "$FB_DIR"
if [[ ! -f "$FB_DB" ]]; then
  "$FB_BIN" -d "$FB_DB" config init
  # Listen only on the Pi itself; Nginx passes requests in from the network.
  "$FB_BIN" -d "$FB_DB" config set --address 127.0.0.1 --port 8080 \
      --root "$DATA/files" --baseurl /files
  while true; do
    read -rsp "Choose a File Browser password for user 'admin' (12+ characters): " FB_PW; echo
    [[ ${#FB_PW} -ge 12 ]] && break
    echo "Too short. Try again."
  done
  "$FB_BIN" -d "$FB_DB" users add admin "$FB_PW" --perm.admin \
    || "$FB_BIN" -d "$FB_DB" users update admin --password "$FB_PW"
  unset FB_PW
fi
chown -R "$OWNER:$OWNER" "$FB_DIR"

cat > /etc/systemd/system/filebrowser.service <<EOF
[Unit]
Description=File Browser (CODEX files)
After=network.target
RequiresMountsFor=$DATA

[Service]
User=$OWNER
ExecStart=$FB_BIN -d $FB_DB
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

# --- 4. Kiwix (Wikipedia and other libraries) --------------------------------
say "4/7  Setting up kiwix-serve"
KIWIX_BIN="$(command -v kiwix-serve)"
cat > /etc/systemd/system/kiwix.service <<EOF
[Unit]
Description=Kiwix offline library (CODEX)
After=network.target
RequiresMountsFor=$DATA
# Only start once at least one .zim file exists.
ConditionPathExistsGlob=$DATA/zim/*.zim

[Service]
User=$OWNER
# Serves every .zim file in the folder. Restart this service after adding files.
ExecStart=/bin/sh -c 'exec $KIWIX_BIN --address=127.0.0.1 --port=8081 --urlRootLocation=/wiki $DATA/zim/*.zim'
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

# --- 5. Offline maps ---------------------------------------------------------
say "5/7  Downloading the map viewer libraries, fonts and the pmtiles tool"
ASSETS="$DATA/maps/assets"
mkdir -p "$ASSETS/js"
curl -fsSL -o "$ASSETS/js/maplibre-gl.js"  https://unpkg.com/maplibre-gl@5/dist/maplibre-gl.js
curl -fsSL -o "$ASSETS/js/maplibre-gl.css" https://unpkg.com/maplibre-gl@5/dist/maplibre-gl.css
curl -fsSL -o "$ASSETS/js/pmtiles.js"      https://unpkg.com/pmtiles@4/dist/pmtiles.js
curl -fsSL -o "$ASSETS/js/basemaps.js"     https://unpkg.com/@protomaps/basemaps@5/dist/basemaps.js

if [[ ! -d "$ASSETS/fonts" || ! -d "$ASSETS/sprites" ]]; then
  # Unpack on the SSD, not /tmp: /tmp may live in RAM, and the Pi has only 512 MB.
  TMP="$(mktemp -d -p "$DATA")"
  curl -fsSL -o "$TMP/assets.zip" \
    https://github.com/protomaps/basemaps-assets/archive/refs/heads/main.zip
  unzip -q "$TMP/assets.zip" -d "$TMP"
  rm -rf "$ASSETS/fonts" "$ASSETS/sprites"
  cp -r "$TMP/basemaps-assets-main/fonts" "$TMP/basemaps-assets-main/sprites" "$ASSETS/"
  rm -rf "$TMP"
fi

if ! command -v pmtiles >/dev/null; then
  PMT_URL="$(curl -fsSL https://api.github.com/repos/protomaps/go-pmtiles/releases/latest \
             | grep -o 'https://[^"]*Linux_arm64\.tar\.gz' | head -n1 || true)"
  [[ -n "$PMT_URL" ]] || die "Could not find the pmtiles download on GitHub."
  curl -fsSL "$PMT_URL" | tar -xz -C /usr/local/bin pmtiles
  chmod 755 /usr/local/bin/pmtiles
fi
chown -R "$OWNER:$OWNER" "$DATA/maps"

# --- 6. Nginx (the front door) -----------------------------------------------
say "6/7  Configuring Nginx"
# One shared config for setup.sh and extras.sh (see nginx/codex.conf in the kit).
sed "s#@DATA@#$DATA#g" "$KIT_DIR/nginx/codex.conf" > /etc/nginx/sites-available/codex
# Also answer on IPv6 when this Pi has it: computers often look up name.local as an IPv6 address.
[[ -f /proc/net/if_inet6 ]] && sed -i 's#^    listen 80 default_server;#    listen 80 default_server;\n    listen [::]:80 default_server;#' /etc/nginx/sites-available/codex
ln -sf /etc/nginx/sites-available/codex /etc/nginx/sites-enabled/codex
rm -f /etc/nginx/sites-enabled/default
nginx -t

# --- 7. Start everything -----------------------------------------------------
say "7/7  Starting services"
systemctl daemon-reload
systemctl enable --now filebrowser
systemctl enable kiwix
systemctl restart kiwix || true      # skipped quietly until you add a .zim file
systemctl enable nginx
systemctl restart nginx

IP="$(hostname -I | awk '{print $1}')"
say "Done."
cat <<EOF

  Dashboard:   http://$(hostname).local   (or http://$IP)
  Files:       http://$(hostname).local/files   (user: admin)
  Library:     http://$(hostname).local/wiki    (starts after you add .zim files)
  Maps:        http://$(hostname).local/maps    (needs a region.pmtiles file)

  Content folders on the SSD:
    $DATA/files   your documents and PDFs
    $DATA/zim     Kiwix .zim files    -> then: sudo systemctl restart kiwix
    $DATA/maps    region.pmtiles

  Next: run  sudo bash extras.sh  to add search and the admin panel.

EOF
