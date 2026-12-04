#!/usr/bin/env bash
# =============================================================================
# CODEX: full OpenStreetMap place and address search.
#
# Downloads OpenStreetMap data for your states from Geofabrik, pulls out every
# named place and street address, and builds the search index CODEX uses for
# Places results and the map's Nearby buttons. The map's look doesn't change.
#
# Run AFTER extras.sh, inside tmux (it can take an hour), from the kit folder:
#     sudo bash osm.sh washington oregon        # US states by name
#     sudo bash osm.sh https://download.geofabrik.de/europe/germany-latest.osm.pbf   # anywhere
# Easier: Admin → Maps picks regions from a list and runs this for you.
#
# Run it again any time to update with the latest OpenStreetMap data.
# The admin page (Maps tab) also runs it, without sudo, once osmium is installed.
# Needs about 6 GB free on the SSD and a Pi with 4 GB+ memory (use the Pi 5).
# =============================================================================
set -euo pipefail

DATA=/srv/codex
OWNER="${SUDO_USER:-$(id -un)}"
OSM_DIR="$DATA/osm"
FINAL="$DATA/index/osm_places.db"
BUILD="$DATA/index/osm_places.building.db"
STATES=("$@")
[[ ${#STATES[@]} -gt 0 ]] || { echo "Name at least one US state or Geofabrik download link (see the top of this file)."; exit 1; }

# Progress lines for the admin page's progress bar.
step() { echo "@@STEP $*"; }
say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31mError: %s\033[0m\n' "$*" >&2; exit 1; }
if [[ $EUID -eq 0 ]]; then as_owner() { sudo -u "$OWNER" "$@"; }; else as_owner() { "$@"; }; fi

[[ $EUID -eq 0 ]] || command -v osmium >/dev/null || die "Run this with sudo the first time:  sudo bash osm.sh"
mountpoint -q "$DATA" || die "The CODEX SSD isn't mounted at $DATA."
[[ -f /opt/codex/osm_places.py ]] || die "Run extras.sh from this kit first (it installs the importer)."
MEM_GB=$(awk '/MemTotal/ {printf "%d", $2/1024/1024}' /proc/meminfo)
[[ "$MEM_GB" -ge 3 ]] || die "This needs a Pi with at least 4 GB of memory. Build it on the Pi 5; the result moves with the SSD."
FREE_GB=$(df -BG --output=avail "$DATA" | tail -1 | tr -dc 0-9)
[[ "$FREE_GB" -ge 6 ]] || die "Only ${FREE_GB} GB free on the SSD; this needs about 6 GB."

say "1/4  Installing osmium (OpenStreetMap toolkit)"
if command -v osmium >/dev/null; then echo "  Already installed."; else apt-get install -y osmium-tool; fi

if [[ $EUID -eq 0 ]]; then install -d -o "$OWNER" -g "$OWNER" "$OSM_DIR" "$DATA/index"; else mkdir -p "$OSM_DIR" "$DATA/index"; fi
rm -f "$BUILD"

# Each argument is a US state name ("new york") or a full Geofabrik download link (any country or region).
# Sets URL, and NAME for the local file ("europe-germany").
resolve() {
  if [[ $1 == *://* ]]; then
    URL="$1"; NAME="${1#*://*/}"; NAME="${NAME%-latest.osm.pbf}"; NAME="${NAME//\//-}"
    NAME="$(printf '%s' "$NAME" | tr -cd 'A-Za-z0-9_-')"      # only safe characters in file names
  else
    NAME="${1,,}"; NAME="${NAME// /-}"; NAME="$(printf '%s' "$NAME" | tr -cd 'a-z0-9-')"
    URL="https://download.geofabrik.de/north-america/us/$NAME-latest.osm.pbf"
  fi
}

say "2/4  Downloading OpenStreetMap data"
i=0
for a in "${STATES[@]}"; do
  resolve "$a"; s="$NAME"; i=$((i + 1))
  step download "$i" "${#STATES[@]}" "$s" "$URL"
  f="$OSM_DIR/$s-latest.osm.pbf"
  if [[ -f "$f" && -n "$(find "$f" -mtime -7 2>/dev/null)" ]]; then
    echo "  $s: downloaded within the last week, reusing it."
    continue
  fi
  echo "  $s…"
  as_owner curl -fL --no-progress-meter --retry 5 --retry-delay 10 -C - -o "$f.part" \
    "$URL" \
    || die "Download of $s failed. Check the name and the internet connection, then run this again (it resumes)."
  as_owner mv "$f.part" "$f"
done

say "3/4  Reading places and addresses (the slow part)"
i=0
for a in "${STATES[@]}"; do
  resolve "$a"; s="$NAME"; i=$((i + 1))
  step read "$i" "${#STATES[@]}" "$s"
  echo "  $s:"
  # Keep things with a name or a house number, plus unnamed essentials for the map's Nearby
  # buttons (water taps, toilets, shelters…), and the points needed to place them.
  as_owner osmium tags-filter "$OSM_DIR/$s-latest.osm.pbf" nwr/name nwr/addr:housenumber \
    "nwr/amenity=drinking_water,water_point,toilets,shelter,fuel,pharmacy,hospital,clinic,doctors,police,fire_station" \
    nwr/emergency=defibrillator,assembly_point nwr/man_made=water_tap nwr/natural=spring nwr/healthcare \
    nwr/shop=supermarket,convenience,grocery,greengrocer,general,food nwr/social_facility=shelter \
    -o "$OSM_DIR/$s-named.pbf" --overwrite --no-progress
  as_owner bash -c "osmium export '$OSM_DIR/$s-named.pbf' -f geojsonseq -a type,id \
      --geometry-types=point,linestring,polygon -o - --no-progress 2>/dev/null \
    | python3 /opt/codex/osm_places.py ingest '$BUILD'"
  rm -f "$OSM_DIR/$s-named.pbf"
done

say "4/4  Building the search index"
step finish
as_owner python3 /opt/codex/osm_places.py finish "$BUILD" "$FINAL"

# Re-apply any official address files added with addresses.sh.
step addresses
for csv in "$OSM_DIR"/addresses/*.csv; do
  [[ -f "$csv" ]] || continue
  echo "  Adding addresses from $(basename "$csv")…"
  as_owner python3 /opt/codex/osm_places.py add-addresses "$FINAL" "$csv"
done

# The downloads are only needed while building, and are often bigger than the index itself.
# KEEP_OSM=1 keeps them (a rebuild within a week then skips downloading).
if [[ "${KEEP_OSM:-0}" != 1 ]]; then rm -f "$OSM_DIR"/*-latest.osm.pbf "$OSM_DIR"/*.part; fi
step done

cat <<EOF

  Done. Search now finds places, points of interest and street addresses
  across: ${STATES[*]}.
  Try searching for "hospital" plus a town name, or a street address.

  The OpenStreetMap downloads were deleted to save space (run with KEEP_OSM=1
  to keep them). Files in $OSM_DIR/addresses are kept: osm.sh re-adds them on
  every rebuild.

EOF
