#!/usr/bin/env python3
"""
CODEX API: search and admin controls.

Code layout: this file has search and the web API. The rest is split by job:
  config.py      where files live, and the settings file      search.py      ranking and Kiwix
  file_index.py  searching inside your files                  jobs.py        book indexes, spelling list
  system.py      services and disk use                        extras.py      notice board, QR sign, pins
  maps_mgr.py    downloading map regions                      osm_places.py  place and address search
  library_mgr.py downloading libraries                        books.py, spelling.py, places.py: indexers

Runs on 127.0.0.1:8082 behind Nginx. Uses the Python standard library, plus
`pdftotext` (poppler-utils) for PDFs, python3-libzim for book indexes and the
spelling list, and `sudo systemctl` for the few admin actions allowed in
/etc/sudoers.d/codex-api.

Public:   GET  /api/search?q=...&only=all|places|wiki|books|medical|files[&exact=1]
          GET  /api/places/near?name=&lat=&lon=   details for a place clicked on the map
          GET  /api/places/nearby?cat=&lat=&lon=  closest hospitals, water… (cat: hospital, water, fuel…)
          GET  /api/whereami                      this Pi's network name and addresses, for the home page
          GET  /api/notice                        the home page notice board; POST /api/admin/notice {"text"}
          GET  /api/admin/sign                    printable sign with Wi-Fi and address QR codes
          GET  /api/pins                          saved pins; POST /api/admin/pins {id?, name, note, lat, lon}
Admin (Nginx asks for the admin password before these are reached):
          GET  /api/admin/status
          GET  /api/admin/library            installed libraries, downloads, indexes
          GET  /api/admin/catalog?q=         libraries available to download
          GET  /api/admin/bundles[/<id>]     ready-made library sets; POST /bundles/download {"id", "files"}
          POST /api/admin/reindex            re-read the file folder
          POST /api/admin/spelling           rebuild the spelling word list
          GET  /api/admin/files              space used and folders
          GET  /api/admin/storage            what is using the disk
          GET  /api/admin/maps               map download status; GET /maps/regions = every region in the world
          POST /api/admin/maps/build {"states": [region ids], "zoom", "places", "check"} | /maps/cancel
          GET  /api/admin/synonyms           POST it {"text"} to save, or /reset
          POST /api/admin/rebuild-places
          POST /api/admin/library/settings   {"file", "group", "priority"}
          POST /api/admin/library/index | index-stop | index-remove   {"file"}
          POST /api/admin/library/download | cancel | delete
          POST /api/admin/restart-kiwix
          POST /api/admin/power              {"action": "shutdown"|"reboot"}
"""
import json
import os
import shutil
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import books
import bundles
import library_mgr
import maps_mgr
import osm_places
import places
import search as S
import spelling
from config import (BOOKS_DIR, BUILT_IN_SEARCH, DATA, INDEX, MAPS, OSM_DB, PLACES_DB, PORT, SPELL_DB, ZIM_DIR,
                    load_settings, save_settings, reset_synonyms, save_synonyms, set_library,
                    synonyms_path, synonyms_state)
from extras import (delete_pin, get_notice, get_wifi, load_pins, save_pin, set_notice, set_wifi, sign_page,
                    whereami)
from file_index import files_summary, index_state, reindex, search_files
from jobs import books_state, remove_index, spelling_state, start_indexing, start_spelling, stop_indexing
from system import map_files, service_active, storage, sudo

FILTERS = ("all", "places", "wiki", "books", "medical", "files")
SECTIONS = ("medical", "wiki", "books", "files", "places")   # tie-break order

place_state = {"running": False, "done": 0, "total": 0, "count": None, "last": None, "error": None, "phase": ""}
place_lock = threading.Lock()
library = None                                       # library_mgr.Manager, created at start-up
mapper = None                                        # maps_mgr.Builder, created at start-up


# --------------------------------------------------------------------------
# Places
# --------------------------------------------------------------------------
def build_places():
    if not place_lock.acquire(blocking=False):
        return
    try:
        places.build(MAPS, PLACES_DB, place_state)
    finally:
        place_lock.release()


def search_places(q, limit=8):
    if os.path.exists(OSM_DB):
        found = osm_places.search(OSM_DB, S.fts_query(q), limit)
        if found:
            return found
    return places.search(PLACES_DB, S.fts_query(q), limit)


def map_link(p):
    qs = {"lat": p["lat"], "lon": p["lon"], "z": p["zoom"], "label": p["name"]}
    if p.get("file") and p["file"] != "region.pmtiles":
        qs["file"] = p["file"]
    return "/maps/?" + urllib.parse.urlencode(qs)


# --------------------------------------------------------------------------
# Search
# --------------------------------------------------------------------------
def book_results(words, zims, limit=12):
    """Matching pages from the book text indexes, shaped like Kiwix results."""
    if not os.path.isdir(BOOKS_DIR) or not zims:
        return []
    titles = {b["path"]: b["title"] for b in S.kiwix_books() if b.get("path")}
    out = []
    for rank, h in enumerate(books.search(BOOKS_DIR, ZIM_DIR, words, limit, zims)):
        lib = h["zim"][:-4]
        out.append({"title": h["title"], "url": f"/wiki/content/{lib}/" + urllib.parse.quote(h["path"]),
                    "book": titles.get(lib, lib), "snippet": h["snippet"], "book_rank": rank})
    return out


def library_search(queries, libs, weights, big):
    """Kiwix + book-index results for the query and its synonyms, ranked together."""
    if not libs:
        return []
    zims = {lib + ".zim" for lib in libs}

    def one(job):
        q, factor = job
        found = S.search_kiwix(q, libs, per_book=20 if big else 10)
        found += [(r, 0, False) for r in book_results(S.words_of(q) or [q], zims, 20 if big else 12)]
        return q, factor, found

    best = {}
    with ThreadPoolExecutor(max_workers=3) as ex:
        for q, factor, found in ex.map(one, queries):
            S.rank_library(found, q, weights, factor, into=best)
    return S.finish_library(best, 80 if big else 30)


def run_search(q, only="all"):
    settings = load_settings()
    info = {b["path"]: S.lib_settings(b["path"], settings) for b in S.kiwix_books() if b.get("path")}
    weights = {p: i["weight"] for p, i in info.items()}
    groups = S.GROUPS if only == "all" else (only,) if only in S.GROUPS else ()
    libs = {p for p, i in info.items() if i["group"] in groups}
    big = only != "all"                                  # one kind only: show more of it
    queries = [(q, 1.0)] + [(a, 0.9) for a in S.alternates(q, [synonyms_path()])]
    words = S.words_of(q)

    with ThreadPoolExecutor(max_workers=3) as ex:
        f_places = ex.submit(search_places, q, 30 if big else 8) if only in ("all", "places") else None
        f_files = ex.submit(search_files, q, 40 if big else 10) if only in ("all", "files") else None
        f_lib = ex.submit(library_search, queries, libs, weights, big)
        found_places = [dict(p, url=map_link(p)) for p in (f_places.result() if f_places else [])]
        files = f_files.result() if f_files else []
        lib = f_lib.result()
    if f_files and not files:
        for alt, _ in queries[1:]:
            files = search_files(alt, 40 if big else 10)
            if files:
                break

    sections = {"places": found_places, "files": files}
    for g in S.GROUPS:
        sections[g] = [dict(r, group=g) for r in lib if info.get(r["lib"], {}).get("group") == g]

    # How sure we are that each result is what was wanted (0..~1.4), for ordering and Best matches.
    strength = {
        "places": [S.place_strength(p, q, words) for p in found_places],
        "files": [S.file_strength(f, words, i) for i, f in enumerate(files)],
    }
    for g in S.GROUPS:
        strength[g] = [S.library_strength(r, q, words) for r in sections[g]]
    top = {k: max(v[:3], default=0) - SECTIONS.index(k) * 0.001 for k, v in strength.items()}
    order = [k for k in sorted(top, key=lambda k: -top[k]) if sections[k]]

    # Best matches: only worth showing when there's a lot to scroll through.
    best = []
    if only == "all" and len(order) > 1 and sum(len(sections[k]) for k in order) >= 8:
        cands = sorted(((s, k, i) for k in order for i, s in enumerate(strength[k][:5]) if s >= 0.8),
                       key=lambda x: -x[0])
        per = {}
        for s, k, i in cands:
            if per.get(k, 0) < 3 and len(best) < 5:
                per[k] = per.get(k, 0) + 1
                best.append({"type": k, "item": sections[k][i]})
        if all(b["type"] == order[0] for b in best):     # they'd just repeat the first section
            best = []

    return {"q": q, "only": only, "order": order, "best": best,
            "counts": {k: len(v) for k, v in sections.items()},
            "alternates": [a for a, _ in queries[1:]], **sections}


def do_search(q, only, exact=False):
    """Search, plus a spelling suggestion. exact: the user asked for these words as typed."""
    res = run_search(q, only)
    fix = None if exact else spelling.suggest(SPELL_DB, q, skip=S.STOPWORDS)
    if fix and fix.lower() != q.lower():
        if not any(res["counts"].values()):
            fixed = run_search(fix, only)               # nothing found: show the corrected search instead
            if any(fixed["counts"].values()):
                fixed["corrected_from"] = q
                return fixed
        res["suggestion"] = fix
    return res


# --------------------------------------------------------------------------
# Admin
# --------------------------------------------------------------------------


def sys_status():
    usage = shutil.disk_usage(DATA) if os.path.exists(DATA) else None
    temp = mem = uptime = None
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            temp = int(f.read().strip()) / 1000
    except Exception:
        pass
    try:
        with open("/proc/meminfo") as f:
            mem = {k: int(v.split()[0]) * 1024 for k, v in (line.split(":") for line in f)}
    except Exception:
        mem = {}
    try:
        with open("/proc/uptime") as f:
            uptime = float(f.read().split()[0])
    except Exception:
        pass
    return {
        "services": {s: service_active(s) for s in ("nginx", "filebrowser", "kiwix")},
        # Kiwix only starts once there's at least one library to serve.
        "zims": len([f for f in os.listdir(ZIM_DIR) if f.endswith(".zim")]) if os.path.isdir(ZIM_DIR) else 0,
        "index": dict(index_state),
        "spelling": spelling_state(),
        "places": dict(place_state, count=place_state["count"] if place_state["count"] is not None
                       else places.count(PLACES_DB), has_map=bool(places.signature(MAPS)),
                       osm=osm_places.info(OSM_DB)),
        "disk": {"total": usage.total, "used": usage.used, "free": usage.free} if usage else None,
        "temp_c": temp,
        "memory": {"total": mem.get("MemTotal"), "available": mem.get("MemAvailable")},
        "uptime_s": uptime,
        "books": [b["title"] for b in S.kiwix_books()],
        "maps": map_files(),
    }


def library_state():
    usage = shutil.disk_usage(ZIM_DIR) if os.path.isdir(ZIM_DIR) else None
    settings = load_settings()
    installed = library.installed()
    for item in installed:
        lib = item.get("file", "")[:-4]
        item.update(S.lib_settings(lib, settings))
        item.pop("weight", None)
        item["built_in_search"] = bool(BUILT_IN_SEARCH.match(item.get("file", "")))
    titles = {b["path"] + ".zim": b["title"] for b in S.kiwix_books() if b.get("path")}
    for item in installed:                         # not loaded in Kiwix yet: still give it a readable name
        f = item.get("file", "")
        if f not in titles and S.friendly(f):
            titles[f] = S.friendly(f)
    return {"installed": installed, "queue": library.status(), "free": usage.free if usage else None,
            "titles": titles,
            "books": books_state()}


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "CODEX"

    def log_message(self, *args):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n or n > 400_000:
            return {}
        try:
            return json.loads(self.rfile.read(n))
        except Exception:
            return {}

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(u.query)
        g = lambda k, d="": (qs.get(k) or [d])[0]
        if u.path == "/api/search":
            q, only = g("q").strip()[:200], g("only", "all")
            if only not in FILTERS:
                only = "all"
            if not q:
                return self.send_json({"q": "", "only": only, "order": [], "best": [], "counts": {}})
            return self.send_json(do_search(q, only, g("exact") == "1"))
        if u.path == "/api/whereami":
            return self.send_json(whereami())
        if u.path == "/api/notice":
            return self.send_json(get_notice())
        if u.path == "/api/admin/wifi":
            return self.send_json(get_wifi())
        if u.path == "/api/admin/sign":
            body = sign_page().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if u.path == "/api/pins":
            return self.send_json(load_pins())
        if u.path == "/api/places/nearby":
            try:
                lat, lon = float(g("lat")), float(g("lon"))
            except ValueError:
                return self.send_json({"error": "lat and lon needed"}, 400)
            found = osm_places.nearby(OSM_DB, g("cat"), lat, lon)
            return self.send_json({"results": found or [], "rebuild": found is None and os.path.exists(OSM_DB)})
        if u.path == "/api/places/near":
            try:
                lat, lon = float(g("lat")), float(g("lon"))
            except ValueError:
                return self.send_json({"error": "lat and lon needed"}, 400)
            return self.send_json({"place": osm_places.near(OSM_DB, g("name")[:200], lat, lon)})
        if u.path == "/api/admin/status":
            return self.send_json(sys_status())
        if u.path == "/api/admin/maps/regions":
            return self.send_json(mapper.region_list())
        if u.path == "/api/admin/maps":
            return self.send_json(mapper.status())
        if u.path == "/api/admin/storage":
            return self.send_json(storage())
        if u.path == "/api/admin/files":
            return self.send_json(dict(files_summary(), index=dict(index_state)))
        if u.path == "/api/admin/synonyms":
            return self.send_json(synonyms_state())
        if u.path == "/api/admin/library":
            return self.send_json(library_state())
        if u.path == "/api/admin/bundles":
            files = [f["file"] for f in library.installed()]
            free = shutil.disk_usage(ZIM_DIR).free if os.path.isdir(ZIM_DIR) else None
            return self.send_json({"bundles": bundles.summary(files), "free": free})
        if u.path.startswith("/api/admin/bundles/"):
            try:
                res = bundles.resolve(u.path.rsplit("/", 1)[-1], library)
            except ValueError as e:
                return self.send_json({"error": str(e)}, 502)
            res["free"] = shutil.disk_usage(ZIM_DIR).free if os.path.isdir(ZIM_DIR) else None
            return self.send_json(res)
        if u.path == "/api/admin/catalog":
            try:
                start = max(0, int(g("start", "0")))
            except ValueError:
                start = 0
            try:
                res = library.catalog(g("q").strip()[:100], g("lang", "eng")[:8], start)
                for it in res.get("results", []):
                    it["title"] = S.friendly(it.get("file", ""), it.get("title", ""))
                return self.send_json(res)
            except Exception as e:
                return self.send_json({"error": "Couldn't reach the Kiwix catalogue. "
                                                f"Is the Pi connected to the internet? ({e})"}, 502)
        self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        # Only accept JSON. A web page elsewhere can't send that without the browser asking
        # first, so it can't trick a logged-in admin's browser into pressing buttons here.
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send_json({"ok": False, "error": "Expected JSON."}, 415)
        body = self.read_json()
        f = str(body.get("file", ""))
        actions = {
            "/api/admin/reindex": lambda: threading.Thread(target=reindex, daemon=True).start(),
            "/api/admin/rebuild-places": lambda: threading.Thread(target=build_places, daemon=True).start(),
            "/api/admin/spelling": start_spelling,
            "/api/admin/synonyms": lambda: save_synonyms(body.get("text")),
            "/api/admin/synonyms/reset": reset_synonyms,
            "/api/admin/library/settings": lambda: set_library(f, body.get("group"), body.get("priority")),
            "/api/admin/library/index": lambda: start_indexing(f),
            "/api/admin/library/index-stop": stop_indexing,
            "/api/admin/library/index-remove": lambda: remove_index(f),
            "/api/admin/library/download": lambda: library.add(
                str(body.get("url", "")), str(body.get("title", ""))[:200], body.get("size"),
                bool(body.get("replace", True))),
            "/api/admin/maps/build": lambda: mapper.start(body.get("states"), int(body.get("zoom") or 15),
                                                          body.get("places", True), bool(body.get("check"))),
            "/api/admin/maps/cancel": lambda: mapper.cancel(),
            "/api/admin/maps/places": lambda: mapper.start_places(),
            "/api/admin/maps/regions-refresh": lambda: mapper.load_index(force=True),
            "/api/admin/pins": lambda: save_pin(body),
            "/api/admin/notice": lambda: set_notice(body.get("text")),
            "/api/admin/wifi": lambda: set_wifi(body),
            "/api/admin/pins/delete": lambda: delete_pin(str(body.get("id", ""))),
            "/api/admin/bundles/download": lambda: bundles.download(str(body.get("id", "")),
                                                                  [str(f) for f in body.get("files") or []], library),
            "/api/admin/library/cancel": lambda: library.cancel(str(body.get("id", ""))),
            "/api/admin/library/delete": lambda: (library.delete(f), remove_index(f)),  # its index goes too
        }
        if path in actions:
            try:
                actions[path]()
                return self.send_json({"ok": True})
            except ValueError as e:
                return self.send_json({"ok": False, "error": str(e)}, 400)
        if path == "/api/admin/restart-kiwix":
            r = sudo("restart", "kiwix")
            S.forget_catalog()
            return self.send_json({"ok": r.returncode == 0, "error": r.stderr.strip()})
        if path == "/api/admin/power":
            action = {"shutdown": "poweroff", "reboot": "reboot"}.get(body.get("action"))
            if not action:
                return self.send_json({"ok": False}, 400)
            self.send_json({"ok": True})
            threading.Timer(1.5, lambda: sudo(action)).start()
            return
        self.send_json({"error": "not found"}, 404)


# --------------------------------------------------------------------------
# Start-up
# --------------------------------------------------------------------------
def periodic_reindex():
    while True:
        reindex()
        if places.needs_build(MAPS, PLACES_DB) and not place_state["running"]:
            threading.Thread(target=build_places, daemon=True).start()   # new or changed map file
        time.sleep(900)  # every 15 minutes: only new or changed files are read


def library_changed():
    """A library was added or removed: reload Kiwix and forget the cached list of libraries."""
    sudo("restart", "kiwix")
    S.forget_catalog()


if __name__ == "__main__":
    os.makedirs(INDEX, exist_ok=True)
    library = library_mgr.Manager(ZIM_DIR, os.path.join(INDEX, "downloads.json"), library_changed)
    mapper = maps_mgr.Builder(MAPS, INDEX, lambda: threading.Thread(target=build_places, daemon=True).start(),
                              load_settings, save_settings)
    threading.Thread(target=periodic_reindex, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
