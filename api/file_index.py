"""
Your files: a full-text index of everything in /srv/codex/files (PDFs, e-books,
text and web pages), so search can look inside them. The Private folder is skipped.
"""
import os
import sqlite3
import subprocess
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET

import search as S
from config import FILES, HL_END, HL_START, INDEX, INDEX_DB, MAX_TEXT, PRIVATE, TEXT_EXT

index_state = {"running": False, "files": 0, "last": None, "error": None}
index_lock = threading.Lock()


def db():
    os.makedirs(INDEX, exist_ok=True)
    con = sqlite3.connect(INDEX_DB, timeout=30)
    con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5("
                "path UNINDEXED, name, body, tokenize='porter unicode61')")
    con.execute("CREATE TABLE IF NOT EXISTS seen (path TEXT PRIMARY KEY, mtime REAL)")
    return con


def epub_text(full):
    """Text of an .epub book, chapters in reading order (an .epub is a zip of web pages)."""
    import zipfile
    with zipfile.ZipFile(full) as z:
        names = z.namelist()
        order = []
        try:
            container = ET.fromstring(z.read("META-INF/container.xml"))
            opf_path = next(e.get("full-path") for e in container.iter() if S.local(e.tag) == "rootfile")
            opf = ET.fromstring(z.read(opf_path))
            base = os.path.dirname(opf_path)
            manifest = {e.get("id"): e.get("href") for e in opf.iter() if S.local(e.tag) == "item"}
            for e in opf.iter():
                if S.local(e.tag) == "itemref" and e.get("idref") in manifest:
                    href = urllib.parse.unquote(manifest[e.get("idref")].split("#")[0])
                    order.append(os.path.normpath(os.path.join(base, href)).replace(os.sep, "/"))
        except Exception:
            pass
        if not order:                                   # no readable table of contents: use file order
            order = sorted(n for n in names if n.lower().endswith((".xhtml", ".html", ".htm")))
        parts, total = [], 0
        for n in order:
            if n in names:
                t = S.strip_html(z.read(n).decode("utf-8", "replace"))
                parts.append(t)
                total += len(t)
                if total > MAX_TEXT:
                    break
        return "\n\n".join(parts)[:MAX_TEXT]


def extract_text(full):
    ext = os.path.splitext(full)[1].lower()
    try:
        if ext == ".epub":
            return epub_text(full)
        if ext == ".pdf":
            out = subprocess.run(["pdftotext", "-q", "-enc", "UTF-8", full, "-"],
                                 capture_output=True, timeout=120)
            return out.stdout.decode("utf-8", "replace")[:MAX_TEXT]
        if ext in TEXT_EXT:
            with open(full, encoding="utf-8", errors="replace") as f:
                text = f.read(MAX_TEXT)
            return S.strip_html(text) if ext in (".html", ".htm") else text
    except Exception:
        pass
    return ""  # other types are found by file name only


def walk_files():
    for root, dirs, names in os.walk(FILES):
        top = os.path.relpath(root, FILES) == "."
        dirs[:] = [d for d in dirs if not d.startswith(".") and not (top and d == PRIVATE)]
        for n in names:
            if not n.startswith("."):
                full = os.path.join(root, n)
                yield os.path.relpath(full, FILES), full


def reindex():
    """Index new and changed files, and forget deleted ones."""
    if not index_lock.acquire(blocking=False):
        return
    index_state.update(running=True, error=None)
    try:
        con = db()
        seen = dict(con.execute("SELECT path, mtime FROM seen"))
        present = set()
        for rel, full in walk_files():
            present.add(rel)
            try:
                mtime = os.path.getmtime(full)
            except OSError:
                continue
            if seen.get(rel) == mtime:
                continue
            body = extract_text(full)
            name = os.path.basename(rel)
            con.execute("DELETE FROM docs WHERE path = ?", (rel,))
            con.execute("INSERT INTO docs (path, name, body) VALUES (?, ?, ?)",
                        (rel, name.replace("_", " ").replace("-", " ") + " " + name, body))
            con.execute("INSERT OR REPLACE INTO seen (path, mtime) VALUES (?, ?)", (rel, mtime))
            con.commit()
        for gone in set(seen) - present:
            con.execute("DELETE FROM docs WHERE path = ?", (gone,))
            con.execute("DELETE FROM seen WHERE path = ?", (gone,))
        con.commit()
        index_state["files"] = con.execute("SELECT COUNT(*) FROM seen").fetchone()[0]
        con.close()
        index_state["last"] = time.time()
    except Exception as e:
        index_state["error"] = str(e)
    finally:
        index_state["running"] = False
        index_lock.release()


def search_files(q, limit=10):
    match = S.fts_query(q)
    if not match:
        return []
    con = db()
    rows = []
    for m in (match, S.fts_query(q, "OR")):              # every word first, then any word
        try:
            rows = con.execute(
                "SELECT path, snippet(docs, 2, ?, ?, '…', 14) FROM docs WHERE docs MATCH ? "
                "ORDER BY bm25(docs, 0, 4.0, 1.0) LIMIT ?", (HL_START, HL_END, m, limit)).fetchall()
        except sqlite3.OperationalError:
            rows = []
        if rows:
            break
    con.close()
    return [{"path": p, "name": os.path.basename(p), "folder": os.path.dirname(p),
             "snippet": s.strip() if s and HL_START in s else ""} for p, s in rows]


_files_cache = {"t": 0, "data": None}


def files_summary():
    """Space used by your files, and the top-level folders (Private is never searched or shown to guests)."""
    if time.time() - _files_cache["t"] < 60 and _files_cache["data"]:
        return _files_cache["data"]
    folders, total, count = {}, 0, 0
    for root, dirs, names in os.walk(FILES):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        rel = os.path.relpath(root, FILES)
        top = "" if rel == "." else rel.split(os.sep)[0]
        for n in names:
            if n.startswith("."):
                continue
            try:
                size = os.path.getsize(os.path.join(root, n))
            except OSError:
                continue
            f = folders.setdefault(top, {"name": top, "files": 0, "size": 0, "private": top == PRIVATE})
            f["files"] += 1
            f["size"] += size
            total += size
            count += 1
    data = {"total": total, "count": count,
            "folders": sorted(folders.values(), key=lambda f: (f["name"] != "", f["name"].lower()))}
    _files_cache.update(t=time.time(), data=data)
    return data
