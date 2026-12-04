"""
CODEX settings: where everything lives on the SSD, and the small settings file
(library groups and priorities, map regions, notice board, Wi-Fi details) that the
admin page changes.
"""
import json
import os
import re

import search as S

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("CODEX_DATA", "/srv/codex")
FILES = os.path.join(DATA, "files")
MAPS = os.path.join(DATA, "maps")
ZIM_DIR = os.path.join(DATA, "zim")
INDEX = os.path.join(DATA, "index")
INDEX_DB = os.path.join(INDEX, "search.db")
PLACES_DB = os.path.join(INDEX, "places.db")
OSM_DB = os.path.join(INDEX, "osm_places.db")
BOOKS_DIR = os.path.join(INDEX, "books")              # slim text indexes, one per library
BOOKS_STATUS = os.path.join(INDEX, "books_status.json")
SPELL_DB = os.path.join(INDEX, "spelling.db")
SPELL_STATUS = os.path.join(INDEX, "spelling_status.json")
SETTINGS = os.path.join(INDEX, "settings.json")
PINS = os.path.join(INDEX, "pins.json")                  # saved map pins everyone sees
SYNONYMS_DEFAULT = os.path.join(HERE, "synonyms.txt")   # the list that ships with CODEX
SYNONYMS_MINE = os.path.join(INDEX, "synonyms.txt")      # your edited copy, made in Admin → Search
PORT = int(os.environ.get("CODEX_PORT", "8082"))
PRIVATE = "Private"                # top-level folder never shown to guests
TEXT_EXT = {".txt", ".md", ".csv", ".html", ".htm"}
MAX_TEXT = 2_000_000               # characters kept per file
HL_START, HL_END = "\x01", "\x02"  # snippet markers; the page turns them into <mark>
BUILT_IN_SEARCH = re.compile(r"(wikipedia|mdwiki|wiktionary|wikivoyage|wikibooks|wikiversity|wikisource|"
                             r"wikiquote|wikinews|ifixit)_")


def load_settings():
    try:
        with open(SETTINGS) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(**changes):
    cur = load_settings()
    cur.update(changes)
    os.makedirs(INDEX, exist_ok=True)
    with open(SETTINGS + ".tmp", "w") as f:
        json.dump(cur, f)
    os.replace(SETTINGS + ".tmp", SETTINGS)


def set_library(fname, group, priority):
    lib = fname[:-4] if fname.endswith(".zim") else fname
    if not re.fullmatch(r"[\w.\-]+", lib or ""):
        raise ValueError("Not a library name.")
    if group not in S.GROUPS or priority not in S.WEIGHTS:
        raise ValueError("Unknown group or priority.")
    libs = load_settings().get("libraries") or {}
    libs[lib] = {"group": group, "priority": priority}
    save_settings(libraries=libs)


def synonyms_path():
    return SYNONYMS_MINE if os.path.exists(SYNONYMS_MINE) else SYNONYMS_DEFAULT


def synonyms_state():
    with open(synonyms_path(), encoding="utf-8") as f:
        text = f.read()
    return {"text": text, "custom": os.path.exists(SYNONYMS_MINE), "groups": len(S.synonym_groups([synonyms_path()]))}


def save_synonyms(text):
    if not isinstance(text, str) or len(text) > 300_000:
        raise ValueError("The list is too long.")
    os.makedirs(INDEX, exist_ok=True)
    with open(SYNONYMS_MINE + ".tmp", "w", encoding="utf-8") as f:
        f.write(text.replace("\r\n", "\n"))
    os.replace(SYNONYMS_MINE + ".tmp", SYNONYMS_MINE)


def reset_synonyms():
    if os.path.exists(SYNONYMS_MINE):
        os.remove(SYNONYMS_MINE)
