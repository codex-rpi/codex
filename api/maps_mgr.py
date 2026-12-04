"""
Map regions for CODEX: pick countries, states or regions anywhere in the world in
the admin page, and CODEX downloads a street map covering them (and, if asked,
refreshes place and address search).

The list of regions, their outlines and their OpenStreetMap downloads come from
Geofabrik's index (the same source place search uses).

The map comes from Protomaps' free daily world map. `pmtiles extract` reads
only the parts covering the chosen states, so the world file (140 GB) is never
downloaded. The result replaces maps/region.pmtiles when it's complete, so the
current map keeps working until then.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
import urllib.request

BUILDS = "https://build-metadata.protomaps.dev/builds.json"
PLANET = "https://build.protomaps.com/{}"
GEO_INDEX = "https://download.geofabrik.de/index-v1.json"
PMTILES = shutil.which("pmtiles") or "/usr/local/bin/pmtiles"
OSM_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "osm.sh")

# US state codes saved by the older, US-only version of this page.
OLD_STATES = {'AL': 'Alabama',
              'AK': 'Alaska',
              'AZ': 'Arizona',
              'AR': 'Arkansas',
              'CA': 'California',
              'CO': 'Colorado',
              'CT': 'Connecticut',
              'DE': 'Delaware',
              'DC': 'District of Columbia',
              'FL': 'Florida',
              'GA': 'Georgia',
              'HI': 'Hawaii',
              'ID': 'Idaho',
              'IL': 'Illinois',
              'IN': 'Indiana',
              'IA': 'Iowa',
              'KS': 'Kansas',
              'KY': 'Kentucky',
              'LA': 'Louisiana',
              'ME': 'Maine',
              'MD': 'Maryland',
              'MA': 'Massachusetts',
              'MI': 'Michigan',
              'MN': 'Minnesota',
              'MS': 'Mississippi',
              'MO': 'Missouri',
              'MT': 'Montana',
              'NE': 'Nebraska',
              'NV': 'Nevada',
              'NH': 'New Hampshire',
              'NJ': 'New Jersey',
              'NM': 'New Mexico',
              'NY': 'New York',
              'NC': 'North Carolina',
              'ND': 'North Dakota',
              'OH': 'Ohio',
              'OK': 'Oklahoma',
              'OR': 'Oregon',
              'PA': 'Pennsylvania',
              'RI': 'Rhode Island',
              'SC': 'South Carolina',
              'SD': 'South Dakota',
              'TN': 'Tennessee',
              'TX': 'Texas',
              'UT': 'Utah',
              'VT': 'Vermont',
              'VA': 'Virginia',
              'WA': 'Washington',
              'WV': 'West Virginia',
              'WI': 'Wisconsin',
              'WY': 'Wyoming'}
DETAIL = {15: "Full detail (buildings and house numbers)", 13: "Lighter (streets, about a quarter of the size)"}


UA = {"User-Agent": "CODEX/1.0 (offline library; pmtiles extract)"}   # the default Python one gets blocked


def latest_build():
    """Newest daily world map, e.g. '20261202.pmtiles'."""
    try:
        with urllib.request.urlopen(urllib.request.Request(BUILDS, headers=UA), timeout=30) as r:
            builds = json.load(r)
        keys = sorted(b["key"] for b in builds if re.fullmatch(r"\d{8}\.pmtiles", b.get("key", "")))
        if keys:
            return keys[-1]
    except Exception:
        pass
    # The build list isn't reachable: look for the newest file directly, going back up to two weeks.
    for days in range(15):
        key = time.strftime("%Y%m%d", time.gmtime(time.time() - days * 86400)) + ".pmtiles"
        try:
            req = urllib.request.Request(PLANET.format(key), method="HEAD", headers=UA)
            with urllib.request.urlopen(req, timeout=20):
                return key
        except Exception:
            continue
    raise RuntimeError("Couldn't reach Protomaps to find the newest map. Is the Pi connected to the internet?")


def parse_size(text):
    """'... archive size of 2.3 GB' -> bytes."""
    m = re.findall(r"archive size of ([\d.]+)\s*([KMGT]?i?B)", text)
    if not m:
        return None
    n, unit = m[-1]
    return int(float(n) * {"B": 1, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12,
                           "KiB": 1024, "MiB": 1024 ** 2, "GiB": 1024 ** 3, "TiB": 1024 ** 4}[unit])


def local_name(url):
    """Same naming as osm.sh: '.../europe/germany-latest.osm.pbf' -> 'europe-germany'."""
    path = url.split("://", 1)[-1].split("/", 1)[-1]
    return path[: -len("-latest.osm.pbf")].replace("/", "-") if path.endswith("-latest.osm.pbf") else path


def remote_size(url):
    try:
        req = urllib.request.Request(url, method="HEAD", headers=UA)
        with urllib.request.urlopen(req, timeout=20) as r:
            return int(r.headers.get("Content-Length") or 0)
    except Exception:
        return 0


def gb(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e8 else f"{max(1, round(n / 1e6))} MB"


def dir_size(path):
    """Space actually written: pmtiles reserves the full file size up front, so count real blocks."""
    total = 0
    for root, _, names in os.walk(path):
        for n in names:
            try:
                total += os.stat(os.path.join(root, n)).st_blocks * 512
            except OSError:
                pass
    return total


class Builder:
    def __init__(self, maps_dir, index_dir, on_map_ready, settings_get, settings_put):
        self.maps = maps_dir
        self.work = os.path.join(maps_dir, ".building")
        self.osm_log = os.path.join(index_dir, "osm_update.log")
        self.osm_dir = os.path.join(os.path.dirname(os.path.abspath(maps_dir)), "osm")
        self.on_map_ready = on_map_ready
        self.get, self.put = settings_get, settings_put
        self.lock = threading.Lock()
        self.proc = None
        self.cancelled = False
        self.state = {"state": "idle"}
        self.index_path = os.path.join(index_dir, "geofabrik-index.json")
        self.index_state = {"loading": False, "error": None}
        self._regions = None
        self._sizes = {}                                  # download sizes, looked up once

    def places_progress(self):
        """Where place search has got to, from the progress lines osm.sh writes.
        Each region counts 1 for downloading and 2 for reading; building the index counts 1."""
        try:
            with open(self.osm_log, errors="replace") as f:
                text = f.read()
        except OSError:
            return {"percent": 0, "detail": ""}
        steps = [m.split() for m in re.findall(r"@@STEP ([^\r\n]*)", text)]
        lines = [l.strip() for l in re.sub(r"@@STEP [^\r\n]*", "", text).replace("\r", "\n").splitlines() if l.strip()]
        if not steps:
            return {"percent": 0, "detail": "starting…"}
        last = steps[-1]
        names = {s[1]: s[3] for s in steps if s[0] in ("download", "read") and len(s) > 3}
        regs = self.regions() or {}
        readable = {local_name(r["pbf"]): self.label(i) for i, r in regs.items()
                    if i in (self.state.get("codes") or [])}
        n = int(next((s[2] for s in steps if len(s) > 2), 1))
        total = n * 3 + 1
        label = lambda k: f"{readable.get(names.get(k), (names.get(k) or '?').replace('-', ' ').title())} ({k} of {n})"
        if last[0] == "download":
            i, url = int(last[1]), last[4] if len(last) > 4 else ""
            part = os.path.join(self.osm_dir, last[3] + "-latest.osm.pbf.part")
            size = self._sizes.get(url)
            if size is None and url:
                size = self._sizes[url] = remote_size(url)
            got = os.path.getsize(part) if os.path.exists(part) else 0
            frac = min(1, got / size) if size else 0
            return {"percent": round(100 * ((i - 1) + frac) / total),
                    "detail": f"downloading {label(last[1])}" + (f": {got / 1e6:,.0f} of {size / 1e6:,.0f} MB" if size else "")}
        if last[0] == "read":
            i = int(last[1])
            count = next((l for l in reversed(lines) if "features read" in l), "")
            return {"percent": round(100 * (n + (i - 1) * 2 + 1) / total),
                    "detail": f"reading {label(last[1])}" + (f": {count.strip()}" if count else "")}
        if last[0] == "finish":
            return {"percent": round(100 * (total - 0.5) / total), "detail": "building the search index (last step)"}
        if last[0] in ("addresses", "done"):
            return {"percent": 99, "detail": "adding official address files"}
        return {"percent": 0, "detail": ""}

    # ---------------------------------------------------------------- the world's regions
    def regions(self):
        """id -> {name, parent, pbf, geometry}, from Geofabrik's index (downloaded once, refreshed monthly)."""
        if self._regions is not None:
            return self._regions
        if not os.path.exists(self.index_path):
            return None
        try:
            with open(self.index_path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return None
        out = {}
        for ft in data.get("features", []):
            pr = ft.get("properties") or {}
            pbf = (pr.get("urls") or {}).get("pbf")
            if pr.get("id") and pbf and ft.get("geometry"):
                out[pr["id"]] = {"name": pr.get("name", pr["id"]), "parent": pr.get("parent"),
                                 "pbf": pbf, "geometry": ft["geometry"]}
        self._regions = out
        return out

    def load_index(self, force=False):
        """Download the region list in the background (needs internet once)."""
        fresh = os.path.exists(self.index_path) and time.time() - os.path.getmtime(self.index_path) < 30 * 86400
        if self.index_state["loading"] or (fresh and not force):
            return

        def work():
            self.index_state.update(loading=True, error=None)
            try:
                req = urllib.request.Request(GEO_INDEX, headers=UA)
                with urllib.request.urlopen(req, timeout=120) as r:
                    body = r.read()
                json.loads(body)                          # make sure it's whole before keeping it
                with open(self.index_path + ".tmp", "wb") as f:
                    f.write(body)
                os.replace(self.index_path + ".tmp", self.index_path)
                self._regions = None
            except Exception as e:
                self.index_state["error"] = f"Couldn't download the list of regions ({e}). Is the Pi online?"
            finally:
                self.index_state["loading"] = False
        threading.Thread(target=work, daemon=True).start()

    def label(self, i):
        """A region's name, plus its parent's when the name alone is ambiguous (Georgia, Georgia)."""
        regs = self.regions() or {}
        r = regs.get(i)
        if not r:
            return i
        if sum(1 for x in regs.values() if x["name"] == r["name"]) > 1 and r["parent"] in regs:
            return f"{r['name']} ({regs[r['parent']]['name']})"
        return r["name"]

    def selection(self, ids):
        """Valid region ids, without any that sit inside another chosen region."""
        regs = self.regions() or {}
        ids = {str(i) for i in ids or [] if str(i) in regs}

        def inside_chosen(i):
            p = regs[i]["parent"]
            while p:
                if p in ids:
                    return True
                p = regs.get(p, {}).get("parent")
            return False
        return sorted(i for i in ids if not inside_chosen(i))

    def current(self):
        """The saved map, upgrading one saved by the older US-states-only version."""
        saved = dict(self.get().get("map") or {})
        regs = self.regions()
        if "states" in saved and "regions" not in saved and regs:
            by_name = {r["name"]: i for i, r in regs.items() if r["parent"] == "us"}
            saved["regions"] = [by_name[OLD_STATES[c]] for c in saved["states"]
                                if OLD_STATES.get(c) in by_name]
        if regs and saved.get("regions"):
            saved["names"] = [self.label(i) for i in saved["regions"] if i in regs]
        return saved

    # ---------------------------------------------------------------- status
    def status(self):
        st = dict(self.state)
        if st.get("state") == "map" and st.get("estimate"):
            st["done"] = dir_size(self.work)
            # pmtiles prints its own progress ("fetching tiles  45% |███ |"); trust that when it's there.
            try:
                with open(os.path.join(self.work, "extract.log"), "rb") as f:
                    f.seek(max(0, os.path.getsize(f.name) - 4000))
                    tail = f.read().decode("utf-8", "replace")
                pct = re.findall(r"(\d{1,3})%", tail)
                if pct:
                    st["percent"] = min(99, int(pct[-1]))
            except OSError:
                pass
        if st.get("state") == "places":
            st.update(self.places_progress())
        regs = self.regions()
        if regs and st.get("codes"):
            st["names"] = [self.label(c) for c in st["codes"]]
        if regs is None or not os.path.exists(self.index_path) or \
                time.time() - os.path.getmtime(self.index_path) > 30 * 86400:
            self.load_index()
        return {"job": st, "current": self.current(), "have_tool": os.path.exists(PMTILES),
                "index": dict(self.index_state, ready=bool(regs)),
                "detail_levels": [{"zoom": z, "label": t} for z, t in DETAIL.items()]}

    def region_list(self):
        """Every region without outlines, for the picker: [{id, name, parent}]."""
        regs = self.regions() or {}
        return [{"id": i, "name": r["name"], "parent": r["parent"]} for i, r in regs.items()]

    # ---------------------------------------------------------------- control
    def start(self, codes, zoom, places, dry=False):
        """Download a map for these regions. dry: only work out how much space it needs."""
        if not self.regions():
            raise ValueError("The list of regions hasn't downloaded yet. Is the Pi online?")
        codes = self.selection(codes)
        if not codes:
            raise ValueError("Pick at least one region.")
        if zoom not in DETAIL:
            raise ValueError("Unknown detail level.")
        if not os.path.exists(PMTILES):
            raise ValueError("The pmtiles tool isn't installed. Run setup.sh again, or see the build guide.")
        if not self.lock.acquire(blocking=False):
            raise ValueError("A map download is already running.")
        self.cancelled = False
        self.state = {"state": "starting", "codes": codes, "zoom": zoom, "places": bool(places), "dry": dry,
                      "started": time.time(), "step": "Finding the newest map"}
        threading.Thread(target=self._run, args=(codes, zoom, bool(places), dry), daemon=True).start()

    def cancel(self):
        self.cancelled = True
        p = self.proc
        if p and p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)      # the whole job, including curl and osmium
                p.wait(10)
            except (OSError, subprocess.TimeoutExpired):
                p.kill()

    # ---------------------------------------------------------------- the job
    def _sub(self, cmd, **kw):
        self.proc = subprocess.Popen(cmd, start_new_session=True, **kw)
        return self.proc

    def osm_needed(self, codes):
        """Bytes of OpenStreetMap downloads still needed (files from the last week are reused)."""
        total = 0
        regs = self.regions()
        for c in codes:
            url = regs[c]["pbf"]
            f = os.path.join(self.osm_dir, local_name(url) + "-latest.osm.pbf")
            if os.path.exists(f) and time.time() - os.path.getmtime(f) < 7 * 86400:
                continue
            total += remote_size(url)
        return total

    def start_places(self):
        """Rebuild place search for the regions already on the map, without downloading the map again."""
        codes = self.selection(self.current().get("regions"))
        if not codes:
            raise ValueError("CODEX doesn't know which regions your map covers yet. Download a map here first.")
        if not self.lock.acquire(blocking=False):
            raise ValueError("A map download is already running.")
        self.cancelled = False
        self.state = {"state": "places", "codes": codes, "places": True, "started": time.time(),
                      "step": "Updating place and address search", "detail": "", "only_places": True}
        threading.Thread(target=self._run_places, args=(codes,), daemon=True).start()

    def _places(self, codes, after_map=True):
        names = [self.regions()[c]["pbf"] for c in codes]     # osm.sh takes the download links
        self.state.update(state="places", step="Updating place and address search", detail="")
        with open(self.osm_log, "w") as log:
            p = self._sub(["bash", OSM_SCRIPT, *names], stdout=log, stderr=subprocess.STDOUT)
            p.wait()
        self._check_cancel()
        if p.returncode != 0:
            raise RuntimeError(("The map is updated, but place search failed. " if after_map else
                                "Place search failed. ") + "Details are in " + self.osm_log)

    def _run_places(self, codes):
        try:
            self._places(codes, after_map=False)
            self.state = {"state": "done", "codes": codes, "finished": time.time()}
        except Cancelled:
            self.state = {"state": "cancelled", "codes": codes, "finished": time.time()}
        except Exception as e:
            self.state = {"state": "error", "codes": codes, "error": str(e), "finished": time.time()}
        finally:
            self.proc = None
            self.lock.release()

    def _run(self, codes, zoom, places, dry=False):
        try:
            shutil.rmtree(self.work, ignore_errors=True)
            os.makedirs(self.work)
            build = latest_build()
            src = PLANET.format(build)
            geo = os.path.join(self.work, "region.geojson")
            with open(geo, "w") as f:
                regs = self.regions()            # the regions' real outlines, so nothing extra is downloaded
                json.dump({"type": "FeatureCollection", "features": [
                    {"type": "Feature", "properties": {}, "geometry": regs[c]["geometry"]} for c in codes]}, f)
            out = os.path.join(self.work, "region.pmtiles")
            # Big temporary files go on the SSD, not /tmp (which lives in memory on Pi OS).
            env = dict(os.environ, TMPDIR=self.work)
            cmd = [PMTILES, "extract", src, out, "--region=" + geo, f"--maxzoom={zoom}"]

            self.state.update(state="sizing", step="Working out the download size", build=build)
            p = self._sub(cmd + ["--dry-run"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, text=True)
            text, _ = p.communicate(timeout=600)
            self._check_cancel()
            estimate = parse_size(text or "") if p.returncode == 0 else None   # unknown: no percentage shown

            # Space check. While building, the new map sits beside the old one plus temporary files,
            # and place search keeps the downloads, a filtered copy and the index being built.
            osm = self.osm_needed(codes) if places else 0
            need_map = (estimate or 0) * 2.2
            need_osm = osm * 2.5
            free = shutil.disk_usage(self.maps).free
            reserve = 2e9                                  # always leave a little room for everything else
            sizing = {"map_size": estimate, "osm_size": osm, "need": need_map + need_osm + reserve,
                      "free": free, "fits": free >= need_map + need_osm + reserve}
            if dry:
                self.state = dict(self.state, state="sized", **sizing, finished=time.time())
                return
            if not sizing["fits"]:
                parts = [f"the map about {gb(need_map)} while building"]
                if places:
                    parts.append(f"place search about {gb(need_osm)}")
                raise RuntimeError(f"Not enough space: {' and '.join(parts)}, plus {gb(reserve)} kept spare. "
                                   f"The SSD has {gb(free)} free. Pick fewer states, choose Lighter detail, "
                                   "or free up space (Library tab).")

            self.state.update(state="map", step="Downloading the map", estimate=estimate)
            with open(os.path.join(self.work, "extract.log"), "w") as log:
                p = self._sub(cmd + ["--download-threads=4"], stdout=log, stderr=subprocess.STDOUT, env=env)
                p.wait()
            self._check_cancel()
            if p.returncode != 0 or not os.path.exists(out):
                with open(os.path.join(self.work, "extract.log"), errors="replace") as f:
                    tail = f.read().strip().splitlines()[-1:] or ["unknown error"]
                raise RuntimeError("The map download failed: " + tail[0][-200:])

            os.replace(out, os.path.join(self.maps, "region.pmtiles"))
            self.put(map={"regions": codes, "zoom": zoom, "build": build[:8], "built": time.time()})
            shutil.rmtree(self.work, ignore_errors=True)
            self.on_map_ready()

            if places:
                self._places(codes)
            self.state = {"state": "done", "codes": codes, "finished": time.time()}
        except Cancelled:
            self.state = {"state": "cancelled", "codes": codes, "finished": time.time()}
        except Exception as e:
            self.state = {"state": "error", "codes": codes, "error": str(e), "finished": time.time()}
        finally:
            self.proc = None
            if self.state.get("state") not in ("done",):
                shutil.rmtree(self.work, ignore_errors=True)
            self.lock.release()

    def _check_cancel(self):
        if self.cancelled:
            raise Cancelled()


class Cancelled(Exception):
    pass
