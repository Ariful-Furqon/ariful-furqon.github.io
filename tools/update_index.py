#!/usr/bin/env python3
"""Indexing labels (Scopus quartile, SINTA rank) for the venues on the page.

Writes pubindex.json, which script.js reads to show "Scopus Q2" / "SINTA 3"
badges and the Scopus/SINTA filter. It is keyed by venue, exactly as the venue
is written on the page, so every paper in the same journal shares its labels:

    {"Jurnal Komputer Terapan": {"issn": ["2443-4159", "2460-5255"],
                                 "scopus": null, "sinta": 3}, ...}

  scopus  "Q1".."Q4", or "Scopus" for an indexed source without a quartile
          (many conference proceedings), or null
  sinta   1..6, or null

What the script does:
  * adds every venue on the page that is not in the file yet, with its ISSNs
    (from OpenAlex, through one of the venue's DOIs), and both labels null;
  * with --sjr, fills "scopus" from SCImago's journal ranking, matched by ISSN.
    SCImago only lists sources indexed in Scopus, so a match also means
    "indexed in Scopus". Download the file in a browser from
    https://www.scimagojr.com/journalrank.php ("Download data"), then run
        python tools/update_index.py --sjr scimagojr.csv

Values already in the file are never overwritten (fix one by hand and it
stays), except "scopus" when --sjr finds a quartile for that ISSN. SINTA ranks
are entered by hand (from https://sinta.kemdiktisaintek.go.id/journals).
"""

import argparse
import csv
import io
import json
import os
import sys
import time
import urllib.error
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import update_bib as B  # noqa: E402  (page parsing)
import update_cites as C  # noqa: E402  (DOI of a link)
import update_pubs as U  # noqa: E402

INDEX_JSON = "pubindex.json"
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


def read_sjr(path):
    """{ISSN without hyphen: (quartile or None)} from SCImago's CSV (semicolon-separated)."""
    with io.open(path, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh, delimiter=";"))
    if not rows or "Issn" not in rows[0]:
        sys.exit("update_index: %s does not look like SCImago's journalrank CSV" % path)
    out = {}
    for row in rows:
        q = (row.get("SJR Best Quartile") or "").strip()
        for issn in (row.get("Issn") or "").replace(" ", "").split(","):
            if issn:
                out[issn.upper()] = q if q in ("Q1", "Q2", "Q3", "Q4") else None
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sjr", help="SCImago journalrank CSV to fill the Scopus quartiles from")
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
                    label = sjr[key] or "Scopus"
                    if entry["scopus"] != label:
                        entry["scopus"] = label
                        filled += 1
                    break

    U.write(INDEX_JSON, json.dumps(dict(sorted(index.items())), ensure_ascii=False, indent=1) + "\n")
    print("pubindex.json: %d venues (%d new), %d Scopus labels set from SJR; "
          "%d with a Scopus label, %d with a SINTA rank"
          % (len(index), added, filled, sum(1 for e in index.values() if e["scopus"]),
             sum(1 for e in index.values() if e["sinta"])))


if __name__ == "__main__":
    main()
