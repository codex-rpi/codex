"""
Place index for CODEX: reads place names out of the offline map (.pmtiles) and
stores them in a small SQLite search index, so search can find towns, streets,
hospitals, schools, parks and so on, and link straight to them on the map.

Pure Python standard library: a minimal PMTiles v3 reader and a minimal
Mapbox Vector Tile decoder, enough to pull out named points.
"""
import math
import os
import sqlite3
import struct
import time
import zlib

# Which map layers to read, and how close two same-named items must be to count
# as duplicates (in degrees: 0.001 is about 100 m, 0.01 about 1 km).
LAYERS = {"places": (0, 0.001), "pois": (1, 0.001), "roads": (2, 0.01)}
NAME_KEYS = ("name:en", "name")
KIND_KEYS = ("kind", "pmap:kind")          # Protomaps v4 / v3 schemas
SKIP_KINDS = {"country", "region"}         # too broad to be useful as a map pin
KIND_LABELS = {"locality": "town or city", "neighbourhood": "neighbourhood", "macrohood": "district",
               "major_road": "road", "minor_road": "street", "highway": "highway", "path": "path",
               "other": "road"}


# --------------------------------------------------------------------------
# Low-level helpers
# --------------------------------------------------------------------------
def varint(buf, pos):
    result = shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7


def zigzag(n):
    return (n >> 1) ^ -(n & 1)


def fields(buf, pos, end):
    """Yield (field number, wire type, value) for a protobuf message slice.
    Length-delimited values are returned as (start, end) offsets."""
    while pos < end:
        key, pos = varint(buf, pos)
        num, wt = key >> 3, key & 7
        if wt == 0:
            val, pos = varint(buf, pos)
        elif wt == 1:
            val = buf[pos:pos + 8]
            pos += 8
        elif wt == 2:
            ln, pos = varint(buf, pos)
            val = (pos, pos + ln)
            pos += ln
        elif wt == 5:
            val = buf[pos:pos + 4]
            pos += 4
        else:
            raise ValueError(f"unsupported wire type {wt}")
        yield num, wt, val


def packed(buf, start, end):
    out, pos = [], start
    while pos < end:
        v, pos = varint(buf, pos)
        out.append(v)
    return out


def decompress(data, kind):
    if kind in (0, 1):            # unknown / none
        return data
    if kind == 2:                 # gzip
        return zlib.decompress(data, 47)
    raise ValueError("This map file uses a compression type CODEX can't read (only gzip is supported).")


# --------------------------------------------------------------------------
# PMTiles v3 reader
# --------------------------------------------------------------------------
class PMTiles:
    def __init__(self, path):
        self.f = open(path, "rb")
        h = self.f.read(127)
        if len(h) < 127 or h[:7] != b"PMTiles" or h[7] != 3:
            raise ValueError("Not a PMTiles version 3 file.")
        (self.root_off, self.root_len, self.meta_off, self.meta_len, self.leaf_off, self.leaf_len,
         self.data_off, self.data_len, self.n_addressed, self.n_entries, self.n_contents) = struct.unpack_from("<11Q", h, 8)
        (self.clustered, self.internal_comp, self.tile_comp, self.tile_type,
         self.minzoom, self.maxzoom) = struct.unpack_from("<6B", h, 96)
        if self.tile_type != 1:
            raise ValueError("The map file doesn't contain vector tiles.")

    def close(self):
        self.f.close()

    def read(self, off, length):
        self.f.seek(off)
        return self.f.read(length)

    def directory(self, off, length):
        buf = decompress(self.read(off, length), self.internal_comp)
        n, pos = varint(buf, 0)
        ids, last = [], 0
        for _ in range(n):
            v, pos = varint(buf, pos)
            last += v
            ids.append(last)
        runs, lens, offs = [], [], []
        for _ in range(n):
            v, pos = varint(buf, pos)
            runs.append(v)
        for _ in range(n):
            v, pos = varint(buf, pos)
            lens.append(v)
        for i in range(n):
            v, pos = varint(buf, pos)
            offs.append(offs[i - 1] + lens[i - 1] if v == 0 and i > 0 else v - 1)
        return list(zip(ids, runs, lens, offs))

    def tiles(self, zoom):
        """Yield (z, x, y, data_offset, length) for every stored tile at one zoom."""
        lo = (4 ** zoom - 1) // 3          # first tile id at this zoom
        hi = lo + 4 ** zoom                # first tile id of the next zoom
        seen_offsets = set()

        def walk(off, length, end_id):
            entries = self.directory(off, length)
            for i, (tid, run, ln, o) in enumerate(entries):
                nxt = entries[i + 1][0] if i + 1 < len(entries) else end_id
                if run == 0:               # pointer to a leaf directory covering [tid, nxt)
                    if tid < hi and nxt > lo:
                        yield from walk(self.leaf_off + o, ln, nxt)
                    continue
                first = max(tid, lo)
                if first >= min(tid + run, hi):
                    continue
                if o in seen_offsets:      # identical tile already read (e.g. open ocean)
                    continue
                seen_offsets.add(o)
                x, y = hilbert_xy(zoom, first - lo)
                yield zoom, x, y, self.data_off + o, ln

        yield from walk(self.root_off, self.root_len, 1 << 62)

    def count(self, zoom):
        return sum(1 for _ in self.tiles(zoom))

    def tile(self, off, length):
        return decompress(self.read(off, length), self.tile_comp)


def hilbert_xy(z, d):
    n = 1 << z
    x = y = 0
    s, t = 1, d
    while s < n:
        rx = 1 & (t // 2)
        ry = 1 & (t ^ rx)
        if ry == 0:
            if rx == 1:
                x, y = s - 1 - x, s - 1 - y
            x, y = y, x
        x += s * rx
        y += s * ry
        t //= 4
        s *= 2
    return x, y


def tile_to_lonlat(z, x, y, px, py, extent):
    n = 1 << z
    lon = (x + px / extent) / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + py / extent) / n))))
    return lon, lat


# --------------------------------------------------------------------------
# Vector tile decoding: only named features from the layers we want
# --------------------------------------------------------------------------
def decode_value(buf, s, e):
    for num, wt, v in fields(buf, s, e):
        if num == 1:
            return buf[v[0]:v[1]].decode("utf-8", "replace")
        if num == 2:
            return struct.unpack("<f", v)[0]
        if num == 3:
            return struct.unpack("<d", v)[0]
        if num in (4, 5):
            return v
        if num == 6:
            return zigzag(v)
        if num == 7:
            return bool(v)
    return None


def named_features(buf, z, x, y):
    """Yield (layer, name, kind, lon, lat) for named features in one tile."""
    for num, _, (ls, le) in ((n, w, v) for n, w, v in fields(buf, 0, len(buf)) if n == 3):
        name = None
        extent = 4096
        keys, values, feats = [], [], []
        for fnum, _, v in fields(buf, ls, le):
            if fnum == 1:
                name = buf[v[0]:v[1]].decode("utf-8", "replace")
            elif fnum == 5:
                extent = v
            elif fnum == 3:
                keys.append(v)
            elif fnum == 4:
                values.append(v)
            elif fnum == 2:
                feats.append(v)
        if name not in LAYERS:
            continue
        keys = [buf[s:e].decode("utf-8", "replace") for s, e in keys]
        want = {i for i, k in enumerate(keys) if k in NAME_KEYS or k in KIND_KEYS}
        if not want:
            continue
        cache = {}
        for fs, fe in feats:
            tags, geom = [], []
            for fnum, wt, v in fields(buf, fs, fe):
                if fnum == 2:
                    tags = packed(buf, *v) if wt == 2 else [v]
                elif fnum == 4:
                    geom = packed(buf, v[0], min(v[1], v[0] + 15)) if wt == 2 else [v]
            props = {}
            for i in range(0, len(tags) - 1, 2):
                k = tags[i]
                if k in want:
                    vi = tags[i + 1]
                    if vi not in cache:
                        cache[vi] = decode_value(buf, *values[vi])
                    props[keys[k]] = cache[vi]
            label = next((props[k] for k in NAME_KEYS if isinstance(props.get(k), str) and props[k].strip()), None)
            if not label or len(geom) < 3 or geom[0] & 7 != 1:
                continue
            kind = next((props[k] for k in KIND_KEYS if isinstance(props.get(k), str)), "")
            if kind in SKIP_KINDS:
                continue
            lon, lat = tile_to_lonlat(z, x, y, zigzag(geom[1]), zigzag(geom[2]), extent)
            yield name, label.strip(), kind, lon, lat


# --------------------------------------------------------------------------
# Index building and searching
# --------------------------------------------------------------------------
def open_db(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path, timeout=30)
    con.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
    return con


def build(maps_dir, db_path, state):
    """(Re)build the place index from every .pmtiles file in maps_dir."""
    files = sorted(f for f in os.listdir(maps_dir) if f.endswith(".pmtiles")) if os.path.isdir(maps_dir) else []
    tmp = db_path + ".building"
    if os.path.exists(tmp):
        os.remove(tmp)
    con = open_db(tmp)
    con.execute("CREATE TABLE raw (name TEXT, kind TEXT, layer INTEGER, glat INTEGER, glon INTEGER,"
                " lat REAL, lon REAL, file TEXT, PRIMARY KEY (name, kind, glat, glon))")
    state.update(running=True, done=0, total=0, error=None, phase="Counting map tiles")
    try:
        jobs = []
        for fname in files:
            pm = PMTiles(os.path.join(maps_dir, fname))
            zmax = min(pm.maxzoom, 15)
            for z in sorted({min(pm.maxzoom, 12), zmax}):
                if z >= pm.minzoom:
                    jobs.append((fname, z, pm.count(z)))
            pm.close()
        state["total"] = sum(n for _, _, n in jobs)
        state["phase"] = "Reading place names"
        batch = []
        for fname, z, _ in jobs:
            pm = PMTiles(os.path.join(maps_dir, fname))
            for tz, tx, ty, off, ln in pm.tiles(z):
                try:
                    data = pm.tile(off, ln)
                    for layer, label, kind, lon, lat in named_features(data, tz, tx, ty):
                        rank, grid = LAYERS[layer]
                        batch.append((label, kind, rank, round(lat / grid), round(lon / grid), lat, lon, fname))
                except Exception:
                    pass                      # one damaged tile shouldn't stop the whole index
                state["done"] += 1
                if len(batch) >= 5000:
                    con.executemany("INSERT OR IGNORE INTO raw VALUES (?,?,?,?,?,?,?,?)", batch)
                    con.commit()
                    batch = []
            pm.close()
        con.executemany("INSERT OR IGNORE INTO raw VALUES (?,?,?,?,?,?,?,?)", batch)
        state["phase"] = "Finishing"
        con.execute("CREATE VIRTUAL TABLE places USING fts5(name, kind UNINDEXED, layer UNINDEXED,"
                    " lat UNINDEXED, lon UNINDEXED, file UNINDEXED, tokenize='unicode61')")
        con.execute("INSERT INTO places SELECT name, kind, layer, lat, lon, file FROM raw")
        con.execute("DROP TABLE raw")
        sig = signature(maps_dir)
        con.execute("INSERT OR REPLACE INTO meta VALUES ('signature', ?)", (sig,))
        con.commit()
        state["count"] = con.execute("SELECT COUNT(*) FROM places").fetchone()[0]
        con.execute("VACUUM")
        con.close()
        os.replace(tmp, db_path)
        state["last"] = time.time()
    except Exception as e:
        state["error"] = str(e)
        con.close()
        if os.path.exists(tmp):
            os.remove(tmp)
    finally:
        state.update(running=False, phase="")


def signature(maps_dir):
    try:
        return ";".join(f"{f}:{os.path.getmtime(os.path.join(maps_dir, f))}"
                        for f in sorted(os.listdir(maps_dir)) if f.endswith(".pmtiles"))
    except OSError:
        return ""


def needs_build(maps_dir, db_path):
    sig = signature(maps_dir)
    if not sig:
        return False
    try:
        con = open_db(db_path)
        row = con.execute("SELECT v FROM meta WHERE k = 'signature'").fetchone()
        con.close()
        return not row or row[0] != sig
    except sqlite3.Error:
        return True


def count(db_path):
    try:
        con = sqlite3.connect(db_path)
        n = con.execute("SELECT COUNT(*) FROM places").fetchone()[0]
        con.close()
        return n
    except sqlite3.Error:
        return 0


def search(db_path, match, limit=8):
    if not match or not os.path.exists(db_path):
        return []
    try:
        con = sqlite3.connect(db_path)
        rows = con.execute("SELECT name, kind, layer, lat, lon, file, bm25(places) FROM places "
                           "WHERE places MATCH ? ORDER BY bm25(places) LIMIT 40", (match,)).fetchall()
        con.close()
    except sqlite3.Error:
        return []
    rows.sort(key=lambda r: (r[2], r[6], len(r[0])))      # towns first, then POIs, then streets
    out, seen = [], set()
    for name, kind, layer, lat, lon, fname, _ in rows:
        key = (name.lower(), kind)
        if key in seen and layer == 2:                       # one entry per street name
            continue
        seen.add(key)
        out.append({"name": name, "kind": KIND_LABELS.get(kind, (kind or "place").replace("_", " ")),
                    "lat": round(lat, 6), "lon": round(lon, 6), "file": fname,
                    "zoom": {0: 13, 1: 17, 2: 16}.get(layer, 15)})
        if len(out) >= limit:
            break
    return out
