#!/usr/bin/env python3
"""
Book text index for CODEX ("slim" full-text index).

Kiwix's own search only covers what each library's makers chose to index; for
the Project Gutenberg collections that's just each book's description. This
reads every page and PDF inside a .zim library with libzim, splits the text into
sections of a few paragraphs, and indexes the words only (no copy of the text).
When you search, the matching section is read back out of the .zim file.

    python3 books.py build  LIBRARY.zim  INDEX.db  STATUS.json     # used by the admin panel
Needs:  sudo apt install python3-libzim   (or: sudo pip3 install --break-system-packages libzim)
"""
import collections
import html
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time

CHUNK = 1500          # characters per indexed section
MIN_TEXT = 200        # ignore pages with less text than this (menus, covers, redirects)
PDF_TIMEOUT = 120


def have_libzim():
    try:
        import libzim.reader  # noqa: F401
        return True
    except Exception:
        return False


def open_archive(path):
    from libzim.reader import Archive
    return Archive(str(path))


# --------------------------------------------------------------------------
# Text extraction (the same functions are used when indexing and when reading
# a passage back, so section numbers always line up)
# --------------------------------------------------------------------------
_BLOCK = re.compile(r"<(script|style|noscript|head|nav|footer)\b.*?</\1\s*>", re.S | re.I)
_BREAK = re.compile(r"<\s*(br|/p|/div|/h[1-6]|/li|/tr|/blockquote|/pre|hr)\b[^>]*>", re.I)
_TAG = re.compile(r"<[^>]+>")


def html_text(raw):
    s = bytes(raw).decode("utf-8", "replace") if not isinstance(raw, str) else raw
    s = _BLOCK.sub(" ", s)
    s = _BREAK.sub("\n", s)
    s = _TAG.sub(" ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n\n", s)
    return s.strip()


def pdf_text(raw, tmpdir):
    with tempfile.NamedTemporaryFile(suffix=".pdf", dir=tmpdir, delete=True) as f:
        f.write(raw)
        f.flush()
        try:
            out = subprocess.run(["pdftotext", "-q", "-enc", "UTF-8", f.name, "-"],
                                 capture_output=True, timeout=PDF_TIMEOUT)
            return out.stdout.decode("utf-8", "replace")
        except Exception:
            return ""


def item_text(item, tmpdir):
    mt = (item.mimetype or "").lower()
    if mt.startswith("text/html") or mt.startswith("application/xhtml"):
        return html_text(bytes(item.content))
    if mt == "application/pdf":
        return pdf_text(bytes(item.content), tmpdir)
    if mt.startswith("text/plain"):
        return bytes(item.content).decode("utf-8", "replace")
    return ""


def sections(text):
    """Split text into ~CHUNK-character sections at paragraph breaks."""
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n(?=\s{2,}|[A-Z][^\n]{0,80}\n)", text) if p.strip()]
    out, cur = [], ""
    for p in paras:
        while len(p) > CHUNK * 2:                     # one huge paragraph: cut it at a sentence
            cut = p.rfind(". ", 0, CHUNK) + 1 or CHUNK
            out.append((cur + "\n" + p[:cut]).strip() if cur else p[:cut].strip())
            cur, p = "", p[cut:].strip()
        if cur and len(cur) + len(p) > CHUNK:
            out.append(cur)
            cur = ""
        cur = (cur + "\n\n" + p) if cur else p
    if cur:
        out.append(cur)
    return out


# --------------------------------------------------------------------------
# Building an index
# --------------------------------------------------------------------------
def write_status(path, **st):
    st["updated"] = time.time()
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, path)


def entries(arc):
    """Every entry id in the archive, across libzim versions."""
    n = getattr(arc, "all_entry_count", None) or getattr(arc, "entry_count", 0)
    for i in range(n):
        try:
            yield arc._get_entry_by_id(i)
        except Exception:
            continue


def build(zim_path, db_path, status_path):
    name = os.path.basename(zim_path)
    tmp_db = db_path + ".building"
    tmpdir = os.path.join(os.path.dirname(db_path), "tmp")
    os.makedirs(tmpdir, exist_ok=True)
    if os.path.exists(tmp_db):
        os.remove(tmp_db)
    started = time.time()
    try:
        arc = open_archive(zim_path)
        total = getattr(arc, "all_entry_count", None) or getattr(arc, "entry_count", 0)
        con = sqlite3.connect(tmp_db)
        con.execute("PRAGMA journal_mode=OFF")
        con.execute("PRAGMA synchronous=OFF")
        con.execute("CREATE TABLE docs (id INTEGER PRIMARY KEY, path TEXT, title TEXT)")
        con.execute("CREATE TABLE chunks (id INTEGER PRIMARY KEY, doc INTEGER, n INTEGER)")
        # content='' = "contentless": only the word index is stored, not the text itself.
        con.execute("CREATE VIRTUAL TABLE fts USING fts5(title, body, content='', tokenize='porter unicode61')")
        con.execute("CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT)")
        done = pages = secs = 0
        last = 0
        doc_id = chunk_id = 0
        for e in entries(arc):
            done += 1
            if time.time() - last > 2:
                write_status(status_path, file=name, state="indexing", done=done, total=total,
                             pages=pages, sections=secs, started=started)
                last = time.time()
            try:
                if e.is_redirect:
                    continue
                item = e.get_item()
                text = item_text(item, tmpdir)
            except Exception:
                continue
            if len(text) < MIN_TEXT:
                continue
            doc_id += 1
            pages += 1
            title = (e.title or e.path).strip()
            con.execute("INSERT INTO docs VALUES (?,?,?)", (doc_id, e.path, title))
            for n, sec in enumerate(sections(text)):
                chunk_id += 1
                secs += 1
                con.execute("INSERT INTO chunks VALUES (?,?,?)", (chunk_id, doc_id, n))
                con.execute("INSERT INTO fts (rowid, title, body) VALUES (?,?,?)",
                            (chunk_id, title if n == 0 else "", sec))
            if pages % 200 == 0:
                con.commit()
        write_status(status_path, file=name, state="finishing", done=done, total=total,
                     pages=pages, sections=secs, started=started)
        con.execute("INSERT INTO fts(fts) VALUES ('optimize')")
        con.execute("INSERT INTO meta VALUES ('built', ?)", (str(time.time()),))
        con.execute("INSERT INTO meta VALUES ('pages', ?)", (str(pages),))
        con.execute("INSERT INTO meta VALUES ('sections', ?)", (str(secs),))
        con.commit()
        con.execute("VACUUM")
        con.close()
        os.replace(tmp_db, db_path)
        write_status(status_path, file=name, state="done", done=done, total=total, pages=pages,
                     sections=secs, started=started, size=os.path.getsize(db_path))
    except Exception as ex:
        if os.path.exists(tmp_db):
            os.remove(tmp_db)
        write_status(status_path, file=name, state="error", error=str(ex), started=started)
        raise


# --------------------------------------------------------------------------
# Searching and reading passages back
# --------------------------------------------------------------------------
_archives = collections.OrderedDict()   # a few open libraries, reused between searches
_texts = collections.OrderedDict()      # recently read pages (PDFs are slow to convert)


def _archive(zim_path):
    if zim_path not in _archives:
        _archives[zim_path] = open_archive(zim_path)
        while len(_archives) > 6:
            _archives.popitem(last=False)
    return _archives[zim_path]


def page_sections(zim_path, path, tmpdir):
    key = (zim_path, path)
    if key not in _texts:
        e = _archive(zim_path).get_entry_by_path(path)
        _texts[key] = sections(item_text(e.get_item(), tmpdir))
        while len(_texts) > 20:
            _texts.popitem(last=False)
    else:
        _texts.move_to_end(key)
    return _texts[key]


def info(db_path):
    try:
        con = sqlite3.connect(db_path)
        meta = dict(con.execute("SELECT k, v FROM meta"))
        con.close()
        return {"built": float(meta["built"]), "pages": int(meta["pages"]), "sections": int(meta["sections"]),
                "size": os.path.getsize(db_path)}
    except Exception:
        return None


def _word_query(w):
    w = re.sub(r"[^\w]", "", w)
    if not w:
        return None
    return f'"{w}"*' if len(w) >= 4 else f'"{w}"'      # "kit" must not match "kitten"


def search(index_dir, zim_dir, words, limit=8, zims=None):
    """Find books (or pages) that contain all the search words anywhere, rank them by how much
    of their text is about those words, and return each with its best-matching passage.
    zims: only search these library files (None = all)."""
    import math
    words = [w for w in (words or []) if _word_query(w)][:8]
    if not words:
        return []
    scored = []
    for f in os.listdir(index_dir) if os.path.isdir(index_dir) else []:
        if not f.endswith(".db"):
            continue
        zim = f[:-3] + ".zim"
        if zims is not None and zim not in zims:
            continue
        if not os.path.exists(os.path.join(zim_dir, zim)):
            continue
        try:
            con = sqlite3.connect(os.path.join(index_dir, f))
            n_docs = con.execute("SELECT count(*) FROM docs").fetchone()[0] or 1
            per_doc = collections.defaultdict(dict)          # doc -> {word: sections mentioning it}
            for w in words:
                rows = con.execute("SELECT c.doc, count(*) FROM fts JOIN chunks c ON c.id = fts.rowid "
                                   "WHERE fts MATCH ? GROUP BY c.doc", (_word_query(w),)).fetchall()
                for doc, cnt in rows:
                    per_doc[doc][w] = cnt
            if not per_doc:
                con.close()
                continue
            # Sections where all the words appear close together ("first aid kit") count for a lot.
            near = {}
            if len(words) > 1:
                near_q = "NEAR(" + " ".join(_word_query(w) for w in words) + ", 12)"
                near = dict(con.execute("SELECT c.doc, count(*) FROM fts JOIN chunks c ON c.id = fts.rowid "
                                        "WHERE fts MATCH ? GROUP BY c.doc", (near_q,)).fetchall())
            df = {w: sum(1 for d in per_doc.values() if w in d) for w in words}
            docs = {d: (p, t) for d, p, t in con.execute(
                "SELECT id, path, title FROM docs WHERE id IN (%s)" % ",".join(map(str, per_doc)))}
            # A word in the title counts as found, even if no text section mentions it.
            for d, (_, title) in docs.items():
                tl = title.lower()
                for w in words:
                    if w.lower()[:5] in tl and w not in per_doc[d]:
                        per_doc[d][w] = 0
            best_cover = max(len(v) for v in per_doc.values())
            for d, found in per_doc.items():
                if len(found) < best_cover:                 # need every word (or as many as any book has)
                    continue
                path, title = docs.get(d, ("", ""))
                tl = title.lower()
                in_title = sum(1 for w in words if w.lower()[:5] in tl)
                if near and d not in near and in_title < len(words):
                    continue                                 # words only scattered far apart in this book
                score = sum(math.log(1 + found[w]) * math.log(1 + n_docs / (1 + df[w])) for w in found)
                score += 4 * in_title                        # words in the title
                score += 6 * math.log(1 + near.get(d, 0))    # words used together
                scored.append((score, len(found), f, zim, d, path, title))
            con.close()
        except sqlite3.Error:
            continue
    scored.sort(key=lambda x: (-x[1], -x[0]))
    out, tmpdir = [], os.path.join(index_dir, "tmp")
    os.makedirs(tmpdir, exist_ok=True)
    for score, cover, f, zim, d, path, title in scored[:limit * 2]:
        # Pick the passage using the words the title doesn't already explain ("thrush" in
        # "thrush harmful" for "Birds useful and birds harmful"), so it shows them in use.
        rest = [w for w in words if w.lower()[:5] not in title.lower()] or words
        any_words = "body : (" + " OR ".join(_word_query(w) for w in rest) + ")"
        try:
            con = sqlite3.connect(os.path.join(index_dir, f))
            row = None
            if len(words) > 1:
                row = con.execute("SELECT c.n FROM fts JOIN chunks c ON c.id = fts.rowid WHERE fts MATCH ? "
                                  "AND c.doc = ? ORDER BY bm25(fts) LIMIT 1",
                                  ("NEAR(" + " ".join(_word_query(w) for w in words) + ", 12)", d)).fetchone()
            if not row:
                row = con.execute("SELECT c.n FROM fts JOIN chunks c ON c.id = fts.rowid WHERE fts MATCH ? "
                                  "AND c.doc = ? ORDER BY bm25(fts) LIMIT 1", (any_words, d)).fetchone()
            con.close()
            n = row[0] if row else 0
            secs = page_sections(os.path.join(zim_dir, zim), path, tmpdir)
            text = secs[n] if n < len(secs) else (secs[0] if secs else "")
        except Exception:
            continue
        out.append({"zim": zim, "path": path, "title": title,
                    "snippet": highlight(text, words), "score": round(score, 2), "cover": cover})
        if len(out) >= limit:
            break
    return out


def highlight(text, words, width=300):
    """A short excerpt around the first matching word."""
    low = text.lower()
    pos = min((low.find(w.lower()[:5]) for w in words if low.find(w.lower()[:5]) >= 0), default=0)
    start = max(0, pos - 40)                          # start just before the first match
    snip = text[start:start + width].replace("\n", " ")
    return ("…" if start else "") + snip.strip() + ("…" if start + width < len(text) else "")


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "build":
        try:
            os.nice(10)                                   # stay polite to the rest of CODEX
        except OSError:
            pass
        build(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        sys.exit(__doc__)
