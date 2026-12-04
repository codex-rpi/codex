"""
Search helpers for CODEX: talking to Kiwix, turning questions into search words,
synonyms, library groups (Wiki / Books / Medical), and ranking results so the
most relevant come first.
"""
import html
import html.parser
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import json
from concurrent.futures import ThreadPoolExecutor

KIWIX = os.environ.get("CODEX_KIWIX", "http://127.0.0.1:8081")
KIWIX_ROOT = "/wiki"


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def local(tag):
    return tag.rsplit("}", 1)[-1]


def fetch(url, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read()


class _Text(html.parser.HTMLParser):
    SKIP = {"script", "style", "noscript", "table", "nav", "footer", "sup"}

    def __init__(self):
        super().__init__()
        self.parts, self.depth = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.depth += 1
        elif tag in ("p", "br", "li", "h1", "h2", "h3", "h4", "div"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if not self.depth:
            self.parts.append(data)


def strip_html(s):
    p = _Text()
    try:
        p.feed(s)
    except Exception:
        return re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", "".join(p.parts))).strip()


# --------------------------------------------------------------------------
# Words
# --------------------------------------------------------------------------
STOPWORDS = set("""a an and are as at be but by can do does for from how i if in is it its me my
of on or so that the their there these this to was what when where which who why will with you your
about after also am any anything been before being both could did doing done each else ever every
get gets getting give go goes going gone got had has have having here into just keep know like
made make makes making many may might more most much must need needs needed now often
other our please put puts really same say says see should some something such take tell
than them then they thing things too try until use used uses using very
want wants way ways we went were whats would yes""".split())
FILLER = {"nearest", "near", "best", "good", "include", "includes", "including", "contain", "contains",
          "list", "explain", "describe", "kind", "kinds", "type", "types"}


def words_of(q):
    """Search words in a query: "What goes into a first aid kit?" -> ["first", "aid", "kit"]."""
    words = [w for w in re.findall(r"\w+", q) if w.lower() not in STOPWORDS]
    core = [w for w in words if w.lower() not in FILLER]
    return (core or words)[:12]


def term(w):
    """FTS search term: short words must match exactly ("kit" must not match "kitten")."""
    w = re.sub(r"[^\w]", "", w)
    return f'"{w}"*' if len(w) >= 4 else f'"{w}"'


def fts_query(q, op="AND"):
    return f" {op} ".join(term(w) for w in words_of(q))


def stem(w):
    w = w.lower()
    for end in ("ies", "es", "s", "ing", "ed"):
        if len(w) > len(end) + 3 and w.endswith(end):
            return w[: -len(end)]
    return w


def coverage(text, words):
    """Share of the search words that appear in text (word endings ignored)."""
    if not words:
        return 0
    have = {stem(w) for w in re.findall(r"\w+", text.lower())}
    return sum(1 for w in words if stem(w) in have) / len(words)


def norm_title(s):
    return re.sub(r"[\W_]+", " ", s.lower()).strip()


# --------------------------------------------------------------------------
# Synonyms (an editable text file: one group of same-meaning terms per line)
# --------------------------------------------------------------------------
_syn_cache = {}


def synonym_groups(paths):
    groups = []
    for path in paths:
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        if _syn_cache.get(path, (None,))[0] != mtime:
            found = []
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.split("#", 1)[0].strip()
                    terms = [norm_title(t) for t in line.split(",") if norm_title(t)]
                    if len(terms) > 1:
                        found.append(terms)
            _syn_cache[path] = (mtime, found)
        groups += _syn_cache[path][1]
    return groups


def alternates(q, paths, limit=2):
    """Other ways to say the query: "heart attack treatment" -> ["myocardial infarction treatment"].
    The longest matching phrase wins, so "cold frame" isn't read as the illness "cold"."""
    nq = " " + norm_title(q) + " "
    hits = sorted(((t, g) for g in synonym_groups(paths) for t in g if f" {t} " in nq),
                  key=lambda h: -len(h[0]))
    out, used = [], []
    for t, group in hits:
        if any(t in u for u in used):                     # part of a longer phrase already matched
            continue
        used.append(t)
        for other in group:
            alt = nq.replace(f" {t} ", f" {other} ").strip()
            if other != t and alt not in out and len(out) < limit:
                out.append(alt)
        if len(out) >= limit:
            break
    return out


# --------------------------------------------------------------------------
# Library groups (Wiki / Books / Medical) and priorities
# --------------------------------------------------------------------------
GROUPS = ("wiki", "books", "medical")
WEIGHTS = {"lower": 0.7, "normal": 1.0, "higher": 1.3}


def default_group(lib):
    n = lib.lower()
    if re.search(r"mdwiki|medic|health|wikem|nhs|medline|first.?aid|military-medicine|\bwho\b", n):
        return "medical"
    if re.match(r"(gutenberg|wikibooks|wikisource|libretexts|openstax)_", n) or "book" in n:
        return "books"
    return "wiki"


def lib_settings(lib, settings):
    s = (settings.get("libraries") or {}).get(lib, {})
    group = s.get("group") if s.get("group") in GROUPS else default_group(lib)
    priority = s.get("priority") if s.get("priority") in WEIGHTS else "normal"
    return {"group": group, "priority": priority, "weight": WEIGHTS[priority]}


def lib_of(url):
    """'/wiki/content/wikipedia_en_all_nopic_2026-06/A/Water' -> 'wikipedia_en_all_nopic_2026-06'."""
    m = re.match(r"/wiki/content/([^/]+)/", url or "")
    return m.group(1) if m else ""


def url_key(url):
    return urllib.parse.unquote(url).replace(" ", "_").lower()


# --------------------------------------------------------------------------
# Friendly library names
# --------------------------------------------------------------------------
# Project Gutenberg's libraries are split by Library of Congress class letter (lcc-s = Agriculture).
LCC = {"a": "General Works", "b": "Philosophy, Psychology and Religion", "c": "History: Auxiliary Sciences",
       "d": "World History", "e": "History of the Americas", "f": "Local History of the Americas",
       "g": "Geography, Anthropology and Recreation", "h": "Social Sciences", "j": "Political Science",
       "k": "Law", "l": "Education", "m": "Music", "n": "Fine Arts", "p": "Language and Literature",
       "q": "Science", "r": "Medicine", "s": "Agriculture", "t": "Technology", "u": "Military Science",
       "v": "Naval Science", "z": "Bibliography and Library Science"}


def friendly(name, title=""):
    """A readable library name: 'gutenberg_en_lcc-s_2026-11a.zim' -> 'Project Gutenberg: Agriculture'."""
    m = re.search(r"gutenberg_[a-z]{2,3}_lcc-([a-z])", name or "", re.I)
    if m and m.group(1).lower() in LCC:
        return "Project Gutenberg: " + LCC[m.group(1).lower()]
    return title


# --------------------------------------------------------------------------
# Kiwix
# --------------------------------------------------------------------------
_catalog = {"t": 0, "books": []}


def kiwix_books():
    """Installed libraries: name, title, id and the path used in /wiki/content/<path>/ links."""
    if time.time() - _catalog["t"] < 300:
        return _catalog["books"]
    out = []
    try:
        root = ET.fromstring(fetch(f"{KIWIX}{KIWIX_ROOT}/catalog/v2/entries?count=-1"))
        for entry in root:
            if local(entry.tag) != "entry":
                continue
            info = {local(c.tag): (c.text or "") for c in entry}
            path = next((c.get("href").rstrip("/").rsplit("/", 1)[-1] for c in entry
                         if local(c.tag) == "link" and "/content/" in (c.get("href") or "")), "")
            if info.get("name"):
                out.append({"name": info["name"],
                            "title": friendly(info["name"], info.get("title", info["name"])),
                            "id": info.get("id", "").replace("urn:uuid:", ""), "path": path})
    except Exception:
        pass
    _catalog.update(t=time.time(), books=out)
    return out


def forget_catalog():
    _catalog["t"] = 0
    _methods.clear()


def kiwix_query(params):
    """One Kiwix full-text search; a list of results, or None if Kiwix refused it."""
    try:
        root = ET.fromstring(fetch(f"{KIWIX}{KIWIX_ROOT}/search?{urllib.parse.urlencode(params)}"))
    except Exception:
        return None
    out = []
    for item in root.iter():
        if local(item.tag) != "item":
            continue
        info, book = {}, ""
        for c in item:
            if local(c.tag) == "book":
                book = next((t.text or "" for t in c if local(t.tag) == "title"), "")
            else:
                info[local(c.tag)] = c.text or ""
        if info.get("link"):
            out.append({"title": info.get("title", ""), "url": info["link"], "book": book,
                        "snippet": strip_html(info.get("description", ""))[:300]})
    return out


def kiwix_suggest(params, lib):
    """Kiwix's fast title lookup for one library; a list of results, or None if refused."""
    try:
        data = json.loads(fetch(f"{KIWIX}{KIWIX_ROOT}/suggest?{urllib.parse.urlencode(params)}"))
    except Exception:
        return None
    out = []
    for s in data if isinstance(data, list) else []:
        if s.get("kind") == "path" and s.get("path") and s.get("value"):
            out.append({"title": html.unescape(s["value"]),
                        "url": f"/wiki/content/{lib}/" + urllib.parse.quote(s["path"]),
                        "book": "", "snippet": "", "title_hit": True})
    return out


# Different Kiwix versions accept different ways to point a search at one library;
# find the one that works here and remember it.
_methods = {}
FILTERS = [("books.id", "id"), ("content", "path"), ("books.name", "name")]


def per_library(kind, books, make_params, run):
    """Run one request per library, in parallel, using whichever library filter this Kiwix accepts."""
    methods = [_methods[kind]] if kind in _methods else FILTERS
    for param, field in methods:
        jobs = [b for b in books if b.get(field)]
        with ThreadPoolExecutor(max_workers=6) as ex:
            outs = list(ex.map(lambda b: (b, run(dict(make_params(b), **{param: b[field]}), b)), jobs))
        if any(found for _, found in outs):
            _methods[kind] = (param, field)
            return outs
    return []


def search_kiwix(q, libs=None, per_book=10):
    """Full-text and title results from Kiwix for one query, before ranking.
    libs: library paths to search (None = all). Returns [(result, pos, phrase_hit)]."""
    books = [b for b in kiwix_books() if libs is None or b["path"] in libs]
    if not books:
        return []
    words = words_of(q)
    patterns = [(q, False)]
    if len(words) > 1:
        patterns.insert(0, ('"' + " ".join(words) + '"', True))       # exact phrase first
    found = []
    for pat, phrase in patterns:
        outs = per_library("search", books, lambda b: {"pattern": pat, "format": "xml", "pageLength": per_book},
                           lambda p, b: kiwix_query(p))
        if not outs and pat == patterns[-1][0] and not found:
            # No per-library filter works on this Kiwix: search everything at once.
            outs = [({"title": "Library"}, kiwix_query({"pattern": pat, "format": "xml",
                                                        "pageLength": per_book * len(books)}) or [])]
        for b, res in outs:
            for pos, r in enumerate(res or []):
                r["book"] = r.get("book") or b["title"]
                found.append((r, pos, phrase))
    # Title lookup: finds the article whose title is exactly what was typed.
    outs = per_library("suggest", books, lambda b: {"term": " ".join(words) or q, "count": 8},
                       lambda p, b: kiwix_suggest(p, b["path"]))
    for b, res in outs:
        for pos, r in enumerate(res or []):
            r["book"] = b["title"]
            found.append((r, pos, False))
    if libs is not None:                                  # the merged fallback can return other libraries
        found = [f for f in found if lib_of(f[0]["url"]) in libs]
    return found


# --------------------------------------------------------------------------
# Ranking
# --------------------------------------------------------------------------
def relevance(r, q, words, pos, phrase_hit):
    """Score one library result. Returns (score, coverage of the search words)."""
    title = norm_title(r["title"])
    nq = norm_title(" ".join(words) or q)
    snip = r.get("snippet", "").lower()
    qs = [stem(w) for w in words] or [stem(q)]
    tw = {stem(w) for w in title.split()}
    in_title = sum(1 for w in qs if w in tw) / len(qs)

    if r.get("title_hit"):                                # from the title lookup
        if title == nq or title == norm_title(q):
            return 200, 1                                 # exact title: "Chemical burn"
        if in_title == 1:
            return (130 if title.startswith(nq) else 90) + 10 / (1 + pos), 1
        return 0, 0                                       # a title that only shares some words

    if "book_rank" in r:
        # From a book text index: every word appears in the book; ranked by how much it's about them.
        return 50 + 30 * in_title + 25 / (1 + r["book_rank"]), 1

    sw = {stem(w) for w in re.findall(r"\w+", snip)}
    in_snip = sum(1 for w in qs if w in sw) / len(qs)
    covered = sum(1 for w in qs if w in tw or w in sw) / len(qs)
    if not snip.strip():
        # Kiwix found it but sent no summary (common for matches deep in long pages): trust its order.
        return 30 + 40 * in_title + 10 / (1 + pos) + (10 if phrase_hit else 0), 1
    if covered == 0 or (len(qs) > 1 and covered < 0.5):
        return 0, 0                                       # doesn't really mention what was asked
    score = 40 * in_title + 20 * in_snip + 10 / (1 + pos)
    if title == nq:
        score += 100
    elif len(qs) > 1 and nq in title:
        score += 60
    if len(qs) > 1 and nq in snip:
        score += 15
    if phrase_hit:
        score += 10
    return score, covered


def rank_library(found, q, weights, factor=1.0, into=None):
    """Score, weight and de-duplicate library results. Adds to `into` (url key -> entry)."""
    words = words_of(q)
    best = into if into is not None else {}
    for r, pos, phrase in found:
        sc, cov = relevance(r, q, words, pos, phrase)
        if not sc:
            continue
        lib = lib_of(r["url"])
        sc *= weights.get(lib, 1.0) * factor
        k = url_key(r["url"])
        old = best.get(k)
        if not old or sc > old["score"]:
            best[k] = dict(r, score=round(sc, 1), cover=cov, lib=lib)
        keep = best[k]
        for other in (old, r):                            # the title lookup has no summary: borrow one
            if other and not keep.get("snippet") and other.get("snippet"):
                keep["snippet"] = other["snippet"]
    return best


def finish_library(best, limit):
    ranked = sorted(best.values(), key=lambda r: -r["score"])
    if any(r["cover"] == 1 for r in ranked):             # some mention every word: hide partial matches
        ranked = [r for r in ranked if r["cover"] == 1]
    out = [r for r in ranked if r["score"] >= 15][:limit]
    for r in out:
        r.pop("cover", None)
        r.pop("title_hit", None)
        r.pop("book_rank", None)
    return out


def place_strength(p, q, words):
    name = norm_title(p["name"])
    if name == norm_title(q) or name == norm_title(" ".join(words)):
        s = 1.05                                          # exact place name
    else:
        s = max(0.85 * coverage(p["name"], words) + 0.15 * coverage(p["kind"], words),
                0.75 * coverage(p["name"] + " " + p["kind"], words))
    if re.match(r"\s*\d+\s+\w", q):                       # starts with a house number: an address
        s += 0.4
    return s


def library_strength(r, q, words):
    if norm_title(r["title"]) in (norm_title(q), norm_title(" ".join(words))):
        return 1.0
    return 0.85 if r["score"] >= 60 else 0.45 + 0.35 * coverage(r["title"], words)


def file_strength(f, words, rank=0):
    return 0.4 + 0.45 * coverage(os.path.splitext(f["name"])[0], words) + (0.05 if f.get("snippet") else 0) \
        - 0.03 * rank
