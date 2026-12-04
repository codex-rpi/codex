#!/usr/bin/env bash
# =============================================================================
# CODEX extras: search page and admin panel.
#
# Run AFTER setup.sh, from inside the unzipped kit folder:
#     sudo bash extras.sh
#
# Safe to run again: it backs up anything it replaces and asks before
# changing your home page.
# =============================================================================
set -euo pipefail

KIT_DIR="$(cd "$(dirname "$0")" && pwd)"
DATA=/srv/codex
OWNER="${SUDO_USER:-pi}"
STAMP="$(date +%Y%m%d-%H%M%S)"
HTPASSWD=/etc/nginx/codex-admin.htpasswd

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31mError: %s\033[0m\n' "$*" >&2; exit 1; }
ask() { local a; read -rp "$1 [y/N] " a; [[ "$a" =~ ^[Yy] ]]; }

# --- 0. Checks ---------------------------------------------------------------
[[ $EUID -eq 0 ]] || die "Run this with sudo:  sudo bash extras.sh"
id "$OWNER" >/dev/null 2>&1 || die "User '$OWNER' not found."
mountpoint -q "$DATA" || die "The CODEX SSD isn't mounted at $DATA. Run setup.sh first."
for f in api/codex_api.py api/bundles.py api/config.py api/file_index.py api/jobs.py api/system.py api/extras.py api/maps_mgr.py osm.sh api/search.py api/spelling.py api/synonyms.txt api/places.py api/osm_places.py api/library_mgr.py api/books.py maps/index.html admin/admin.html www/search.html www/browse.html www/codex.js www/index.html nginx/codex.conf; do
  [[ -f "$KIT_DIR/$f" ]] || die "Missing $f. Run this from inside the unzipped codex-kit folder."
done

# --- 1. Packages -------------------------------------------------------------
say "1/6  Installing packages"
apt-get update
# poppler-utils: reads PDFs · qrencode: the printable sign · osmium-tool: place search
# fonts-noto-color-emoji: icons on the Pi's own browser
apt-get install -y poppler-utils openssl python3 qrencode osmium-tool fonts-noto-color-emoji
apt-get install -y python3-libzim || echo "Note: python3-libzim not available from apt; book text search needs: sudo pip3 install --break-system-packages libzim"

# --- 2. API service ----------------------------------------------------------
say "2/6  Installing the CODEX search and admin service"
install -d -m 755 /opt/codex /opt/codex/web
install -m 644 "$KIT_DIR"/api/*.py "$KIT_DIR/api/synonyms.txt" /opt/codex/
chmod 755 /opt/codex/codex_api.py
install -m 755 "$KIT_DIR/osm.sh" /opt/codex/osm.sh
install -m 644 "$KIT_DIR/admin/admin.html" /opt/codex/web/admin.html
install -d -o "$OWNER" -g "$OWNER" "$DATA/index" "$DATA/osm"   # the admin page builds place search here

cat > /etc/systemd/system/codex-api.service <<EOF
[Unit]
Description=CODEX search and admin API
After=network.target
RequiresMountsFor=$DATA

[Service]
User=$OWNER
Environment=CODEX_DATA=$DATA
ExecStart=/usr/bin/python3 /opt/codex/codex_api.py
Restart=on-failure
RestartSec=5
Nice=10

[Install]
WantedBy=multi-user.target
EOF

# Allow the service to run exactly these admin actions, nothing else.
cat > /etc/sudoers.d/codex-api <<EOF
$OWNER ALL=(root) NOPASSWD: /usr/bin/systemctl restart kiwix, /usr/bin/systemctl poweroff, /usr/bin/systemctl reboot
EOF
chmod 440 /etc/sudoers.d/codex-api
visudo -cf /etc/sudoers.d/codex-api >/dev/null || { rm -f /etc/sudoers.d/codex-api; die "sudoers rule was invalid."; }

# --- 3. Web pages ------------------------------------------------------------
say "3/6  Installing the search and file browser pages"
install -m 644 -o "$OWNER" "$KIT_DIR/www/search.html" "$DATA/www/search.html"
install -m 644 -o "$OWNER" "$KIT_DIR/www/browse.html" "$DATA/www/browse.html"
install -m 644 -o "$OWNER" "$KIT_DIR/www/theme.css" "$DATA/www/theme.css"
install -m 644 -o "$OWNER" "$KIT_DIR/www/codex.js" "$DATA/www/codex.js"
chown -R "$OWNER:$OWNER" "$DATA/www"
# A customised home page keeps its look; it only needs the language and notice script.
if [[ -f "$DATA/www/index.html" ]] && ! grep -q '/codex.js' "$DATA/www/index.html"; then
  sed -i 's#</head>#<script src="/codex.js"></script>\n</head>#' "$DATA/www/index.html"
fi
install -m 644 -o "$OWNER" "$KIT_DIR/maps/index.html" "$DATA/maps/index.html"

if grep -q 'action="/search/"' "$DATA/www/index.html" 2>/dev/null; then
  echo "Your home page already has the search box. Leaving it as it is."
else
  echo "The new home page adds a search box and changes the bottom link to the Admin panel."
  if ask "Replace your home page with the new version? (Yours is backed up first.)"; then
    cp -a "$DATA/www/index.html" "$DATA/www/index.html.bak-$STAMP"
    install -m 644 -o "$OWNER" "$KIT_DIR/www/index.html" "$DATA/www/index.html"
    sed -i -e "s#@IP@#$(hostname -I | awk '{print $1}')#g" -e "s#@HOST@#$(hostname)#g" "$DATA/www/index.html"
    echo "Done. Your old page is saved as $DATA/www/index.html.bak-$STAMP"
  else
    echo "Kept your home page. Search is still at http://$(hostname).local/search/ and admin at /admin/."
  fi
fi

# Let the web server read files you upload (needed for downloads on /browse/).
usermod -aG "$OWNER" www-data
chmod -R g+rX "$DATA/files"

# --- 4. Admin password -------------------------------------------------------
say "4/6  Admin panel password"
if [[ -s "$HTPASSWD" ]] && ! ask "An admin password is already set. Change it?"; then
  echo "Keeping the current admin password."
else
  read -rp "Admin username [admin]: " ADMIN_USER; ADMIN_USER="${ADMIN_USER:-admin}"
  while true; do
    read -rsp "Admin password (8+ characters): " P1; echo
    read -rsp "Type it again: " P2; echo
    [[ "$P1" == "$P2" && ${#P1} -ge 8 ]] && break
    echo "Passwords didn't match or were too short. Try again."
  done
  printf '%s:%s\n' "$ADMIN_USER" "$(openssl passwd -apr1 "$P1")" > "$HTPASSWD"
  unset P1 P2
  chown root:www-data "$HTPASSWD"; chmod 640 "$HTPASSWD"
  echo "Admin password saved."
fi

# --- 5. Nginx ----------------------------------------------------------------
say "5/6  Updating the web server configuration"
CONF=/etc/nginx/sites-available/codex
[[ -f "$CONF" ]] && cp -a "$CONF" "$CONF.bak-$STAMP"
sed "s#@DATA@#$DATA#g" "$KIT_DIR/nginx/codex.conf" > "$CONF"
# Also answer on IPv6 when this Pi has it: computers often look up name.local as an IPv6 address.
[[ -f /proc/net/if_inet6 ]] && sed -i 's#^    listen 80 default_server;#    listen 80 default_server;\n    listen [::]:80 default_server;#' "$CONF"
ln -sf "$CONF" /etc/nginx/sites-enabled/codex
if ! nginx -t; then
  [[ -f "$CONF.bak-$STAMP" ]] && cp -a "$CONF.bak-$STAMP" "$CONF"
  die "The new web server config failed its check, so the old one was restored."
fi

# --- 7. Start ----------------------------------------------------------------
say "6/6  Starting services"
systemctl daemon-reload
systemctl enable codex-api
systemctl restart codex-api
systemctl restart nginx

cat <<EOF

  Search:       http://$(hostname).local/search/
  Admin panel:  http://$(hostname).local/admin/   (the password you just set)
  Files index:  builds in the background; new files are found every 15 minutes.

EOF
