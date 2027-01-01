#!/usr/bin/env python3
"""Check every external link on the page and report the broken ones.

Each link in id/index.html (publications, grants, profile links, ...) and each PDF
button in data/pubmeta.json is opened the way a browser would, following redirects. A link counts as

  * ok        - it answered 2xx/3xx;
  * unchecked - the site refused an automated visitor (401/403/429, Cloudflare
                challenges, LinkedIn's 999, ...). Those pages open fine in a
                browser, so they are not reported as broken;
  * unreachable - no answer in time, still so after a slower retry. Reported, but
                often a server that ignores visitors from abroad;
  * broken    - 404/410, a server error (5xx, Cloudflare 52x), an unknown host or
                a refused connection, still so after a retry.

Google Scholar search links are skipped: Google refuses automated visitors and
they are only a fallback for papers without a DOI anyway.

    python tools/check_links.py                       # print the result
    python tools/check_links.py --report broken.md    # also write a Markdown report

In GitHub Actions it also sets the step outputs `broken`, `unreachable` and `checked` (counts).
"""

import argparse
import concurrent.futures
import html
import os
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import update_pubs as U  # noqa: E402  (shared read and the browser user agent)

SKIP = re.compile(r"^https?://(scholar\.google\.[^/]+/scholar\?|(www\.)?linkedin\.com/)")
# Answers that mean "not for robots" rather than "gone".
UNCHECKED = {202, 401, 403, 405, 406, 429, 468, 999}
TIMEOUT = 30
RETRY_AFTER = 8


def page_links():
    """[(url, label, section)] for every external link, first occurrence of each URL."""
    page = U.read("id/index.html")
    body = page[page.index("<body"):]
    seen, out = set(), []
    section = "Header"
    for m in re.finditer(r'<section id="([^"]+)"|<a\s[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>', body, re.S):
        if m.group(1):
            section = m.group(1)
            continue
        url = html.unescape(m.group(2))
        if url in seen or SKIP.match(url):
            continue
        seen.add(url)
        label = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html.unescape(m.group(3)))).strip()
        out.append((url, label or url, section))
    # The open-access PDF buttons (data/pubmeta.json, from tools/update_cites.py).
    try:
        meta = __import__("json").loads(U.read("data/pubmeta.json"))
    except (IOError, OSError, ValueError):
        meta = {}
    titles = {u: l for u, l, _ in out}
    for link, info in meta.items():
        pdf = info.get("pdf")
        if pdf and pdf not in seen:
            seen.add(pdf)
            out.append((pdf, "PDF: " + titles.get(link, link), "pdf"))
    return out


def probe(url, timeout=TIMEOUT, verify=True):
    """(status, detail): status is an HTTP code, or 0 when there was no answer."""
    req = urllib.request.Request(url, headers={
        "User-Agent": U.BROWSER_UA,
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "en,id;q=0.8",
    })
    context = None if verify else ssl._create_unverified_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=context) as resp:
            resp.read(2048)
            return resp.status, resp.geturl()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.reason or ""
    except (urllib.error.URLError, socket.timeout, TimeoutError, ssl.SSLError, ConnectionError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        if verify and isinstance(reason, ssl.SSLCertVerificationError):
            # Many journal servers send an incomplete certificate chain. Browsers
            # repair that on their own and Python does not, so only ask whether the
            # page is there. Nothing is sent and the response is thrown away.
            return probe(url, timeout, verify=False)
        if isinstance(reason, socket.gaierror):
            return 0, "unknown host"
        if isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in str(reason):
            return 0, "timed out"
        return 0, str(reason)[:80]


def classify(status, detail):
    if 200 <= status < 400:
        return "ok"
    if status in UNCHECKED:
        return "unchecked"
    if status == 0 and (detail == "timed out" or "network is unreachable" in detail.lower()):
        # A server that ignores visitors from abroad (GitHub runs in the US), or a
        # route the checking machine lacks (GitHub's runners have no IPv6), rather
        # than a page that is gone: reported, but not enough to open an issue.
        return "unreachable"
    return "broken"


def check(url, timeout=TIMEOUT):
    status, detail = probe(url, timeout)
    return status, detail, classify(status, detail)


def describe(status, detail):
    return ("HTTP %d %s" % (status, detail)).strip() if status else detail


def table(rows):
    lines = ["| Section | Link | Problem |", "|---|---|---|"]
    for (url, label, section), (status, detail, _) in rows:
        label = label.replace("|", "\\|")[:90]
        lines.append("| %s | [%s](%s) | %s |" % (section, label, url, describe(status, detail).replace("|", "/")))
    return lines


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", help="write a Markdown report of the problems to this file")
    args = ap.parse_args()

    links = page_links()
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda link: check(link[0]), links))
    # Servers hiccup and some refuse several requests at once: a failure only
    # counts if it happens again, one request at a time and with more patience.
    for i, (link, result) in enumerate(zip(links, results)):
        if result[2] in ("broken", "unreachable"):
            time.sleep(RETRY_AFTER)
            results[i] = check(link[0], timeout=TIMEOUT * 2)

    rows = list(zip(links, results))
    group = {k: [(l, r) for l, r in rows if r[2] == k] for k in ("ok", "unchecked", "unreachable", "broken")}
    broken, unreachable = group["broken"], group["unreachable"]
    print("Checked %d links: %d ok, %d unchecked (bot protection), %d unreachable (timed out), %d broken"
          % (len(rows), len(group["ok"]), len(group["unchecked"]), len(unreachable), len(broken)))
    for kind, items in (("BROKEN", broken), ("TIMEOUT", unreachable)):
        for (url, label, section), (status, detail, _) in items:
            print("%-8s[%s] %s\n        %s -> %s" % (kind, section, label[:80], url, describe(status, detail)))

    if args.report:
        lines = ["The weekly link check found **%d broken link%s** on the website (checked %d links)."
                 % (len(broken), "" if len(broken) == 1 else "s", len(rows)), ""]
        if broken:
            lines += table(broken) + [""]
        if unreachable:
            lines += ["These did not answer in time. That is often a server that ignores visitors from "
                      "abroad (the check runs on GitHub's servers in the US), so check them in a browser:", ""]
            lines += table(unreachable) + [""]
        lines += ["%d more could not be checked because the site blocks automated visitors; "
                  "they are not counted." % len(group["unchecked"]), "",
                  "For a publication whose page is really gone, link it to another copy (Semantic Scholar, "
                  "ResearchGate, the journal's new address) in `id/index.html`, then run `python tools/build.py`.", "",
                  "This issue is updated by every weekly run and closed automatically once no link is broken."]
        with open(args.report, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write("broken=%d\nunreachable=%d\nchecked=%d\n" % (len(broken), len(unreachable), len(rows)))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and args.report and (broken or unreachable):
        with open(summary, "a", encoding="utf-8") as fh, open(args.report, encoding="utf-8") as rep:
            fh.write("### Link check\n\n" + rep.read() + "\n")


if __name__ == "__main__":
    main()
