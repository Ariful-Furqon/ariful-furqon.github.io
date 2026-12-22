"""Tell IndexNow search engines (Bing, Yandex, Seznam, Naver, ...) which pages changed.

The key is the name and content of the <32 hex>.txt file at the site root; the
engines fetch it to check that the ping comes from the site owner. No account
or secret is needed.

    python tools/indexnow.py            # pages changed by the last commit
    python tools/indexnow.py --all      # every page
"""
import argparse
import json
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = "https://ariful-furqon.github.io/"
def page_url(path):
    """The address of a generated page (any .../index.html), or None for other files."""
    if path == "index.html" or path.endswith("/index.html"):
        return BASE + path[:-len("index.html")]
    return None


def key():
    found = [p for p in ROOT.glob("*.txt") if re.fullmatch(r"[0-9a-f]{32}\.txt", p.name)]
    if len(found) != 1:
        sys.exit("expected exactly one <32 hex>.txt key file at the site root")
    return found[0].stem


def changed_pages():
    out = subprocess.run(["git", "diff", "--name-only", "HEAD~1", "HEAD"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    return [u for u in map(page_url, out) if u]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--all", action="store_true", help="submit every page, changed or not")
    args = ap.parse_args()

    if args.all:
        urls = sorted(filter(None, (page_url(p.relative_to(ROOT).as_posix())
                                    for p in ROOT.rglob("index.html") if ".git" not in p.parts)))
    else:
        urls = changed_pages()
    if not urls:
        print("No page changed; nothing to submit.")
        return
    k = key()
    body = json.dumps({"host": "ariful-furqon.github.io", "key": k,
                       "keyLocation": BASE + k + ".txt", "urlList": urls}).encode()
    req = urllib.request.Request("https://api.indexnow.org/indexnow", data=body,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            status = resp.status
    except urllib.error.HTTPError as exc:
        # 422/403 mean the key file is not live yet or does not match; worth a look.
        sys.exit("IndexNow refused the submission: HTTP %s %s" % (exc.code, exc.read()[:200]))
    print("IndexNow accepted %d URL(s) (HTTP %s):" % (len(urls), status))
    for u in urls:
        print("  " + u)


if __name__ == "__main__":
    main()
