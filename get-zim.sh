#!/usr/bin/env bash
# =============================================================================
# CODEX: download a Kiwix library (.zim) in the background with tmux.
#
#     bash get-zim.sh https://lb.download.kiwix.org/zim/wikipedia/wikipedia_en_all_nopic_2026-06.zim
#
# The download keeps going if you disconnect or close the terminal, and resumes
# where it left off if you run the same command again after an interruption.
# When it finishes, Kiwix is restarted so the new library appears.
#   Watch progress:  tmux attach -t zim     (leave again: Ctrl+B, then D)
# =============================================================================
set -euo pipefail

URL="${1:-}"
DEST=/srv/codex/zim
[[ -n "$URL" ]] || { echo "Usage: bash get-zim.sh <download link ending in .zim>"; exit 1; }
[[ "$URL" == *.zim ]] || { echo "That link doesn't end in .zim."; exit 1; }
mountpoint -q /srv/codex || { echo "The CODEX SSD isn't mounted."; exit 1; }
command -v tmux >/dev/null || sudo apt-get install -y tmux

NAME="$(basename "$URL")"
if [[ -f "$DEST/$NAME" ]]; then echo "$NAME is already in the library."; exit 0; fi

# Check there's room before starting.
SIZE=$(curl -sIL "$URL" | awk 'tolower($1)=="content-length:" {n=$2} END {print n+0}')
HAVE=$(stat -c %s "$DEST/$NAME.part" 2>/dev/null || echo 0)
FREE=$(df -B1 --output=avail "$DEST" | tail -1 | tr -dc 0-9)
if [[ "$SIZE" -gt 0 ]]; then
  NEED=$(( SIZE - HAVE ))
  printf 'Download size: %s GB. Free space on the SSD: %s GB.\n' "$(( SIZE / 1000000000 ))" "$(( FREE / 1000000000 ))"
  [[ "$NEED" -lt "$FREE" ]] || { echo "Not enough free space on the SSD for this file."; exit 1; }
fi

if tmux has-session -t zim 2>/dev/null; then
  echo "A download is already running. Watch it with:  tmux attach -t zim"; exit 1
fi

# Download to a .part file so Kiwix never sees a half-finished library,
# then rename it and restart Kiwix.
tmux new-session -d -s zim bash -c "
  echo 'Downloading $NAME'
  until curl -fL --retry 10 --retry-delay 15 -C - -o '$DEST/$NAME.part' '$URL'; do
    echo 'Connection dropped. Retrying in 30 seconds…'; sleep 30
  done
  mv '$DEST/$NAME.part' '$DEST/$NAME'
  echo 'Download finished. Restarting Kiwix…'
  sudo -n /usr/bin/systemctl restart kiwix && echo 'Done: the new library is available.' \
    || echo 'Downloaded. Restart Kiwix from the admin panel to load it.'
  echo 'Press Enter to close this window.'; read
"

echo
echo "Download started in the background."
echo "  Watch progress:  tmux attach -t zim    (leave again: Ctrl+B, then D)"
