# ariful-furqon.github.io

Personal academic website of Muhammad Ariful Furqon, lecturer in Informatics at Universitas Jember and PhD student at the Japan Advanced Institute of Science and Technology (JAIST).

**Live site:** https://ariful-furqon.github.io/ (English) · [Bahasa Indonesia](https://ariful-furqon.github.io/id/) · [日本語](https://ariful-furqon.github.io/ja/)

A static site on GitHub Pages: plain HTML, CSS and JavaScript, with a few Python scripts that generate the translated and research pages.

## Structure

| Path | Contents | Edit by hand? |
|---|---|---|
| `id/index.html` | Home page in Indonesian, the source for the other languages | Yes |
| `index.html` | Home page in English | No, generated |
| `data/i18n.json` | Text of the home page in three languages | Yes |
| `data/topics.json` | Text of the research topic pages and the publication graph | Yes |
| `data/code.json` | Repositories under "Data and Code" | Yes |
| `data/theses.json` | Supervised theses on the home page, without student names | Yes |
| `data/portfolio.json` | Products on the portfolio page | Yes |
| `data/pubs-ignore.txt` | Titles the weekly update must never add | Yes |
| `data/` (other files) | BibTeX, citation counts and indexing labels | Updated by `tools/` |
| `assets/` | Stylesheet, scripts and fonts | Yes |
| `img/` | Portrait and product pictures; `icons/` for the app icons, `logos/` for the profile links | Yes |
| `img/og/` | Link previews | No, generated |
| `riset/`, `graf-publikasi/`, `portofolio/` | Research topics, publication graph and portfolio in Indonesian | No, generated |
| `en/`, `ja/`, `sitemap.xml` | Other pages in English, all pages in Japanese (`en/` itself leads to the English home page) | No, generated |
| `cv/` | CV as PDF in three languages | No, generated |
| `tools/` | Python scripts that build and update the site | Yes |
| `local/` | Downloads and one-off output, not in the repository | |

The folders with pages are the public addresses of the site, so they keep their names. Old addresses (such as `riset/kesehatan/`) lead to the new ones; they are listed under `moved` in `data/topics.json`.

`404.html`, `robots.txt`, `favicon.ico`, `site.webmanifest` and the two verification files (`google….html` for Search Console, `<32 characters>.txt` for IndexNow) have to stay in the top folder.

## Making a change

1. Edit `id/index.html` or a file in `data/`.
2. Rebuild:

   ```
   python tools/make_og.py              # link preview pictures (needs Chrome and Pillow)
   python tools/build.py --stamp-date   # pages and sitemap
   python tools/make_cv.py              # CV PDFs (needs Chrome)
   ```

3. Commit everything, including the generated files. A check on GitHub fails if they are out of date.

After a change to `assets/style.css` or `assets/script.js`, raise the `?v=` number in `id/index.html` so browsers fetch the new file.

## Automatic updates

- **Every Monday:** citation counts are refreshed, new publications are proposed in a pull request (with a topic and methods for the publication graph, chosen from the title), and broken links are reported in an issue.
- **After every deployment:** changed pages are reported to Bing and other search engines through IndexNow.

## License

See [LICENSE](LICENSE). The fonts have their own licenses in `assets/fonts/`.
