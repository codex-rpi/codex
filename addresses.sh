#!/usr/bin/env bash
# =============================================================================
# CODEX: add official state address points to address search.
#
# OpenStreetMap is missing many addresses in some states. This downloads a
# state's own address-point data and merges it into CODEX's place search,
# skipping addresses OpenStreetMap already has. Run AFTER osm.sh:
#     sudo bash addresses.sh oregon
#     sudo bash addresses.sh montana
#     sudo bash addresses.sh /path/to/file     # any address-point CSV, ZIP, shapefile or geodatabase
#
# osm.sh re-applies these files automatically whenever it rebuilds.
# =============================================================================
set -euo pipefail

DATA=/srv/codex
OWNER="${SUDO_USER:-pi}"
DIR="$DATA/osm/addresses"
DB="$DATA/index/osm_places.db"
OREGON_URL="https://geohub.oregon.gov/api/download/v1/items/36a8e51b74cf4053ae2273f95006fc61/csv?layers=0"
MONTANA_DIR="http://ftpgeoinfo.msl.mt.gov/Data/Spatial/MSDI/AddressStructures/"

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31mError: %s\033[0m\n' "$*" >&2; exit 1; }
as_owner() { sudo -u "$OWNER" "$@"; }

[[ $EUID -eq 0 ]] || die "Run this with sudo:  sudo bash addresses.sh oregon   (or montana, or a file)"
[[ -f "$DB" ]] || die "Run osm.sh first: this adds to the place index it builds."
[[ -f /opt/codex/osm_places.py ]] || die "Run extras.sh from this kit first."
[[ $# -ge 1 ]] || die "Say which: sudo bash addresses.sh oregon   |   montana   |   /path/to/file"
install -d -o "$OWNER" -g "$OWNER" "$DIR"

# Convert a shapefile / geodatabase / ZIP of either into a CSV with longitude and latitude.
to_csv() {   # to_csv SOURCE NAME
  local src="$1" name="$2" work
  command -v ogr2ogr >/dev/null || { say "Installing GDAL (map data converter)"; apt-get install -y gdal-bin; }
  work="$(mktemp -d -p "$DIR")"; chown "$OWNER" "$work"
  if [[ "$src" == *.zip ]]; then
    echo "  Unzipping…"
    as_owner unzip -q -o "$src" -d "$work/unzipped"
    src="$(find "$work/unzipped" -maxdepth 3 -name '*.gdb' -type d | head -1 || true)"
    [[ -n "$src" ]] || src="$(find "$work/unzipped" -name '*.shp' -printf '%s %p\n' | sort -nr | head -1 | cut -d' ' -f2- || true)"
    [[ -n "$src" ]] || die "No geodatabase or shapefile found inside the ZIP."
  fi
  echo "  Converting to longitude/latitude (a few minutes)…"
  as_owner ogr2ogr -f CSV "$work/csv" "$src" -t_srs EPSG:4326 -lco GEOMETRY=AS_XY -skipfailures 2>/dev/null || true
  # Pick the largest output table that has address numbers in it.
  local best=""
  for f in $(ls -S "$work"/csv/*.csv 2>/dev/null); do
    head -1 "$f" | grep -qi 'add_number\|addnum\|address' && { best="$f"; break; }
  done
  [[ -n "$best" ]] || die "Couldn't find an address table in $1."
  as_owner mv "$best" "$DIR/$name.csv"
  rm -rf "$work"
}

case "$1" in
  oregon)
    CSV="$DIR/oregon.csv"
    if [[ ! -s "$CSV" ]]; then
      say "Downloading Oregon Address Points (about 2 million addresses, roughly 1 GB)"
      as_owner curl -fL --retry 5 --retry-delay 20 -o "$CSV.part" "$OREGON_URL" \
        || die "Download failed. Run this again, or download the CSV from https://catalog.data.gov/dataset/oregon-address-points in a browser and run:  sudo bash addresses.sh /path/to/the.csv"
      head -c 1 "$CSV.part" | grep -q '[{<]' && { rm -f "$CSV.part"; die "The server sent a web page instead of the CSV (it may still be preparing the file). Wait a few minutes and run this again."; }
      as_owner mv "$CSV.part" "$CSV"
    else
      echo "Using the Oregon file downloaded earlier."
    fi
    ;;
  montana)
    CSV="$DIR/montana.csv"
    if [[ ! -s "$CSV" ]]; then
      say "Finding the Montana Structures & Addresses download"
      LIST="$(curl -fsL "$MONTANA_DIR")" || die "Couldn't reach the Montana State Library download site."
      FILE="$(grep -oiE 'href="[^"]+\.zip"' <<<"$LIST" | sed -E 's/href="//I; s/"$//' | grep -i 'gdb' | head -1 || true)"
      [[ -n "$FILE" ]] || FILE="$(grep -oiE 'href="[^"]+\.zip"' <<<"$LIST" | sed -E 's/href="//I; s/"$//' | head -1 || true)"
      [[ -n "$FILE" ]] || die "No download found at $MONTANA_DIR. Download it in a browser from https://msl.mt.gov/geoinfo/msdi/structures_and_addresses and run:  sudo bash addresses.sh /path/to/file.zip"
      [[ "$FILE" == http* ]] || FILE="${MONTANA_DIR%/}/$(basename "$FILE")"
      say "Downloading $(basename "$FILE")"
      as_owner curl -fL --retry 5 --retry-delay 20 -o "$DIR/montana.zip" "$FILE" || die "Download failed. Run this again (it starts over)."
      to_csv "$DIR/montana.zip" montana
      rm -f "$DIR/montana.zip"
    else
      echo "Using the Montana file converted earlier."
    fi
    ;;
  *)
    [[ -e "$1" ]] || die "Not 'oregon', 'montana' or an existing file: $1"
    NAME="$(basename "${1%.*}" | tr -c 'A-Za-z0-9_-' '_')"
    if [[ "$1" == *.csv ]]; then
      CSV="$DIR/$NAME.csv"
      [[ "$(realpath "$1")" == "$(realpath -m "$CSV")" ]] || install -o "$OWNER" -m 644 "$1" "$CSV"
    else
      to_csv "$(realpath "$1")" "$NAME"
      CSV="$DIR/$NAME.csv"
    fi
    ;;
esac

say "Adding addresses to search"
as_owner python3 /opt/codex/osm_places.py add-addresses "$DB" "$CSV"
echo
echo "Done. Try searching for a street address."
