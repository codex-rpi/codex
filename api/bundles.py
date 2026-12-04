"""
Library bundles: ready-made sets of Kiwix libraries that install with one tap
(Admin → Library → Bundles).

A bundle lists libraries by pattern, not by exact file, so it always finds the
newest version in the Kiwix catalogue. Each library is described by:
    label   what the admin page shows
    q       words to search the Kiwix catalogue with
    files   file-name patterns to accept, most preferred first
            (e.g. the picture-free edition before the full one)
    title   optional title pattern, for libraries whose file names vary
    name    optional Kiwix series name (e.g. wikipedia_en_all), looked up exactly first
Edit the BUNDLES list to change what's in them.
"""
import re
import time
from concurrent.futures import ThreadPoolExecutor

BUNDLES = [
    {"id": "essentials", "title": "Emergency essentials", "icon": "first-aid", "start_here": True, "est_gb": 15,
     "desc": "Medical guides, disaster prep, water treatment, knots and a compact Wikipedia.",
     "items": [
         {"label": "WikiMed medical encyclopedia", "name": "mdwiki_en_all", "q": "mdwiki", "files": [r"^mdwiki_en_all_maxi_", r"^mdwiki_en_all_"]},
         {"label": "Wikipedia: medicine articles", "name": "wikipedia_en_medicine", "q": "wikipedia medicine",
          "files": [r"^wikipedia_en_medicine_maxi_", r"^wikipedia_en_medicine_nopic_"]},
         {"label": "Military Medicine", "q": "military medicine", "files": [r"military-medicine"]},
         {"label": "Ready.gov disaster preparedness", "q": "ready.gov", "files": [r"^ready\.gov_en_"]},
         {"label": "Water treatment", "q": "water treatment", "files": [r"^zimgit-water"]},
         {"label": "Knots", "q": "knots", "files": [r"^zimgit-knots", r"^wikipedia_en_knots_maxi_", r"^wikipedia_en_knots_"]},
         {"label": "Wikipedia (compact: intro of every article)", "name": "wikipedia_en_all", "q": "wikipedia",
          "files": [r"^wikipedia_en_all_mini_"]},
     ]},
    {"id": "fix", "title": "Fix and make", "icon": "tool", "est_gb": 15,
     "desc": "Repair guides, DIY answers, low-tech know-how and practical old books.",
     "items": [
         {"label": "iFixit repair guides", "name": "ifixit_en_all", "q": "ifixit", "files": [r"^ifixit_en_all_"]},
         {"label": "Low-tech Magazine", "q": "lowtech", "files": [r"low.?tech"]},
         {"label": "Appropedia (sustainable DIY)", "q": "appropedia",
          "files": [r"^appropedia_en_all_maxi_", r"^appropedia_en_"]},
         {"label": "DIY Stack Exchange", "name": "diy.stackexchange.com_en_all", "q": "diy", "files": [r"^diy\.stackexchange\.com_en_all_"]},
         {"label": "Project Gutenberg: Technology", "q": "gutenberg", "files": [r"^gutenberg_en_lcc-t_"]},
     ]},
    {"id": "homestead", "title": "Homestead", "icon": "plant", "est_gb": 8,
     "desc": "Growing food, livestock, preserving, water and off-grid living.",
     "items": [
         {"label": "Project Gutenberg: Agriculture", "q": "gutenberg", "files": [r"^gutenberg_en_lcc-s_"]},
         {"label": "Appropedia (sustainable DIY)", "q": "appropedia",
          "files": [r"^appropedia_en_all_maxi_", r"^appropedia_en_"]},
         {"label": "Gardening Stack Exchange", "q": "gardening stack exchange",
          "files": [r"^gardening\.stackexchange\.com_en_all_"]},
         {"label": "Cooking Stack Exchange", "q": "cooking stack exchange",
          "files": [r"^cooking\.stackexchange\.com_en_all_"]},
         {"label": "Water treatment", "q": "water treatment", "files": [r"^zimgit-water"]},
     ]},
    {"id": "reference", "title": "Full reference", "icon": "books", "est_gb": 55,
     "desc": "All of Wikipedia (without pictures), plus dictionary, travel guides and textbooks.",
     "items": [
         {"label": "Wikipedia (all articles, no pictures)", "name": "wikipedia_en_all", "q": "wikipedia", "files": [r"^wikipedia_en_all_nopic_"]},
         {"label": "Wiktionary dictionary", "name": "wiktionary_en_all", "q": "wiktionary",
          "files": [r"^wiktionary_en_all_nopic_", r"^wiktionary_en_all_"]},
         {"label": "Wikivoyage travel guides", "name": "wikivoyage_en_all", "q": "wikivoyage",
          "files": [r"^wikivoyage_en_all_nopic_", r"^wikivoyage_en_all_"]},
         {"label": "Wikibooks textbooks", "name": "wikibooks_en_all", "q": "wikibooks",
          "files": [r"^wikibooks_en_all_nopic_", r"^wikibooks_en_all_"]},
     ]},
    {"id": "learning", "title": "Learning", "icon": "school", "est_gb": 10,
     "desc": "A children's encyclopedia, science simulations, textbooks and courses.",
     "items": [
         {"label": "Vikidia (encyclopedia for children)", "name": "vikidia_en_all", "q": "vikidia",
          "files": [r"^vikidia_en_all_maxi_", r"^vikidia_en_all_"]},
         {"label": "PhET science simulations", "q": "phet", "files": [r"^phet_en_all_", r"^phet_en_"]},
         {"label": "Wikibooks textbooks", "name": "wikibooks_en_all", "q": "wikibooks",
          "files": [r"^wikibooks_en_all_nopic_", r"^wikibooks_en_all_"]},
         {"label": "Wikiversity courses", "name": "wikiversity_en_all", "q": "wikiversity",
          "files": [r"^wikiversity_en_all_nopic_", r"^wikiversity_en_all_"]},
     ]},
    {"id": "mini", "title": "Mini reference", "icon": "mini", "est_gb": 3,
     "desc": "The smallest editions of the essentials, for small drives and the Pi Zero.",
     "items": [
         {"label": "Wikipedia (top articles, compact)", "name": "wikipedia_en_top", "q": "wikipedia top",
          "files": [r"^wikipedia_en_top_mini_", r"^wikipedia_en_top_nopic_", r"^wikipedia_en_100_mini_"]},
         {"label": "WikiMed medical encyclopedia (compact)", "name": "mdwiki_en_all", "q": "mdwiki",
          "files": [r"^mdwiki_en_all_mini_", r"^mdwiki_en_all_nopic_", r"^mdwiki_en_all_\d"]},
         {"label": "Wikivoyage travel guides (compact)", "name": "wikivoyage_en_all", "q": "wikivoyage",
          "files": [r"^wikivoyage_en_all_mini_", r"^wikivoyage_en_all_nopic_"]},
         {"label": "Ready.gov disaster preparedness", "q": "ready.gov", "files": [r"^ready\.gov_en_"]},
         {"label": "Water treatment", "q": "water treatment", "files": [r"^zimgit-water"]},
         {"label": "Knots", "q": "knots", "files": [r"^zimgit-knots", r"^wikipedia_en_knots_maxi_", r"^wikipedia_en_knots_"]},
     ]},
]
BY_ID = {b["id"]: b for b in BUNDLES}


def _matches(item, fname, title=""):
    """Which preference (0 = best) a library file meets for this item, or None."""
    for i, pat in enumerate(item["files"]):
        if re.search(pat, fname, re.I) and (not item.get("title") or re.search(item["title"], title or fname, re.I)):
            return i
    return None


def best_match(item, found):
    """From catalogue results: the most preferred edition, newest version. None if nothing fits."""
    ranked = [(rank, r) for r in found if (rank := _matches(item, r["file"], r.get("title", ""))) is not None]
    if not ranked:
        return None
    top = min(rank for rank, _ in ranked)
    return max((r for rank, r in ranked if rank == top), key=lambda r: r["version"])


def installed_file(item, files):
    """The installed library file that fills this item, if any."""
    hits = [(rank, f) for f in files if (rank := _matches(item, f)) is not None]
    return min(hits)[1] if hits else None


def summary(installed_files):
    """Every bundle with how much of it is installed (no internet needed)."""
    out = []
    for b in BUNDLES:
        have = sum(1 for it in b["items"] if installed_file(it, installed_files))
        out.append({"id": b["id"], "title": b["title"], "icon": b["icon"], "desc": b["desc"],
                    "est_gb": b["est_gb"], "start_here": b.get("start_here", False),
                    "count": len(b["items"]), "installed": have})
    return out


_resolved = {}


def check(catalog_url=None):
    """Print each bundle's libraries as the catalogue has them, with near misses for any not found.
    Run on the Pi:  python3 /opt/codex/bundles.py check"""
    import library_mgr
    lib = library_mgr.Manager.__new__(library_mgr.Manager)          # catalogue lookups only
    lib.queue, lib.zim_dir = [], "/nonexistent"
    lib.installed_series = lambda: {}
    for b in BUNDLES:
        print(f"\n== {b['title']}")
        for item in b["items"]:
            found = []
            if item.get("name"):
                found = lib.catalog("", "", 0, 30, name=item["name"])["results"]
            if not found:
                found = lib.catalog(item["q"], "eng", 0, 100)["results"]
            r = best_match(item, found)
            if r:
                print(f"  ok       {item['label']}: {r['file']}")
            else:
                near = ", ".join(f"{r['file']} ({r['title']})" for r in found[:6]) or "nothing"
                print(f"  MISSING  {item['label']}  (search '{item['q']}' found: {near})")


def resolve(bundle_id, library):
    """Look each library up in the Kiwix catalogue: newest version, size and download link."""
    b = BY_ID.get(bundle_id)
    if not b:
        raise ValueError("No such bundle.")
    cached = _resolved.get(bundle_id)
    if cached and time.time() - cached[0] < 1800:
        items = cached[1]
    else:
        def find(item):
            try:
                found = []
                if item.get("name"):                      # exact series lookup is the most reliable
                    found = library.catalog("", "", 0, 30, name=item["name"])["results"]
                if not found:
                    found = library.catalog(item["q"], "eng", 0, 100)["results"]
            except Exception as e:
                return dict(label=item["label"], status="error", error=str(e))
            r = best_match(item, found)                   # preferred edition, newest version
            if not r:
                return dict(label=item["label"], status="missing")
            status = {"have_newer": "installed"}.get(r["status"], r["status"] or "new")   # yours is newer: fine
            return dict(label=item["label"], title=r["title"], file=r["file"], url=r["url"], size=r["size"],
                        status=status)
        with ThreadPoolExecutor(max_workers=4) as ex:
            items = list(ex.map(find, b["items"]))
        if any(i["status"] == "error" for i in items):
            raise ValueError("Couldn't reach the Kiwix catalogue. Is the Pi connected to the internet?")
        _resolved[bundle_id] = (time.time(), items)
    # Refresh what's installed or queued since the lookup.
    have = {f["file"] for f in library.installed()}
    queued = {q["file"] for q in library.status() if q["status"] in ("queued", "downloading")}
    out = []
    for it in items:
        it = dict(it)
        if it.get("file") in queued:
            it["status"] = "queued"
        elif it.get("file") in have:
            it["status"] = "installed"
        elif it["status"] == "queued" or (it["status"] == "installed" and not installed_file(
                {"files": [re.escape(it["file"].rsplit("_", 1)[0]) + "_"]}, have)):
            it["status"] = "new"                          # was removed or cancelled since
        out.append(it)
    return {"id": b["id"], "title": b["title"], "desc": b["desc"], "items": out}


def download(bundle_id, files, library):
    """Queue the chosen libraries from a bundle that was looked up first."""
    cached = _resolved.get(bundle_id)
    if not cached:
        raise ValueError("Look the bundle up first.")
    chosen = [i for i in cached[1] if i.get("file") in set(files or [])
              and i["status"] in ("new", "update")]
    if not chosen:
        raise ValueError("Nothing to download: everything ticked is already installed or queued.")
    for i in chosen:
        try:
            library.add(i["url"], i["title"], i["size"], True)
        except ValueError as e:
            if "already" not in str(e).lower():
                raise
    return len(chosen)


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["check"]:
        check()
    else:
        print(__doc__)
