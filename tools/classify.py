"""Give a new publication its topic and methods on the publication graph.

tools/update_pubs.py calls this for every publication it adds. The topic is read from
the words of the title (community service from the venue) and the methods from the names
already listed in data/topics.json. A title that fits no topic stays in "Others". The
result is written to data/topics.json, and the pull request says what was chosen so that
it can be corrected before merging.

    python tools/classify.py            # compare the rules with the topics set by hand
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build import PUB_KINDS, read  # noqa: E402

TOPICS_JSON = "data/topics.json"

# The first rule that matches decides, so the narrow topics come before the broad ones.
TOPIC_RULES = [
    ("games", r"\bgames?\b|permainan|gamification|gamifikasi"),
    ("knowledge_graph", r"knowledge (graph|base|representation)|\bgraph(?!s? (neural|convolution|attention))(?<!agri-graph)|\bgraf\b|ontolog|semantic (web|bayesian)|web semantik"
                        r"|link prediction"),
    ("nlp", r"sentimen|hoax|hoaks|fake news|\btexts?\b|\bteks\b|language (model|processing)|bahasa alami|\bNLP\b|\bLLMs?\b|\w*BERT\b"
            r"|bidirectional encoder|chatbot|virtual assistant|asisten virtual|question answering|named entity|summari[sz]ation|translation"),
    ("forecasting", r"forecast|peramalan|meramal|time series|deret waktu|\bS?ARIMA|holt-winters"
                    r"|(prediksi|prediction of|predicting) (the )?(harga|penjualan|prices?|sales|inflasi|inflation|demand|permintaan)"),
    ("machine_learning", r"machine learning|deep learning|pembelajaran mesin|classif|klasifikasi|cluster|klaster|neural network"
                         r"|jaringan s[y]?araf|predict|prediksi|data analysis|analisis data|data mining|segmentasi|segmentation|detection|deteksi"
                         r"|recognition|pengenalan (citra|pola|wajah)|feature selection|seleksi fitur|visuali[sz]ation"),
]

# Other ways a listed method is written in titles; the key is its English name in topics.json.
METHOD_WORDS = {
    "GNN": r"graph (neural|convolutional|attention) networks?|\bGCN\b|\bGAT\b",
    "CNN": r"convolutional neural networks?|\bCNNs?\b",
    "Artificial neural network": r"artificial neural networks?|jaringan s[y]?araf tiruan",
    "Exponential smoothing": r"exponential smoothing|holt-winters",
    "ARIMA": r"\bS?ARIMA\b",
    "Sentiment analysis": r"sentiment analysis|analisis sentimen",
    "SVM": r"support vector machines?|\bSVM\b",
    "Systematic literature review": r"systematic (literature )?review|(tinjauan|kajian|ulasan) literatur sistematis",
    "Web crawling": r"(data|web) (crawling|scraping)|crawling data",
    "GraphRAG": r"\bgraph ?rag\b|graph retrieval[- ]augmented",
    "Support vector regression": r"support vector regression|\bSVR\b",
    "LSTM": r"long short[- ]term memory|\b(Bi-?)?LSTM\b",
}


def method_rule(method):
    """A pattern for one method: its own names, plus the spellings above."""
    names = {method["en"], method["id"]}
    words = [r"\b%s(?:e?s)?\b" % re.escape(n).replace(r"\-", "[- ]").replace(r"\ ", "[- ]") for n in names]
    return "|".join(words + ([METHOD_WORDS[method["en"]]] if method["en"] in METHOD_WORDS else []))


def topic_of(title, venue):
    """A topic key, "service" for community service, or None when no rule fits."""
    if re.search(dict(PUB_KINDS)["service"], venue or "", re.I):
        return "service"
    return next((key for key, rule in TOPIC_RULES if re.search(rule, title, re.I)), None)


def methods_of(title, methods):
    return [m for m in methods if re.search(method_rule(m), title, re.I)]


def service_group(topics):
    return next(g for g in topics["graph"]["groups"] if "topic" not in g and not g.get("rest"))


def add(topics, link, title, venue, year, years):
    """File one publication in the topics dict; returns (topic name or None, [method name, ...]).

    years is {publication link: year}, used to keep each list newest first.
    """
    def insert(papers):
        if link not in papers:
            papers.insert(next((i for i, p in enumerate(papers) if years.get(p, 0) <= year), len(papers)), link)

    key, name = topic_of(title, venue), None
    if key == "service":
        group = service_group(topics)
        insert(group["papers"])
        name = group["en"]
    elif key:
        insert(topics[key]["papers"])
        name = topics[key]["en"]["title"]
    found = methods_of(title, topics["graph"]["methods"])
    for method in found:
        insert(method["papers"])
    return name, [m["en"] for m in found]


def main():
    import update_bib
    sys.stdout.reconfigure(encoding="utf-8")
    topics, right, extra = json.loads(read(TOPICS_JSON)), 0, 0
    pubs = update_bib.page_pubs()
    groups = {"service": service_group(topics)["papers"]}
    groups.update((k, topics[k]["papers"]) for k, _ in TOPIC_RULES)
    for link, title, venue, _year in pubs:
        real, guess = [k for k, papers in groups.items() if link in papers], topic_of(title, venue)
        if guess in real or not (guess or real):
            right += 1
        else:
            print("topic: %s, by hand: %s | %s" % (guess, ", ".join(real) or "others", title))
        for m in methods_of(title, topics["graph"]["methods"]):
            if link not in m["papers"]:
                extra += 1
                print("method not listed by hand: %s | %s" % (m["en"], title))
    print("%d of %d topics as set by hand, %d extra methods" % (right, len(pubs), extra))


if __name__ == "__main__":
    main()
