#!/usr/bin/env python3
"""Make the downloadable CVs, cv/Muhammad-Ariful-Furqon-CV-<lang>.pdf.

Everything comes from the generated home pages (index.html, en/, ja/) plus
bibtex.json (authors, volume, pages, DOI), pubindex.json (SINTA/Scopus) and
courses.json (teaching history), so
there is no separate CV text to maintain. Run it after tools/build.py:

    python tools/make_cv.py            # remake the PDFs whose content changed
    python tools/make_cv.py --force    # remake all of them
    python tools/make_cv.py --check    # only report whether they are up to date

Printing needs Chrome or Edge; set CHROME to its path if it is not found. The
Japanese CV also needs a Japanese font (on Ubuntu: fonts-noto-cjk).
cv/source.json keeps a hash of what each PDF was made from; --check compares it,
which needs no browser. The citation numbers are left out of the hash: they move
almost every week, and a new PDF each time would only bloat the repository. The
month in the footer is in it, so the numbers are refreshed at least monthly.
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
    ("service", r"pengabdian|abdi|papuma|community serv|untuk masyarakat|jiter-pm"),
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
@font-face {{ font-family: "CV Sans"; font-weight: 400 700; font-display: block; src: url(fonts/source-sans-3-latin.woff2); unicode-range: U+0000-00FF, U+2000-206F; }}
@font-face {{ font-family: "CV Sans"; font-weight: 400 700; font-display: block; src: url(fonts/source-sans-3-latin-ext.woff2); unicode-range: U+0100-02FF, U+1E00-1EFF; }}
@font-face {{ font-family: "CV Serif"; font-weight: 500 700; font-display: block; src: url(fonts/source-serif-4-latin.woff2); unicode-range: U+0000-00FF, U+2000-206F; }}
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
.short div {{ grid-template-columns: 11mm 1fr; }}
dt {{ color: #5b6670; }}
.kind {{ color: #5b6670; }}
.kind, .keep {{ white-space: nowrap; }}
:lang(ja) dd, :lang(ja) section:not(:first-of-type) > p {{ word-break: auto-phrase; text-wrap: pretty; }}
ol {{ list-style: none; }}
ol li {{ position: relative; padding: 0 0 1.2mm 8.5mm; break-inside: avoid; orphans: 3; widows: 3; }}
ol li > .n {{ position: absolute; left: 0; width: 6.5mm; text-align: right; color: #5b6670; }}
.doi {{ color: #1c5f8a; overflow-wrap: anywhere; }}
.courses {{ list-style: none; columns: 2; column-gap: 8mm; margin-top: 1.5mm; }}
.courses li {{ display: flex; justify-content: space-between; gap: 3mm; padding: .5mm 0; break-inside: avoid; }}
.courses li span:last-child {{ color: #5b6670; font-size: 8.4pt; text-align: right; flex-shrink: 0; max-width: 30mm; }}
.tag {{ font-size: 8.2pt; font-weight: 600; color: #0f6e6a; white-space: nowrap; }}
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


def person(name):
    """A BibTeX name as "Family, G. N."; the owner in bold. Names that came
    without a comma are left whole: guessing the family name would be wrong."""
    last, comma, first = [x.strip() for x in re.sub(r"\d", "", name).partition(",")]
    if "furqon" in last.lower() and "ariful" in (first + last).lower():
        return "<b>Furqon, M. A.</b>"
    if not comma or not first or first == last:
        return esc(last or first)
    return esc("%s, %s" % (last, " ".join(w[0].upper() + "." for w in first.split())))


def people(field):
    out = []
    for name in field.split(" and "):
        shown = person(name) if name.strip(" ,") else ""
        if shown and shown not in out:
            out.append(shown)
    out = out or ["<b>Furqon, M. A.</b>"]
    return out[0] if len(out) == 1 else ", ".join(out[:-1]) + ", &amp; " + out[-1]


def paper(n, link, title, venue, year, bibs, index, cv):
    fields = update_bib.parse_bibtex(bibs[link])[1] if link in bibs else {}
    shown_venue = re.sub(r"^(Tesis|Skripsi)\b", lambda m: cv.get(m.group(1).lower(), m.group(1)), venue)
    where = "<i>%s</i>" % esc(shown_venue) if venue else ""
    if fields.get("volume"):
        where += ", <i>%s</i>" % esc(fields["volume"].lstrip("0"))
        if fields.get("number"):
            where += "(%s)" % esc(fields["number"].lstrip("0"))
    if fields.get("pages"):
        where += ", %s" % esc(fields["pages"])
    # A DOI is printed in full; long search and record addresses only by site name.
    shown = re.sub(r"^https?://(www\.)?", "", link)
    if not shown.startswith("doi.org/"):
        shown = shown.split("/")[0]
    labels = index.get(venue, {})
    tags = []
    # As in script.js: a source Scopus dropped only counts up to its last covered year.
    if labels.get("scopus") and year <= labels.get("scopus_until", year):
        tags.append("Scopus" if labels["scopus"] == "Scopus" else "Scopus " + labels["scopus"])
    if labels.get("sinta"):
        tags.append("SINTA %s" % labels["sinta"])
    end = "" if title.endswith(("?", "!", ".")) else "."
    return ('<li><span class="n">%d.</span>%s (%d). %s%s %s%s <a class="doi" href="%s">%s</a></li>' % (
        n, people(fields.get("author", "")), year, esc(title), end, where + "." if where else "",
        ' <span class="tag">[%s]</span>' % ", ".join(tags) if tags else "",
        esc(link), esc(shown)))


def cv_html(lang, cfg, pubs, bibs, index):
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
                items.append(paper(n, *pub, bibs=bibs, index=index, cv=cv))
            lists.append("<h3>%s (%d)</h3>\n<ol>\n%s\n</ol>" % (esc(cv[kind]), len(items), "\n".join(items)))
    h, i10, cites = re.search(r"h-index (\d+) · i10-index (\d+) · (\d+) <span", page).groups()
    summary = '<p class="muted">%s</p>' % esc(cv["summary"].format(total=len(pubs), h=h, i10=i10, cites=cites))
    if cv.get("note"):
        summary += '\n<p class="muted">%s</p>' % esc(cv["note"])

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
    interests = [text_of(x) for x in re.findall(r"<li data-i18n=\"ri_\d+\">(.*?)</li>", section("research"))]
    courses = [(words[c["name"]], c["years"]) for c in json.loads(read("courses.json"))["courses"]]
    on_page = [text_of(x) for x in re.findall(r'<li data-i18n="course_\d+">(.*?)</li>', section("teaching"))]
    sep = "、" if lang == "ja" else ", "
    year, month = DATE_MODIFIED.search(read("index.html")).group(2)[:7].split("-")
    updated = cv["updated"].format(month=cv["months"].split()[int(month) - 1], year=year)

    sections = "\n".join([
        block(words["h_about"], "<p>%s</p>" % esc(words["about_text"])),
        block(words["h_research"], "<p>%s</p>" % esc(sep.join(interests))),
        block(words["h_education"], timeline("education")),
        block(words["h_positions"], timeline("positions")),
        block(words["h_publications"], summary + "\n" + "\n".join(lists)),
        block(words["h_grants"], awards("grants")),
        block(words["h_patents"], awards("patents")),
        block(words["h_teaching"], 
              '<p class="muted">%s</p>\n<ul class="courses">\n%s\n</ul>' % (esc(words["course_note"]), "\n".join(
                  "<li><span>%s</span> <span>%s</span></li>" % (esc(a), esc(b)) for a, b in courses))),
    ])
    # Nothing may go missing quietly when the markup of the home page changes.
    for key, tag in (("education", 'class="yr"'), ("positions", 'class="yr"'),
                     ("grants", 'class="year"'), ("patents", 'class="year"')):
        made = (timeline if "yr" in tag else awards)(key).count("<dt>")
        if made != section(key).count(tag):
            sys.exit("make_cv: %s has %d entries on the page but %d in the CV" % (key, section(key).count(tag), made))
    if not interests or not on_page or set(on_page) - {name for name, _ in courses}:
        sys.exit("make_cv: no research interests, or a course on the page is missing from courses.json")

    return PAGE.format(
        lang=lang, root="{root}", title=esc(cv["title"]), sections=sections, affil=affil,
        footer=("Muhammad Ariful Furqon · " + updated).replace('"', ""),
        yearcol="33mm" if lang != "ja" else "28mm",
        cjk='"Noto Sans CJK JP", "Yu Gothic Medium", "Yu Gothic", "Hiragino Kaku Gothic ProN", sans-serif',
        name_ja='<p class="name-ja">ムハンマド・アリフル・フルコン</p>\n' if lang == "ja" else "",
        contact="".join("<div>%s</div>" % " ".join("<span>%s</span>" % c for c in line)
                        for line in (contact[:3], contact[3:7], contact[7:]) if line))


def read_config():
    return json.loads(read("i18n.json"))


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

    pubs, bibs = update_bib.page_pubs(), json.loads(read("bibtex.json"))
    index = json.loads(read("pubindex.json"))
    old = json.loads(read(HASHES)) if os.path.exists(os.path.join(ROOT, HASHES)) else {}
    new, stale = {}, []
    for lang, cfg in read_config()["languages"].items():
        source = cv_html(lang, cfg, pubs, bibs, index)
        content = re.sub(r'<p class="muted">[^<]*h-index.*?</p>', "", source)
        new[lang] = hashlib.sha256(content.encode("utf-8")).hexdigest()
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
