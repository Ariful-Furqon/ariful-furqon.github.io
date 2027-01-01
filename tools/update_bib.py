#!/usr/bin/env python3
"""Keep a BibTeX entry for every publication on the page.

Writes two files that the site serves:
  * data/bibtex.json       - {publication link: BibTeX entry}, read by the "Cite" button
  * data/publications.bib  - every entry in page order, for "Download all (.bib)"

Entries come from the DOI's registration agency (Crossref, DataCite, ...) by
content negotiation on doi.org, so the author list and venue are the publisher's.
A publication that the page links somewhere other than doi.org is matched by
exact title on OpenAlex to find its DOI. Without any DOI, the entry is built from
the page and OpenAlex's author list (or, failing that, only the owner's name).

Entries already in data/bibtex.json are kept as they are, so a hand-corrected entry
stays put; entries whose publication left the page are dropped. To fetch one
again, delete its line from data/bibtex.json (or pass --refresh to redo them all).

    python tools/update_bib.py            # fetch only what is missing
    python tools/update_bib.py --refresh  # fetch everything again
"""

import argparse
import html
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse

sys.path.insert(0, __import__("os").path.dirname(__file__))
import update_pubs as U  # noqa: E402  (shared fetch/read/write and page parsing)

OWNER = "Furqon, Muhammad Ariful"
BIB_JSON = "data/bibtex.json"
BIB_FILE = "data/publications.bib"
FIELD_ORDER = ["author", "title", "journal", "booktitle", "school", "institution", "publisher",
               "year", "month", "volume", "number", "pages", "doi", "url", "note"]
# Same rules as the type filter in script.js, to pick an entry type without a DOI.
KINDS = [("misc", r"preprint|arxiv|ssrn|zenodo"),
         ("thesis", r"skripsi|tesis|thesis|disertasi|dissertation"),
         ("inproceedings", r"conference|konferensi|proceeding|prosiding|seminar|symposium|tronshow|workshop")]
STOP = {"a", "an", "the", "of", "on", "in", "for", "and", "to", "with", "using", "pada", "dan", "di",
        "untuk", "dengan", "yang", "menggunakan", "berbasis", "sebagai"}


# --------------------------------------------------------------------------- page

def person(name):
    """A BibTeX name as "Family, G. N."; the owner in bold. Names that came
    without a comma are left whole: guessing the family name would be wrong."""
    last, comma, first = [x.strip() for x in re.sub(r"\d", "", name).partition(",")]
    if "furqon" in last.lower() and "ariful" in (first + last).lower():
        return "<b>Furqon, M. A.</b>"
    if not comma or not first or first == last:
        return U.esc(last or first)
    return U.esc("%s, %s" % (last, " ".join(w[0].upper() + "." for w in first.split())))


def people(field):
    out = []
    for name in field.split(" and "):
        shown = person(name) if name.strip(" ,") else ""
        if shown and shown not in out:
            out.append(shown)
    out = out or ["<b>Furqon, M. A.</b>"]
    return out[0] if len(out) == 1 else ", ".join(out[:-1]) + ", &amp; " + out[-1]


def page_pubs():
    """[(link, title, venue, year)] in page order."""
    page = U.read("id/index.html")
    start, end = U.pub_region(page)
    region = page[start:end]
    groups = list(U.PUB_GROUP.finditer(region))
    out = []
    for i, g in enumerate(groups):
        body = region[g.end():groups[i + 1].start() if i + 1 < len(groups) else len(region)]
        for m in re.finditer(r'<li><a href="([^"]*)"[^>]*>(.*?)</a>\.(?: <span class="authors">.*?</span>)?(?: <span class="venue">(.*?)</span>\.)?</li>', body):
            out.append((html.unescape(m.group(1)), html.unescape(m.group(2)),
                        html.unescape(m.group(3) or ""), int(g.group(1))))
    return out


# --------------------------------------------------------------------------- BibTeX parsing

def parse_bibtex(text):
    """Parse one BibTeX entry into (type, {field: value}). Values keep inner braces."""
    m = re.match(r"\s*@(\w+)\s*\{\s*[^,]*,", text)
    if not m:
        raise ValueError("not a BibTeX entry")
    kind, i, fields = m.group(1).lower(), m.end(), {}
    while True:
        m = re.compile(r"\s*([\w-]+)\s*=\s*").match(text, i)
        if not m:
            break
        name, i = m.group(1).lower(), m.end()
        if text[i] in "{\"":
            close = "}" if text[i] == "{" else "\""
            depth, j = 0, i
            while True:
                c = text[j]
                if c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                if (close == "}" and depth == 0 and c == "}") or (close == "\"" and j > i and c == "\"" and depth == 0):
                    break
                j += 1
            value, i = text[i + 1:j], j + 1
        else:
            m = re.compile(r"[^,}\s]+").match(text, i)
            value, i = m.group(0), m.end()
        fields[name] = value.strip()
        m = re.compile(r"\s*,?").match(text, i)
        i = m.end()
    return kind, fields


def tidy(value):
    """Crossref sometimes leaves HTML (<i>, &amp;) and line breaks in values."""
    value = re.sub(r"<[^>]+>", "", html.unescape(value))
    return re.sub(r"\s+", " ", value).strip()


def ascii_word(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", text.lower())


def make_key(fields, used):
    first = fields.get("author", OWNER).split(" and ")[0]
    last = first.split(",")[0] if "," in first else first.split()[-1]
    word = next((ascii_word(w) for w in re.findall(r"[^\W_]+", fields.get("title", ""))
                 if ascii_word(w) and ascii_word(w) not in STOP), "paper")
    base = "%s%s%s" % (ascii_word(last) or "anon", fields.get("year", ""), word)
    key, n = base, 1
    while key in used:
        n += 1
        key = "%s%s" % (base, "abcdefghijklmnopqrstuvwxyz"[n - 1] if n <= 26 else n)
    used.add(key)
    return key


def fix_owner(entry):
    """Publishers spell the owner's name in odd ways ("Ariful Furqon, Muhammad",
    "Furqon, Muhammad ’Ariful", or plain "Furqon, Muhammad"); write it one way everywhere. Safe to run twice."""
    m = re.search(r"(\n\s*author\s*=\s*\{)(.*?)(\},?\n)", entry, re.S)
    if not m:
        return entry
    names = [OWNER if "furqon" in ascii_word(n) and ("ariful" in ascii_word(n)
                                                      or ascii_word(n) == "furqonmuhammad") else n
             for n in m.group(2).split(" and ")]
    return entry[:m.start(2)] + " and ".join(names) + entry[m.end(2):]


def render(kind, fields, key):
    names = [f for f in FIELD_ORDER if fields.get(f)] + sorted(f for f in fields if f not in FIELD_ORDER and fields[f])
    width = max(len(n) for n in names)
    body = ",\n".join("  %s = {%s}" % (n.ljust(width), fields[n]) for n in names)
    return "@%s{%s,\n%s\n}" % (kind, key, body)


# --------------------------------------------------------------------------- sources

def lookup(title):
    """OpenAlex record with exactly this title (and the owner among its authors):
    {"doi": ... or None, "authors": [display names]}. OpenAlex is used rather than
    Semantic Scholar because it does not rate-limit unauthenticated clients so hard."""
    data = U.get_json("https://api.openalex.org/works?per-page=5&select=title,doi,authorships&search="
                      + urllib.parse.quote(title))
    for w in data.get("results") or []:
        names = [a["author"]["display_name"] for a in w.get("authorships") or []]
        if U.norm(w.get("title") or "") == U.norm(title) and any("furqon" in ascii_word(n) for n in names):
            doi = (w.get("doi") or "").replace("https://doi.org/", "") or None
            return {"doi": doi, "authors": names}
    return None


def from_doi(doi):
    text = U.fetch("https://doi.org/" + urllib.parse.quote(doi, safe="/"),
                   {"Accept": "application/x-bibtex; charset=utf-8"})
    kind, fields = parse_bibtex(text)
    fields = {k: tidy(v) for k, v in fields.items()}
    fields["doi"] = doi
    fields["url"] = "https://doi.org/" + doi
    fields.pop("issn", None)
    fields.pop("isbn", None)
    if fields.get("month"):
        fields["month"] = fields["month"].lower()
    return kind, fields


def from_page(link, title, venue, year, authors):
    kind = next((k for k, pat in KINDS if re.search(pat, venue, re.I)), "article")
    fields = {"author": " and ".join(authors) if authors else OWNER, "title": title, "year": str(year), "url": link}
    if kind == "article":
        fields["journal"] = venue
    elif kind == "inproceedings":
        fields["booktitle"] = venue
    elif kind == "thesis":
        kind = "phdthesis" if re.search(r"disertasi|dissertation", venue, re.I) else \
            "mastersthesis" if re.search(r"tesis\b|master", venue, re.I) and "skripsi" not in venue.lower() else "misc"
        school = venue.split(",", 1)[1].strip() if "," in venue else venue
        if kind == "misc":
            fields["note"] = venue
        else:
            fields["school"] = school
    else:
        fields["publisher" if venue else "note"] = venue or "Preprint"
    return kind, fields


def bib_name(name):
    """'Muhammad Ariful Furqon' -> 'Furqon, Muhammad Ariful' (BibTeX name order)."""
    parts = name.split()
    return name if len(parts) < 2 else "%s, %s" % (parts[-1], " ".join(parts[:-1]))


def build_entry(link, title, venue, year):
    doi = link.split("doi.org/", 1)[1] if "doi.org/" in link else None
    record = None
    if not doi:
        try:
            record = lookup(title)
            time.sleep(1)
        except (urllib.error.URLError, ValueError) as exc:
            print("  OpenAlex failed for %r: %s" % (title[:50], exc), file=sys.stderr)
        if record:
            doi = record["doi"]
    if doi:
        try:
            kind, fields = from_doi(urllib.parse.unquote(doi))
            names = fields.get("author", "")
            if not names:
                # Some registrations carry no authors (IJETT's Crossref record): ask OpenAlex.
                if record is None:
                    try:
                        record = lookup(title)
                    except (urllib.error.URLError, ValueError):
                        record = None
                found = [bib_name(n) for n in (record or {}).get("authors") or []]
                fields["author"] = " and ".join(found) if found else OWNER
                names = fields["author"]
            if record is not None and "furqon" not in ascii_word(names):
                # A DOI found by title search must be the owner's paper: OpenAlex
                # sometimes merges a same-titled paper by other people.
                print("  rejected %s for %r: the owner is not among its authors" % (doi, title[:50]),
                      file=sys.stderr)
            else:
                return page_overrides(kind, fields, title, venue, year), "doi"
        except (urllib.error.URLError, ValueError) as exc:
            print("  doi.org failed for %s: %s" % (doi, exc), file=sys.stderr)
        if record is not None and "furqon" not in ascii_word(" ".join(record.get("authors") or [])):
            record = None
    authors = [bib_name(n) for n in (record or {}).get("authors") or []]
    kind, fields = from_page(link, title, venue, year, authors)
    return (kind, fields), "openalex" if authors else "page only"


def page_overrides(kind, fields, title, venue, year):
    """The page is curated by hand; registries are not always right.

    Title: the page's (registries have typos and ALL-CAPS titles). Type: the page's
    kind wins for theses and preprints (ResearchGate DOIs come back as @article
    "Unpublished", SSRN as @article). A missing journal/booktitle comes from the page.
    """
    fields["title"] = title
    fields.pop("language", None)
    is_preprint = re.search(dict(KINDS)["misc"], venue, re.I)
    is_thesis = re.search(dict(KINDS)["thesis"], venue, re.I)
    if is_preprint or is_thesis:
        for f in ("journal", "booktitle", "school", "note"):
            fields.pop(f, None)
        if fields.get("publisher") == "Unpublished" or is_thesis:
            fields.pop("publisher", None)
        page_kind, page_fields = from_page("", title, venue, year, [])
        kind = page_kind if is_thesis else "misc"
        if page_fields.get("school"):
            fields["school"] = page_fields["school"]
        else:
            fields["note"] = venue  # e.g. "SSRN Preprint", "Skripsi, Universitas Negeri Malang"
    elif kind == "article" and not fields.get("journal") and venue:
        fields["journal"] = venue
    elif kind == "inproceedings" and not fields.get("booktitle") and venue:
        fields["booktitle"] = venue
    return kind, fields


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true", help="fetch every entry again")
    args = ap.parse_args()

    pubs = page_pubs()
    try:
        cache = {} if args.refresh else json.loads(U.read(BIB_JSON))
    except (IOError, OSError, ValueError):
        cache = {}

    used = {re.match(r"@\w+\{([^,]+),", v).group(1) for k, v in cache.items() if k in {p[0] for p in pubs}}
    out, fetched, sparse = {}, 0, []
    for link, title, venue, year in pubs:
        if link in cache:
            out[link] = cache[link]
            continue
        (kind, fields), how = build_entry(link, title, venue, year)
        out[link] = render(kind, fields, make_key(fields, used))
        fetched += 1
        print("  %-16s %s" % (how, title[:70]))
        if how == "page only":
            sparse.append(title)

    out = {k: fix_owner(v) for k, v in out.items()}
    U.write(BIB_JSON, json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    U.write(BIB_FILE, "\n\n".join(out[p[0]] for p in pubs) + "\n")
    print("BibTeX: %d entries, %d fetched, %d dropped" % (len(out), fetched, len(set(cache) - set(out))))
    for t in sparse:
        print("warning: no author list found, only the owner is listed: %s" % t, file=sys.stderr)


if __name__ == "__main__":
    main()
