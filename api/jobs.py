"""
Background jobs: book text indexes and the spelling list. Each runs as its own
low-priority process, so search stays quick while they work.
"""
import json
import os
import re
import subprocess
import sys
import time

import books
import spelling
from config import (BOOKS_DIR, BOOKS_STATUS, BUILT_IN_SEARCH, DATA, HERE, SPELL_DB, SPELL_STATUS, ZIM_DIR)

jobs = {"books": None, "spelling": None}             # background indexer processes


def running(job):
    p = jobs[job]
    return bool(p and p.poll() is None)


def read_status(path, job):
    try:
        with open(path) as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    if st.get("state") in ("indexing", "finishing", "building") and not running(job):
        st["state"] = "interrupted"
    st["running"] = running(job)
    return st


def launch(job, script, *args):
    jobs[job] = subprocess.Popen([sys.executable, os.path.join(HERE, script), "build", *args],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def books_state():
    """Which libraries have a text index, and what the indexer is doing now."""
    indexed = {}
    if os.path.isdir(BOOKS_DIR):
        for f in os.listdir(BOOKS_DIR):
            if f.endswith(".db"):
                indexed[f[:-3] + ".zim"] = books.info(os.path.join(BOOKS_DIR, f))
    return {"indexed": indexed, "indexer": read_status(BOOKS_STATUS, "books"), "libzim": books.have_libzim()}


def start_indexing(fname):
    if not re.fullmatch(r"[\w.\-]+\.zim", fname or "") or not os.path.isfile(os.path.join(ZIM_DIR, fname)):
        raise ValueError("That library isn't installed.")
    if BUILT_IN_SEARCH.match(fname):
        raise ValueError("This library already has full-text search built in.")
    if not books.have_libzim():
        raise ValueError("Install libzim first:  sudo apt install python3-libzim")
    if running("books") or running("spelling"):
        raise ValueError("Another index is being built. One at a time.")
    os.makedirs(BOOKS_DIR, exist_ok=True)
    books.write_status(BOOKS_STATUS, file=fname, state="indexing", done=0, total=0, pages=0, sections=0,
                       started=time.time())
    launch("books", "books.py", os.path.join(ZIM_DIR, fname), os.path.join(BOOKS_DIR, fname[:-4] + ".db"),
           BOOKS_STATUS)


def stop_indexing():
    p = jobs["books"]
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
    for f in os.listdir(BOOKS_DIR) if os.path.isdir(BOOKS_DIR) else []:
        if f.endswith(".building"):
            os.remove(os.path.join(BOOKS_DIR, f))
    st = read_status(BOOKS_STATUS, "books")
    if st:
        books.write_status(BOOKS_STATUS, **dict(st, state="stopped"))


def remove_index(fname):
    if not re.fullmatch(r"[\w.\-]+\.zim", fname or ""):
        raise ValueError("Not a library file name.")
    path = os.path.join(BOOKS_DIR, fname[:-4] + ".db")
    if os.path.exists(path):
        os.remove(path)


def spelling_state():
    return {"info": spelling.info(SPELL_DB), "builder": read_status(SPELL_STATUS, "spelling"),
            "libzim": books.have_libzim()}


def start_spelling():
    if running("spelling") or running("books"):
        raise ValueError("Another index is being built. One at a time.")
    spelling.write_status(SPELL_STATUS, state="building", started=time.time(), step="Starting", done=0, total=0)
    launch("spelling", "spelling.py", DATA, SPELL_DB, SPELL_STATUS)
