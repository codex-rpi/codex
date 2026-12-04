"""
The Pi itself: running commands, the services CODEX manages, and what is using
the disk.
"""
import os
import shutil
import subprocess
import time

import search as S
from config import BOOKS_DIR, DATA, FILES, INDEX, INDEX_DB, MAPS, OSM_DB, PLACES_DB, SPELL_DB, ZIM_DIR

def run(cmd, timeout=20):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception as e:
        return subprocess.CompletedProcess(cmd, 1, "", str(e))


def service_active(name):
    return run(["systemctl", "is-active", name]).stdout.strip() == "active"


def sudo(*args):
    return run(["sudo", "-n", "/usr/bin/systemctl", *args], timeout=120)


_storage_cache = {"t": 0, "data": None}


def du(path):
    """Space a file or folder really takes on disk."""
    if os.path.isfile(path):
        return os.stat(path).st_blocks * 512
    total = 0
    for root, _, names in os.walk(path):
        for n in names:
            try:
                total += os.lstat(os.path.join(root, n)).st_blocks * 512
            except OSError:
                pass
    return total


def storage():
    """What is using the disk, by kind, plus the biggest single items."""
    if time.time() - _storage_cache["t"] < 60 and _storage_cache["data"]:
        return _storage_cache["data"]
    usage = shutil.disk_usage(DATA)
    titles = {b["path"] + ".zim": b["title"] for b in S.kiwix_books() if b.get("path")}
    big = []

    zims = partial = 0
    for f in os.listdir(ZIM_DIR) if os.path.isdir(ZIM_DIR) else []:
        n = du(os.path.join(ZIM_DIR, f))
        if f.endswith(".zim"):
            zims += n
            big.append({"name": titles.get(f) or S.friendly(f, f), "detail": f, "size": n, "tab": "library"})
        else:
            partial += n                                  # unfinished downloads
    for f in os.listdir(MAPS) if os.path.isdir(MAPS) else []:
        if f.endswith(".pmtiles"):
            big.append({"name": "Map: " + f, "detail": "maps/" + f, "size": du(os.path.join(MAPS, f)), "tab": "maps"})
    osm_dir = os.path.join(DATA, "osm")
    place_files = [OSM_DB, OSM_DB + "-wal", PLACES_DB, os.path.join(INDEX, "osm_places.building.db")]
    places_size = du(osm_dir) + sum(du(p) for p in place_files if os.path.exists(p))
    if os.path.exists(OSM_DB):
        big.append({"name": "Place and address search", "detail": "index/osm_places.db", "size": du(OSM_DB), "tab": "maps"})

    groups = [
        {"key": "library", "label": "Libraries", "size": zims, "tab": "library"},
        {"key": "downloads", "label": "Unfinished downloads", "size": partial, "tab": "library"},
        {"key": "books", "label": "Book text indexes", "size": du(BOOKS_DIR) if os.path.isdir(BOOKS_DIR) else 0,
         "tab": "library"},
        {"key": "maps", "label": "Maps", "size": du(MAPS), "tab": "maps"},
        {"key": "places", "label": "Place search data", "size": places_size, "tab": "maps"},
        {"key": "files", "label": "Your files", "size": du(FILES) if os.path.isdir(FILES) else 0, "tab": "files"},
        {"key": "search", "label": "Search indexes", "size": sum(du(p) for p in (INDEX_DB, SPELL_DB) if os.path.exists(p)),
         "tab": "search"},
    ]
    groups = [g for g in groups if g["size"] > 0]
    counted = sum(g["size"] for g in groups)
    groups.append({"key": "other", "label": "System and everything else", "size": max(0, usage.used - counted),
                   "tab": None})
    data = {"total": usage.total, "used": usage.used, "free": usage.free, "groups": groups,
            "biggest": sorted(big, key=lambda b: -b["size"])[:8]}
    _storage_cache.update(t=time.time(), data=data)
    return data


def map_files():
    out = []
    for f in sorted(os.listdir(MAPS)) if os.path.isdir(MAPS) else []:
        full = os.path.join(MAPS, f)
        if f.endswith(".pmtiles") and os.path.isfile(full):
            st = os.stat(full)
            out.append({"file": f, "size": st.st_size, "modified": st.st_mtime})
    return out
