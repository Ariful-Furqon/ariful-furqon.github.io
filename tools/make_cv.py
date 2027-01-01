#!/usr/bin/env python3
"""Make the downloadable CVs, cv/Muhammad-Ariful-Furqon-CV-<lang>.pdf.

Everything comes from the generated home pages (index.html, id/, ja/) plus
data/bibtex.json (authors, volume, pages, DOI), so
there is no separate CV text to maintain. Run it after tools/build.py:

    python tools/make_cv.py            # remake the PDFs whose content changed
    python tools/make_cv.py --force    # remake all of them
    python tools/make_cv.py --check    # only report whether they are up to date

Printing needs Chrome or Edge; set CHROME to its path if it is not found. The
Japanese CV also needs a Japanese font (on Ubuntu: fonts-noto-cjk).
cv/source.json keeps a hash of what each PDF was made from; --check compares it,
which needs no browser.
"""

import argparse
import hashlib
import html as H
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build import DATE_MODIFIED, ROOT, esc, read, write  # noqa: E402
import update_bib  # noqa: E402

PDF = "cv/Muhammad-Ariful-Furqon-CV-%s.pdf"
HASHES = "cv/source.json"

# Same rules, in the same order, as pubKinds in script.js.
KINDS = [
    ("preprint", r"preprint|arxiv|ssrn|zenodo"),
    ("thesis", r"skripsi|tesis|thesis|disertasi|dissertation"),
    ("service", r"pengabdian|abdi|papuma|community serv|untuk masyarakat|jiter-pm|digital masyarakat"),
    ("conf", r"conference|konferensi|proceeding|prosiding|seminar|symposium|tronshow|workshop"),
]
KIND_ORDER = ["journal", "conf", "preprint", "service", "thesis"]
PROFILES = ["ORCID", "Scopus ID", "Google Scholar", "SINTA", "Web of Science", "GitHub"]

PAGE = """<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<base href="{root}">
<title>{title}</title>
<meta name="author" content="Muhammad Ariful Furqon">
<style>
@font-face {{ font-family: "CV Sans"; font-weight: 400 700; font-display: block; src: url(assets/fonts/source-sans-3-latin.woff2); unicode-range: U+0000-00FF, U+2000-206F; }}
@font-face {{ font-family: "CV Sans"; font-weight: 400 700; font-display: block; src: url(assets/fonts/source-sans-3-latin-ext.woff2); unicode-range: U+0100-02FF, U+1E00-1EFF; }}
@font-face {{ font-family: "CV Serif"; font-weight: 500 700; font-display: block; src: url(assets/fonts/source-serif-4-latin.woff2); unicode-range: U+0000-00FF, U+2000-206F; }}
@page {{
  size: A4; margin: 14mm 16mm 16mm;
  @bottom-left {{ content: "{footer}"; font: 8pt "CV Sans", {cjk}; color: #5b6670; }}
  @bottom-right {{ content: counter(page) " / " counter(pages); font: 8pt "CV Sans"; color: #5b6670; }}
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; font: 9.3pt/1.38 "CV Sans", {cjk}; color: #16202a; }}
a {{ color: inherit; text-decoration: none; }}
h1, h2, h3, p, ul, ol, dl, dd {{ margin: 0; padding: 0; }}
header {{ display: flex; gap: 7mm; align-items: center; padding-bottom: 4.5mm; border-bottom: 1.6pt solid #0f6e6a; }}
header img {{ width: 27mm; height: 27mm; border-radius: 50%; object-fit: cover; flex-shrink: 0; }}
h1 {{ font: 600 21pt/1.15 "CV Serif", {cjk}; margin-bottom: 1.2mm; }}
.name-ja {{ color: #5b6670; margin-bottom: 1mm; }}
.contact {{ margin-top: 1.6mm; font-size: 8.9pt; color: #3d4954; }}
.contact span {{ white-space: nowrap; }}
.contact div span:not(:last-child)::after {{ content: "\\00a0\\00a0·\\00a0"; }}
section {{ margin-top: 4.4mm; }}
section:last-child {{ break-inside: avoid; }}
h2 {{ font: 600 12.4pt/1.3 "CV Serif", {cjk}; color: #0f6e6a; border-bottom: .6pt solid #b9c6c9; padding-bottom: .8mm; margin-bottom: 2mm; break-after: avoid; }}
h3 {{ font-size: 10pt; font-weight: 700; margin: 3.2mm 0 1.2mm; break-after: avoid; }}
.rows div {{ display: grid; grid-template-columns: {yearcol} 1fr; gap: 3mm; padding: .55mm 0; break-inside: avoid; }}
.rows div:nth-last-child(-n+2):not(:first-child) {{ break-before: avoid; }}  /* never one row alone on a page */
.short div {{ grid-template-columns: 11mm 1fr; }}
dt {{ color: #5b6670; }}
.kind {{ color: #5b6670; }}
.kind, .keep {{ white-space: nowrap; }}
p, dd {{ text-wrap: pretty; }}
:lang(ja) dd, :lang(ja) section:not(:first-of-type) > p {{ word-break: auto-phrase; text-wrap: pretty; }}
ol {{ list-style: none; }}
ol li {{ position: relative; padding: 0 0 1.2mm 8.5mm; break-inside: avoid; orphans: 3; widows: 3; }}
ol li > .n {{ position: absolute; left: 0; width: 6.5mm; text-align: right; color: #5b6670; }}
.doi {{ color: #1c5f8a; overflow-wrap: anywhere; }}
table {{ width: 100%; margin-top: 2mm; border-collapse: collapse; }}
th, td {{ padding: 1mm 2.5mm; border: .5pt solid #cdd8da; text-align: left; }}
th {{ background: #e8f2f1; color: #0f5a57; font-weight: 700; }}
tr {{ break-inside: avoid; }}
:is(th, td):first-child {{ width: 11mm; text-align: center; }}
:is(th, td):nth-child(3) {{ width: 30mm; text-align: center; }}
:is(th, td):nth-child(4) {{ width: 46mm; }}
.muted {{ color: #5b6670; }}
</style>
</head>
<body>
<header>
<img src="img/avatar.jpg" alt="">
<div>
<h1>Muhammad Ariful Furqon</h1>
{name_ja}{affil}
<div class="contact">{contact}</div>
</div>
</header>
{sections}
</body>
</html>
"""


def text_of(fragment):
    return re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", "", fragment))).strip()


def paper(n, link, title, venue, year, bibs, cv):
    fields = update_bib.parse_bibtex(bibs[link])[1] if link in bibs else {}
    shown_venue = re.sub(r"^(Tesis|Skripsi)\b", lambda m: cv.get(m.group(1).lower(), m.group(1)), venue)
    if shown_venue != venue:  # a thesis: name the university as under "Education"
        for name, local in cv.get("campuses", {}).items():
            shown_venue = shown_venue.replace(name, local)
    if re.search("[\u3040-\u9fff]", shown_venue):  # Japanese is not set in italics
        where = esc(shown_venue.replace(", ", "、"))
    else:
        where = "<i>%s</i>" % esc(shown_venue) if venue else ""
    if fields.get("volume"):
        where += ", <i>%s</i>" % esc(fields["volume"].lstrip("0"))
        if fields.get("number"):
            where += "(%s)" % esc(fields["number"].lstrip("0"))
    if fields.get("pages"):
        where += ', <span class="keep">%s</span>' % esc(fields["pages"])
    # A DOI is printed in full; long search and record addresses only by site name.
    shown = re.sub(r"^https?://(www\.)?", "", link)
    if not shown.startswith("doi.org/"):
        shown = shown.split("/")[0]
    end = "" if title.endswith(("?", "!", ".")) else "."
    return ('<li><span class="n">%d.</span>%s (%d). %s%s %s <a class="doi" href="%s">%s</a></li>' % (
        n, update_bib.people(fields.get("author", "")), year, esc(title), end, where + "." if where else "",
        esc(link), esc(shown)))


def cv_html(lang, cfg, pubs, bibs):
    page = read(cfg["path"] + "index.html")
    cv, words = cfg["cv"], cfg["dict"]

    def section(key):
        return re.search(r'<section id="%s".*?</section>' % key, page, re.S).group(0)

    def block(heading, body):
        return "<section>\n<h2>%s</h2>\n%s\n</section>" % (esc(heading), body)

    def rows(pairs, kind=""):
        return '<dl class="rows%s">\n%s\n</dl>' % (kind, "\n".join(
            "<div><dt>%s</dt><dd>%s</dd></div>" % (esc(a), b) for a, b in pairs))

    def timeline(key):
        return rows([(text_of(a), esc(text_of(b))) for a, b in re.findall(
            r'<li><span class="yr"[^>]*>(.*?)</span>(<span data-i18n="(?:edu|pos)_.*?)</li>', section(key), re.S)])

    def awards(key):
        out = []
        for title, year in re.findall(r'<li><span class="item-title">(.*?)</span><span class="year">(\d+)</span></li>',
                                      section(key), re.S):
            kind = re.search(r'<span class="kind"[^>]*>(.*?)</span>', title)
            name = text_of(title[:kind.start()] if kind else title)
            if lang == "ja":
                name = name.rstrip("。")  # titles take no full stop in Japanese
            name = re.sub(r"COVID-19|\(1D-CNN\)", r'<span class="keep">\g<0></span>', esc(name))
            out.append((year, name + (' <span class="kind">%s</span>' % esc(text_of(kind.group(1))) if kind else "")))
        return rows(out, " short")

    groups = {k: [] for k in KIND_ORDER}
    for pub in pubs:
        groups[next((k for k, rx in KINDS if re.search(rx, pub[2], re.I)), "journal")].append(pub)
    n, lists = 0, []
    for kind in KIND_ORDER:
        if groups[kind]:
            items = []
            for pub in groups[kind]:
                n += 1
                items.append(paper(n, *pub, bibs=bibs, cv=cv))
            lists.append("<h3>%s (%d)</h3>\n<ol>\n%s\n</ol>" % (esc(cv[kind]), len(items), "\n".join(items)))

    cards = {}
    for href, name, value in re.findall(r'class="profile-link-card"[^>]*? href="([^"]+)".*?<strong>(.*?)</strong>'
                                        r'<span class="profile-link-url"[^>]*>(.*?)</span>', page, re.S):
        cards[name] = (H.unescape(href), re.sub(r"^ID ", "", text_of(value)))
    contact = ['<a href="mailto:%s">%s</a>' % (m, m) for m in dict.fromkeys(
        re.findall(r'href="mailto:([^"]+)"', page))]
    site = read_config()["base"] + cfg["path"]
    contact.append('<a href="%s">%s</a>' % (site, site.split("//")[1].rstrip("/")))
    for name in PROFILES:
        href, value = cards[name]
        contact.append('<a href="%s">%s</a>' % (
            esc(href), esc(name if name == "Google Scholar" else "%s: %s" % (name.replace(" ID", ""), value))))

    affil = "\n".join("<p>%s</p>" % esc(words[a] + words[b])
                      for a, b in (("role_unej", "org_unej"), ("role_jaist", "org_jaist")))
    interests = [text for key, text in words.items() if re.fullmatch(r"ri_\d+", key)]  # only the CV shows these
    sep = "、" if lang == "ja" else ", "
    # The latest academic year, as on the home page, with its link to the whole history; a table like the one on PDDikti.
    courses = re.findall(r'<li data-i18n="course_\d+">(.*?)</li>', section("teaching"))
    course_year = re.search(r"\d{4}/\d{4}", words["course_now"]).group()
    history = re.search(r'<a href="([^"]+)"[^>]*data-i18n="course_all"', section("teaching")).group(1)
    year, month = DATE_MODIFIED.search(read("index.html")).group(2)[:7].split("-")
    updated = cv["updated"].format(month=cv["months"].split()[int(month) - 1], year=year)

    sections = "\n".join([
        block(words["h_about"], "<p>%s</p>" % esc(words["about_text"])),
        block(words["h_research"], "<p>%s</p>" % sep.join('<span class="keep">%s</span>' % esc(x) for x in interests)),
        block(words["h_education"], timeline("education")),
        block(words["h_positions"], timeline("positions")),
        block(words["h_publications"], "\n".join(lists)),
        block(words["h_grants"], awards("grants")),
        block(words["h_patents"], awards("patents")),
        block(words["h_teaching"],
              '<p><a class="doi" href="%s">%s</a></p>\n<table>\n<tr>%s</tr>\n%s\n</table>\n<p>%s%s%s</p>' % (
                  history, esc(words["course_all"]), "".join("<th>%s</th>" % esc(x) for x in cv["course_cols"]),
                  "\n".join("<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (n, x, course_year, esc(cv["course_univ"]))
                            for n, x in enumerate(courses, 1)),
                  esc(words["h_supervision"]), "：" if lang == "ja" else ": ", esc(words["sup_count"]))),
    ])
    # Nothing may go missing quietly when the markup of the home page changes.
    for key, tag in (("education", 'class="yr"'), ("positions", 'class="yr"'),
                     ("grants", 'class="year"'), ("patents", 'class="year"')):
        made = (timeline if "yr" in tag else awards)(key).count("<dt>")
        if made != section(key).count(tag):
            sys.exit("make_cv: %s has %d entries on the page but %d in the CV" % (key, section(key).count(tag), made))
    if not interests or not courses:
        sys.exit("make_cv: no research interests or no courses found")

    return PAGE.format(
        lang=lang, root="{root}", title=esc(cv["title"]), sections=sections, affil=affil,
        footer=("Muhammad Ariful Furqon · " + updated).replace('"', ""),
        yearcol="33mm" if lang != "ja" else "28mm",
        cjk='"Noto Sans CJK JP", "Yu Gothic Medium", "Yu Gothic", "Hiragino Kaku Gothic ProN", sans-serif',
        name_ja='<p class="name-ja">ムハンマド・アリフル・フルコン</p>\n' if lang == "ja" else "",
        contact="".join("<div>%s</div>" % " ".join("<span>%s</span>" % c for c in line)
                        for line in (contact[:3], contact[3:7], contact[7:]) if line))


def read_config():
    return json.loads(read("data/i18n.json"))


def find_chrome():
    places = [os.environ.get("CHROME")]
    places += [shutil.which(n) for n in ("google-chrome", "google-chrome-stable", "chromium", "chrome", "msedge")]
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LocalAppData")):
        if root:
            places += [os.path.join(root, "Google/Chrome/Application/chrome.exe"),
                       os.path.join(root, "Microsoft/Edge/Application/msedge.exe")]
    places.append("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    for path in places:
        if path and os.path.exists(path):
            return path
    sys.exit("make_cv: Chrome or Edge not found; set CHROME to its path")


def print_pdf(chrome, source, target):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        page, made = os.path.join(tmp, "cv.html"), os.path.join(tmp, "cv.pdf")
        root = pathlib.Path(ROOT).as_uri() + "/"
        with open(page, "w", encoding="utf-8") as fh:
            fh.write(source.replace("{root}", root))
        # CI runners may forbid Chrome's sandbox; the page printed is our own.
        extra = ["--no-sandbox"] if os.environ.get("CI") else []
        subprocess.run([chrome, *extra, "--headless=new", "--disable-gpu", "--no-first-run",
                        "--user-data-dir=" + os.path.join(tmp, "profile"), "--virtual-time-budget=5000",
                        "--no-pdf-header-footer", "--generate-pdf-document-outline",
                        "--print-to-pdf=" + made, pathlib.Path(page).as_uri()],
                       check=True, timeout=90, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not os.path.exists(made) or os.path.getsize(made) < 20000:
            sys.exit("make_cv: Chrome made no usable PDF for %s" % target)
        os.makedirs(os.path.dirname(os.path.join(ROOT, target)), exist_ok=True)
        shutil.copyfile(made, os.path.join(ROOT, target))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="remake every PDF")
    ap.add_argument("--check", action="store_true", help="exit 1 if a PDF is out of date")
    args = ap.parse_args()

    pubs, bibs = update_bib.page_pubs(), json.loads(read("data/bibtex.json"))
    old = json.loads(read(HASHES)) if os.path.exists(os.path.join(ROOT, HASHES)) else {}
    new, stale = {}, []
    for lang, cfg in read_config()["languages"].items():
        source = cv_html(lang, cfg, pubs, bibs)
        new[lang] = hashlib.sha256(source.encode("utf-8")).hexdigest()
        if args.force or old.get(lang) != new[lang] or not os.path.exists(os.path.join(ROOT, PDF % lang)):
            stale.append((lang, source))
    if args.check:
        if stale:
            sys.exit("CV out of date: %s. Run 'python tools/make_cv.py'." % ", ".join(s[0] for s in stale))
        print("CVs are up to date")
        return
    if not stale:
        print("CVs are up to date")
        return
    chrome = find_chrome()
    for lang, source in stale:
        print_pdf(chrome, source, PDF % lang)
        print("made %s" % (PDF % lang))
    write(HASHES, json.dumps(new, indent=2) + "\n")


if __name__ == "__main__":
    main()
