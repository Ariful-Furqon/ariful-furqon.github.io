#!/usr/bin/env python3
"""Indexing labels (Scopus quartile, SINTA rank) for the venues on the page.

Writes data/pubindex.json, which script.js reads to show "Scopus Q2" / "SINTA 3"
badges and the Scopus/SINTA filter. It is keyed by venue, exactly as the venue
is written on the page, so every paper in the same journal shares its labels:

    {"Jurnal Komputer Terapan": {"issn": ["2443-4159", "2460-5255"],
                                 "scopus": null, "sinta": 3}, ...}

  scopus  "Q1".."Q4", or "Scopus" for an indexed source without a quartile
          (many conference proceedings), or null
  sinta   1..6, or null
  scopus_until  only for a source Scopus discontinued: the last year it covered.
          Papers from later years get no Scopus badge.

What the script does:
  * adds every venue on the page that is not in the file yet, with its ISSNs
    (from OpenAlex, through one of the venue's DOIs), and both labels null;
  * with --sjr, fills "scopus" from SCImago's journal ranking, matched by ISSN.
    SCImago only lists sources indexed in Scopus, so a match also means
    "indexed in Scopus". Download the file in a browser from
    https://www.scimagojr.com/journalrank.php ("Download data"), then run
        python tools/update_index.py --sjr "local/scimagojr 2025.csv"

  * with --sinta, fills "sinta" from SINTA's journal search
    (https://sinta.kemdiktisaintek.go.id/journals). A result counts only if one
    of its ISSNs is the venue's (or, for a venue without ISSN, its name is the
    same). SINTA refuses GitHub's servers, so run this on your own computer.
        python tools/update_index.py --sinta

Values already in the file are never overwritten (fix one by hand and it
stays), except "scopus" when --sjr finds a quartile for that ISSN. --sinta
only fills ranks that are still null (add --sinta-refresh to redo them all,
e.g. after an accreditation round).
"""

import argparse
import csv
import html
import io
import json
import re
import os
import sys
import time
import urllib.error
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import update_bib as B  # noqa: E402  (page parsing)
import update_cites as C  # noqa: E402  (DOI of a link)
import update_pubs as U  # noqa: E402

INDEX_JSON = "data/pubindex.json"
# Not a journal or proceedings: nothing to rank.
NO_VENUE = ("preprint", "arxiv", "ssrn", "skripsi", "tesis", "thesis")


def issns_for(link):
    doi = C.doi_of(link)
    if not doi:
        return []
    try:
        w = U.get_json("https://api.openalex.org/works/doi:%s?select=primary_location"
                       % urllib.parse.quote(doi, safe="/"))
    except (urllib.error.URLError, ValueError):
        return []
    return ((w.get("primary_location") or {}).get("source") or {}).get("issn") or []


def sinta_search(query):
    """[(name, {ISSN without hyphen}, rank or None)] from one SINTA journal search page."""
    page = U.fetch("https://sinta.kemdiktisaintek.go.id/journals?q=" + urllib.parse.quote_plus(query),
                   {"User-Agent": U.BROWSER_UA})
    out = []
    for block in page.split('<div class="list-item row')[1:]:
        name = re.search(r'class="affil-name[^>]*>\s*<a[^>]*>(.*?)<', block, re.S)
        issns = re.findall(r"ISSN\s*:\s*([0-9Xx]{8})", block)
        rank = re.search(r"\bS([1-6])\s*<span[^>]*>\s*Accredited", block)
        if name:
            out.append((html.unescape(name.group(1)).strip(), {i.upper() for i in issns},
                        int(rank.group(1)) if rank else None))
    return out


def sinta_rank(venue, issns):
    """SINTA rank for a venue, or None. Tries the name, the part before ':' or '(',
    then each ISSN, and stops at the first result that really is this venue."""
    wanted = {i.replace("-", "").upper() for i in issns}
    queries = [venue, re.split(r"[:(]", venue)[0].strip()] + sorted(wanted)
    for q in dict.fromkeys(q for q in queries if len(q) >= 4):
        try:
            results = sinta_search(q)
        except (urllib.error.URLError, ValueError) as exc:
            print("  SINTA failed for %r: %s" % (q, exc), file=sys.stderr)
            return None
        time.sleep(1.5)  # be gentle with SINTA
        for name, found, rank in results:
            if (wanted and wanted & found) or (not wanted and U.norm(name) == U.norm(venue)):
                return rank, name
    return None


def read_sjr(path):
    """{ISSN without hyphen: (quartile or None, last covered year or None)} from
    SCImago's CSV (semicolon-separated). The year is set only for a source that
    Scopus discontinued: papers after it are not indexed."""
    with io.open(path, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh, delimiter=";"))
    if not rows or "Issn" not in rows[0]:
        sys.exit("update_index: %s does not look like SCImago's journalrank CSV" % path)
    out = {}
    for row in rows:
        q = (row.get("SJR Best Quartile") or "").strip()
        until = None
        if "(discontinued)" in (row.get("Title") or ""):
            years = re.findall(r"\d{4}", row.get("Coverage") or "")
            until = int(max(years)) if years else None
        for issn in (row.get("Issn") or "").replace(" ", "").split(","):
            if issn:
                out[issn.upper()] = (q if q in ("Q1", "Q2", "Q3", "Q4") else None, until)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sjr", help="SCImago journalrank CSV to fill the Scopus quartiles from")
    ap.add_argument("--sinta", action="store_true", help="fill missing SINTA ranks from SINTA's journal search")
    ap.add_argument("--sinta-refresh", action="store_true", help="with --sinta: look up every venue again")
    args = ap.parse_args()

    try:
        index = json.loads(U.read(INDEX_JSON))
    except (IOError, OSError, ValueError):
        index = {}

    added = 0
    for link, _title, venue, _year in B.page_pubs():
        if not venue or venue in index or any(k in venue.lower() for k in NO_VENUE):
            continue
        index[venue] = {"issn": issns_for(link), "scopus": None, "sinta": None}
        added += 1
        time.sleep(0.15)
    # A venue may have no ISSN on its first paper; try its other papers.
    for link, _title, venue, _year in B.page_pubs():
        if venue in index and not index[venue]["issn"]:
            index[venue]["issn"] = issns_for(link)

    filled = 0
    if args.sjr:
        sjr = read_sjr(args.sjr)
        for venue, entry in index.items():
            for issn in entry["issn"]:
                key = issn.replace("-", "").upper()
                if key in sjr:
                    quartile, until = sjr[key]
                    label = quartile or "Scopus"
                    if entry["scopus"] != label or entry.get("scopus_until") != until:
                        entry["scopus"] = label
                        filled += 1
                    if until:
                        entry["scopus_until"] = until
                    else:
                        entry.pop("scopus_until", None)
                    break

    ranked = 0
    if args.sinta:
        for venue, entry in sorted(index.items()):
            if entry["sinta"] is not None and not args.sinta_refresh:
                continue
            hit = sinta_rank(venue, entry["issn"])
            if hit and hit[0]:
                entry["sinta"] = hit[0]
                ranked += 1
                print("  SINTA %d  %s%s" % (hit[0], venue[:70], "" if U.norm(hit[1]) == U.norm(venue) else "  (SINTA: %s)" % hit[1][:50]))
            elif hit:
                print("  in SINTA, not accredited: %s" % venue[:70])
            else:
                print("  not in SINTA: %s" % venue[:70])

    U.write(INDEX_JSON, json.dumps(dict(sorted(index.items())), ensure_ascii=False, indent=1) + "\n")
    print("data/pubindex.json: %d venues (%d new), %d Scopus labels set from SJR, %d SINTA ranks set; "
          "%d with a Scopus label, %d with a SINTA rank"
          % (len(index), added, filled, ranked, sum(1 for e in index.values() if e["scopus"]),
             sum(1 for e in index.values() if e["sinta"])))


if __name__ == "__main__":
    main()
