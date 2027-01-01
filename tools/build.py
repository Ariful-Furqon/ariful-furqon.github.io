#!/usr/bin/env python3
"""Generate the English and Japanese home pages from id/index.html, and the research
topic pages and their list (all three languages) from data/topics.json.

id/index.html is the Indonesian source of truth. Every translatable string is
marked with data-i18n="<key>" in the markup, and the values live in data/i18n.json.
This script rewrites those strings plus the per-language head metadata and the
JSON-LD graph, then writes index.html (English) and ja/index.html.

It first rebuilds the publication list's JSON-LD in id/index.html itself from the
visible list, data/bibtex.json and data/pubindex.json (see sync_publications_jsonld).

Run after any edit to id/index.html or data/i18n.json:

    python tools/build.py
"""

import argparse
import collections
import datetime
import hashlib
import io
import json
import os
import re
import sys
from html import unescape as html_unescape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE_LANG = "id"
SOURCE = "id/index.html"
DEFAULT_LANG = "en"  # hreflang x-default: what search engines offer readers of any other language


def read(path):
    with io.open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        return fh.read()


def write(path, text):
    full = os.path.join(ROOT, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with io.open(full, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def esc(text):
    """Escape a string for use as HTML text or as an attribute value."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def replace_once(html, old, new, what):
    if html.count(old) != 1:
        sys.exit("build: expected exactly one %s in id/index.html, found %d" % (what, html.count(old)))
    return html.replace(old, new)


def translate_marked_text(html, dictionary):
    """Replace the text of every element carrying data-i18n with its translation."""
    missing = set()

    def swap(match):
        tag, attrs, body = match.group(1), match.group(2), match.group(3)
        key = re.search(r'data-i18n="([^"]+)"', attrs).group(1)
        if key not in dictionary:
            missing.add(key)
            return match.group(0)
        if "<" in body:
            sys.exit("build: data-i18n=\"%s\" wraps nested markup; translate its parts instead" % key)
        return "<%s%s>%s</%s>" % (tag, attrs, esc(dictionary[key]), tag)

    pattern = re.compile(r'<(\w+)([^>]*\bdata-i18n="[^"]+"[^>]*)>(.*?)</\1>', re.DOTALL)
    out = pattern.sub(swap, html)
    if missing:
        sys.exit("build: no translation for %s" % ", ".join(sorted(missing)))
    return out


def localize_jsonld(block, lang, page_url, cfg):
    """Rewrite the JSON-LD graph for one language."""
    graph = json.loads(block)["@graph"]
    ld = cfg["jsonld"]
    meta = cfg["meta"]
    anchor = lambda name: page_url + "#" + name

    for node in graph:
        kind = node["@type"]
        if kind == "ProfilePage":
            node["@id"] = anchor("webpage")
            node["url"] = page_url
            node["name"] = meta["title"]
            node["inLanguage"] = lang
            node["hasPart"] = {"@id": anchor("publications")}
        elif kind == "Person":
            # The @id stays the ORCID across all three pages: one person, one identifier.
            node["url"] = page_url
            node["jobTitle"] = ld["job_title"]
            node["description"] = ld["person_description"]
            node["hasOccupation"]["name"] = ld["occupation_name"]
            node["mainEntityOfPage"] = {"@id": anchor("webpage")}
            node["subjectOf"] = {"@id": anchor("publications")}
        elif kind == "ItemList":
            node["@id"] = anchor("publications")
            node["name"] = ld["list_name"]
            node["description"] = ld["list_description"]
        # WebSite is deliberately left alone: it describes the site as a whole.

    return json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False, indent=2)


def build(lang, cfg, source, base, langs):
    html = source
    meta = cfg["meta"]
    page_url = base + cfg["path"]

    # JSON-LD first, while the source block is still intact.
    start = html.index('<script type="application/ld+json">')
    open_end = html.index(">", start) + 1
    end = html.index("</script>", open_end)
    localized = localize_jsonld(html[open_end:end], lang, page_url, cfg)
    html = html[:open_end] + "\n" + localized + "\n    " + html[end:]

    html = translate_marked_text(html, cfg["dict"])

    src = langs[SOURCE_LANG]
    src_meta, src_url = src["meta"], base + src["path"]

    # Document language and per-language head metadata.
    html = replace_once(html, '<html lang="%s">' % SOURCE_LANG, '<html lang="%s">' % lang, "<html> tag")
    html = replace_once(html, "<title>%s</title>" % esc(src_meta["title"]),
                        "<title>%s</title>" % esc(meta["title"]), "<title>")
    for prop, old, new in [
        ('name="description"', src_meta["description"], meta["description"]),
        ('name="keywords"', src_meta["keywords"], meta["keywords"]),
        ('property="og:title"', src_meta["title"], meta["title"]),
        ('property="og:description"', src_meta["og_description"], meta["og_description"]),
        ('property="og:image:alt"', src_meta["og_image_alt"], meta["og_image_alt"]),
        ('name="twitter:title"', src_meta["title"], meta["title"]),
        ('name="twitter:description"', src_meta["og_description"], meta["og_description"]),
        ('name="twitter:image:alt"', src_meta["og_image_alt"], meta["og_image_alt"]),
    ]:
        html = replace_once(html, '<meta %s content="%s" />' % (prop, esc(old)),
                            '<meta %s content="%s" />' % (prop, esc(new)), prop)

    html = replace_once(html, '<link rel="canonical" href="%s" />' % src_url,
                        '<link rel="canonical" href="%s" />' % page_url, "canonical link")
    html = replace_once(html, '<meta property="og:url" content="%s" />' % src_url,
                        '<meta property="og:url" content="%s" />' % page_url, "og:url")

    # og:locale — this page's locale first, the other two as alternates.
    others = [c["locale"] for code, c in langs.items() if code != lang]
    locale_block = '<meta property="og:locale" content="%s" />' % cfg["locale"]
    locale_block += "".join(
        '\n    <meta property="og:locale:alternate" content="%s" />' % loc for loc in others)
    src_locales = '<meta property="og:locale" content="%s" />' % src["locale"]
    src_locales += "".join(
        '\n    <meta property="og:locale:alternate" content="%s" />' % c["locale"]
        for code, c in langs.items() if code != SOURCE_LANG)
    html = replace_once(html, src_locales, locale_block, "og:locale block")

    # Avatar alt text, theme-toggle label, publication toggle labels.
    html = replace_once(html, 'alt="%s"' % esc(src_meta["image_alt"]),
                        'alt="%s"' % esc(meta["image_alt"]), "avatar alt text")
    for key, what in [("theme_label", "theme toggle label"), ("cv_label", "CV button label")]:
        html = replace_once(html,
                            'aria-label="%s" title="%s"' % (esc(src_meta[key]), esc(src_meta[key])),
                            'aria-label="%s" title="%s"' % (esc(meta[key]), esc(meta[key])), what)
    html = replace_once(html,
                        'data-show="%s" data-hide="%s">%s<' % (esc(src_meta["pub_toggle_show"]),
                                                               esc(src_meta["pub_toggle_hide"]),
                                                               esc(src_meta["pub_toggle_show"])),
                        'data-show="%s" data-hide="%s">%s<' % (esc(meta["pub_toggle_show"]),
                                                               esc(meta["pub_toggle_hide"]),
                                                               esc(meta["pub_toggle_show"])),
                        "publication toggle")

    # The printed CV footer carries this page's own address.
    html = replace_once(html, '<div class="print-url">%s</div>' % src_url,
                        '<div class="print-url">%s</div>' % page_url, "print URL")

    # The CV button and the link under "Teaching" go to this language's PDF.
    html = html.replace('href="/cv/Muhammad-Ariful-Furqon-CV-%s.pdf"' % SOURCE_LANG,
                        'href="/cv/Muhammad-Ariful-Furqon-CV-%s.pdf"' % lang)

    # Landmark labels that screen readers read out.
    html = replace_once(html, '<nav class="site-nav" aria-label="%s">' % esc(src_meta["nav_label"]),
                        '<nav class="site-nav" aria-label="%s">' % esc(meta["nav_label"]), "nav label")
    html = replace_once(html, '<div class="lang-toggle" role="group" aria-label="%s">' % esc(src_meta["language_label"]),
                        '<div class="lang-toggle" role="group" aria-label="%s">' % esc(meta["language_label"]),
                        "language switcher label")

    # Mark the active language in the switcher.
    link = '<a href="/%s" data-lang="%s" hreflang="%s" lang="%s"'
    active = ' class="active" aria-current="page">'
    html = replace_once(html, (link % (src["path"], SOURCE_LANG, SOURCE_LANG, SOURCE_LANG)) + active,
                        (link % (src["path"], SOURCE_LANG, SOURCE_LANG, SOURCE_LANG)) + ">", "active ID link")
    html = replace_once(html, (link % (cfg["path"], lang, lang, lang)) + ">",
                        (link % (cfg["path"], lang, lang, lang)) + active, "%s language link" % lang)

    html = replace_once(html, '<a class="nav-logo" href="/%s"' % src["path"], '<a class="nav-logo" href="/%s"' % cfg["path"],
                        "nav logo link")

    return html


# Google's structured-data validator rejects a bare date here, so dateModified
# carries a full ISO 8601 timestamp. The sitemap uses just its date part.
TIMEZONE = "+07:00"  # WIB, matching the workLocation in the JSON-LD
DATE_MODIFIED = re.compile(r'("dateModified":\s*")([^"]+)(")')


def stamp_date(today):
    """Set id/index.html's JSON-LD dateModified to today. Everything else follows it."""
    html = read(SOURCE)
    match = DATE_MODIFIED.search(html)
    if not match:
        sys.exit("build: no dateModified found in id/index.html")
    stamp = "%sT00:00:00%s" % (today, TIMEZONE)
    if match.group(2) == stamp:
        print("date already %s" % stamp)
        return
    write(SOURCE, DATE_MODIFIED.sub(lambda m: m.group(1) + stamp + m.group(3), html, count=1))
    print("stamped dateModified %s -> %s" % (match.group(2), stamp))


def topic_lastmods(pages, base, lastmod):
    """{path: date} for the generated topic pages, before they are written.

    A page keeps the date it has in the sitemap until its own content changes;
    search engines ignore lastmod when every page claims to change every time.
    """
    def content(html):
        return re.sub(r"\?v=[0-9a-f]+", "", html)

    try:
        dates = dict(re.findall(r"<loc>%s([^<]*)</loc>.*?<lastmod>([^<]+)</lastmod>" % re.escape(base),
                                read("sitemap.xml"), re.S))
    except (IOError, OSError):
        dates = {}
    out = {}
    for path, html in pages.items():
        try:
            same = content(read(path + "index.html")) == content(html)
        except (IOError, OSError):
            same = False
        out[path] = dates.get(path, lastmod) if same else lastmod
    return out


def build_sitemap(base, langs, lastmod, image, topics=None, topic_dates=None):
    """One <url> per language, each listing all three as alternates; then the same
    for every research topic page."""
    def alternates(paths):
        out = "".join('    <xhtml:link rel="alternate" hreflang="%s" href="%s%s" />\n' % (code, base, p)
                      for code, p in paths.items())
        return out + '    <xhtml:link rel="alternate" hreflang="x-default" href="%s%s" />' % (
            base, paths[DEFAULT_LANG])

    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
           ' xmlns:image="http://www.google.com/schemas/sitemap-image/1.1"'
           ' xmlns:xhtml="http://www.w3.org/1999/xhtml">']
    home = alternates({code: c["path"] for code, c in langs.items()})
    for code, cfg in langs.items():
        out.append("  <url>")
        out.append("    <loc>%s%s</loc>" % (base, cfg["path"]))
        out.append(home)
        out.append("    <lastmod>%s</lastmod>" % lastmod)
        out.append("    <changefreq>weekly</changefreq>")
        out.append("    <priority>%s</priority>" % ("1.0" if code == DEFAULT_LANG else "0.9"))
        out.append("    <image:image>")
        out.append("      <image:loc>%s</image:loc>" % image)
        out.append("      <image:title>Muhammad Ariful Furqon</image:title>")
        out.append("      <image:caption>%s</image:caption>" % esc(cfg["meta"]["sitemap_caption"]))
        out.append("    </image:image>")
        out.append("  </url>")
    for topic in (topics or {}).values():
        links = alternates(topic["paths"])
        for code, path in topic["paths"].items():
            out.append("  <url>")
            out.append("    <loc>%s%s</loc>" % (base, path))
            out.append(links)
            out.append("    <lastmod>%s</lastmod>" % (topic_dates or {}).get(path, lastmod))
            out.append("    <changefreq>monthly</changefreq>")
            out.append("    <priority>%s</priority>" % ("0.8" if code == SOURCE_LANG else "0.7"))
            out.append("  </url>")
    out.append("</urlset>")
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- research topic pages

TOPIC_PAGE = """<!doctype html>
<html lang="{lang}">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <meta name="description" content="{description}" />
    <meta name="author" content="Muhammad Ariful Furqon" />
    <meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1" />
    <meta name="theme-color" content="#0f6e6e" />
    <title>{meta_title}</title>
    <link rel="icon" type="image/svg+xml" href="{favicon}" />
    <link rel="icon" type="image/png" sizes="192x192" href="/img/icons/icon-192.png" />
    <link rel="apple-touch-icon" href="/img/icons/apple-touch-icon.png" />
    <link rel="manifest" href="/site.webmanifest" />
    <link rel="canonical" href="{url}" />
{hreflang}
    <meta property="og:type" content="article" />
    <meta property="og:site_name" content="Muhammad Ariful Furqon" />
    <meta property="og:locale" content="{locale}" />
    <meta property="og:title" content="{meta_title}" />
    <meta property="og:description" content="{description}" />
    <meta property="og:url" content="{url}" />
    <meta property="og:image" content="{og_image}" />
    <meta property="og:image:width" content="1200" />
    <meta property="og:image:height" content="630" />
    <meta property="og:image:alt" content="{og_image_alt}" />
    <meta name="twitter:card" content="summary_large_image" />
    <meta name="twitter:title" content="{meta_title}" />
    <meta name="twitter:description" content="{description}" />
    <meta name="twitter:image" content="{og_image}" />
    <link rel="preload" as="font" type="font/woff2" href="/assets/fonts/source-sans-3-latin.woff2" crossorigin />
    <link rel="preload" as="font" type="font/woff2" href="/assets/fonts/source-serif-4-latin.woff2" crossorigin />
    <link rel="stylesheet" href="{stylesheet}" />
    <script>
      (function () {{
        var t = null;
        try {{ t = localStorage.getItem('theme'); }} catch (e) {{}}
        if (t !== 'dark' && t !== 'light') {{
          t = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
        }}
        document.documentElement.setAttribute('data-theme', t);
      }})();
    </script>
    <script type="application/ld+json">
{jsonld}
    </script>
  </head>
  <body>
    <a class="skip-link" href="#main">{skip_link}</a>
    <nav class="site-nav" aria-label="{nav_label}">
      <div class="nav-inner">
        <a class="nav-logo" href="{home}" aria-label="Muhammad Ariful Furqon">MAF</a>
        <ul class="nav-links">
          <li><a href="{home}">{home_label}</a></li>
{menu}
        </ul>
        <div class="lang-toggle" role="group" aria-label="{language_label}">
          {switcher}
        </div>
{cv_button}
        <button type="button" class="theme-toggle" id="theme-toggle" aria-pressed="false" aria-label="{theme_label}" title="{theme_label}">
          <svg class="icon-moon" viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" /></svg>
          <svg class="icon-sun" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 17a5 5 0 1 1 0-10 5 5 0 0 1 0 10zm0-15 1.8 3h-3.6L12 2zm0 20-1.8-3h3.6L12 22zM2 12l3-1.8v3.6L2 12zm20 0-3 1.8v-3.6l3 1.8zM4.9 4.9l3.4.6-2.1 2.7-1.3-3.3zm14.2 14.2-3.4-.6 2.1-2.7 1.3 3.3zM19.1 4.9l-1.3 3.3-2.1-2.7 3.4-.6zM4.9 19.1l1.3-3.3 2.1 2.7-3.4.6z" /></svg>
        </button>
      </div>
    </nav>
{lang_offer}
    <main class="page topic-page" id="main">
{main}
    </main>

    <footer>
      <div>© <span id="year"></span> Muhammad&nbsp;Ariful&nbsp;Furqon&nbsp;— {org} · JAIST</div>
    </footer>
    <script src="{script}"></script>
  </body>
</html>
"""


# What goes inside <main>: one topic, and the list of all topics.
TOPIC_MAIN = """      <p class="topic-back"><a href="{back_href}">{back}</a></p>
      <div class="page-head">
        <h1>{title}</h1>
        <p>{lead}</p>
      </div>
      <section aria-labelledby="stats-heading">
        <h2 id="stats-heading" class="visually-hidden">{stats_h}</h2>
        <ul class="head-stats is-four">
{stats}
        </ul>
      </section>
      <div class="topic-layout">
        <nav class="topic-toc" aria-labelledby="toc-heading">
          <p id="toc-heading">{toc_h}</p>
          <ol>
{toc}
          </ol>
        </nav>
        <div class="topic-body">
      <section aria-labelledby="overview-heading">
        <h2 id="overview-heading">{overview_h}</h2>
        <div class="topic-rows">
{sections}
        </div>
      </section>
      <section aria-labelledby="method-heading">
        <h2 id="method-heading">{method_h}</h2>
        <ol class="topic-rows topic-steps">
{steps}
        </ol>
        <p class="topic-paper-meta topic-source">{method_source}</p>
      </section>
      <section aria-labelledby="results-heading">
        <h2 id="results-heading">{results_h}</h2>
{results}
      </section>
      <section aria-labelledby="terms-heading">
        <h2 id="terms-heading">{terms_h}</h2>
        <dl class="topic-rows">
{terms}
        </dl>
      </section>
      <section aria-labelledby="papers-heading">
        <h2 id="papers-heading">{papers_h}</h2>
        <ol class="topic-papers topic-papers-card">
{papers}
        </ol>
      </section>
{code}{records}        </div>
      </div>
{cite_dialog}
      <div class="graph-banner">
        <div>
          <h2>{graph_title}</h2>
          <p>{graph_text}</p>
          <a href="{graph_href}">{see_topic}</a>
        </div>
{graph_art}
      </div>
      <section aria-labelledby="others-heading">
        <h2 id="others-heading">{others_h}</h2>
        <ul class="topic-others">
{others}
        </ul>
      </section>"""

TOPIC_INDEX_MAIN = """      <div class="page-head">
        <h1>{title}</h1>
        <p>{lead}</p>
      </div>
      <div class="topic-grid topic-index">
{themes}
      </div>
      <div class="graph-banner">
        <div>
          <h2>{graph_title}</h2>
          <p>{graph_text}</p>
          <a href="{graph_href}">{graph_link}</a>
        </div>
{graph_art}
      </div>"""


PORTFOLIO_MAIN = """      <div class="page-head">
        <h1>{title}</h1>
        <p>{lead}</p>
      </div>
{products}"""


PRODUCT = """      <article class="topic-card work">
        <a class="work-shot" href="{page}" target="_blank" rel="noreferrer" tabindex="-1" aria-hidden="true"><img src="/{image}" alt="" width="{width}" height="{height}" /></a>
        <div class="work-text">
          <p class="work-kind"><span class="code-kind">{kind}</span></p>
          <h2><a href="{page}" target="_blank" rel="noreferrer">{title}</a></h2>
          <p>{text}</p>
          <p class="work-acts"><a class="is-first" href="{page}" target="_blank" rel="noreferrer" aria-label="{open}: {title}">{open}</a>{source}</p>
        </div>
        <ul class="work-points">
{points}
        </ul>
      </article>"""


GRAPH_MAIN = """      <div class="page-head">
        <h1>{title}</h1>
        <p>{lead}</p>
      </div>
      <section aria-labelledby="stats-heading">
        <h2 id="stats-heading" class="visually-hidden">{stats_h}</h2>
        <ul class="head-stats">
{stats}
        </ul>
      </section>
      <section class="pub-graph" id="pub-graph" aria-labelledby="graph-heading">
        <h2 id="graph-heading" class="visually-hidden">{graph_h}</h2>
        <noscript><p>{noscript}</p></noscript>
        <div class="graph-body">
          <div class="graph-tools">
            <input type="search" id="graph-search" list="graph-names" placeholder="{search}" aria-label="{search}" autocomplete="off" />
            <datalist id="graph-names"></datalist>
            <span class="graph-switches">
              <label><input type="checkbox" id="graph-methods" checked /> {show_methods}</label>
              <label><input type="checkbox" id="graph-people" checked /> {show_people}</label>
            </span>
            <div class="graph-filters">
              <select id="graph-kind" aria-label="{kind_l}">{kind_options}</select>
              <select id="graph-index" aria-label="{index_l}"><option value="">{f_index}</option><option value="scopus">Scopus</option><option value="sinta">SINTA</option></select>
              <span class="graph-years"><span aria-hidden="true">{f_years}</span>
                <select id="graph-from" aria-label="{from_l}">{from_options}</select><span aria-hidden="true">–</span><select id="graph-to" aria-label="{to_l}">{to_options}</select>
              </span>
              <button type="button" id="graph-clear" hidden>{f_clear}</button>
              <span class="graph-shown" id="graph-shown" role="status"></span>
            </div>
          </div>
          <div class="graph-canvas">
            <ul class="graph-legend">
{legend}
            </ul>
            <div class="graph-stage">
              <svg role="img" aria-label="{aria}"></svg>
              <div class="graph-tip" hidden></div>
              <button type="button" class="graph-full" id="graph-full" data-exit="{exit_full}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/></svg><span>{full}</span></button>
              <span class="graph-zoom">
                <button type="button" data-zoom="out" aria-label="{zoom_out}" title="{zoom_out}">−</button>
                <button type="button" data-zoom="in" aria-label="{zoom_in}" title="{zoom_in}">+</button>
                <button type="button" data-zoom="reset">{reset}</button>
              </span>
            </div>
          </div>
          <div class="graph-panel" id="graph-panel" tabindex="-1" aria-live="polite"></div>
        </div>
        <p class="topic-paper-meta"><span class="for-mouse">{tips}</span><span class="for-touch">{tips_touch}</span></p>
      </section>
      <section aria-labelledby="list-heading">
        <h2 id="list-heading">{list_h}</h2>
{groups}
        <p class="topic-paper-meta">{note}</p>
      </section>
      <script type="application/json" id="graph-data">{data}</script>
      <script src="/assets/graph.js?v={version}" defer></script>"""


# Line icons for the section cards (24x24, drawn with currentColor).
TOPIC_ICONS = {
    "chip": '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2.5"/><rect x="10" y="10" width="4" height="4" rx=".8"/><path d="M9.5 6V3M14.5 6V3M9.5 21v-3M14.5 21v-3M6 9.5H3M6 14.5H3M21 9.5h-3M21 14.5h-3"/></svg>',
    "leaf": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 19c0-8.3 5.7-14 14-14 0 8.3-5.7 14-14 14z"/><path d="M5 19l8-8"/></svg>',
    "chart": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20h16"/><path d="M7 16v-3M12 16V9M17 16V6"/><path d="M5 10l5-4 4 3 6-5"/></svg>',
    "graph": '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="7" r="2.5"/><circle cx="12" cy="18" r="2.5"/><circle cx="19" cy="17" r="1.8"/><path d="M8.3 6.4l7.2.4M7.3 8.2l3.6 7.6M16.9 9.2l-3.8 6.6M14.5 18l2.7-.7"/></svg>',
    "text": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16v11H10l-4 4v-4H4z"/><path d="M8 9h8M8 12.5h5"/></svg>',
    "pulse": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 12h4l3-7 4 14 3-7h4"/></svg>',
    "game": '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="7" width="18" height="11" rx="5"/><path d="M8 10.5v4M6 12.5h4M15 11.5h.01M17.5 13.5h.01"/></svg>',
    "shield": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.5l7 2.5v5.5c0 4.3-2.9 7.5-7 9-4.1-1.5-7-4.7-7-9V6z"/><path d="M9 12l2.2 2.2L15.2 10"/></svg>',
    "music": '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="7" cy="17.5" r="2.5"/><circle cx="17" cy="15.5" r="2.5"/><path d="M9.5 17.5V6.5l10-2v11"/></svg>',
    "cup": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 9h11v6a4 4 0 0 1-4 4H9a4 4 0 0 1-4-4z"/><path d="M16 10.5h1.5a2.5 2.5 0 0 1 0 5H16M9 3.5v2.5M12.5 3.5v2.5"/></svg>',
    "building": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 11l9-7 9 7M6 9.5V19h12V9.5M3 19h18M10 19v-5h4v5"/></svg>',
    "people": '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="3"/><path d="M3.5 19c.6-3.2 2.8-5 5.5-5s4.9 1.8 5.5 5"/><circle cx="17" cy="9" r="2.3"/><path d="M15.8 14.2c2.4-.3 4.3 1.2 4.7 4.3"/></svg>',
}

# The wider drawing on the banner that leads to the publication graph.
GRAPH_BANNER_ART = """        <svg viewBox="0 0 300 124" aria-hidden="true">
          <path d="M150 62 108 32M150 62 116 96M150 62 196 36M150 62 188 98M108 32 58 26M108 32 52 68M116 96 52 68M116 96 70 104M196 36 240 58M196 36 188 98M188 98 240 58M240 58 274 92M188 98 232 108" fill="none" stroke="#fff" stroke-width="1.3" opacity=".45"/>
          <circle cx="150" cy="62" r="24" fill="#5ecfc4" opacity=".28"/><circle cx="150" cy="62" r="14" fill="#5ecfc4"/>
          <g fill="#fff"><circle cx="108" cy="32" r="7"/><circle cx="188" cy="98" r="8"/><circle cx="52" cy="68" r="6"/><circle cx="240" cy="58" r="8"/></g>
          <g fill="#ffcf70"><circle cx="116" cy="96" r="7"/><circle cx="196" cy="36" r="6"/><circle cx="274" cy="92" r="5"/></g>
          <g fill="#a5ebe3"><circle cx="58" cy="26" r="4"/><circle cx="70" cy="104" r="4"/><circle cx="232" cy="108" r="4"/></g>
        </svg>"""


# The home page: a knowledge graph for agriculture. The crop stands in the middle, linked to its
# pests, diseases, treatment, weather, water and yield.
HOME_ART = """        <svg class="topic-art" viewBox="9 8 302 240" aria-hidden="true">
          <defs><marker id="art-arrow" viewBox="0 0 6 6" refX="5" refY="3" markerWidth="4.5" markerHeight="4.5" orient="auto"><path d="M0 0 6 3 0 6z" fill="#fff" fill-opacity=".6"/></marker></defs>
          <g stroke="#fff" fill="none">
            <path d="M49 50 24 33M81 47 109 21M191 27 221 19M280 68 302 53M276 96 301 126M275 198 298 219M243 200 215 233M137 231 99 237M39 192 19 212M38 160 17 139" stroke-width="1.2" stroke-opacity=".3"/>
            <path d="M128 106 87 77" stroke-width="1.8" stroke-opacity=".5" marker-end="url(#art-arrow)"/>
            <path d="M165 89 169 57" stroke-width="1.8" stroke-opacity=".5" marker-end="url(#art-arrow)"/>
            <path d="M195 112 241 90" stroke-width="1.8" stroke-opacity=".5" marker-end="url(#art-arrow)"/>
            <path d="M194 147 235 171" stroke-width="1.8" stroke-opacity=".5" marker-end="url(#art-arrow)"/>
            <path d="M158 167 157 204" stroke-width="1.8" stroke-opacity=".5" marker-end="url(#art-arrow)"/>
            <path d="M124 144 79 165" stroke-width="1.8" stroke-opacity=".5" marker-end="url(#art-arrow)"/>
            <path d="M63 86 57 149" stroke-width="1.5" stroke-opacity=".42" stroke-dasharray="4 5" marker-end="url(#art-arrow)"/>
            <path d="M192 43 242 68" stroke-width="1.5" stroke-opacity=".42" stroke-dasharray="4 5" marker-end="url(#art-arrow)"/>
            <path d="M263 103 260 157" stroke-width="1.5" stroke-opacity=".42" stroke-dasharray="4 5" marker-end="url(#art-arrow)"/>
            <path d="M136 218 78 188" stroke-width="1.5" stroke-opacity=".42" stroke-dasharray="4 5" marker-end="url(#art-arrow)"/>
            <path d="M150 38 91 55" stroke-width="1.5" stroke-opacity=".42" stroke-dasharray="4 5" marker-end="url(#art-arrow)"/>
          </g>
          <g fill="#fff" fill-opacity=".45"><circle cx="20" cy="30" r="5"/><circle cx="112" cy="18" r="4.5"/><circle cx="226" cy="18" r="5"/><circle cx="306" cy="50" r="5"/><circle cx="304" cy="130" r="4.5"/><circle cx="302" cy="222" r="5"/><circle cx="212" cy="236" r="4.5"/><circle cx="94" cy="238" r="5"/><circle cx="16" cy="216" r="5"/><circle cx="14" cy="136" r="4.5"/></g>
          <circle cx="160" cy="128" r="46" fill="#5ecfc4" fill-opacity=".16"/>
          <circle cx="160" cy="128" r="37" fill="#5ecfc4"/>
          <circle cx="66" cy="62" r="21" fill="#ffffff"/>
          <circle cx="172" cy="32" r="20" fill="#9fe3dc"/>
          <circle cx="264" cy="80" r="20" fill="#ffffff"/>
          <circle cx="258" cy="184" r="22" fill="#ffd27a"/>
          <circle cx="156" cy="228" r="19" fill="#ffd27a"/>
          <circle cx="54" cy="176" r="22" fill="#ffffff"/>
          <g fill="none" stroke="#0e3b3f" stroke-linecap="round" stroke-linejoin="round">
            <g transform="translate(130.0 98.0) scale(2.50)" stroke-width="1.05"><path d="M12 21.5V8M12 8.2c-1.9-1.5-1.9-4 0-5.9 1.9 1.9 1.9 4.4 0 5.9z"/><path d="M12 11.8c-2.9.1-4.6-1.4-4.8-4 2.8-.1 4.6 1.4 4.8 4zM12 11.8c2.9.1 4.6-1.4 4.8-4-2.8-.1-4.6 1.4-4.8 4z"/><path d="M12 15.4c-2.9.1-4.6-1.4-4.8-4 2.8-.1 4.6 1.4 4.8 4zM12 15.4c2.9.1 4.6-1.4 4.8-4-2.8-.1-4.6 1.4-4.8 4z"/><path d="M12 19c-2.9.1-4.6-1.4-4.8-4 2.8-.1 4.6 1.4 4.8 4zM12 19c2.9.1 4.6-1.4 4.8-4-2.8-.1-4.6 1.4-4.8 4z"/></g>
            <g transform="translate(48.0 44.0) scale(1.50)" stroke-width="1.55"><ellipse cx="12" cy="13.8" rx="4" ry="5.4"/><path d="M9.6 9.2a2.5 2.5 0 0 1 4.8 0M12 9.2v10M8 12.4H4.6M8.2 16l-3 2M16 12.4h3.4M15.8 16l3 2M8.8 10.2 6.4 7.6M15.2 10.2l2.4-2.6M10.4 6.9 9 4.8M13.6 6.9 15 4.8"/></g>
            <g transform="translate(155.2 15.2) scale(1.40)" stroke-width="1.55"><path d="M7.4 15.5h9a3.3 3.3 0 0 0 .4-6.5 5 5 0 0 0-9.5.8 2.9 2.9 0 0 0 .1 5.7zM9 18.2l-.8 1.8M12.4 18.2l-.8 1.8M15.8 18.2l-.8 1.8"/></g>
            <g transform="translate(247.2 63.2) scale(1.40)" stroke-width="1.55"><path d="M12 3.8c3.4 4.1 5.3 6.9 5.3 9.8a5.3 5.3 0 0 1-10.6 0c0-2.9 1.9-5.7 5.3-9.8zM9.6 14a2.6 2.6 0 0 0 2.2 2.5"/></g>
            <g transform="translate(240.0 166.0) scale(1.50)" stroke-width="1.55"><path d="M4.5 19.5h15M7.5 16.5v-3.5M12 16.5V10M16.5 16.5V7.5"/></g>
            <g transform="translate(139.2 211.2) scale(1.40)" stroke-width="1.55"><path d="M12 3.8l6.6 2.4v5.3c0 4.1-2.8 7-6.6 8.6-3.8-1.6-6.6-4.5-6.6-8.6V6.2zM9 12l2.2 2.2L15.2 10"/></g>
            <g transform="translate(36.0 158.0) scale(1.50)" stroke-width="1.55"><path d="M5 19c0-8.3 5.7-14 14-14 0 8.3-5.7 14-14 14zM5 19l7.5-7.5"/><g fill="#0e3b3f" stroke="none"><circle cx="15.8" cy="8.6" r="1.3"/><circle cx="10.4" cy="10.2" r="1"/><circle cx="13.6" cy="13.6" r="1.1"/></g></g>
          </g>
        </svg>"""


# More line icons, used only in the hero drawings.
ART_ICONS = {
    "doc": '<path d="M6.5 3.5h7.5l4 4v13H6.5zM14 3.5v4h4M9.5 11.5h5.5M9.5 14.5h5.5M9.5 17.5h3"/>',
    "tag": '<path d="M4 4.5h7.5l8.5 8.5-7 7L4.5 11.5z"/><circle cx="8.3" cy="8.6" r="1.4"/>',
    "flask": '<path d="M9 4h6M10.2 4v5.5L5 18.2c-.6 1 .1 2.3 1.3 2.3h11.4c1.2 0 1.9-1.3 1.3-2.3L13.8 9.5V4M7.5 15h9"/>',
    "book": '<path d="M12 6.5C10 5 7 4.5 3.5 4.8v13C7 17.5 10 18 12 19.5c2-1.5 5-2 8.5-1.7v-13C17 4.5 14 5 12 6.5zM12 6.5v13"/>',
    "calendar": '<rect x="4" y="5.5" width="16" height="14.5" rx="2"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4M8 13.5h.01M12 13.5h.01M16 13.5h.01M8 16.8h.01M12 16.8h.01"/>',
    "quote": '<path d="M10 7.5H5v5.5h5zM10 13c0 2.2-1.2 3.5-3.5 4M19 7.5h-5v5.5h5zM19 13c0 2.2-1.2 3.5-3.5 4"/>',
    "bug": '<ellipse cx="12" cy="13.8" rx="4" ry="5.4"/><path d="M9.6 9.2a2.5 2.5 0 0 1 4.8 0M12 9.2v10M8 12.4H4.6M8.2 16l-3 2M16 12.4h3.4M15.8 16l3 2M8.8 10.2 6.4 7.6M15.2 10.2l2.4-2.6M10.4 6.9 9 4.8M13.6 6.9 15 4.8"/>',
    "database": '<ellipse cx="12" cy="6" rx="7" ry="2.7"/><path d="M5 6v12c0 1.5 3.1 2.7 7 2.7s7-1.2 7-2.7V6M5 12c0 1.5 3.1 2.7 7 2.7s7-1.2 7-2.7"/>',
    "image": '<rect x="3.5" y="5" width="17" height="14" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M4 17l5-4.5 3.5 3 3-2.5 5 4"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3A4 4 0 0 0 13 5.3l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    "news": '<path d="M4 5h13v14.5H6a2 2 0 0 1-2-2zM17 9h3v8.5a2 2 0 0 1-2 2h-1M7 8.5h7M7 12h3v3.5H7zM12.5 12H14M12.5 15.5H14"/>',
    "smile": '<circle cx="12" cy="12" r="8"/><path d="M8.5 14c1.8 2.4 5.2 2.4 7 0M9.3 9.5v.6M14.7 9.5v.6"/>',
    "bot": '<rect x="4.5" y="8.5" width="15" height="10.5" rx="3"/><path d="M12 8.5V5M9.3 12.8v1M14.7 12.8v1M10 16.3h4M2.5 12.5v3M21.5 12.5v3"/><circle cx="12" cy="4" r="1"/>',
    "phone": '<rect x="7" y="3.5" width="10" height="17" rx="2"/><path d="M11 17.5h2"/>',
    "ribbon": '<path d="M8 20.5 15 10a3.7 3.7 0 1 0-6 0l7 10.5"/>',
    "code": '<path d="M8 7.5 3.5 12 8 16.5M16 7.5l4.5 4.5-4.5 4.5M13.7 5.5l-3.4 13"/>',
    "shop": '<path d="M5 11v8.5h14V11M4 9l1.5-4.5h13L20 9c0 2.7-4 2.7-4 0 0 2.7-4 2.7-4 0 0 2.7-4 2.7-4 0 0 2.7-4 2.7-4 0zM10 19.5V15h4v4.5"/>',
    "pen": '<path d="M4 20l1-4.5L16 4.5l3.5 3.5-11 11zM13.5 7l3.5 3.5M13 20h7"/>',
    "coin": '<circle cx="12" cy="12" r="8.7"/><path d="M7.3 15.5V8.3h2.2a2 2 0 0 1 0 4H7.3M9.7 12.3l2 3.2M13.8 17.7v-6M13.8 13.6a1.9 1.9 0 1 1 0 .1"/>',
    "mountain": '<path d="M2.5 19 9 7.5l3.5 6 2.5-4L21.5 19zM7 11l2 1.5 2-1.5"/>',
    "shirt": '<path d="M9 4.5 3.5 7.5 5.5 12l2-.8V20h9v-8.8l2 .8 2-4.5L15 4.5c-.8 2.5-5.2 2.5-6 0z"/>',
    "flow": '<rect x="8.5" y="3.5" width="7" height="4.5" rx="1"/><path d="M12 8v3M12 11l3.5 3L12 17l-3.5-3zM15.5 14H20v5.5M8.5 14H4v5.5"/>',
    "monitor": '<rect x="3.5" y="5" width="17" height="11" rx="2"/><path d="M12 16v3.5M8.5 19.5h7"/>',
    "cap": '<path d="M2.5 9.5 12 5l9.5 4.5L12 14zM6.5 11.5V16c3 2.5 8 2.5 11 0v-4.5M21.5 9.5V15"/>',
}

# What each hero drawing shows: the icon in the middle, then its six neighbours clockwise from
# the top left (upper left, top, upper right, lower right, bottom, lower left).
HERO_ART = {
    "portfolio": ("monitor", "game", "phone", "leaf", "code", "people", "smile"),  # products and who uses them
    "index": ("graph", "text", "chip", "leaf", "chart", "game", "pulse"),  # the topics and where they are applied
    "graph": ("doc", "tag", "flask", "people", "book", "calendar", "quote"),  # what a publication is linked to
    "knowledge_graph": ("graph", "bug", "leaf", "database", "link", "image", "pulse"),
    "nlp": ("text", "news", "smile", "music", "shield", "bot", "phone"),
    "machine_learning": ("chip", "ribbon", "code", "leaf", "shop", "pen", "pulse"),
    "forecasting": ("chart", "cup", "calendar", "coin", "mountain", "shirt", "pulse"),
    "games": ("game", "book", "leaf", "flow", "people", "monitor", "cap"),
}


def topic_art(page):
    """The hero drawing of a research page: the home page's graph with the icons of HERO_ART."""
    def shapes(name):
        return ART_ICONS.get(name) or re.search(r"<svg[^>]*>(.*)</svg>", TOPIC_ICONS[name]).group(1)
    spots = ((160, 128, 2.05, 1.3), (66, 62, 1.25, 1.75), (172, 32, 1.2, 1.75), (264, 80, 1.2, 1.75),
             (258, 184, 1.3, 1.7), (156, 228, 1.12, 1.8), (54, 176, 1.3, 1.7))
    icons = "\n".join('            <g transform="translate(%.1f %.1f) scale(%s)" stroke-width="%s">%s</g>' % (
        x - 12 * size, y - 12 * size, size, line, shapes(name))
        for (x, y, size, line), name in zip(spots, HERO_ART[page]))
    start = HOME_ART.index("\n", HOME_ART.index('<g fill="none" stroke="#0e3b3f"')) + 1
    return HOME_ART[:start] + icons + "\n          </g>\n        </svg>"


def topic_papers(key, links, pubs):
    """The <li> items and JSON-LD mentions for papers given by their links on the page."""
    by_link = {link: (title, venue, year) for link, title, venue, year in pubs}
    missing = [link for link in links if link not in by_link]
    if missing:
        sys.exit("build: topic %s lists papers not on the page: %s" % (key, ", ".join(missing)))
    papers, mentions = [], []
    for link in links:
        title, venue, year = by_link[link]
        papers.append('          <li><a href="%s" target="_blank" rel="noreferrer">%s</a>'
                      '<span class="topic-paper-meta">%s%s</span></li>'
                      % (esc(link), esc(title), esc(venue) + ", " if venue else "", year))
        mentions.append({"@type": "ScholarlyArticle", "name": title, "url": link, "datePublished": str(year)})
    return papers, mentions


def topic_records(topic, lang, dictionary, index, home_html):
    """The grants and IP records listed under "records" in data/topics.json, by their keys in
    data/i18n.json; titles come from there and years from the lists on the home page."""
    lists = []
    for name, heading in (("grants", "h_grants"), ("ip", "h_patents")):
        rows = []
        for key in topic.get("records", {}).get(name, []):
            row = re.search(r'<li>(?:(?!</li>).)*data-i18n="%s"(?:(?!</li>).)*<span class="year">(\d{4})</span></li>' % re.escape(key),
                            home_html, re.S)
            if not row or key not in dictionary:
                sys.exit("build: data/topics.json lists a record that is not on the home page: %s" % key)
            rows.append((int(row.group(1)), '              <li><span class="item-title">%s</span><span class="year">%s</span></li>'
                         % (esc(dictionary[key].rstrip(".。")), row.group(1))))
        if rows:
            rows.sort(key=lambda r: -r[0])
            lists.append((esc(dictionary[heading]), "\n".join(r[1] for r in rows)))
    if not lists:
        return ""
    # One kind only: the section is named after it and its list needs no heading.
    cards = "\n".join('          <div%s>\n%s            <ul class="grant-list">\n%s\n            </ul>\n          </div>'
                      % ((' class="topic-row"', "            <h3>%s</h3>\n" % name, rows) if len(lists) > 1 else ("", "", rows))
                      for name, rows in lists)
    return ('      <section aria-labelledby="records-heading">\n        <h2 id="records-heading">%s</h2>\n'
            '        <div class="topic-rows topic-records">\n%s\n        </div>\n      </section>\n'
            % (esc(index[lang]["records_h"]) if len(lists) > 1 else lists[0][0], cards))


def moved_page(lang, base, path, title):
    """The page left at the old address of a topic. It leads to the new one, which search
    engines read as a permanent move; a "#..." in the address is kept."""
    return ('<!doctype html>\n<html lang="%s">\n  <head>\n    <meta charset="utf-8" />\n    <title>%s</title>\n'
            '    <link rel="canonical" href="%s" />\n    <script>location.replace("/%s" + location.hash);</script>\n'
            '    <meta http-equiv="refresh" content="0; url=/%s" />\n'
            '    <meta name="viewport" content="width=device-width, initial-scale=1" />\n  </head>\n'
            '  <body><p><a href="/%s">%s</a></p></body>\n</html>\n' % (lang, esc(title), base + path, path, path, path, esc(title)))


def cite_dialog(home_html, dictionary):
    """The home page's BibTeX window with its label templates, in the page's language."""
    block = re.search(r'[ \t]*<dialog class="cite-dialog".*?</dialog>', home_html, re.S).group(0)
    return translate_marked_text(block, dictionary)


def number(text, lang):
    """A number written the English way in data/topics.json, in the page's own style."""
    return text.translate(str.maketrans(".,", ",.")) if lang == "id" else text


def topic_results(topic, lang, index, pubs):
    """What stands under "results": bar charts, then notes with limits. Also the source of the method.

    A chart is a table whose cells carry a bar, so it reads the same without the picture.
    """
    t, words = topic[lang], index[lang]
    titles = {link: title for link, title, _venue, _year in pubs}

    def source(link):
        if link not in titles:
            sys.exit("build: data/topics.json cites a paper that is not on the page: %s" % link)
        return '%s <a href="%s" target="_blank" rel="noreferrer">%s</a>' % (
            esc(words["source"]), esc(link), esc(titles[link]))

    # Two charts a row; a wide one, or one that would stand alone, takes the whole row.
    wides = [bool(c.get("wide")) for c in topic["charts"]]
    start = None
    for i, wide in enumerate(wides + [True]):
        if wide and start is not None:
            wides[start] = True
        start = i if not wide and start is None else None
    cards = []
    for i, (chart, text) in enumerate(zip(topic["charts"], t["charts"]), 1):
        sizes = [float(v.replace(",", "")) for v in chart["values"]]
        top = chart.get("max") or max(sizes)
        rows = []
        for j, (value, size, label) in enumerate(zip(chart["values"], sizes, text["labels"])):
            name, sub = label if isinstance(label, list) else (label, "")
            rows.append('              <tr role="row"><th scope="row" role="rowheader">%s%s</th><td role="cell"><span class="bar-row"><span class="bar%s" style="width:%.1f%%">'
                        '</span><span class="bar-value">%s%s</span></span></td></tr>' % (
                            esc(name), " <span>%s</span>" % esc(sub) if sub else "",
                            "" if j in chart["main"] else " bar-other", size / top * 100,
                            number(value, lang), chart.get("unit", "")))
        cards.append('          <section class="topic-card topic-chart%s" aria-labelledby="c%d-heading">\n'
                     '            <h3 id="c%d-heading">%s</h3>\n            <p class="topic-paper-meta">%s</p>\n'
                     '            <table role="table" aria-labelledby="c%d-heading">\n%s\n            </table>\n%s          </section>' % (
                         " is-wide" if wides[i - 1] else "", i, i, esc(text["h"]), esc(text["note"]), i, "\n".join(rows),
                         '            <p class="topic-paper-meta topic-source">%s</p>\n' % source(chart["paper"])
                         if chart["paper"] else ""))
    html = ('        <div class="topic-charts">\n%s\n        </div>\n        <div class="topic-rows">\n'
            '          <section class="topic-row topic-notes" aria-labelledby="notes-heading">\n'
            '            <h3 id="notes-heading">%s</h3>\n            <ul>\n%s\n            </ul>\n          </section>\n        </div>' % (
                "\n".join(cards), esc(words["notes_h"]), "\n".join("              <li>%s</li>" % esc(n) for n in t["notes"])))
    return html, source(topic["method_paper"])


def og_path(key, lang):
    """The preview picture of a research page, made by tools/make_og.py."""
    path = "img/og/%s-%s.jpg" % (key.replace("_", "-"), lang)
    if not os.path.exists(os.path.join(ROOT, path)):
        sys.exit("build: %s is missing; run 'python tools/make_og.py' first" % path)
    return path


def cv_button(home_html, lang, cfg):
    """The home page's CV button, for the CV in the page's language."""
    button = re.search(r'[ \t]*<a class="cv-print".*?</a>', home_html, re.S).group(0)
    button = button.replace("CV-%s.pdf" % SOURCE_LANG, "CV-%s.pdf" % lang)
    button = re.sub(r'(aria-label|title)="[^"]*"', lambda m: '%s="%s"' % (m.group(1), esc(cfg["meta"]["cv_label"])), button)
    return translate_marked_text(button, cfg["dict"])


def keep_together(html):
    """Japanese lines may break inside "COVID-19": hold it together where it stands in Japanese text."""
    jp = "[\u3040-\u30ff\u4e00-\u9fff、。・]"
    parts = re.split(r"(<script.*?</script>|<[^>]*>)", html, flags=re.S)
    html = "".join(x if x.startswith("<") or not re.search(jp, x)
                   else x.replace("COVID-19", '<span class="keep">COVID-19</span>') for x in parts)
    # A card's heading is a flex row (icon, text), so its text has to stay one piece.
    return re.sub(r'(<h2[^>]*><span class="topic-icon">.*?</span>)((?:(?!</h2>).)*class="keep".*?)</h2>',
                  r"\1<span>\2</span></h2>", html)


def topic_page(key, t, paths, lang, base, langs, home_html, main, jsonld, index):
    """The shared page around a topic's <main>: head metadata, menu, footer."""
    cfg = langs[lang]
    head = re.search(r"<head>(.*?)</head>", home_html, re.S).group(1)
    favicon = re.search(r'<link rel="icon" type="image/svg\+xml" href="([^"]+)"', head).group(1)
    stylesheet = re.search(r'<link rel="stylesheet" href="([^"]+)"', head).group(1).lstrip("/")
    script = re.search(r'<script src="([^"]+)"></script>', home_html).group(1).lstrip("/")
    og_image = base + og_path(key, lang)
    jsonld["@graph"][0]["primaryImageOfPage"] = {
        "@type": "ImageObject", "url": og_image, "width": 1200, "height": 630}

    hreflang = "\n".join('    <link rel="alternate" hreflang="%s" href="%s%s" />' % (code, base, p)
                         for code, p in paths.items())
    hreflang += '\n    <link rel="alternate" hreflang="x-default" href="%s%s" />' % (
        base, paths[DEFAULT_LANG])
    switcher = "".join(
        '<a href="/%s" data-lang="%s" hreflang="%s" lang="%s"%s>%s</a>' % (
            p, code, code, code, ' class="active" aria-current="page"' if code == lang else "", code.upper())
        for code, p in paths.items())

    menu = "\n".join('          <li><a href="/%s"%s>%s</a></li>' % (
        path, ' class="is-current" aria-current="page"' if path == paths[lang] else "", esc(name))
        for name, path in cfg["menu"])
    return TOPIC_PAGE.format(
        lang_offer=lang_offer(), menu=menu, skip_link=esc(cfg["dict"]["skip_link"]), org=esc(cfg["dict"]["org_unej"]),
        lang=lang, url=base + paths[lang], home="/" + cfg["path"], locale=cfg["locale"], favicon=favicon,
        hreflang=hreflang, meta_title=esc(t["meta_title"]), description=esc(t["description"]),
        og_image=og_image, og_image_alt=esc(index[lang]["og_alt"].format(title=t["title"])),
        stylesheet="/" + stylesheet, script="/" + script, switcher=switcher,
        jsonld="      " + json.dumps(jsonld, ensure_ascii=False, indent=2).replace("\n", "\n      "),
        nav_label=esc(cfg["meta"]["nav_label"]), home_label=esc(cfg["meta"]["home_label"]),
        cv_button=cv_button(home_html, lang, cfg), language_label=esc(cfg["meta"]["language_label"]),
        theme_label=esc(cfg["meta"]["theme_label"]), main=keep_together(main) if lang == "ja" else main)


def build_topic(key, topics, lang, base, langs, home_html, pubs, orcid, index, graph):
    """One research topic page, generated whole from data/topics.json (no source HTML)."""
    topic = topics[key]
    t = topic[lang]
    cfg = langs[lang]
    url = base + topic["paths"][lang]
    sections = []
    for i, sec in enumerate(t["sections"], 1):
        paras = "\n".join("              <p>%s</p>" % esc(p) for p in sec["p"])
        sections.append('          <section class="topic-row" aria-labelledby="s%d-heading">\n'
                        '            <h3 id="s%d-heading">%s%s</h3>\n            <div>\n%s\n            </div>\n'
                        "          </section>" % (i, i, TOPIC_ICONS[sec["icon"]], esc(sec["h"]), paras))
    stats = "\n".join('          <li><strong>%s</strong><span>%s</span></li>' % (esc(x["n"]), esc(x["label"]))
                       for x in t["stats"])

    papers, mentions = topic_papers(key, topic["papers"], pubs)
    # Indexing labels are written here; script.js adds citations, PDF and Cite to the same row,
    # because the citation counts change weekly without a rebuild.
    details = graph_details(pubs)
    def fields(link):
        names = [a[lang] for a in index["applications"] if link in a["papers"]]
        return '<span class="topic-paper-meta">%s</span>' % esc(index[lang]["applied"].format(names=", ".join(names))) if names else ""

    papers = [item.replace("</li>", fields(link) + '<span class="paper-acts">%s</span></li>' % " ".join(
        '<span class="idx-badge idx-%s">%s</span>' % (label.split()[0].lower(), esc(label))
        for label in details[link].get("i", []))) for item, link in zip(papers, topic["papers"])]

    jsonld = {"@context": "https://schema.org", "@graph": [
        {"@type": "WebPage", "@id": url + "#webpage", "url": url, "name": t["title"],
         "description": t["description"], "inLanguage": lang,
         "isPartOf": {"@id": base + "#website"}, "author": {"@id": orcid},
         "breadcrumb": {"@id": url + "#breadcrumb"},
         "about": [{"@type": "Thing", "name": a["name"],
                    "sameAs": "https://www.wikidata.org/wiki/" + a["wikidata"]} for a in topic["about"]],
         "mentions": mentions},
        {"@type": "BreadcrumbList", "@id": url + "#breadcrumb", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Muhammad Ariful Furqon", "item": base + cfg["path"]},
            {"@type": "ListItem", "position": 2, "name": index[lang]["title"], "item": base + index["paths"][lang]},
            {"@type": "ListItem", "position": 3, "name": t["title"], "item": url}]},
    ]}
    others = "\n".join('          <li><a href="/%s"><span class="topic-icon">%s</span>%s</a></li>' % (
                           other["paths"][lang], TOPIC_ICONS[other["icon"]], esc(other[lang]["title"]))
                       for k, other in ((theme["topic"], topics[theme["topic"]]) for theme in index["themes"])
                       if k != key)
    steps = "\n".join("          <li class=\"topic-row\"><h3>%s</h3><p>%s</p></li>" % (esc(x["h"]), esc(x["p"])) for x in t["method"]["steps"])
    results, method_source = topic_results(topic, lang, index, pubs)
    words = index[lang]
    terms = "\n".join('          <div class="topic-row"><dt>%s</dt><dd>%s</dd></div>' % (esc(x["t"]), esc(x["d"]))
                      for x in t["terms"])
    code, records = topic_code(key, lang, cfg["dict"]), topic_records(topic, lang, cfg["dict"], index, home_html)
    # The contents beside the text; the last two parts are not on every page.
    parts = [("overview", esc(words["overview_h"])), ("method", esc(words["method_h"])), ("results", esc(words["results_h"])),
             ("terms", esc(words["terms_h"])), ("papers", esc(t["papers_h"]))]
    parts += re.findall(r'<h2 id="(code|records)-heading">(.*?)</h2>', code + records)
    toc = "\n".join('            <li><a href="#%s-heading">%s</a></li>' % part for part in parts)
    main = TOPIC_MAIN.format(
        toc_h=esc(words["toc_h"]), toc=toc, overview_h=esc(words["overview_h"]), terms_h=esc(words["terms_h"]), terms=terms,
        method_h=esc("%s%s%s" % (words["method_h"], "：" if lang == "ja" else ": ", t["method"]["h"])), steps=steps,
        method_source=method_source, results_h=esc(words["results_h"]), results=results,
        graph_href="/%s#%s" % (graph["paths"][lang], key), see_topic=esc(graph[lang]["see_topic"]),
        graph_title=esc(graph[lang]["title"]), graph_text=esc(graph[lang]["banner"]), graph_art=GRAPH_BANNER_ART,
        others=others, others_h=esc(index[lang]["others_h"]),
        back_href="/" + index["paths"][lang], back=esc(index[lang]["topic_back"]),
        title=esc(t["title"]), lead=esc(t["lead"]), papers_h=esc(t["papers_h"]),
        sections="\n".join(sections), papers="\n".join(papers),
        code=code, records=records, cite_dialog=cite_dialog(home_html, cfg["dict"]),
        stats=stats, stats_h=esc(t["stats_h"]))
    return topic_page(key, t, topic["paths"], lang, base, langs, home_html, main, jsonld, index)


def build_topic_index(index, topics, lang, base, langs, home_html, pubs, orcid, graph):
    """The list of all research topics; each links to its own page."""
    t = index[lang]
    url = base + index["paths"][lang]
    themes, parts = [], []
    for i, theme in enumerate(index["themes"], 1):
        topic = topics[theme["topic"]]
        papers, mentions = topic_papers(theme["topic"], topic["papers"], pubs)
        count = t["count_one"] if len(papers) == 1 else t["count"].format(n=len(papers))
        href = topic["paths"][lang]
        more = ('          <p class="topic-more"><a href="/%s" aria-label="%s: %s">%s</a></p>\n'
                % (href, esc(t["more"].rstrip(" →")), esc(theme[lang]["h"]), esc(t["more"])))
        part = {"@type": "WebPage", "@id": base + href + "#webpage", "url": base + href,
                "name": theme[lang]["h"], "description": theme[lang]["p"]}
        part["mentions"] = mentions
        parts.append(part)
        # The first topic is the main focus: a card of its own row, with its key figures.
        focus = figures = ""
        if i == 1:
            focus = '          <p class="topic-focus">%s</p>\n' % esc(t["focus"])
            figures = '          <ul class="topic-figures">\n%s\n          </ul>\n' % "\n".join(
                "            <li><strong>%s</strong><span>%s</span></li>" % (esc(x["n"]), esc(x["label"]))
                for x in topic[lang]["stats"])
        themes.append('        <section class="topic-card%s" aria-labelledby="t%d-heading">\n%s'
                      '          <h2 id="t%d-heading"><span class="topic-icon">%s</span><a href="/%s">%s</a></h2>\n'
                      '          <p>%s</p>\n%s%s'
                      '          <details class="topic-details">\n            <summary>%s</summary>\n'
                      '            <ol class="topic-papers">\n%s\n            </ol>\n          </details>\n'
                      "        </section>" % (" is-main" if i == 1 else "", i, focus, i, TOPIC_ICONS[topic["icon"]], href,
                                              esc(theme[lang]["h"]), esc(theme[lang]["p"]), figures, more, esc(count),
                                              "\n".join("    " + p for p in papers)))

    jsonld = {"@context": "https://schema.org", "@graph": [
        {"@type": "CollectionPage", "@id": url + "#webpage", "url": url, "name": t["title"],
         "description": t["description"], "inLanguage": lang,
         "isPartOf": {"@id": base + "#website"}, "author": {"@id": orcid},
         "breadcrumb": {"@id": url + "#breadcrumb"}, "hasPart": parts},
        {"@type": "BreadcrumbList", "@id": url + "#breadcrumb", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Muhammad Ariful Furqon", "item": base + langs[lang]["path"]},
            {"@type": "ListItem", "position": 2, "name": t["title"], "item": url}]},
    ]}
    main = TOPIC_INDEX_MAIN.format(
        title=esc(t["title"]), lead=esc(t["lead"]),
        themes="\n".join(themes),
        graph_href="/" + graph["paths"][lang], graph_link=esc(graph[lang]["home_link"]),
        graph_title=esc(graph[lang]["title"]), graph_text=esc(graph[lang]["banner"]), graph_art=GRAPH_BANNER_ART)
    return topic_page("index", t, index["paths"], lang, base, langs, home_html, main, jsonld, index)


def build_portfolio(page, lang, base, langs, home_html, orcid, index):
    """The portfolio: products that lead to their own pages, from data/portfolio.json."""
    t, url, author = page[lang], base + page["paths"][lang], {"@id": orcid}
    products, works = [], []
    for item in page["products"]:
        words = item[lang]
        source = ""
        if item.get("source"):
            source = '<a href="%s" target="_blank" rel="noreferrer" aria-label="%s: %s">%s</a>' % (
                esc(item["source"]), esc(t["source"]), esc(words["title"]), esc(t["source"]))
        products.append(PRODUCT.format(
            page=esc(item["page"]), image=item["image"], width=item["width"], height=item["height"],
            kind=esc(words["kind"]), title=esc(words["title"]), text=esc(words["text"]), open=esc(words["open"]), source=source,
            points="\n".join("          <li>%s</li>" % esc(x) for x in words["points"])))
        works.append({"@type": item["type"], "name": words["title"], "url": item["page"], "description": words["text"],
                      "image": base + item["image"], "inLanguage": item["languages"], "isAccessibleForFree": True, "author": author})
    jsonld = {"@context": "https://schema.org", "@graph": [
        {"@type": "CollectionPage", "@id": url + "#webpage", "url": url, "name": t["title"],
         "description": t["description"], "inLanguage": lang,
         "isPartOf": {"@id": base + "#website"}, "author": author,
         "breadcrumb": {"@id": url + "#breadcrumb"}, "hasPart": works},
        {"@type": "BreadcrumbList", "@id": url + "#breadcrumb", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Muhammad Ariful Furqon", "item": base + langs[lang]["path"]},
            {"@type": "ListItem", "position": 2, "name": t["title"], "item": url}]},
    ]}
    main = PORTFOLIO_MAIN.format(title=esc(t["title"]), lead=esc(t["lead"]),
                                 products="\n".join(products))
    return topic_page("portfolio", t, page["paths"], lang, base, langs, home_html, main, jsonld, index)


# --------------------------------------------------------------------------- publication graph

def coauthors(pubs, aliases):
    """{publication link: [co-author, ...]} from data/bibtex.json, without the owner.

    One person is often spelled in several ways: the word order is ignored, and
    aliases (data/topics.json) joins the rest. The most common spelling is shown.
    """
    import update_bib
    bibs = json.loads(read("data/bibtex.json"))
    spellings, found = {}, {}
    for link, _title, _venue, _year in pubs:
        keys = []
        try:
            fields = update_bib.parse_bibtex(bibs[link])[1] if link in bibs else {}
        except ValueError:
            fields = {}
        for name in (fields.get("author") or "").split(" and "):
            last, _, first = [x.strip() for x in name.partition(",")]
            words = re.sub(r"\d", "", "%s %s" % (first, last)).split()
            name = " ".join(w for i, w in enumerate(words) if i == 0 or w != words[i - 1])
            name = aliases.get(name, name)
            if not name or ("furqon" in name.lower() and "ariful" in name.lower()):
                continue
            key = tuple(sorted(name.lower().split()))
            spellings.setdefault(key, collections.Counter())[name] += 1
            if key not in keys:
                keys.append(key)
        found[link] = keys
    shown = {k: c.most_common(1)[0][0] for k, c in spellings.items()}
    return {link: [shown[k] for k in keys] for link, keys in found.items()}


# The type of a publication, read from its venue; the same rules as pubKinds in script.js.
PUB_KINDS = [
    ("preprint", r"preprint|arxiv|ssrn|zenodo"),
    ("thesis", r"skripsi|tesis|thesis|disertasi|dissertation"),
    ("service", r"pengabdian|abdi|papuma|community serv|untuk masyarakat|jiter-pm|digital masyarakat"),
    ("conf", r"conference|konferensi|proceeding|prosiding|seminar|symposium|tronshow|workshop"),
]


def graph_details(pubs):
    """{publication link: type, index labels, volume, number, pages, publisher and DOI}, for the
    graph's filters and side panel; empty values are left out."""
    import update_bib
    bibs, index = json.loads(read("data/bibtex.json")), json.loads(read("data/pubindex.json"))
    found = {}
    for link, _title, venue, year in pubs:
        try:
            fields = update_bib.parse_bibtex(bibs[link])[1] if link in bibs else {}
        except ValueError:
            fields = {}
        info, labels = index.get(venue, {}), []
        # A journal Scopus dropped only counts for papers up to its last covered year.
        if info.get("scopus") and not (info.get("scopus_until") and year > info["scopus_until"]):
            labels.append("Scopus" if info["scopus"] == "Scopus" else "Scopus " + info["scopus"])
        if info.get("sinta"):
            labels.append("SINTA %s" % info["sinta"])
        item = {"k": next((k for k, rule in PUB_KINDS if re.search(rule, venue, re.I)), "journal"), "i": labels,
                "vol": fields.get("volume"), "no": fields.get("number"),
                "pp": (fields.get("pages") or "").replace("--", "–"),
                "by": re.sub(r"[{}]", "", fields.get("publisher") or fields.get("school") or ""),
                "doi": fields.get("doi")}
        found[link] = {k: v for k, v in item.items() if v}
    return found


def build_graph(graph, index, topics, lang, base, langs, home_html, pubs, orcid):
    """The publication graph; graph.js draws it from the JSON in the page. The same
    publications follow as a plain list, for readers without the picture."""
    t = graph[lang]
    url = base + graph["paths"][lang]
    # A research topic has the same name here as on its own page.
    graph = {**graph, "groups": [{**g, **{x: topics[g["topic"]][x]["title"] for x in langs}} if "topic" in g else g
                                 for g in graph["groups"]]}
    known = [p[0] for p in pubs]
    members = []
    for group in graph["groups"]:
        links = (topics[group["topic"]]["papers"] if "topic" in group else []) + group.get("papers", [])
        topic_papers("graph/" + group["en"], links, pubs)  # stops the build on an unknown link
        members.append(set(links))
    listed = set().union(*members)
    for group, links in zip(graph["groups"], members):
        if group.get("rest"):
            links.update(link for link in known if link not in listed)
    shown = [(g, m) for g, m in zip(graph["groups"], members) if m]  # an empty "rest" group is left out
    graph, members = {**graph, "groups": [g for g, _ in shown]}, [m for _, m in shown]
    people_of = coauthors(pubs, graph["aliases"])
    people = sorted({n for names in people_of.values() for n in names})
    at = {n: i for i, n in enumerate(people)}
    for method in graph["methods"]:
        topic_papers("graph/" + method["en"], method["papers"], pubs)  # also stops on an unknown link
    # A method becomes a point when it connects papers; a method of one paper is only named.
    methods = [m for m in graph["methods"] if len(m["papers"]) > 1]
    lone = [m for m in graph["methods"] if len(m["papers"]) == 1]
    details = graph_details(pubs)

    data = {
        "topics": [{"name": g[lang], **({"id": g["topic"], "url": "/" + topics[g["topic"]]["paths"][lang]}
                                        if "topic" in g else {})}
                   for g in graph["groups"]],
        "pubs": [{"t": title, "v": venue, "y": year, "u": link,
                  "g": [i for i, links in enumerate(members) if link in links],
                  "a": [at[n] for n in people_of[link]],
                  "m": [i for i, m in enumerate(methods) if link in m["papers"]],
                  "x": [m[lang] for m in lone if link in m["papers"]],
                  **details[link]} for link, title, venue, year in pubs],
        "people": people, "methods": [m[lang] for m in methods], "kinds": t["kinds"], "strings": t["strings"]}
    years = [p[3] for p in pubs]
    numbers = [len(pubs), len(people), len(graph["groups"]), len(graph["methods"]), "%s–%s" % (min(years), max(years))]
    stats = "\n".join("          <li><strong>%s</strong><span>%s</span></li>" % (n, esc(label))
                      for n, label in zip(numbers, t["stats"]))
    legend = "\n".join('              <li><button type="button" aria-describedby="about-%s"><span class="graph-key key-%s"></span>%s</button>'
                       '<span id="about-%s" hidden>%s</span></li>' % (kind, kind, esc(text), kind, esc(about))
                       for kind, text, about in zip(("topic", "pub", "method", "person"), t["legend"], t["legend_about"]))
    groups, mentions = [], []
    for group, links in zip(graph["groups"], members):
        rows = []
        for link in [x for x in known if x in links]:
            item = topic_papers("graph", [link], pubs)[0][0]
            if people_of[link]:
                item = item.replace("</li>", '<span class="topic-paper-meta">%s</span></li>' % esc(
                    t["with"].format(names=", ".join(people_of[link]))))
            used = [m[lang] for m in graph["methods"] if link in m["papers"]]
            if used:
                item = item.replace("</li>", '<span class="topic-paper-meta">%s</span></li>' % esc(
                    t["uses"].format(names=("、" if lang == "ja" else ", ").join(used))))
            rows.append("    " + item)
        if rows:
            n = len(rows)
            count = t["strings"]["paper_one"] if n == 1 else t["strings"]["papers"].format(n=n)
            groups.append('        <details class="topic-details graph-group">\n          <summary><span>%s</span> <span class="graph-count">%s</span></summary>\n'
                          '            <ol class="topic-papers">\n%s\n            </ol>\n        </details>'
                          % (esc(group[lang]), esc(count), "\n".join(rows)))
    mentions = topic_papers("graph", known, pubs)[1]
    jsonld = {"@context": "https://schema.org", "@graph": [
        {"@type": "CollectionPage", "@id": url + "#webpage", "url": url, "name": t["title"],
         "description": t["description"], "inLanguage": lang,
         "isPartOf": {"@id": base + "#website"}, "author": {"@id": orcid},
         "breadcrumb": {"@id": url + "#breadcrumb"}, "mentions": mentions},
        {"@type": "BreadcrumbList", "@id": url + "#breadcrumb", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Muhammad Ariful Furqon", "item": base + langs[lang]["path"]},
            {"@type": "ListItem", "position": 2, "name": t["title"], "item": url}]},
    ]}
    span = range(min(years), max(years) + 1)
    options = lambda order, chosen: "".join('<option value="%d"%s>%d</option>' % (
        y, " selected" if y == chosen else "", y) for y in order)
    kinds_used = {d["k"] for d in details.values()}
    main = GRAPH_MAIN.format(
        kind_options="".join('<option value="%s">%s</option>' % ("" if k == "all" else k, esc(name))
                             for k, name in t["kinds"].items() if k == "all" or k in kinds_used),
        from_options=options(span, min(years)), to_options=options(reversed(span), max(years)),
        stats=stats, legend=legend, groups="\n".join(groups),
        data=json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"),
        version=hashlib.md5(read("assets/graph.js").encode("utf-8")).hexdigest()[:8],
        **{k: esc(t[k]) for k in ("title", "lead", "stats_h", "graph_h", "noscript", "search", "show_people", "show_methods",
                                  "full", "exit_full", "kind_l", "index_l", "from_l", "to_l", "f_index", "f_years", "f_clear",
                                  "zoom_in", "zoom_out", "reset", "aria", "tips", "tips_touch", "list_h", "note")})
    return topic_page("graph", t, graph["paths"], lang, base, langs, home_html, main, jsonld, index)


# --------------------------------------------------------------------------- publications JSON-LD

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def sync_publications_jsonld():
    """Rebuild the JSON-LD ItemList in id/index.html from the visible publication list.

    The list on the page is the source of truth; data/bibtex.json (tools/update_bib.py)
    adds the full author list, DOI, month and publisher, and data/pubindex.json
    (tools/update_index.py) the journal's ISSNs. Co-authors are named, the owner is
    the Person node itself (his ORCID @id), which ties the graph together.
    """
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import update_bib  # page parsing and the BibTeX parser

    html = read(SOURCE)
    try:
        bibs = json.loads(read("data/bibtex.json"))
    except (IOError, OSError, ValueError):
        bibs = {}
    try:
        index = json.loads(read("data/pubindex.json"))
    except (IOError, OSError, ValueError):
        index = {}
    graph_start = html.index('<script type="application/ld+json">')
    orcid = re.search(r'"@type": "Person",\s*"@id": "([^"]+)"', html[graph_start:]).group(1)

    items = []
    for pos, (link, title, venue, year) in enumerate(update_bib.page_pubs(), 1):
        kind, fields = "misc", {}
        if link in bibs:
            try:
                kind, fields = update_bib.parse_bibtex(bibs[link])
            except ValueError:
                pass
        authors = []
        for name in (fields.get("author") or "").split(" and "):
            name = name.strip()
            if not name:
                continue
            if "," in name:
                last, first = [x.strip() for x in name.split(",", 1)]
                name = ("%s %s" % (first, last)).strip()
            if "furqon" in name.lower() and "ariful" in name.lower():
                authors.append({"@id": orcid})
            else:
                authors.append({"@type": "Person", "name": name})
        if not authors:
            authors = [{"@id": orcid}]

        is_thesis = kind in ("mastersthesis", "phdthesis") or re.search(r"skripsi|tesis", venue, re.I)
        item = {"@type": "Thesis" if is_thesis else "ScholarlyArticle", "name": title, "url": link,
                "author": authors if len(authors) > 1 else authors[0]}
        month = MONTHS.get((fields.get("month") or "")[:3].lower())
        item["datePublished"] = "%d-%02d" % (year, month) if month else str(year)
        if venue and not is_thesis:
            container = {"@type": "Periodical" if kind == "article" or index.get(venue, {}).get("issn")
                         and kind != "inproceedings" else "CreativeWork", "name": venue}
            issns = index.get(venue, {}).get("issn")
            if issns and container["@type"] == "Periodical":
                container["issn"] = issns if len(issns) > 1 else issns[0]
            item["isPartOf"] = container
        if is_thesis and fields.get("school"):
            item["sourceOrganization"] = {"@type": "CollegeOrUniversity", "name": fields["school"]}
        if fields.get("publisher"):
            item["publisher"] = {"@type": "Organization", "name": fields["publisher"]}
        doi = fields.get("doi")
        if doi:
            item["identifier"] = {"@type": "PropertyValue", "propertyID": "DOI", "value": doi}
            if item["url"] != "https://doi.org/" + doi:
                item["sameAs"] = "https://doi.org/" + doi
        items.append({"@type": "ListItem", "position": pos, "item": item})

    key = '"itemListElement": '
    at = html.index(key, graph_start) + len(key)
    indent = html[html.rindex("\n", 0, at) + 1:at - len(key)]
    _old, stop = json.JSONDecoder().raw_decode(html, at)
    body = json.dumps(items, ensure_ascii=False, indent=2).replace("\n", "\n" + indent)
    new = html[:at] + body + html[stop:]
    new = re.sub(r'"numberOfItems": \d+', '"numberOfItems": %d' % len(items), new, count=1)
    if new != html:
        write(SOURCE, new)
        print("synced publication JSON-LD (%d items)" % len(items))


def sync_topic_cards(html, home_topics):
    """Write the topic cards into id/index.html, between their two marker comments."""
    cards = "\n".join(
        '          <li><span class="topic-icon" aria-hidden="true">%s</span>'
        '<h3><a href="/%s" data-i18n="topic_%s_h">%s</a></h3><p data-i18n="topic_%s_p">%s</p></li>' % (
            TOPIC_ICONS[topic["icon"]], topic["paths"][SOURCE_LANG], key, esc(theme[SOURCE_LANG]["h"]),
            key, esc(theme[SOURCE_LANG]["p"])) for key, theme, topic in home_topics)
    return sync_block(html, "topic cards", '        <ul class="home-topics">\n%s\n        </ul>' % cards)


def code_card(repo, lang, words):
    """One repository of data/code.json as a card."""
    key = "code_" + re.sub(r"\W+", "_", repo["name"].lower())
    tag = "code_kind_" + repo["kind"]
    foot = '<span class="code-kind" data-i18n="%s">%s</span>' % (tag, esc(words[tag]))
    if repo["license"]:
        foot += '<span>%s</span>' % esc(repo["license"])
    if repo.get("more"):
        what, url = repo["more"]
        foot += '<a href="%s" target="_blank" rel="noreferrer" data-i18n="code_more_%s">%s</a>' % (
            esc(url), what, esc(words["code_more_" + what]))
    return ('          <li><span class="topic-icon" aria-hidden="true">%s</span>'
            '<h3><a href="https://github.com/Ariful-Furqon/%s" target="_blank" rel="noreferrer">%s</a></h3>'
            '<p data-i18n="%s">%s</p><div class="code-foot">%s</div></li>' % (
                TOPIC_ICONS.get(repo["icon"]) or '<svg viewBox="0 0 24 24" aria-hidden="true">%s</svg>' % ART_ICONS[repo["icon"]],
                repo["repo"], esc(repo["name"]), key, esc(repo[lang]), foot))


def code_repos():
    return json.loads(read("data/code.json"))["repos"]


def topic_code(key, lang, words):
    """The section with the repositories that belong to a topic, or nothing."""
    cards = [code_card(repo, lang, words) for repo in code_repos() if repo.get("topic") == key]
    if not cards:
        return ""
    return ('      <section class="topic-code" aria-labelledby="code-heading">\n        <h2 id="code-heading">%s</h2>\n'
            '        <ul class="home-topics code-list%s">\n%s\n        </ul>\n      </section>\n'
            % (esc(words["h_code"]), " is-one" if len(cards) == 1 else "", "\n".join(cards)))


def sync_code_cards(html, langs):
    """Write the repository cards into id/index.html, and their text into each language's dictionary."""
    repos = [repo for repo in code_repos() if repo.get("home", True)]
    for repo in repos:
        key = "code_" + re.sub(r"\W+", "_", repo["name"].lower())
        for lang, cfg in langs.items():
            cfg["dict"][key] = repo[lang]
    cards = "\n".join(code_card(repo, SOURCE_LANG, langs[SOURCE_LANG]["dict"]) for repo in repos)
    return sync_block(html, "code cards", '        <ul class="home-topics code-list">\n%s\n        </ul>' % cards)


def sync_theses(html, langs):
    """Write the supervised theses into id/index.html, and their text into each language's dictionary."""
    rows = []
    for n, item in enumerate(json.loads(read("data/theses.json"))["theses"], 1):
        for lang, cfg in langs.items():
            cfg["dict"]["thesis_%d" % n] = item[lang] + ("。" if lang == "ja" else ".")
        words = langs[SOURCE_LANG]["dict"]
        role = "sup_" + item["role"]
        rows.append('          <li><span class="item-title"><span data-i18n="thesis_%d">%s</span> '
                    '<span class="kind" data-i18n="%s">%s</span></span><span class="year">%d</span></li>' % (
                        n, esc(words["thesis_%d" % n]), role, esc(words[role]), item["year"]))
    return sync_block(html, "theses", '        <ol class="grant-list">\n%s\n        </ol>' % "\n".join(rows))


def sync_hero(html, words):
    """Write the drawing and the numbers of the home page's hero into id/index.html. The numbers
    are counted from the page itself; citations and h-index come from its Google Scholar line."""
    import update_bib
    h, cites = re.search(r"h-index (\d+) · i10-index \d+ · (\d+) <span", html).groups()
    grants = html[html.index('<section id="grants"'):html.index('<section id="patents"')].count('class="item-title"')
    stats = [(len(update_bib.page_pubs()), "stat_pubs"), (cites, "stat_cites"), (h, "stat_h"), (grants, "stat_grants")]
    rows = "\n".join('          <li><strong>%s</strong><span data-i18n="%s">%s</span></li>' % (n, key, esc(words[key]))
                     for n, key in stats)
    return sync_block(html, "hero extras", '%s\n        <ul class="hero-stats">\n%s\n        </ul>' % (
        HOME_ART, rows))


def lang_offer():
    """lang-offer.js as an inline script. It has to run before the page is first painted, so it
    cannot be a separate file; the comments stay in the source."""
    code = "\n".join(line for line in read("assets/lang-offer.js").splitlines() if not line.lstrip().startswith("//"))
    return "    <script>\n%s\n    </script>" % code.strip()


def sync_block(html, name, body):
    """Replace what stands between the comments "name: ..." and "/name" in id/index.html."""
    block = re.compile(r"(<!-- %s: [^>]*-->\n).*?( *<!-- /%s -->)" % (name, name), re.S)
    if len(block.findall(html)) != 1:
        sys.exit("build: id/index.html needs one pair of %s comments" % name)
    new = block.sub(lambda m: m.group(1) + body + "\n" + m.group(2), html)
    if new != html:
        write(SOURCE, new)
        print("synced %s" % name)
    return new


def sync_authors(html):
    """Write the authors from data/bibtex.json under each title of the publication list in id/index.html."""
    import update_bib
    bibs = json.loads(read("data/bibtex.json"))
    start, end = update_bib.U.pub_region(html)

    def line(m):
        bib = bibs.get(html_unescape(m.group(2)))
        field = update_bib.parse_bibtex(bib)[1].get("author") if bib else None
        return m.group(1) + (' <span class="authors">%s</span>' % update_bib.people(field) if field else "")
    region = re.sub(r'(<li><a href="([^"]*)"[^>]*>.*?</a>\.)(?: <span class="authors">.*?</span>)?',
                    line, html[start:end])
    new = html[:start] + region + html[end:]
    if new != html:
        write(SOURCE, new)
        print("synced authors")
    return new


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stamp-date", action="store_true",
                    help="set dateModified/lastmod to today before building")
    args = ap.parse_args()

    if args.stamp_date:
        stamp_date(datetime.date.today().isoformat())

    sync_publications_jsonld()

    config = json.loads(read("data/i18n.json"))
    base, langs = config["base"], config["languages"]
    source = read(SOURCE)
    topics = {k: v for k, v in json.loads(read("data/topics.json")).items() if not k.startswith("_")}
    index = topics.pop("index")
    graph = topics.pop("graph")
    moved = topics.pop("moved")
    portfolio = json.loads(read("data/portfolio.json"))

    # The topic cards under "Research Interests" come from data/topics.json; each language gets its own
    # text and the address of the topic page in the same language.
    home_topics = [(theme["topic"], theme, topics[theme["topic"]]) for theme in index["themes"]]
    for key, theme, _topic in home_topics:
        for lang, cfg in langs.items():
            cfg["dict"]["topic_%s_h" % key] = theme[lang]["h"]
            cfg["dict"]["topic_%s_p" % key] = theme[lang]["p"]
    source = sync_topic_cards(source, home_topics)
    source = sync_code_cards(source, langs)
    source = sync_theses(source, langs)
    source = sync_hero(source, langs[SOURCE_LANG]["dict"])
    source = sync_block(source, "language offer", lang_offer())
    source = sync_authors(source)

    singles = [("topic_index_link", index), ("graph_link", graph), ("portfolio_link", portfolio)]
    for name, page in singles:
        for lang, cfg in langs.items():
            cfg["dict"][name] = page[lang]["home_link"]
            if page is portfolio:
                cfg["dict"]["hero_portfolio"] = page[lang]["title"]
        link = '<a href="/%s" data-i18n="%s">%s</a>' % (
            page["paths"][SOURCE_LANG], name, esc(page[SOURCE_LANG]["home_link"]))
        if link not in source:
            sys.exit("build: id/index.html should contain\n  %s" % link)

    # The Indonesian text lives in both files; they must not drift apart.
    visible = re.sub(r"<!--.*?-->", "", source, flags=re.S)
    for key, text in re.findall(r'data-i18n="([^"]+)"[^>]*>([^<]*)<', visible):
        if html_unescape(text) != langs[SOURCE_LANG]["dict"].get(key):
            sys.exit("build: %s differs between id/index.html and data/i18n.json:\n  %s\n  %s"
                     % (key, text, langs[SOURCE_LANG]["dict"].get(key)))

    for lang, cfg in langs.items():
        if lang == SOURCE_LANG:
            continue
        html = build(lang, cfg, source, base, langs)
        for key, _theme, topic in home_topics:
            html = replace_once(html, 'href="/%s"' % topic["paths"][SOURCE_LANG],
                                'href="/%s"' % topic["paths"][lang], "link to topic %s" % key)
        for name, page in singles:
            # More than one link may lead there; the check on id/index.html above makes sure there is one.
            html = html.replace('href="/%s"' % page["paths"][SOURCE_LANG], 'href="/%s"' % page["paths"][lang])
        out = os.path.join(cfg["path"], "index.html").replace("\\", "/")
        if lang == "ja":
            head, body = html.split("<body", 1)
            html = head + "<body" + keep_together(body)
        write(out, html)
        print("built %s" % out)

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import update_bib
    pubs = update_bib.page_pubs()
    orcid = re.search(r'"@type": "Person",\s*"@id": "([^"]+)"', source).group(1)
    for lang, cfg in langs.items():
        cfg["menu"] = [(page[lang]["title"], page["paths"][lang]) for page in (index, graph, portfolio)]
    pages = {}
    for key, topic in topics.items():
        for lang in langs:
            pages[topic["paths"][lang]] = build_topic(
                key, topics, lang, base, langs, source, pubs, orcid, index, graph)

    for lang in langs:
        pages[index["paths"][lang]] = build_topic_index(
            index, topics, lang, base, langs, source, pubs, orcid, graph)
        pages[graph["paths"][lang]] = build_graph(
            graph, index, topics, lang, base, langs, source, pubs, orcid)
        pages[portfolio["paths"][lang]] = build_portfolio(portfolio, lang, base, langs, source, orcid, index)

    # The home pages carry id/index.html's dateModified; topic pages the day they last changed.
    lastmod = DATE_MODIFIED.search(source)
    if not lastmod:
        sys.exit("build: no dateModified found in id/index.html")
    topic_dates = topic_lastmods(pages, base, lastmod.group(2)[:10])
    for path, html in pages.items():
        write(path + "index.html", html)
        print("built %sindex.html" % path)

    for old in moved.values():
        to = graph if old["to"] == "graph" else topics[old["to"]]
        for lang in langs:
            write(old["paths"][lang] + "index.html", moved_page(lang, base, to["paths"][lang], to[lang]["title"]))

    # The English home page was at /en/ until January 2027.
    write("en/index.html", moved_page("en", base, langs["en"]["path"], langs["en"]["meta"]["title"]))

    # The 404 page is written by hand; only its stylesheet version follows the site.
    stylesheet = re.search(r'href="/(assets/style\.css\?v=\d+)"', source).group(1)
    write("404.html", re.sub(r'href="/assets/style\.css\?v=\d+"', 'href="/%s"' % stylesheet, read("404.html")))

    # The sitemap points image search at the portrait, not the social share card.
    image = re.search(r'"image": "([^"]+)"', source).group(1)
    write("sitemap.xml", build_sitemap(base, langs, lastmod.group(2)[:10], image,
                                       {"index": index, "graph": graph, "portfolio": portfolio, **topics}, topic_dates))
    print("built sitemap.xml")


if __name__ == "__main__":
    main()
