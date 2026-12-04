#!/usr/bin/env python3
"""
Full OpenStreetMap place and address index for CODEX.

Reads OpenStreetMap features as GeoJSON lines (from `osmium export -f geojsonseq`)
and builds a search index of named places, points of interest and street
addresses, each with a location for the map.

    osmium export state.pbf -f geojsonseq -a type,id -o - | python3 osm_places.py ingest DB
    python3 osm_places.py finish DB        # assigns towns, builds the search index

Search (used by codex_api.py):  osm_places.search(db_path, fts_match, limit)
"""
import json
import math
import os
import re
import sqlite3
import sys
import time

# What a feature is, in order of preference: (tag, layer). Layer 0 = towns,
# 1 = points of interest, 2 = streets, 3 = addresses.
KIND_TAGS = ["amenity", "healthcare", "emergency", "shop", "tourism", "leisure", "office", "craft",
             "public_transport", "railway", "aeroway", "historic", "natural", "man_made", "military",
             "landuse", "building"]
PLACE_KINDS = {"city", "town", "village", "hamlet", "suburb", "neighbourhood", "quarter", "locality",
               "isolated_dwelling"}
LIFECYCLE = ("disused:", "abandoned:", "demolished:", "razed:", "was:", "removed:", "destroyed:",
             "dismantled:", "construction:", "proposed:")
LABELS = {"amenity=hospital": "hospital", "healthcare=hospital": "hospital", "amenity=clinic": "clinic",
          "amenity=doctors": "doctor", "amenity=pharmacy": "pharmacy", "amenity=fire_station": "fire station",
          "amenity=police": "police", "amenity=fuel": "fuel station", "amenity=shelter": "shelter",
          "amenity=drinking_water": "drinking water", "amenity=townhall": "town hall",
          "emergency=ambulance_station": "ambulance station", "shop=supermarket": "supermarket",
          "building=yes": "building", "landuse=residential": "residential area"}
# Essentials for the map's "Nearby" buttons. Unlike search, these include unnamed things
# (most water taps, toilets and shelters have no name). category: [(tag, values or None for any)]
ESSENTIALS = {
    "hospital": [("amenity", {"hospital"}), ("healthcare", {"hospital"})],
    "clinic": [("amenity", {"clinic", "doctors"}), ("healthcare", {"clinic", "doctor", "centre", "urgent_care"})],
    "pharmacy": [("amenity", {"pharmacy"}), ("healthcare", {"pharmacy"})],
    "aed": [("emergency", {"defibrillator"})],
    "water": [("amenity", {"drinking_water", "water_point"}), ("man_made", {"water_tap"}), ("natural", {"spring"})],
    "food": [("shop", {"supermarket", "convenience", "grocery", "greengrocer", "general", "food"})],
    "fuel": [("amenity", {"fuel"})],
    "police": [("amenity", {"police"})],
    "fire": [("amenity", {"fire_station"})],
    "shelter": [("amenity", {"shelter"}), ("emergency", {"assembly_point"}), ("social_facility", {"shelter"})],
    "toilets": [("amenity", {"toilets"})],
}


def essential(tags):
    """(category, kind label) for things the Nearby buttons find, else None."""
    for cat, rules in ESSENTIALS.items():
        for k, vals in rules:
            v = tags.get(k)
            if v and v in vals:
                if v == "spring":
                    return cat, "spring (treat before drinking)"
                if tags.get("drinking_water") == "no" or tags.get("access") in ("private", "no"):
                    return None
                return cat, LABELS.get(f"{k}={v}") or v.replace("_", " ")
    return None


NOISE_KEYS = {"name", "source", "ele", "import_uuid", "attribution", "created_by", "fixme", "note"}
CURRENT_YEAR = time.gmtime().tm_year


def centre(geom):
    """A representative point: the point itself, a line's middle vertex, or an area's box centre."""
    t, c = geom.get("type"), geom.get("coordinates")
    if not c:
        return None
    if t == "Point":
        return c[0], c[1]
    if t == "LineString":
        return tuple(c[len(c) // 2][:2])
    if t == "MultiLineString":
        line = max(c, key=len)
        return tuple(line[len(line) // 2][:2])
    if t in ("Polygon", "MultiPolygon"):
        ring = c[0] if t == "Polygon" else max((p[0] for p in c), key=len)
        xs, ys = [p[0] for p in ring], [p[1] for p in ring]
        return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    return None


def is_gone(tags):
    """Closed, demolished or only-planned features, which shouldn't be searchable as real places."""
    if any(k.startswith(LIFECYCLE) for k in tags) and not any(k in tags for k in KIND_TAGS + ["place", "highway"]):
        return True
    end = tags.get("end_date", "")
    m = re.match(r"(\d{4})", end)
    if m and int(m.group(1)) <= CURRENT_YEAR:
        return True
    return tags.get("opening_hours", "").strip().lower() == "closed"


def classify(tags):
    """Return (layer, kind label) or None if not worth indexing."""
    place = tags.get("place")
    if place in PLACE_KINDS:
        return 0, {"city": "city", "town": "town", "village": "village", "hamlet": "hamlet"}.get(place, place.replace("_", " "))
    hw = tags.get("highway")
    for k in KIND_TAGS:
        v = tags.get(k)
        if v and v not in ("no", "yes") or (v == "yes" and k == "building"):
            label = LABELS.get(f"{k}={v}") or (f"historic {v}" if k == "historic" else v).replace("_", " ").replace(";", ", ")
            return 1, label
    if hw and tags.get("name"):
        return 2, "street" if hw in ("residential", "living_street", "service", "unclassified") else "road"
    if tags.get("name"):
        return 1, "place"
    return None


def completeness(tags, osm_type):
    """Higher for well-mapped, current features: areas over bare points, and real detail over imports."""
    score = sum(1 for k in tags if k not in NOISE_KEYS and not k.startswith(("gnis:", "tiger:", "nhd:")))
    if osm_type in ("way", "relation"):
        score += 3
    if any(k in tags for k in ("website", "phone", "opening_hours", "operator", "addr:street")):
        score += 2
    return score


def address_of(tags):
    num, street = tags.get("addr:housenumber"), tags.get("addr:street")
    if num and street:
        unit = tags.get("addr:unit")
        return f"{num} {street}" + (f" #{unit}" if unit else "")
    return None


# --------------------------------------------------------------------------
# Building
# --------------------------------------------------------------------------
def open_build(path):
    con = sqlite3.connect(path, timeout=60)
    con.execute("PRAGMA journal_mode=OFF")
    con.execute("PRAGMA synchronous=OFF")
    con.execute("CREATE TABLE IF NOT EXISTS raw (osm TEXT, name TEXT, kind TEXT, layer INTEGER, detail TEXT,"
                " city TEXT, score INTEGER, lat REAL, lon REAL, glat INTEGER, glon INTEGER,"
                " PRIMARY KEY (osm, layer))")
    con.execute("CREATE TABLE IF NOT EXISTS ess (osm TEXT PRIMARY KEY, cat TEXT, name TEXT, kind TEXT,"
                " detail TEXT, city TEXT, lat REAL, lon REAL)")
    con.execute("CREATE TABLE IF NOT EXISTS towns (name TEXT, rank INTEGER, lat REAL, lon REAL)")
    con.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
    return con


def ingest(db_path, stream):
    con = open_build(db_path)
    rows, towns, ess, n = [], [], [], 0
    for line in stream:
        line = line.lstrip("\x1e").strip()
        if not line:
            continue
        try:
            f = json.loads(line)
        except ValueError:
            continue
        tags = f.get("properties") or {}
        osm_type, osm_id = tags.pop("@type", "n"), tags.pop("@id", "")
        if is_gone(tags):
            continue
        pt = centre(f.get("geometry") or {})
        if not pt:
            continue
        lon, lat = pt
        osm = f"{osm_type[0]}{osm_id}"
        name = (tags.get("name:en") or tags.get("name") or "").strip()
        addr = address_of(tags)
        city = tags.get("addr:city")
        score = completeness(tags, osm_type)
        cls = classify(tags)
        if name and cls:
            layer, kind = cls
            if osm_type == "node" and score <= 2 and any(k.startswith("gnis:") for k in tags):
                kind += " (unverified)"        # bare government-import point: often closed or moved
            grid = 0.01 if layer == 2 else 0.0005
            rows.append((osm, name, kind, layer, addr, city, score, lat, lon,
                         round(lat / grid), round(lon / grid)))
            if layer == 0 and tags.get("place") in ("city", "town", "village", "hamlet"):
                towns.append((name, {"city": 4, "town": 3, "village": 2}.get(tags["place"], 1), lat, lon))
        if addr:
            rows.append((osm, addr, "address", 3, name or None, city, score, lat, lon,
                         round(lat / 0.0001), round(lon / 0.0001)))
        e = essential(tags)
        if e:
            ess.append((osm, e[0], name, e[1], addr, city, lat, lon))
        n += 1
        if len(rows) >= 20000:
            con.executemany("INSERT OR IGNORE INTO raw VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
            con.executemany("INSERT INTO towns VALUES (?,?,?,?)", towns)
            con.executemany("INSERT OR IGNORE INTO ess VALUES (?,?,?,?,?,?,?,?)", ess)
            con.commit()
            rows, towns, ess = [], [], []
            print(f"\r  {n:,} features read", end="", file=sys.stderr, flush=True)
    con.executemany("INSERT OR IGNORE INTO raw VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.executemany("INSERT INTO towns VALUES (?,?,?,?)", towns)
    con.executemany("INSERT OR IGNORE INTO ess VALUES (?,?,?,?,?,?,?,?)", ess)
    con.commit()
    con.close()
    print(f"\r  {n:,} features read", file=sys.stderr)


def finish(db_path, final_path):
    """Give every place without a town the nearest one, then build the search index."""
    con = open_build(db_path)
    print("  Matching places to the nearest town…", file=sys.stderr)
    cell = 0.25
    grid = {}
    for name, rank, lat, lon in con.execute("SELECT name, rank, lat, lon FROM towns"):
        grid.setdefault((int(lat // cell), int(lon // cell)), []).append((name, rank, lat, lon))

    def nearest(lat, lon):
        best, bd = None, 1e9
        gy, gx = int(lat // cell), int(lon // cell)
        k = math.cos(math.radians(lat))
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for name, rank, tlat, tlon in grid.get((gy + dy, gx + dx), ()):
                    d = ((tlat - lat) ** 2 + ((tlon - lon) * k) ** 2) * (1.6 if rank < 2 else 1.0)
                    if d < bd:
                        best, bd = name, d
        return best if bd < 0.04 else None          # within roughly 20 km

    cur = con.execute("SELECT rowid, lat, lon FROM raw WHERE city IS NULL AND layer > 0")
    updates = []
    for rowid, lat, lon in cur.fetchall():
        town = nearest(lat, lon)
        if town:
            updates.append((town, rowid))
        if len(updates) >= 50000:
            con.executemany("UPDATE raw SET city = ? WHERE rowid = ?", updates)
            con.commit()
            updates = []
    con.executemany("UPDATE raw SET city = ? WHERE rowid = ?", updates)
    con.commit()
    updates = [(t, r) for r, lat, lon in con.execute("SELECT rowid, lat, lon FROM ess WHERE city IS NULL").fetchall()
               if (t := nearest(lat, lon))]
    con.executemany("UPDATE ess SET city = ? WHERE rowid = ?", updates)
    con.execute("DROP TABLE IF EXISTS essentials")
    con.execute("CREATE TABLE essentials AS SELECT cat, name, kind, detail, city, lat, lon FROM ess")
    con.execute("CREATE INDEX essentials_cat_lat ON essentials (cat, lat)")
    con.execute("DROP TABLE ess")
    con.commit()

    print("  Building the search index…", file=sys.stderr)
    # Collapse street segments and duplicate entries to one per name and area.
    con.execute("CREATE TABLE best AS SELECT name, kind, layer, detail, city, MAX(score) AS score, lat, lon "
                "FROM raw GROUP BY name, kind, glat, glon")
    con.execute("DROP TABLE IF EXISTS places")
    con.execute("CREATE VIRTUAL TABLE places USING fts5(name, kind, detail, city, layer UNINDEXED,"
                " score UNINDEXED, lat UNINDEXED, lon UNINDEXED, tokenize='porter unicode61')")
    con.execute("INSERT INTO places SELECT name, kind, COALESCE(detail, ''), COALESCE(city, ''), layer, score, lat, lon FROM best")
    total = con.execute("SELECT COUNT(*) FROM places").fetchone()[0]
    addresses = con.execute("SELECT COUNT(*) FROM best WHERE layer = 3").fetchone()[0]
    con.execute("DROP TABLE best")
    con.execute("DROP TABLE raw")
    con.execute("DROP TABLE towns")
    con.execute("INSERT OR REPLACE INTO meta VALUES ('built', ?)", (str(time.time()),))
    con.execute("INSERT OR REPLACE INTO meta VALUES ('count', ?)", (str(total),))
    con.execute("INSERT OR REPLACE INTO meta VALUES ('addresses', ?)", (str(addresses),))
    con.commit()
    print("  Compacting…", file=sys.stderr)
    con.execute("VACUUM")
    con.close()
    os.replace(db_path, final_path)
    print(f"  Done: {total:,} searchable places, including {addresses:,} addresses.", file=sys.stderr)


# --------------------------------------------------------------------------
# Search
# --------------------------------------------------------------------------
def info(db_path):
    try:
        con = sqlite3.connect(db_path)
        meta = dict(con.execute("SELECT k, v FROM meta"))
        con.close()
        return {"built": float(meta.get("built", 0)), "count": int(meta.get("count", 0)),
                "addresses": int(meta.get("addresses", 0))}
    except (sqlite3.Error, ValueError):
        return None


def search(db_path, match, limit=8):
    if not match or not os.path.exists(db_path):
        return []
    try:
        con = sqlite3.connect(db_path)
        rows = con.execute("SELECT name, kind, layer, detail, city, score, lat, lon, bm25(places, 6.0, 3.0, 1.0, 1.5) "
                           "FROM places WHERE places MATCH ? ORDER BY bm25(places, 6.0, 3.0, 1.0, 1.5) LIMIT 60",
                           (match,)).fetchall()
        con.close()
    except sqlite3.Error:
        return []
    # Towns first, then points of interest, streets and addresses; within those, best match and best mapped.
    rows.sort(key=lambda r: ({0: 0, 1: 1, 3: 2, 2: 3}.get(r[2], 4), r[8] - 0.25 * int(r[5] or 0)))
    out = []
    for name, kind, layer, detail, city, score, lat, lon, _ in rows[:limit]:
        where = ", ".join(x for x in (detail, city) if x)
        out.append({"name": name, "kind": kind + (f" · {where}" if where else ""),
                    "lat": round(lat, 6), "lon": round(lon, 6), "file": "region.pmtiles",
                    "zoom": {0: 13, 1: 17, 2: 16, 3: 18}.get(layer, 16)})
    return out


def bearing(lat1, lon1, lat2, lon2):
    """Compass direction from point 1 to point 2: N, NE, E…"""
    y = math.sin(math.radians(lon2 - lon1)) * math.cos(math.radians(lat2))
    x = math.cos(math.radians(lat1)) * math.sin(math.radians(lat2)) - \
        math.sin(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.cos(math.radians(lon2 - lon1))
    deg = (math.degrees(math.atan2(y, x)) + 360) % 360
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][round(deg / 45) % 8]


def nearby(db_path, cat, lat, lon, limit=10):
    """The closest essentials of one kind (hospital, water…), searching wider until enough are found."""
    if cat not in ESSENTIALS or not os.path.exists(db_path):
        return None
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'essentials'").fetchone():
            con.close()
            return None                                   # built by an older version: needs a rebuild
        k = max(0.1, math.cos(math.radians(lat)))
        rows = []
        for km in (3, 15, 60, 250, 1000):
            dlat, dlon = km / 111.32, km / (111.32 * k)
            rows = con.execute("SELECT name, kind, detail, city, lat, lon FROM essentials WHERE cat = ? "
                               "AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?",
                               (cat, lat - dlat, lat + dlat, lon - dlon, lon + dlon)).fetchall()
            if len(rows) >= limit:
                break
        con.close()
    except sqlite3.Error:
        return None
    out = []
    for name, kind, detail, city, plat, plon in rows:
        d = math.hypot((plat - lat) * 111_320, (plon - lon) * 111_320 * k)
        out.append({"name": name or "", "kind": kind, "address": detail or "", "city": city or "",
                    "lat": round(plat, 6), "lon": round(plon, 6), "distance_m": round(d),
                    "direction": bearing(lat, lon, plat, plon)})
    return sorted(out, key=lambda r: r["distance_m"])[:limit]


def near(db_path, name, lat, lon, radius_m=300):
    """The place with this name closest to a point on the map (for the map's info popups)."""
    words = re.findall(r"\w+", name or "")
    if not words or not os.path.exists(db_path):
        return None
    match = " ".join(f'"{w}"' for w in words[:8])
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        rows = con.execute("SELECT name, kind, layer, detail, city, lat, lon FROM places WHERE places MATCH ? "
                           "AND layer != 3 LIMIT 400", (f"name : ({match})",)).fetchall()
        con.close()
    except sqlite3.Error:
        return None
    best = None
    for n, kind, layer, detail, city, plat, plon in rows:
        dy = (plat - lat) * 111_320
        dx = (plon - lon) * 111_320 * math.cos(math.radians(lat))
        d = math.hypot(dx, dy)
        if d <= radius_m and (best is None or d < best[0]):
            best = (d, {"name": n, "kind": kind, "address": detail or "", "city": city or "",
                        "lat": round(plat, 6), "lon": round(plon, 6), "distance_m": round(d)})
    return best[1] if best else None


# --------------------------------------------------------------------------
# Extra addresses from government address-point files (CSV)
# --------------------------------------------------------------------------
def _pick(header, *candidates):
    low = {h.lower().strip(): h for h in header}
    for c in candidates:
        if c in low:
            return low[c]
    return None


DIRS = {"N", "S", "E", "W", "NE", "NW", "SE", "SW"}


def _title(s):
    """'2550 NE BROADWAY STREET' -> '2550 NE Broadway Street', keeping directions and '5th' tidy."""
    s = " ".join(s.split())
    if not (s.isupper() or s.islower()):
        return s
    out = []
    for w in s.split(" "):
        u = w.upper()
        if u in DIRS or u.startswith("#"):
            out.append(u)
        elif re.fullmatch(r"\d+(ST|ND|RD|TH)", u):
            out.append(w.lower())
        elif re.fullmatch(r"\d+[A-Z]?", u):
            out.append(u)
        else:
            out.append(w.capitalize())
    return " ".join(out)


def add_addresses(db_path, csv_path, source="state"):
    """Merge an address-point CSV (NENA / Oregon Address Point standard and similar) into the index.
    Column names are detected automatically. Addresses already in OpenStreetMap are skipped."""
    import csv
    csv.field_size_limit(10_000_000)
    con = sqlite3.connect(db_path, timeout=60)
    print("  Loading existing addresses…", file=sys.stderr)
    seen = set()
    for name, lat, lon in con.execute("SELECT name, lat, lon FROM places WHERE layer = 3"):
        seen.add((name.lower(), round(lat, 3), round(lon, 3)))
    with open(csv_path, newline="", encoding="utf-8-sig", errors="replace") as f:
        rd = csv.reader(f)
        header = next(rd)
        col = {h: i for i, h in enumerate(header)}
        c_lon = _pick(header, "x", "long", "longitude", "lon", "point_x")
        c_lat = _pick(header, "y", "lat", "latitude", "point_y")
        c_full = _pick(header, "full_addr", "fulladdr", "full_address", "fulladdress", "address", "addr_full", "add_full")
        c_num = _pick(header, "add_number", "addnum", "address_number", "addr_num", "add_num", "house_number", "number")
        c_suf = _pick(header, "addnum_suf", "add_number_suffix")
        parts = [_pick(header, k) for k in ("st_premod", "st_predir", "st_pretyp", "st_presep", "st_name",
                                            "st_postyp", "st_posdir", "st_posmod")]
        c_street = _pick(header, "street", "street_name", "st_fullname", "fullname", "lst_name")
        c_unit = _pick(header, "unit", "unit_number", "addr_unit")
        c_city = _pick(header, "post_comm", "inc_muni", "msag_comm", "city", "postal_community", "community", "uninc_comm")
        if not (c_lon and c_lat):
            sys.exit(f"Couldn't find longitude/latitude columns in {csv_path}. Columns: {', '.join(header[:40])}")
        print(f"  Columns: position={c_lon},{c_lat} address={c_full or c_num} city={c_city}", file=sys.stderr)
        rows, added, skipped, bad = [], 0, 0, 0
        for r in rd:
            try:
                lon, lat = float(r[col[c_lon]]), float(r[col[c_lat]])
            except (ValueError, IndexError):
                bad += 1
                continue
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                bad += 1                      # projected coordinates, not degrees
                continue
            if c_full and r[col[c_full]].strip():
                addr = r[col[c_full]]
            else:
                num = r[col[c_num]].strip() if c_num else ""
                if c_suf and r[col[c_suf]].strip():
                    num += r[col[c_suf]].strip()
                street = " ".join(r[col[p]].strip() for p in parts if p and r[col[p]].strip()) \
                    or (r[col[c_street]].strip() if c_street else "")
                if not (num and street):
                    bad += 1
                    continue
                addr = f"{num} {street}"
                if c_unit and r[col[c_unit]].strip():
                    addr += f" #{r[col[c_unit]].strip()}"
            addr = _title(addr)
            city = _title(r[col[c_city]]) if c_city else ""
            key = (addr.lower(), round(lat, 3), round(lon, 3))
            if key in seen:
                skipped += 1
                continue
            seen.add(key)
            rows.append((addr, "address", "", city, 3, 4, lat, lon))
            if len(rows) >= 20000:
                con.executemany("INSERT INTO places VALUES (?,?,?,?,?,?,?,?)", rows)
                con.commit()
                added += len(rows)
                rows = []
                print(f"\r  {added:,} addresses added", end="", file=sys.stderr, flush=True)
        con.executemany("INSERT INTO places VALUES (?,?,?,?,?,?,?,?)", rows)
        added += len(rows)
    total = con.execute("SELECT COUNT(*) FROM places").fetchone()[0]
    addrs = con.execute("SELECT COUNT(*) FROM places WHERE layer = 3").fetchone()[0]
    con.execute("INSERT OR REPLACE INTO meta VALUES ('count', ?)", (str(total),))
    con.execute("INSERT OR REPLACE INTO meta VALUES ('addresses', ?)", (str(addrs),))
    con.execute("INSERT INTO places(places) VALUES ('optimize')")
    con.commit()
    con.close()
    print(f"\r  {added:,} new addresses added ({skipped:,} were already known, {bad:,} unusable rows).", file=sys.stderr)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "ingest":
        ingest(sys.argv[2], sys.stdin)
    elif len(sys.argv) == 4 and sys.argv[1] == "finish":
        finish(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 4 and sys.argv[1] == "add-addresses":
        add_addresses(sys.argv[2], sys.argv[3])
    else:
        sys.exit("usage: osm_places.py ingest BUILD_DB < geojsonseq  |  osm_places.py finish BUILD_DB FINAL_DB")
