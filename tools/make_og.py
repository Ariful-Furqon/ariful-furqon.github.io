#!/usr/bin/env python3
"""Make the preview pictures of the research pages, img/og/<page>-<lang>.jpg.

These are what WhatsApp, LinkedIn and others show when a page is shared. The text
comes from data/topics.json. Run it before tools/build.py when a title, a card text or
one of the first two key numbers changes:

    python tools/make_og.py            # remake the pictures whose content changed
    python tools/make_og.py --force    # remake all of them
    python tools/make_og.py --check    # only report whether they are up to date

Making them needs Pillow and Chrome or Edge (see make_cv.py). img/og/source.json
keeps a hash of what each picture was made from; --check compares it and needs neither.
"""

import argparse
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build import ROOT, TOPIC_ICONS, esc, read, topic_art, write  # noqa: E402

HASHES = "img/og/source.json"
SITE = "ariful-furqon.github.io"

CARD = """<!doctype html>
<html lang="{lang}"><meta charset="utf-8"><style>
@font-face {{ font-family: SiteSans; font-weight: 400 700; src: url({{root}}assets/fonts/source-sans-3-latin.woff2); }}
@font-face {{ font-family: SiteSerif; font-weight: 500 700; src: url({{root}}assets/fonts/source-serif-4-latin.woff2); }}
* {{ box-sizing: border-box; margin: 0; }}
body {{ position: relative; width: 1200px; height: 630px; overflow: hidden; padding: 50px 64px; color: #fff;
  font: 27px/1.38 SiteSans, "Yu Gothic UI", "Noto Sans CJK JP", sans-serif;
  background: radial-gradient(rgba(255,255,255,.06) 1.3px, transparent 1.7px) 0 0 / 30px 30px, linear-gradient(130deg, #0f6e6e, #123b52); }}
.text {{ width: 700px; }}
h1 {{ font: 700 {size}px/1.14 SiteSerif, "Yu Gothic UI", "Noto Sans CJK JP", serif; text-wrap: balance; word-break: auto-phrase; }}
h1::after {{ content: ""; display: block; width: 90px; height: 5px; margin: 22px 0 20px; background: #5ecfc4; }}
.lead {{ color: rgba(255,255,255,.88); word-break: auto-phrase; }}
.stats {{ display: flex; gap: 44px; margin-top: 26px; }}
.stats div {{ max-width: 320px; text-wrap: balance; font-size: 21px; line-height: 1.3; color: rgba(255,255,255,.85); word-break: auto-phrase; }}
.stats b {{ display: block; font: 700 46px/1.15 SiteSerif, serif; color: #ffd27a; }}
.icons {{ display: flex; gap: 16px; margin-top: 34px; }}
.icons span {{ display: grid; place-items: center; width: 72px; height: 72px; border-radius: 20px; background: rgba(255,255,255,.14); }}
.icons svg {{ width: 38px; fill: none; stroke: #fff; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }}
.art {{ position: absolute; right: 44px; top: 90px; width: 400px; }}
.art svg {{ display: block; width: 100%; height: auto; }}
.who {{ position: absolute; left: 64px; right: 64px; bottom: 40px; display: flex; align-items: center; gap: 18px; font-size: 25px; }}
.who img {{ width: 66px; height: 66px; border-radius: 50%; border: 3px solid #fff; }}
.who b {{ flex: 1; }}
.who span {{ color: #a5ebe3; }}
</style>
<div class="text"><h1>{title}</h1><p class="lead">{lead}</p>{extra}</div>
<div class="art">{art}</div>
<div class="who"><img src="{{root}}img/avatar.jpg" alt=""><b>Muhammad Ariful Furqon</b><span>{site}</span></div>
</html>"""


def cards():
    """{name: html} for every research page in every language."""
    topics = {k: v for k, v in json.loads(read("data/topics.json")).items() if not k.startswith("_")}
    index, graph = topics.pop("index"), topics.pop("graph")
    topics.pop("moved")
    portfolio = json.loads(read("data/portfolio.json"))
    out = {}

    def card(key, lang, title, lead, extra, art):
        # Japanese characters are about twice as wide as Latin ones.
        length = len(title) * (2 if lang == "ja" else 1)
        out["%s-%s" % (key.replace("_", "-"), lang)] = CARD.format(
            lang=lang, title=esc(title), lead=esc(lead), extra=extra, art=art, site=SITE,
            size=62 if length <= 26 else 52)

    for lang in index["paths"]:
        icons = "".join("<span>%s</span>" % TOPIC_ICONS[topics[th["topic"]]["icon"]] for th in index["themes"])
        card("index", lang, index[lang]["title"], index[lang]["og_lead"],
             '<div class="icons">%s</div>' % icons, topic_art("index"))
        card("portfolio", lang, portfolio[lang]["title"], portfolio[lang]["og_lead"], "", topic_art("portfolio"))
        card("graph", lang, graph[lang]["title"], graph[lang]["banner"], "", topic_art("graph"))
        for theme in index["themes"]:
            t = topics[theme["topic"]][lang]
            stats = "".join("<div><b>%s</b>%s</div>" % (
                esc(x["n"]), esc(x["label"]).replace("-", "\u2011").replace("Vocab. Me", "Vocab.\u00a0Me")) for x in t["stats"][:2])
            card(theme["topic"], lang, theme[lang]["h"], theme[lang].get("og_lead", theme[lang]["p"]), '<div class="stats">%s</div>' % stats,
                 topic_art(theme["topic"]))
    return out


def make(chrome, name, html):
    from PIL import Image
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        page, shot = os.path.join(tmp, "card.html"), os.path.join(tmp, "card.png")
        with open(page, "w", encoding="utf-8") as fh:
            fh.write(html.replace("{root}", pathlib.Path(ROOT).as_uri() + "/"))
        subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--hide-scrollbars",
                        "--allow-file-access-from-files", "--user-data-dir=" + os.path.join(tmp, "profile"),
                        "--virtual-time-budget=4000", "--window-size=1200,630", "--screenshot=" + shot,
                        pathlib.Path(page).as_uri()],
                       check=True, timeout=90, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.makedirs(os.path.join(ROOT, "img/og"), exist_ok=True)
        with Image.open(shot) as im:
            if im.size != (1200, 630):
                sys.exit("make_og: %s came out as %sx%s" % ((name,) + im.size))
            im.convert("RGB").save(os.path.join(ROOT, "img/og/%s.jpg" % name), quality=86, optimize=True,
                                   progressive=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="remake every picture")
    ap.add_argument("--check", action="store_true", help="exit 1 if a picture is out of date")
    args = ap.parse_args()

    pages = cards()
    old = json.loads(read(HASHES)) if os.path.exists(os.path.join(ROOT, HASHES)) else {}
    new = {name: hashlib.sha256(html.encode("utf-8")).hexdigest() for name, html in pages.items()}
    stale = [n for n in pages if args.force or old.get(n) != new[n]
             or not os.path.exists(os.path.join(ROOT, "img/og/%s.jpg" % n))]
    if args.check and stale:
        sys.exit("Preview pictures out of date: %s. Run 'python tools/make_og.py'." % ", ".join(stale))
    if not stale:
        print("preview pictures are up to date")
        return
    from make_cv import find_chrome
    chrome = find_chrome()
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda n: make(chrome, n, pages[n]), stale))
    write(HASHES, json.dumps(new, indent=2) + "\n")
    print("made %d preview pictures" % len(stale))


if __name__ == "__main__":
    main()
