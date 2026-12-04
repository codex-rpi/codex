"""
Library manager for CODEX: browse the official Kiwix catalogue, download .zim
libraries in a queue (with resume and progress), and remove old ones.

Used by codex_api.py; all actions sit behind the admin password.
"""
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET

CATALOG = os.environ.get("CODEX_CATALOG", "https://library.kiwix.org/catalog/v2/entries")
ALLOWED_HOSTS = (".kiwix.org",)            # downloads only from Kiwix and its mirrors
SPARE_BYTES = 1_000_000_000                 # always leave 1 GB free on the SSD
SERIES = re.compile(r"^(.+?)_(\d{4}-\d{2})\.zim$")


def local(tag):
    return tag.rsplit("}", 1)[-1]


def series_of(filename):
    """'wikipedia_en_all_nopic_2026-06.zim' -> ('wikipedia_en_all_nopic', '2026-06')."""
    m = SERIES.match(filename)
    return (m.group(1), m.group(2)) if m else (filename[:-4], "")


class Manager:
    def __init__(self, zim_dir, state_file, on_installed):
        self.zim_dir = zim_dir
        self.state_file = state_file
        self.on_installed = on_installed
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.queue = []
        try:
            with open(state_file) as f:
                self.queue = json.load(f)
        except (OSError, ValueError):
            pass
        for it in self.queue:                  # interrupted by a restart: carry on where it stopped
            if it.get("status") == "downloading":
                it["status"] = "queued"
            it["speed"] = 0
        threading.Thread(target=self._worker, daemon=True).start()

    # ---------------- catalogue ----------------
    def catalog(self, q="", lang="eng", start=0, count=20, name=None):
        params = {"count": count, "start": start}
        if q:
            params["q"] = q
        if name:
            params["name"] = name             # one library series, every edition (e.g. wikipedia_en_all)
        if lang:
            params["lang"] = lang
        url = CATALOG + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"User-Agent": "CODEX offline library"})
        with urllib.request.urlopen(req, timeout=25) as r:
            root = ET.fromstring(r.read())
        have = self.installed_series()
        out, total = [], None
        for el in root:
            if local(el.tag) == "totalResults":
                try:
                    total = int((el.text or "0").replace(",", ""))
                except ValueError:
                    pass
            if local(el.tag) != "entry":
                continue
            info, link, size = {}, None, None
            for c in el:
                t = local(c.tag)
                if t == "link" and "acquisition" in (c.get("rel") or ""):
                    link = c.get("href") or ""
                    size = int(c.get("length") or 0) or None
                elif t in ("title", "summary", "name", "flavour", "category", "language", "updated", "articleCount"):
                    info[t] = (c.text or "").strip()
            if not link:
                continue
            link = urllib.parse.urljoin(CATALOG, link)
            if link.endswith(".meta4"):
                link = link[:-6]
            fname = os.path.basename(urllib.parse.urlparse(link).path)
            series, version = series_of(fname)
            mine = have.get(series)
            status = ("installed" if mine == version else
                      "update" if mine and mine < version else         # newer than the one you have
                      "have_newer" if mine else None)
            if any(q_["file"] == fname and q_["status"] in ("queued", "downloading") for q_ in self.queue):
                status = "queued"
            out.append({"title": info.get("title", fname), "summary": info.get("summary", ""),
                        "flavour": info.get("flavour", ""), "category": info.get("category", ""),
                        "language": info.get("language", ""), "updated": info.get("updated", "")[:10],
                        "articles": info.get("articleCount", ""), "size": size, "url": link,
                        "file": fname, "version": version, "status": status})
        return {"results": out, "total": total, "start": start}

    # ---------------- installed ----------------
    def installed(self):
        out = []
        for f in sorted(os.listdir(self.zim_dir)) if os.path.isdir(self.zim_dir) else []:
            if f.endswith(".zim"):
                st = os.stat(os.path.join(self.zim_dir, f))
                out.append({"file": f, "size": st.st_size, "modified": st.st_mtime})
        return out

    def installed_series(self):
        have = {}
        for it in self.installed():
            s, v = series_of(it["file"])
            have[s] = max(have.get(s, ""), v)
        return have

    def delete(self, fname):
        if not re.fullmatch(r"[\w.\-]+\.zim", fname or ""):
            raise ValueError("Not a library file name.")
        path = os.path.join(self.zim_dir, fname)
        if not os.path.isfile(path):
            raise ValueError("That library isn't installed.")
        os.remove(path)
        self.on_installed()

    # ---------------- queue ----------------
    def status(self):
        with self.lock:
            return [dict(it) for it in self.queue]

    def add(self, url, title="", size=None, replace=True):
        p = urllib.parse.urlparse(url or "")
        if p.scheme not in ("http", "https") or not p.hostname or not p.hostname.endswith(ALLOWED_HOSTS):
            raise ValueError("Downloads must come from kiwix.org.")
        fname = os.path.basename(p.path)
        if not re.fullmatch(r"[\w.\-]+\.zim", fname):
            raise ValueError("That isn't a .zim library link.")
        if os.path.exists(os.path.join(self.zim_dir, fname)):
            raise ValueError("That library is already installed.")
        with self.lock:
            if any(it["file"] == fname and it["status"] in ("queued", "downloading") for it in self.queue):
                raise ValueError("That library is already in the download list.")
            self.queue = [it for it in self.queue if it["file"] != fname]      # drop old failed attempts
            self.queue.append({"id": uuid.uuid4().hex[:10], "url": url, "file": fname,
                               "title": title or fname, "size": int(size) if size else None,
                               "done": 0, "speed": 0, "status": "queued", "error": "",
                               "replace": bool(replace), "added": time.time()})
            self._save()
        self.wake.set()

    def cancel(self, item_id):
        with self.lock:
            for it in self.queue:
                if it["id"] == item_id:
                    if it["status"] in ("queued", "downloading"):
                        it["status"] = "cancelled"
                    else:
                        self.queue.remove(it)          # clear a finished or failed entry from the list
                    break
            self._save()

    def _save(self):
        try:
            tmp = self.state_file + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.queue, f)
            os.replace(tmp, self.state_file)
        except OSError:
            pass

    # ---------------- downloading ----------------
    def _finish(self, it, part, final):
        """Move the finished download into place, remove the version it replaces, and reload Kiwix."""
        os.replace(part, final)
        it["status"], it["speed"], it["error"] = "done", 0, ""
        if it.get("replace"):
            series, version = series_of(it["file"])
            for other in self.installed():
                s, v = series_of(other["file"])
                if s == series and other["file"] != it["file"] and v < version:
                    os.remove(os.path.join(self.zim_dir, other["file"]))
        self.on_installed()

    def _worker(self):
        while True:
            with self.lock:
                nxt = next((it for it in self.queue if it["status"] == "queued"), None)
                if nxt:
                    nxt["status"], nxt["error"] = "downloading", ""
                    self._save()
            if not nxt:
                self.wake.wait(30)
                self.wake.clear()
                continue
            self._download(nxt)

    def _download(self, it):
        final = os.path.join(self.zim_dir, it["file"])
        part = final + ".part"
        tries = 0
        while True:
            if it["status"] == "cancelled":
                break
            try:
                have = os.path.getsize(part) if os.path.exists(part) else 0
                if it.get("size"):
                    need = it["size"] - have
                    free = shutil.disk_usage(self.zim_dir).free
                    if need > free - SPARE_BYTES:
                        raise RuntimeError(f"Not enough space: needs {need / 1e9:.1f} GB, "
                                           f"{max(free - SPARE_BYTES, 0) / 1e9:.1f} GB available.")
                headers = {"User-Agent": "CODEX offline library"}
                if have:
                    headers["Range"] = f"bytes={have}-"
                req = urllib.request.Request(it["url"], headers=headers)
                try:
                    r = urllib.request.urlopen(req, timeout=60)
                except urllib.error.HTTPError as e:
                    # 416 = "nothing left to send": the .part file already holds the whole library.
                    total = re.search(r"/(\d+)", e.headers.get("Content-Range") or "")
                    if e.code == 416 and have and (not total or have >= int(total.group(1))):
                        it["size"] = it["done"] = have
                        self._finish(it, part, final)
                        break
                    raise
                with r:
                    if have and r.status != 206:
                        have = 0                        # server ignored the resume request: start over
                    length = r.headers.get("Content-Length")
                    if length:                          # the server's size beats the catalogue's estimate
                        it["size"] = have + int(length)
                    it["done"] = have
                    last_t, last_b = time.time(), have
                    with open(part, "ab" if have else "wb") as f:
                        while True:
                            if it["status"] == "cancelled":
                                break
                            chunk = r.read(1 << 20)
                            if not chunk:
                                break
                            f.write(chunk)
                            it["done"] += len(chunk)
                            now = time.time()
                            if now - last_t >= 2:
                                it["speed"] = (it["done"] - last_b) / (now - last_t)
                                last_t, last_b = now, it["done"]
                if it["status"] == "cancelled":
                    break
                if it.get("size") and it["done"] < it["size"]:
                    raise RuntimeError("The download stopped early.")
                self._finish(it, part, final)
                break
            except Exception as e:
                tries += 1
                it["speed"] = 0
                if "Not enough space" in str(e) or tries >= 6:
                    it["status"], it["error"] = "error", str(e)
                    break
                it["error"] = f"Connection problem, retrying ({tries}/5)…"
                time.sleep(15)
        if it["status"] == "cancelled" and os.path.exists(part):
            os.remove(part)
        with self.lock:
            self._save()
