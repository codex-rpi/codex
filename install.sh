#!/usr/bin/env bash
# =============================================================================
# CODEX installer: the one command to set up CODEX on a Raspberry Pi.
#
#     sudo bash install.sh
#
# It checks the Pi is ready (internet, name lookups, clock), prepares the USB
# drive that will hold your libraries, maps and files, then installs everything
# (setup.sh and extras.sh). Safe to run again: finished steps are skipped.
# =============================================================================
set -euo pipefail

KIT_DIR="$(cd "$(dirname "$0")" && pwd)"
DATA=/srv/codex

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
ok()   { printf '  \033[1;32m✓\033[0m %s\n' "$*"; }
warn() { printf '  \033[1;33m!\033[0m %s\n' "$*"; }
die()  { printf '\n\033[1;31mError: %s\033[0m\n' "$*" >&2; exit 1; }
ask_yes() { local a; read -rp "$1 [Y/n] " a; [[ ! "$a" =~ ^[Nn] ]]; }

[[ $EUID -eq 0 ]] || die "Run this with sudo:  sudo bash install.sh"
[[ -n "${SUDO_USER:-}" && "$SUDO_USER" != root ]] || die "Run this as your normal user with sudo, not as root."
[[ -f "$KIT_DIR/setup.sh" && -f "$KIT_DIR/extras.sh" ]] || die "Run this from inside the codex-kit folder."

# --- 1. The Pi ---------------------------------------------------------------
say "1/5  Checking the Pi"
[[ "$(uname -m)" == aarch64 ]] || die "CODEX needs 64-bit Raspberry Pi OS (this is $(uname -m)). Re-flash with the 64-bit version."
command -v apt-get >/dev/null || die "This doesn't look like Raspberry Pi OS (no apt-get)."
ok "64-bit Raspberry Pi OS"
MEM_MB=$(awk '/MemTotal/ {printf "%d", $2/1024}' /proc/meminfo)
if (( MEM_MB < 1800 )); then
  warn "This Pi has $((MEM_MB / 1024 + 1)) GB of memory. CODEX works, but building place search for big regions needs 4 GB."
else
  ok "$((MEM_MB / 1024 + 1)) GB of memory"
fi

# --- 2. Internet, name lookups and clock ------------------------------------
say "2/5  Checking the internet connection"
ping -c1 -W5 1.1.1.1 >/dev/null 2>&1 || ping -c1 -W5 8.8.8.8 >/dev/null 2>&1 \
  || curl -s -o /dev/null --max-time 8 http://1.1.1.1 \
  || die "The Pi isn't online. Connect it to Wi-Fi or Ethernet (the internet is only needed while installing)."
ok "Online"

if getent hosts deb.debian.org >/dev/null 2>&1 && getent hosts github.com >/dev/null 2>&1; then
  ok "Name lookups work"
else
  # Common on home and travel routers: the router's own name server is slow or broken.
  warn "Name lookups are failing. Switching this Pi to public name servers (1.1.1.1 and 8.8.8.8)."
  command -v nmcli >/dev/null || die "Name lookups fail and NetworkManager isn't available to fix it. Check your router's DNS settings."
  while IFS= read -r con; do
    [[ -n "$con" && "$con" != lo ]] || continue
    nmcli con mod "$con" ipv4.dns "1.1.1.1 8.8.8.8" ipv4.ignore-auto-dns yes || true
    dev="$(nmcli -g GENERAL.DEVICES con show "$con" 2>/dev/null | head -1)"
    [[ -n "$dev" ]] && nmcli device reapply "$dev" >/dev/null 2>&1 || true
  done < <(nmcli -g NAME con show --active)
  sleep 3
  getent hosts deb.debian.org >/dev/null 2>&1 || die "Name lookups still fail. Try another network, or set DNS to 1.1.1.1 on your router."
  ok "Name lookups fixed"
fi

# Routers often pass name lookups on to the internet provider's servers, which can be slow.
# Public servers make library and map downloads start quicker. (The only thing lost: this Pi
# can't look up other home devices by name, like printer.lan, which CODEX never needs.)
if command -v nmcli >/dev/null; then
  CUR_DNS="$(nmcli -g IP4.DNS device show 2>/dev/null | tr '|' ' ' | xargs)"
  if [[ " $CUR_DNS " == *" 1.1.1.1 "* ]]; then
    ok "Using fast public name servers"
  elif ask_yes "  Use fast public name servers (1.1.1.1, 8.8.8.8) instead of your router's? Recommended."; then
    while IFS= read -r con; do
      [[ -n "$con" && "$con" != lo ]] || continue
      nmcli con mod "$con" ipv4.dns "1.1.1.1 8.8.8.8" ipv4.ignore-auto-dns yes || true
      dev="$(nmcli -g GENERAL.DEVICES con show "$con" 2>/dev/null | head -1)"
      [[ -n "$dev" ]] && nmcli device reapply "$dev" >/dev/null 2>&1 || true
    done < <(nmcli -g NAME con show --active)
    sleep 2
    getent hosts deb.debian.org >/dev/null 2>&1 && ok "Switched to public name servers" \
      || warn "Lookups failed after switching; your network may block public name servers."
  fi
fi

# A wrong clock makes secure downloads fail ("certificate not yet valid").
if (( $(date +%Y) < 2025 )); then
  warn "The clock is wrong ($(date)). Syncing it…"
  timedatectl set-ntp true || true
  for _ in $(seq 30); do (( $(date +%Y) >= 2025 )) && break; sleep 1; done
  (( $(date +%Y) >= 2025 )) || die "Couldn't set the clock. Set it by hand:  sudo date -s 'YYYY-MM-DD HH:MM'"
fi
ok "Clock is right: $(date '+%Y-%m-%d %H:%M')"

# --- 3. The drive ------------------------------------------------------------
say "3/5  Preparing the drive for libraries, maps and files"
# Never offer the disk the Pi is running from (its SD card, or a USB drive it boots from).
ROOT_SRC="$(findmnt -no SOURCE /)"
ROOT_DISK="$(lsblk -no PKNAME "$ROOT_SRC" 2>/dev/null | head -1)"
[[ -n "$ROOT_DISK" ]] || ROOT_DISK="$(basename "$ROOT_SRC")"
EXISTING="$(blkid -L CODEX 2>/dev/null || true)"
if [[ -n "$EXISTING" ]]; then
  ok "Found a drive already prepared for CODEX ($EXISTING). Your content on it is kept."
else
  mapfile -t DISKS < <(lsblk -dnpo NAME,TYPE | awk '$2 == "disk" {print $1}' | grep -v "/dev/$ROOT_DISK\$" | grep -v zram || true)
  (( ${#DISKS[@]} > 0 )) || die "No USB drive found. Plug in a USB SSD or flash drive (32 GB or more) and run this again."
  echo "  Drives found (the Pi's own system card isn't listed):"
  for i in "${!DISKS[@]}"; do
    d="${DISKS[$i]}"
    printf '    %d) %s  %s  %s\n' $((i + 1)) "$d" "$(lsblk -dno SIZE "$d" | xargs)" "$(lsblk -dno MODEL "$d" | xargs)"
  done
  if (( ${#DISKS[@]} == 1 )); then
    DISK="${DISKS[0]}"
  else
    read -rp "  Which drive should CODEX use? Number: " n
    [[ "$n" =~ ^[0-9]+$ ]] && (( n >= 1 && n <= ${#DISKS[@]} )) || die "Not a number from the list."
    DISK="${DISKS[$((n - 1))]}"
  fi
  SIZE_GB=$(( $(lsblk -bdno SIZE "$DISK") / 1000000000 ))
  (( SIZE_GB >= 30 )) || die "$DISK is only $SIZE_GB GB. CODEX needs at least 32 GB."
  printf '\n  \033[1;31mEverything on %s (%s GB, %s) will be erased.\033[0m\n' "$DISK" "$SIZE_GB" "$(lsblk -dno MODEL "$DISK" | xargs)"
  read -rp "  Type ERASE to continue: " confirm
  [[ "$confirm" == ERASE ]] || die "Stopped. Nothing was changed."
  # Unmount anything the desktop auto-mounted from this drive.
  for p in $(lsblk -lnpo NAME "$DISK" | tail -n +2); do umount "$p" 2>/dev/null || true; done
  command -v parted >/dev/null || { apt-get update -qq && apt-get install -y -qq parted; }
  wipefs -a "$DISK" >/dev/null
  parted -s "$DISK" mklabel gpt mkpart primary ext4 0% 100%
  partprobe "$DISK" 2>/dev/null || true
  udevadm settle
  PART="$(lsblk -lnpo NAME "$DISK" | tail -n +2 | head -1)"
  [[ -b "$PART" ]] || die "Couldn't create a partition on $DISK."
  mkfs.ext4 -F -q -L CODEX "$PART"
  udevadm settle
  ok "Formatted $PART as CODEX"
fi

# --- 4. A friendly name --------------------------------------------------------
# Phones open http://<name>.local with no router setup, so a short, easy name helps.
say "4/5  Network name"
CUR="$(hostname)"
SUGGEST=codex
echo "  People will open CODEX at http://<name>.local (this Pi is called '$CUR' now)."
while true; do
  read -rp "  Name for this Pi [$SUGGEST]: " NEW; NEW="${NEW:-$SUGGEST}"; NEW="${NEW,,}"
  [[ "$NEW" =~ ^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$ ]] && break
  echo "  Use letters, numbers and dashes only (no spaces), up to 32 characters."
done
if [[ "$NEW" == "$CUR" ]]; then
  ok "Keeping the name '$CUR' (http://$CUR.local)"
else
  hostnamectl set-hostname "$NEW"
  if grep -q "^127.0.1.1" /etc/hosts; then sed -i "s/^127.0.1.1.*/127.0.1.1\t$NEW/" /etc/hosts
  else echo -e "127.0.1.1\t$NEW" >> /etc/hosts; fi
  systemctl restart avahi-daemon 2>/dev/null || true
  ok "Renamed to '$NEW' (http://$NEW.local)"
fi

# --- 5. Install ----------------------------------------------------------------
say "5/5  Installing CODEX (this takes a few minutes)"
bash "$KIT_DIR/setup.sh"
bash "$KIT_DIR/extras.sh"

# --- Check it all works --------------------------------------------------------
say "Final check"
fail=0
for s in nginx filebrowser codex-api; do
  if systemctl is-active --quiet "$s"; then ok "$s running"; else warn "$s isn't running (see: sudo journalctl -u $s -n 30)"; fail=1; fi
done
# The search service takes a few seconds to start after an install, so give it time.
answers() { for _ in $(seq 30); do curl -fs -o /dev/null --max-time 10 "$1" && return 0; sleep 1; done; return 1; }
answers http://127.0.0.1/ && ok "Home page answers" || { warn "Home page isn't answering"; fail=1; }
answers "http://127.0.0.1/api/search?q=test" && ok "Search answers" \
  || { warn "Search isn't answering (see: sudo journalctl -u codex-api -n 30)"; fail=1; }

IP="$(hostname -I | awk '{print $1}')"
echo
if (( fail )); then
  warn "Something needs attention (see above). Running this installer again often fixes it."
else
  printf '\033[1;32m  CODEX is ready.\033[0m\n'
fi
cat <<EOF

  Open it from any phone or computer on the same network:
      http://$IP
      http://$(hostname).local      (works on most phones and computers)

  Next: open Admin (link at the bottom of the home page) to add libraries
  (Library tab) and maps (Maps tab). The internet is only needed for downloads.

EOF
