#!/usr/bin/env python3
"""Pull new publications and Google Scholar metrics into index.html.

Sources:
  * ORCID public API (primary) and Semantic Scholar (fallback) for publications.
  * SerpAPI's google_scholar_author engine for h-index, i10-index and citations.
    Needs SERPAPI_KEY in the environment; without it the metrics are left alone.

New publications are inserted at the top of their year in the list, and the
JSON-LD ItemList and the "show all N publications" counts follow. Titles that
are near-duplicates of what is already on the page are skipped, and so is any
title listed in tools/pubs-ignore.txt (one title per line, # for comments).
Use that file for false positives you rejected in a PR, or they come back.

Run tools/build.py afterwards. The weekly workflow pushes metric changes
straight to main and opens a PR for new publications.

    python tools/update_pubs.py                 # publications and metrics
    python tools/update_pubs.py --only metrics  # Google Scholar numbers only
    python tools/update_pubs.py --only pubs     # publication list only
    python tools/update_pubs.py --dry-run       # only report
"""

import argparse
import difflib
import html
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORCID = "0000-0002-1031-3567"
S2_AUTHOR = "121460337"
SCHOLAR_ID = "IkUbP6sAAAAJ"
SIMILAR = 0.85  # titles at least this similar count as the same paper


def read(path):
    with io.open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        return fh.read()


def write(path, text):
    with io.open(os.path.join(ROOT, path), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def get_json(url, headers=None, tries=4):
    req = urllib.request.Request(url, headers=dict({"User-Agent": "profile-site-updater"}, **(headers or {})))
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            # Semantic Scholar rate-limits unauthenticated clients; back off and retry.
            if exc.code not in (429, 500, 502, 503) or attempt == tries - 1:
                raise
            time.sleep(10 * 2 ** attempt)


def norm(title):
    return re.sub(r"[^a-z0-9]", "", html.unescape(title).lower())


def esc(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def clean(text):
    return re.sub(r"\s+", " ", html.unescape(text or "")).strip()


# --------------------------------------------------------------------------- sources

def from_orcid():
    data = get_json("https://pub.orcid.org/v3.0/%s/works" % ORCID, {"Accept": "application/json"})
    out = []
    for group in data.get("group", []):
        w = group["work-summary"][0]
        title = clean(((w.get("title") or {}).get("title") or {}).get("value"))
        year = (((w.get("publication-date") or {}).get("year")) or {}).get("value")
        venue = clean((w.get("journal-title") or {}).get("value"))
        doi = next((e["external-id-value"] for e in (w.get("external-ids") or {}).get("external-id", [])
                    if e.get("external-id-type") == "doi"), None)
        if title and year:
            out.append({"title": title, "year": int(year), "venue": venue, "doi": doi, "src": "ORCID"})
    return out


def from_semantic_scholar():
    url = ("https://api.semanticscholar.org/graph/v1/author/%s/papers"
           "?fields=title,year,venue,journal,externalIds&limit=500" % S2_AUTHOR)
    out = []
    for p in get_json(url).get("data", []):
        venue = clean(p.get("venue") or (p.get("journal") or {}).get("name"))
        # Semantic Scholar has junk entries (no year, venue text as the title); skip them.
        if p.get("title") and p.get("year") and venue:
            out.append({"title": clean(p["title"]), "year": int(p["year"]), "venue": venue,
                        "doi": (p.get("externalIds") or {}).get("DOI"), "src": "Semantic Scholar"})
    return out


def scholar_metrics(key):
    url = "https://serpapi.com/search.json?" + urllib.parse.urlencode(
        {"engine": "google_scholar_author", "author_id": SCHOLAR_ID, "hl": "en", "num": 1, "api_key": key})
    data = get_json(url)
    if data.get("error"):
        raise RuntimeError(data["error"])
    table = {k: v["all"] for row in data["cited_by"]["table"] for k, v in row.items()}
    return table["h_index"], table["i10_index"], table["citations"]


# --------------------------------------------------------------------------- matching

def is_known(title, known):
    n = norm(title)
    for k in known:
        if n == k or n.startswith(k) or k.startswith(n):
            return True
        if difflib.SequenceMatcher(None, n, k).ratio() >= SIMILAR:
            return True
    return False


def ignored_titles():
    path = os.path.join(ROOT, "tools", "pubs-ignore.txt")
    if not os.path.exists(path):
        return set()
    with io.open(path, encoding="utf-8") as fh:
        return {norm(l) for l in fh if l.strip() and not l.lstrip().startswith("#")}


# --------------------------------------------------------------------------- editing

LI = re.compile(r'          <li><a href="[^"]*"[^>]*>(.*?)</a>\..*?<span class="year">(\d{4})</span>\.</li>\n')
LIST_OPEN = '<ol class="pub-list collapsed" id="pub-list">\n'


def link_for(pub):
    if pub["doi"]:
        return "https://doi.org/" + pub["doi"]
    return "https://scholar.google.com/scholar?q=" + urllib.parse.quote(pub["title"], safe="")


def li_html(pub):
    venue = ' <span class="venue">%s</span>,' % esc(pub["venue"]) if pub["venue"] else ""
    return ('          <li><a href="%s" target="_blank" rel="noreferrer">%s</a>.%s <span class="year">%d</span>.</li>\n'
            % (esc(link_for(pub)), esc(pub["title"]), venue, pub["year"]))


def jsonld_item(pub):
    item = {"@type": "ScholarlyArticle", "name": pub["title"], "url": link_for(pub),
            "author": {"@id": "https://orcid.org/%s" % ORCID}}
    if pub["venue"]:
        item["publisher"] = {"@type": "Organization", "name": pub["venue"]}
    item["datePublished"] = str(pub["year"])
    return {"@type": "ListItem", "position": 0, "item": item}


def insert_pub(page, pub):
    """Insert one publication at the top of its year, in the list and the JSON-LD."""
    start = page.index(LIST_OPEN) + len(LIST_OPEN)
    end = page.index("        </ol>", start)
    items = list(LI.finditer(page, start, end))
    index = next((i for i, m in enumerate(items) if int(m.group(2)) <= pub["year"]), len(items))
    at = items[index].start() if index < len(items) else end
    page = page[:at] + li_html(pub) + page[at:]

    # JSON-LD: keep the ItemList in the same order as the visible list. Only the
    # array itself is re-serialised so the rest of the hand-formatted block stays put.
    key = '"itemListElement": '
    at = page.index(key) + len(key)
    indent = page[page.rindex("\n", 0, at) + 1:at - len(key)]
    elements, stop = json.JSONDecoder().raw_decode(page, at)
    elements.insert(index, jsonld_item(pub))
    for pos, el in enumerate(elements, 1):
        el["position"] = pos
    body = json.dumps(elements, ensure_ascii=False, indent=2).replace("\n", "\n" + indent)
    page = page[:at] + body + page[stop:]
    return re.sub(r'"numberOfItems": \d+', '"numberOfItems": %d' % len(elements), page, count=1)


def set_counts(page, i18n, total):
    page = re.sub(r"semua \d+ publikasi", "semua %d publikasi" % total, page)
    i18n = re.sub(r"semua \d+ publikasi", "semua %d publikasi" % total, i18n)
    i18n = re.sub(r"all \d+ publications", "all %d publications" % total, i18n)
    i18n = re.sub(r"全\d+件の論文", "全%d件の論文" % total, i18n)
    return page, i18n


METRICS = re.compile(r"h-index \d+ · i10-index \d+ · \d+ <span")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="report only, change nothing")
    ap.add_argument("--only", choices=("pubs", "metrics"),
                    help="update only the publication list or only the Google Scholar metrics")
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")

    page, i18n = read("index.html"), read("i18n.json")
    start = page.index(LIST_OPEN)
    known = {norm(m.group(1)) for m in LI.finditer(page, start, page.index("        </ol>", start))}
    known |= ignored_titles()
    report = []

    new = []
    sources = () if args.only == "metrics" else (("ORCID", from_orcid), ("Semantic Scholar", from_semantic_scholar))
    for name, fetch in sources:
        try:
            pubs = fetch()
        except Exception as exc:  # one source failing must not block the other
            print("warning: %s failed: %s" % (name, exc), file=sys.stderr)
            continue
        for pub in pubs:
            if not is_known(pub["title"], known):
                known.add(norm(pub["title"]))
                new.append(pub)

    for pub in sorted(new, key=lambda p: p["year"]):
        page = insert_pub(page, pub)
        report.append("- New publication (%s): **%s**. %s, %d. %s"
                      % (pub["src"], pub["title"], pub["venue"] or "(no venue)", pub["year"], link_for(pub)))

    total = len(LI.findall(page))
    page, i18n = set_counts(page, i18n, total)

    key = os.environ.get("SERPAPI_KEY")
    if args.only == "pubs":
        pass
    elif key:
        try:
            h, i10, cites = scholar_metrics(key)
            old = METRICS.search(page).group(0)
            fresh = "h-index %d · i10-index %d · %d <span" % (h, i10, cites)
            if old != fresh:
                page = page.replace(old, fresh)
                report.append("- Google Scholar: `%s` → `%s`" % (old[:-6], fresh[:-6]))
        except Exception as exc:
            print("warning: Google Scholar metrics failed: %s" % exc, file=sys.stderr)
    else:
        print("note: SERPAPI_KEY not set, Google Scholar metrics left as they are", file=sys.stderr)

    print("\n".join(report) if report else "No changes.")
    if report and not args.dry_run:
        write("index.html", page)
        write("i18n.json", i18n)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with io.open(out, "a", encoding="utf-8") as fh:
            fh.write("changed=%s\n" % ("true" if report else "false"))
            fh.write("report<<EOF\n%s\nEOF\n" % "\n".join(report))


if __name__ == "__main__":
    main()
