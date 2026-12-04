"""
Spelling suggestions for CODEX ("Did you mean ...?").

A word list is built from what's actually on this CODEX: titles in every Kiwix
library, place names, file names and book titles. Typed words that aren't in the
list are matched against it by shared letter-triples, then checked with an edit
distance, so "hemorage" finds "hemorrhage" and "walla wala" finds "walla walla".

Build (runs in the background, started from the admin page):
    python3 spelling.py build <data dir> <out.db> <status.json>
"""
import json
import math
import os
import re
import sqlite3
import sys
import time
from collections import Counter

WORD = re.compile(r"[^\W\d_]{3,24}")
SKIP_PATH = re.compile(r"\.(png|jpe?g|gif|svg|webp|css|js|woff2?|ttf|ico|pdf|mp[34]|webm|json)$", re.I)


def grams(w):
    w = f"^{w}$"
    return {w[i:i + 3] for i in range(len(w) - 2)}


def distance(a, b, cap=3):
    """Damerau-Levenshtein (optimal string alignment) distance, stopping early above cap."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev2, prev = None, list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = a[i - 1] != b[j - 1]
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > cap:
            return cap + 1
        prev2, prev = prev, cur
    return prev[-1]


# --------------------------------------------------------------------------
# Building the word list
# --------------------------------------------------------------------------
def write_status(path, **st):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, path)


def zim_titles(path, status, st):
    try:
        from libzim.reader import Archive
    except Exception:
        return
    try:
        arc = Archive(path)
    except Exception:
        return
    n = getattr(arc, "all_entry_count", None) or getattr(arc, "entry_count", 0)
    for i in range(n):
        try:
            e = arc._get_entry_by_id(i)
            if not SKIP_PATH.search(e.path):
                yield e.title
        except Exception:
            continue
        if i % 50000 == 0:
            write_status(status, **dict(st, done=i, total=n))


def sqlite_rows(path, sql):
    if not os.path.exists(path):
        return
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        for (v,) in con.execute(sql):
            if v:
                yield v
        con.close()
    except sqlite3.Error:
        return


def build(data, out, status):
    os.nice(10)
    counts, local = Counter(), Counter()
    zim_dir = os.path.join(data, "zim")
    zims = sorted(f for f in os.listdir(zim_dir) if f.endswith(".zim")) if os.path.isdir(zim_dir) else []
    st = {"state": "building", "started": time.time(), "step": "", "done": 0, "total": 0}

    def add(counter, text):
        for w in WORD.findall(text.lower()):
            counter[w] += 1

    for k, z in enumerate(zims):
        st.update(step=f"Library {k + 1} of {len(zims)}: {z}")
        for t in zim_titles(os.path.join(zim_dir, z), status, st):
            add(counts, t)
            if len(counts) > 4_000_000:          # keep memory in check on a 4 GB Pi
                counts = Counter({w: c for w, c in counts.items() if c > 1})
    st.update(step="Places, files and books", done=0, total=0)
    write_status(status, **st)
    idx = os.path.join(data, "index")
    for name in sqlite_rows(os.path.join(idx, "osm_places.db"), "SELECT name FROM places WHERE layer != 3"):
        add(local, name)
    for name in sqlite_rows(os.path.join(idx, "places.db"), "SELECT name FROM places"):
        add(local, name)
    for name in sqlite_rows(os.path.join(idx, "search.db"), "SELECT path FROM seen"):
        add(local, os.path.splitext(os.path.basename(name))[0].replace("_", " "))
    books = os.path.join(idx, "books")
    for f in sorted(os.listdir(books)) if os.path.isdir(books) else []:
        if f.endswith(".db"):
            for t in sqlite_rows(os.path.join(books, f), "SELECT title FROM docs"):
                add(local, t)

    # Words seen once in a big library are often typos or junk; keep everything local.
    words = {w: c for w, c in counts.items() if c > 1}
    for w, c in local.items():
        words[w] = words.get(w, 0) + c + 1
    st.update(step="Saving", done=0, total=len(words))
    write_status(status, **st)

    tmp = out + ".building"
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    con.execute("PRAGMA journal_mode=OFF")
    con.execute("PRAGMA synchronous=OFF")
    con.execute("CREATE TABLE words (id INTEGER PRIMARY KEY, word TEXT UNIQUE, n INTEGER)")
    con.execute("CREATE TABLE grams (gram TEXT, len INTEGER, word INTEGER, PRIMARY KEY (gram, len, word)) WITHOUT ROWID")
    con.execute("CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT)")
    batch_w, batch_g = [], []
    for i, (w, c) in enumerate(words.items(), 1):
        batch_w.append((i, w, c))
        batch_g.extend((g, len(w), i) for g in grams(w))
        if len(batch_g) > 200000:
            con.executemany("INSERT INTO words VALUES (?, ?, ?)", batch_w)
            con.executemany("INSERT OR IGNORE INTO grams VALUES (?, ?, ?)", batch_g)
            batch_w, batch_g = [], []
            write_status(status, **dict(st, done=i))
    con.executemany("INSERT INTO words VALUES (?, ?, ?)", batch_w)
    con.executemany("INSERT OR IGNORE INTO grams VALUES (?, ?, ?)", batch_g)
    con.executemany("INSERT INTO meta VALUES (?, ?)", [("built", str(time.time())), ("words", str(len(words))),
                                                        ("libraries", json.dumps(zims))])
    con.commit()
    con.close()
    os.replace(tmp, out)
    write_status(status, state="done", finished=time.time(), words=len(words), libraries=len(zims))


# --------------------------------------------------------------------------
# Looking up
# --------------------------------------------------------------------------
def info(db_path):
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        meta = dict(con.execute("SELECT k, v FROM meta"))
        con.close()
        return {"words": int(meta.get("words", 0)), "built": float(meta.get("built", 0)),
                "libraries": json.loads(meta.get("libraries", "[]"))}
    except Exception:
        return None


def correct_word(con, w):
    """Best replacement for one word, or None if it's fine / nothing close."""
    if con.execute("SELECT 1 FROM words WHERE word = ?", (w,)).fetchone():
        return None
    cap = 1 if len(w) <= 6 else 2 if len(w) <= 10 else 3
    g = sorted(grams(w))
    marks = ",".join("?" * len(g))
    rows = con.execute(
        f"SELECT w.word, w.n, COUNT(*) AS shared FROM grams g JOIN words w ON w.id = g.word "
        f"WHERE g.gram IN ({marks}) AND g.len BETWEEN ? AND ? GROUP BY g.word "
        f"HAVING shared >= ? ORDER BY shared DESC, w.n DESC LIMIT 60",
        (*g, len(w) - cap, len(w) + cap, max(1, len(g) - 3 * cap))).fetchall()
    # Fewer changes is better, but a common word beats a rare one that's one letter closer
    # ("hemorage" -> "hemorrhage", not some rare "hemorge").
    best = None
    for cand, n, _ in rows:
        d = distance(w, cand, cap)
        if d <= cap:
            score = d - 0.6 * math.log10(n)
            if best is None or score < best[1]:
                best = (cand, score)
    return best[0] if best else None


def suggest(db_path, q, skip=()):
    """A corrected version of the query, or None when every word looks right."""
    if not os.path.exists(db_path):
        return None
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    except sqlite3.Error:
        return None
    changed, out = False, []
    try:
        for tok in re.findall(r"\w+|\W+", q):
            low = tok.lower()
            fix = None
            if WORD.fullmatch(low) and len(low) >= 4 and low not in skip:
                fix = correct_word(con, low)
            if fix:
                changed = True
                out.append(fix.capitalize() if tok[:1].isupper() else fix)
            else:
                out.append(tok)
    except sqlite3.Error:
        return None
    finally:
        con.close()
    return "".join(out).strip() if changed else None


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "build":
        try:
            build(*sys.argv[2:])
        except Exception as e:
            write_status(sys.argv[4], state="error", error=str(e))
            raise
    else:
        print(__doc__)
