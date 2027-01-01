"""Write QuickStatements (v1) commands that add the owner's DOI papers to Wikidata.

    python tools/wikidata_qs.py local/wikidata-papers.txt

Paste the file into https://quickstatements.toolforge.org (New batch, Import V1).
Each paper gets: title, type (article / conference paper / preprint), DOI,
publication date, language, journal (when Wikidata knows its ISSN), and authors
in order, with the owner linked to his item and co-authors as name strings.
Papers whose DOI is already on Wikidata, or not registered yet, are skipped, so
it is safe to rerun (wait a day after an upload: the search index lags a little).
"""
import json, re, sys, time, urllib.error, urllib.request, urllib.parse
ME = "Q142761096"  # the owner's Wikidata item
d = json.load(open("data/bibtex.json", encoding="utf-8"))
idx = json.load(open("data/pubindex.json", encoding="utf-8"))
MON = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
ID_WORDS = set("dan yang untuk dengan pada di sistem berbasis menggunakan analisis penerapan metode pengembangan terhadap dalam pelatihan masyarakat aplikasi klasifikasi deteksi prediksi berdasarkan melalui desa peningkatan pemberdayaan menganalisis keterbukaan".split())

def fields(entry):
    return {m.group(1).lower(): m.group(2).strip() for m in re.finditer(r"^\s*(\w+)\s*=\s*\{(.*)\},?\s*$", entry, re.M)}

def sparql(q):
    r = urllib.request.Request("https://query.wikidata.org/sparql?format=json&query=" + urllib.parse.quote(q),
                               headers={"User-Agent": "site-seo-check/1.0"})
    return json.load(urllib.request.urlopen(r, timeout=60))["results"]["bindings"]

issn_of = {v: i.get("issn") or [] for v, i in idx.items()}
all_issn = sorted({x for l in issn_of.values() for x in l})
journal = {}
for b in sparql("SELECT ?j ?issn WHERE { VALUES ?issn {%s} ?j wdt:P236 ?issn }" % " ".join('"%s"' % x for x in all_issn)):
    journal[b["issn"]["value"]] = b["j"]["value"].rsplit("/", 1)[1]

def q(s):
    return '"' + s.replace('"', "'") + '"'

dois = sorted({fields(e)["doi"].upper() for e in d.values() if "doi" in fields(e)})

def get(url):
    r = urllib.request.Request(url, headers={"User-Agent": "site-seo-check/1.0"})
    for left in (3, 2, 1, 0):
        try:
            answer = json.load(urllib.request.urlopen(r, timeout=60))
            if answer.get("error", {}).get("code") != "cirrussearch-too-busy-error": break
            wait = 10
        except urllib.error.HTTPError as e:
            if e.code != 429 or not left: raise
            wait = min(int(e.headers.get("Retry-After") or 10), 60)
        if left: time.sleep(wait)
    if "error" in answer: sys.exit("Request failed: %s" % answer["error"])
    return answer

# The query service no longer holds scholarly articles, so look the DOIs up with the search API.
API = "https://www.wikidata.org/w/api.php?format=json&"
def dois_of(search):
    """DOIs of every item that the search finds."""
    found, offset = set(), 0
    while offset is not None:
        page = get(API + urllib.parse.urlencode({"action": "query", "list": "search", "srlimit": 50,
                                                 "sroffset": offset, "srsearch": search}))
        ids = [h["title"] for h in page["query"]["search"]]
        if ids:
            items = get(API + urllib.parse.urlencode({"action": "wbgetentities", "props": "claims", "ids": "|".join(ids)}))
            found |= {c["mainsnak"]["datavalue"]["value"].upper() for e in items["entities"].values()
                      for c in e.get("claims", {}).get("P356", []) if "datavalue" in c["mainsnak"]}
        offset = page.get("continue", {}).get("sroffset")
    return found

def registered(doi):
    try:
        return get("https://doi.org/api/handles/" + urllib.parse.quote(doi))["responseCode"] == 1
    except urllib.error.HTTPError as e:
        if e.code == 404: return False
        raise

known = dois_of("haswbstatement:P50=" + ME)
rest = [x for x in dois if x not in known]  # perhaps added by someone else, without the link to the owner
for i in range(0, len(rest), 10):
    known |= dois_of("haswbstatement:" + "|".join("P356=" + x for x in rest[i:i + 10]))
unregistered = {x for x in dois if x not in known and not registered(x)}

out, skipped, rows = [], [], []
for link, entry in d.items():
    f = fields(entry)
    kind = re.match(r"@(\w+)", entry).group(1)
    if "doi" not in f or kind == "mastersthesis" or f["doi"].upper() in known | unregistered:
        skipped.append(f.get("title", link)[:60]); continue
    title = re.sub(r"[{}]", "", f["title"])
    lang = "id" if len(ID_WORDS & set(re.findall(r"[a-z]+", title.lower()))) >= 1 else "en"
    venue = re.sub(r"[{}]", "", f.get("journal") or f.get("booktitle") or "")
    year = f.get("year", "")
    mon = MON.get(f.get("month", "")[:3].lower())
    date = "+%s-%02d-00T00:00:00Z/10" % (year, mon) if mon else "+%s-00-00T00:00:00Z/9" % year
    if kind == "misc":
        p31, desc = "Q580922", "preprint published in %s" % year
    elif kind == "inproceedings":
        p31, desc = "Q23927052", "conference paper published in %s" % year
    else:
        p31, desc = "Q13442814", "scholarly article published in %s" % year
    authors = [a.strip() for a in f.get("author", "").split(" and ") if a.strip()]
    lines = ["CREATE", "LAST\tLen\t" + q(title[:250]), "LAST\tDen\t" + q(desc),
             "LAST\tP31\t" + p31, "LAST\tP1476\t%s:%s" % (lang, q(title)),
             "LAST\tP356\t" + q(f["doi"].upper()), "LAST\tP577\t" + date,
             "LAST\tP407\t" + ("Q9240" if lang == "id" else "Q1860")]
    jq = next((journal[x] for x in issn_of.get(venue, []) if x in journal), None)
    if jq: lines.append("LAST\tP1433\t" + jq)
    for i, a in enumerate(authors, 1):
        if a == "Furqon, Muhammad Ariful":
            lines.append("LAST\tP50\t%s\tP1545\t\"%d\"\tP1932\t%s" % (ME, i, q("Muhammad Ariful Furqon")))
        else:
            fam, _, giv = a.partition(", ")
            name = (giv + " " + fam).strip() if giv else fam
            lines.append("LAST\tP2093\t%s\tP1545\t\"%d\"" % (q(name), i))
    out.append("\n".join(lines))
    rows.append((year, title[:70], venue[:40], jq))
open(sys.argv[1], "w", encoding="utf-8").write("\n".join(out) + "\n")
print(len(out), "items;", len(skipped), "skipped:", skipped)
print("DOIs not registered yet:", sorted(unregistered))
print("journals found on Wikidata:", sum(1 for r in rows if r[3]), "of", len(rows))
