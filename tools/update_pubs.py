#!/usr/bin/env python3
"""Pull new publications, IP records and Google Scholar metrics into id/index.html.

Sources:
  * ORCID public API (primary) and Semantic Scholar (fallback) for publications.
  * SINTA (Kemdiktisaintek) author profile, IPRs tab, for intellectual property.
  * SerpAPI's google_scholar_author engine for h-index, i10-index and citations.
    Needs SERPAPI_KEY in the environment; without it the metrics are left alone.

New publications go to the top of their year group (a new group is made for a
new year); the JSON-LD ItemList and the "show all N publications" counts
follow. New IP records go to the top of their year in the Kekayaan Intelektual
list. Titles that are near-duplicates of what is already
on the page are skipped, and so is any title listed in data/pubs-ignore.txt
(one title per line, # for comments). Use that file for false positives you
rejected in a PR, or they come back. Each new publication also gets its topic
and methods in data/topics.json, guessed from the title (tools/classify.py).

Run tools/build.py afterwards. The weekly workflow pushes metric changes
straight to main and opens a PR for new publications and IP records.

    python tools/update_pubs.py                 # everything
    python tools/update_pubs.py --only metrics  # Google Scholar numbers only
    python tools/update_pubs.py --only pubs     # publications and IP records only
    python tools/update_pubs.py --dry-run       # only report
"""

import argparse
import difflib
import hashlib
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
SINTA_IPRS = "https://sinta.kemdiktisaintek.go.id/authors/profile/6757022/?page=%d&view=iprs"
SINTA_PAGES = 4  # SINTA shows 10 per page in a shifting order; read a few and merge
# SINTA answers 403 to clients that do not look like a browser.
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/140.0 Safari/537.36")
# Appended to a source's failure warning, saying what to do about it.
SOURCE_HINTS = {
    "SINTA": " (SINTA refuses GitHub's servers; check IP records by running"
             " `python tools/update_pubs.py --only pubs` on your own computer)",
}
SIMILAR = 0.85  # titles at least this similar count as the same item


def read(path):
    with io.open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        return fh.read()


def write(path, text):
    with io.open(os.path.join(ROOT, path), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def fetch(url, headers=None, tries=4):
    req = urllib.request.Request(url, headers=dict({"User-Agent": "profile-site-updater"}, **(headers or {})))
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            # Semantic Scholar rate-limits unauthenticated clients; back off and retry.
            if exc.code not in (429, 500, 502, 503) or attempt == tries - 1:
                raise
            time.sleep(10 * 2 ** attempt)


def get_json(url, headers=None):
    return json.loads(fetch(url, headers))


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


SINTA_ITEM = re.compile(
    r'<div class="ar-title">\s*<a[^>]*>(.*?)</a>.*?'
    r'<a class="ar-year"[^>]*>(?:<i[^>]*></i>)?\s*(\d{4})\s*</a>.*?'
    r'<a class="ar-quartile"[^>]*>(?:<i[^>]*></i>)?\s*([^<]*?)\s*</a>', re.S)


def from_sinta():
    seen = {}
    for page in range(1, SINTA_PAGES + 1):
        text = fetch(SINTA_IPRS % page, {"User-Agent": BROWSER_UA, "Accept": "text/html"})
        for title, year, kind in SINTA_ITEM.findall(text):
            title, kind = clean(title), clean(kind)
            if title and norm(title) not in seen:
                # The page lists copyrights as plain "Hak Cipta"; this site says "Hak Cipta Nasional".
                kind = "Hak Cipta Nasional" if kind == "Hak Cipta" else kind
                seen[norm(title)] = {"title": title, "year": int(year), "kind": kind, "src": "SINTA"}
    if not seen:
        raise RuntimeError("no IP records found; the SINTA page layout may have changed")
    return list(seen.values())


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
    path = os.path.join(ROOT, "data", "pubs-ignore.txt")
    if not os.path.exists(path):
        return set()
    with io.open(path, encoding="utf-8") as fh:
        return {norm(l) for l in fh if l.strip() and not l.lstrip().startswith("#")}


# --------------------------------------------------------------------------- publications

# The year is not repeated in each entry; it is the heading of the entry's group.
PUB_LI = re.compile(r'<li><a href="[^"]*"[^>]*>(.*?)</a>\..*?</li>')
PUB_GROUP = re.compile(r'          <div class="pub-group">\n            <h3 class="pub-year">(\d{4})</h3>\n')


def pub_region(page):
    start = page.index('id="pub-list"')
    return start, page.index('id="pub-toggle"', start)


def pub_years(page):
    """[(year, link)] for every publication on the page, links as written in the HTML."""
    start, end = pub_region(page)
    parts = PUB_GROUP.split(page[start:end])
    return [(year, link) for year, body in zip(parts[1::2], parts[2::2])
            for link in re.findall(r'<li><a href="([^"]*)"', body)]


def link_for(pub):
    if pub["doi"]:
        return "https://doi.org/" + pub["doi"]
    return "https://scholar.google.com/scholar?q=" + urllib.parse.quote(pub["title"], safe="")


def pub_li(pub):
    venue = ' <span class="venue">%s</span>.' % esc(pub["venue"]) if pub["venue"] else ""
    return ('              <li><a href="%s" target="_blank" rel="noreferrer">%s</a>.%s</li>\n'
            % (esc(link_for(pub)), esc(pub["title"]), venue))


def jsonld_item(pub):
    item = {"@type": "ScholarlyArticle", "name": pub["title"], "url": link_for(pub),
            "author": {"@id": "https://orcid.org/%s" % ORCID}}
    if pub["venue"]:
        item["publisher"] = {"@type": "Organization", "name": pub["venue"]}
    item["datePublished"] = str(pub["year"])
    return {"@type": "ListItem", "position": 0, "item": item}


def insert_pub(page, pub):
    """Insert one publication at the top of its year group, in the list and the JSON-LD."""
    start, end = pub_region(page)
    head = '<h3 class="pub-year">%d</h3>\n            <ol class="pub-list">\n' % pub["year"]
    at = page.find(head, start, end)
    if at != -1:
        at += len(head)
        block = pub_li(pub)
    else:
        # No group for this year yet: open one before the first older year.
        older = [m for m in PUB_GROUP.finditer(page, start, end) if int(m.group(1)) < pub["year"]]
        at = older[0].start() if older else page.rindex("        </div>\n", start, end)
        block = ('          <div class="pub-group">\n            <h3 class="pub-year">%d</h3>\n'
                 '            <ol class="pub-list">\n%s            </ol>\n          </div>\n'
                 % (pub["year"], pub_li(pub)))
    index = len(PUB_LI.findall(page, start, at))
    page = page[:at] + block + page[at:]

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


# --------------------------------------------------------------------------- IP records

IP_LI = re.compile(r'<li><span class="item-title">(.*?)</span><span class="year">(\d{4})</span></li>')


def ip_region(page):
    start = page.index('<ol class="grant-list">', page.index('<section id="patents"'))
    return start, page.index("        </ol>", start)


def ip_title(inner):
    """The Indonesian title inside one IP entry (the first translatable span)."""
    m = re.search(r'<span data-i18n="[^"]+">(.*?)</span>', inner)
    return (m.group(1) if m else inner).rstrip(".")


def ip_key(title):
    """i18n key for an IP title; derived from the title so inserts never shift other keys."""
    return "ip_" + hashlib.sha1(norm(title).encode("utf-8")).hexdigest()[:8]


# Kinds SINTA reports, as i18n key and the text in each language.
KINDS = {
    "Hak Cipta Nasional": ("kind_copyright", {"en": "Registered Copyright (Indonesia)", "ja": "著作権登録（インドネシア）"}),
    "Paten": ("kind_patent", {"en": "Patent", "ja": "特許"}),
    "Paten Sederhana": ("kind_simple_patent", {"en": "Simple Patent", "ja": "簡易特許"}),
}


def add_i18n(cfg, key, texts, after_prefix):
    """Add one key to every language dict, next to the existing keys of its kind."""
    for lang, c in cfg["languages"].items():
        if key in c["dict"]:
            continue
        items = list(c["dict"].items())
        at = next((i for i, (k, _) in enumerate(items) if k.startswith(after_prefix)), len(items))
        items.insert(at, (key, texts.get(lang, texts["id"])))
        c["dict"] = dict(items)


def insert_ip(page, cfg, ip):
    """Insert one IP record at the top of its year and give it i18n entries.

    SINTA only has the Indonesian title, so the English and Japanese pages show
    it untranslated until someone edits data/i18n.json (the PR says so).
    """
    start, end = ip_region(page)
    items = list(IP_LI.finditer(page, start, end))
    after = next((m for m in items if int(m.group(2)) <= ip["year"]), None)
    at = page.rindex("\n", 0, after.start()) + 1 if after else end
    title = ip["title"].rstrip(".") + "."
    key = ip_key(title)
    kind_key, kind_texts = KINDS.get(ip["kind"], ("kind_" + re.sub(r"\W+", "_", ip["kind"].lower()).strip("_"), {}))
    add_i18n(cfg, kind_key, dict(kind_texts, id=ip["kind"]), "ip_")
    add_i18n(cfg, key, {"id": title}, "ip_")
    li = ('          <li><span class="item-title"><span data-i18n="%s">%s</span> '
          '<span class="kind" data-i18n="%s">%s</span></span><span class="year">%d</span></li>\n'
          % (key, esc(title), kind_key, esc(ip["kind"]), ip["year"]))
    return page[:at] + li + page[at:]


# --------------------------------------------------------------------------- counts

def set_counts(page, i18n):
    total = len(PUB_LI.findall(page, *pub_region(page)))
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
                    help="update only publications + IP records, or only the Google Scholar metrics")
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")

    page, i18n = read("id/index.html"), read("data/i18n.json")
    ignored = ignored_titles()
    report = []
    warnings = []  # shown in the run summary and the PR, not only in the log

    def warn(msg):
        print("warning: " + msg, file=sys.stderr)
        warnings.append(msg)

    def collect(sources, known):
        found = []
        for name, source in sources:
            try:
                items = source()
            except Exception as exc:  # one source failing must not block the others
                warn("%s failed: %s" % (name, exc) + SOURCE_HINTS.get(name, ""))
                continue
            for item in items:
                if not is_known(item["title"], known):
                    known.add(norm(item["title"]))
                    found.append(item)
        return found

    if args.only != "metrics":
        known = {norm(m.group(1)) for m in PUB_LI.finditer(page, *pub_region(page))} | ignored
        new = collect((("ORCID", from_orcid), ("Semantic Scholar", from_semantic_scholar)), known)
        if new:
            import classify
            topics = json.loads(read(classify.TOPICS_JSON))
            years = {html.unescape(link): int(year) for year, link in pub_years(page)}
        for pub in sorted(new, key=lambda p: p["year"]):
            page = insert_pub(page, pub)
            report.append("- New publication (%s): **%s**. %s, %d. %s"
                          % (pub["src"], pub["title"], pub["venue"] or "(no venue)", pub["year"], link_for(pub)))
            topic, methods = classify.add(topics, link_for(pub), pub["title"], pub["venue"], pub["year"], years)
            years[link_for(pub)] = pub["year"]
            report.append("  - Topic: %s. Methods: %s. Chosen from the title; to change them, edit `papers` in `%s`."
                          % (topic or "Others (no topic fits the title)", ", ".join(methods) or "none found",
                             classify.TOPICS_JSON))
        if new and not args.dry_run:
            write(classify.TOPICS_JSON, json.dumps(topics, ensure_ascii=False, indent=2) + "\n")

        known = {norm(ip_title(m.group(1))) for m in IP_LI.finditer(page, *ip_region(page))} | ignored
        new_ips = sorted(collect((("SINTA", from_sinta),), known), key=lambda i: i["year"])
        if new_ips:
            cfg = json.loads(i18n)
            for ip in new_ips:
                page = insert_ip(page, cfg, ip)
                report.append("- New IP record (%s): **%s**. %s, %d. Translate `%s` in data/i18n.json (en, ja)."
                              % (ip["src"], ip["title"], ip["kind"], ip["year"], ip_key(ip["title"].rstrip(".") + ".")))
            i18n = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"

        page, i18n = set_counts(page, i18n)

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
            warn("Google Scholar metrics failed: %s" % exc)
    else:
        print("note: SERPAPI_KEY not set, Google Scholar metrics left as they are", file=sys.stderr)

    print("\n".join(report) if report else "No changes.")
    if report and not args.dry_run:
        write("id/index.html", page)
        write("data/i18n.json", i18n)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with io.open(out, "a", encoding="utf-8") as fh:
            fh.write("changed=%s\n" % ("true" if report else "false"))
            fh.write("report<<EOF\n%s\nEOF\n" % "\n".join(report))
            fh.write("warnings<<EOF\n%s\nEOF\n" % "\n".join("- Warning: " + w for w in warnings))
    if os.environ.get("GITHUB_ACTIONS"):
        for w in warnings:
            print("::warning title=Publication updater::%s" % w)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and warnings:
        with io.open(summary, "a", encoding="utf-8") as fh:
            fh.write("### Publication updater warnings\n\n%s\n\n" % "\n".join("- " + w for w in warnings))


if __name__ == "__main__":
    main()
