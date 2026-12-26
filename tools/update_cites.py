#!/usr/bin/env python3
"""Citation counts and open-access PDF links for every publication on the page.

Writes data/pubmeta.json, {publication link: {"cites": n, "pdf": url}}, which script.js
reads to show a citation badge and a "PDF" button next to each paper. Both come
from OpenAlex (free, no key): the paper is found by its DOI, or by exact title
(with the owner among the authors) when the page does not link a DOI.

Counts are OpenAlex's, so they are usually a little lower than Google Scholar's.
A paper OpenAlex does not know keeps whatever data/pubmeta.json already had.

    python tools/update_cites.py

In GitHub Actions it sets the step output `changed` to true or false.
"""

import concurrent.futures
import json
import os
import sys
import time
import urllib.error
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import check_links as CL  # noqa: E402  (which HTTP answers mean "robots not welcome")
import update_bib as B  # noqa: E402  (page parsing, the DOI of a link)
import update_pubs as U  # noqa: E402

META_JSON = "data/pubmeta.json"
SELECT = "title,cited_by_count,best_oa_location,authorships"


def doi_of(link):
    return urllib.parse.unquote(link.split("doi.org/", 1)[1]) if "doi.org/" in link else None


def find(link, title):
    doi = doi_of(link)
    if doi:
        try:
            return U.get_json("https://api.openalex.org/works/doi:%s?select=%s"
                              % (urllib.parse.quote(doi, safe="/"), SELECT))
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
    data = U.get_json("https://api.openalex.org/works?per-page=5&select=%s&search=%s"
                      % (SELECT, urllib.parse.quote(title)))
    for w in data.get("results") or []:
        names = [a["author"]["display_name"] for a in w.get("authorships") or []]
        if U.norm(w.get("title") or "") == U.norm(title) and any("furqon" in B.ascii_word(n) for n in names):
            return w
    return None


def pdf_ok(url):
    """Whether a PDF link is worth showing. OpenAlex's links go stale (journals move,
    old domains redirect to a login page), so the file is opened: kept if it starts
    like a PDF, or if the site only blocks robots or is too slow to tell; dropped if
    it is gone or turns out to be an HTML page."""
    import socket
    import ssl
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": U.BROWSER_UA, "Accept": "application/pdf,*/*;q=0.8"})
    for context in (None, ssl._create_unverified_context()):  # second try: incomplete certificate chains
        try:
            with urllib.request.urlopen(req, timeout=45, context=context) as resp:
                head = resp.read(1024)
                if head.lstrip().startswith(b"%PDF") or "pdf" in (resp.headers.get("Content-Type") or ""):
                    return True
                # A web page instead of the file. At the same address it is a robot
                # check (the PDF is there for people); after a redirect to another
                # page (a login form, the home page) the file is gone.
                return resp.geturl() == url
        except urllib.error.HTTPError as exc:
            # 3xx here means a redirect loop, as with sites that need a cookie first.
            return exc.code in CL.UNCHECKED or 300 <= exc.code < 400
        except (urllib.error.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, ssl.SSLCertVerificationError) and context is None:
                continue
            if isinstance(reason, socket.gaierror):
                return False
            # No answer in time (on Windows: WinError 10060) or no route: too slow
            # to tell, so the link stays, as in tools/check_links.py.
            text = str(reason).lower()
            return any(k in text for k in ("timed out", "unreachable", "10060", "did not properly respond"))
    return False


def main():
    try:
        old = json.loads(U.read(META_JSON))
    except (IOError, OSError, ValueError):
        old = {}

    out, missing = {}, []
    for link, title, _venue, _year in B.page_pubs():
        try:
            work = find(link, title)
        except (urllib.error.URLError, ValueError) as exc:
            print("  OpenAlex failed for %r: %s" % (title[:50], exc), file=sys.stderr)
            work = None
        time.sleep(0.2)  # OpenAlex asks for at most 10 requests a second
        if not work:
            missing.append(title)
            if link in old:
                out[link] = old[link]
            continue
        entry = {"cites": work.get("cited_by_count") or 0}
        pdf = (work.get("best_oa_location") or {}).get("pdf_url")
        if pdf and pdf.startswith("http") and pdf != link:
            entry["pdf"] = pdf
        if old.get(link, {}).get("code"):  # the repository of the paper, set by hand
            entry["code"] = old[link]["code"]
        out[link] = entry

    candidates = [e for e in out.values() if e.get("pdf")]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        verdicts = list(pool.map(lambda e: pdf_ok(e["pdf"]), candidates))
    for entry, ok in zip(candidates, verdicts):
        if not ok:
            print("  PDF link dropped (gone or not a PDF): %s" % entry.pop("pdf"))

    changed = out != old
    if changed:
        U.write(META_JSON, json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    total = sum(e.get("cites", 0) for e in out.values())
    print("OpenAlex: %d papers, %d citations in all, %d with a PDF, %d not found%s"
          % (len(out), total, sum(1 for e in out.values() if e.get("pdf")), len(missing),
             "" if changed else " (no change)"))
    for t in missing:
        print("  not on OpenAlex: %s" % t[:90])

    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as fh:
            fh.write("changed=%s\n" % str(changed).lower())


if __name__ == "__main__":
    main()
