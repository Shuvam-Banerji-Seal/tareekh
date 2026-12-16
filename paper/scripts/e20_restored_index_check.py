"""Would any story restored by flag_nonarticle_rows.py --restore-one-story (1 November
2026, after the retrieval index was built) have entered a BM25 run's top 30? Scores each
restored canonical English story against every topic query, both forms, with the
index's own statistics (BM25 k1 0.9, b 0.4, calibrated against the searcher's score of
its top hit), and writes data/ecir/checks_restored_bm25.json.

Runs in .venv-pyserini, like e16_pyserini.py (JAVA_HOME at its JDK, OPENAI_API_KEY set
to any value)."""
import collections
import json
import math
import os
import sqlite3
import sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from e16_pyserini import INDEX, TOPICS, strip_dates
from pyserini.search.lucene import LuceneSearcher
from pyserini.index.lucene import LuceneIndexReader
from pyserini.analysis import Analyzer, get_lucene_analyzer
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
conn = sqlite3.connect(f"file:{ROOT}/data/news.db?mode=ro", uri=True)
restored = {a for (a,) in conn.execute("SELECT article_id FROM provenance WHERE parser_version='flag_nonarticle_rows/one_story'")}
q = ",".join(map(str, restored))
docs = {a: f"{t or ''}\n{b or ''}" for a, t, b in conn.execute(
    f"""SELECT article_id, title, body_text FROM articles WHERE article_id IN ({q})
        AND is_complete = 1 AND duplicate_of IS NULL AND language = 'en'""")}
print("restored canonical English stories:", len(docs))
an = Analyzer(get_lucene_analyzer())
reader = LuceneIndexReader(INDEX)
st = reader.stats()
N, avgdl = st["documents"], st["total_terms"] / st["documents"]
k1, b = 0.9, 0.4
dfc = {}
def df(t):
    if t not in dfc:
        dfc[t] = reader.get_term_counts(t, analyzer=None)[0] or 0
    return dfc[t]
def score(qterms, text, plus1):
    toks = an.analyze(text); tf = collections.Counter(toks); dl = len(toks); s = 0.0
    for t in qterms:
        if tf[t] and df(t):
            idf = math.log(1 + (N - df(t) + 0.5) / (df(t) + 0.5))
            s += idf * tf[t] * ((k1 + 1) if plus1 else 1) / (tf[t] + k1 * (1 - b + b * dl / avgdl))
    return s
topics = json.load(open(TOPICS))
queries = {"td": {t["id"]: t["title"] + " " + t["description"] for t in topics},
           "nd": {t["id"]: strip_dates(t["title"]) + " " + strip_dates(t["description"]) for t in topics}}
searcher = LuceneSearcher(INDEX); searcher.set_bm25(k1, b)
# calibrate: which formula reproduces the searcher's score of its top hit
tid0, q0 = next(iter(queries["td"].items()))
h0 = searcher.search(q0, k=1)[0]
t0, b0 = conn.execute("SELECT title, body_text FROM articles WHERE article_id = ?", (int(h0.docid),)).fetchone()
raw = f"{t0 or ''}\n{b0 or ''}"
qt0 = an.analyze(q0)
for plus1 in (False, True):
    print("calibration plus1=%s mine=%.3f searcher=%.3f" % (plus1, score(qt0, raw, plus1), h0.score))
plus1 = min((False, True), key=lambda p: abs(score(qt0, raw, p) - h0.score))
enter = []
for form, qs in queries.items():
    for tid, qtext in qs.items():
        hits = searcher.search(qtext, k=30)
        cut = hits[-1].score
        qt = an.analyze(qtext)
        for a, text in docs.items():
            s = score(qt, text, plus1)
            if s >= cut * 0.95:
                enter.append((form, tid, a, round(s, 2), round(cut, 2)))
print("would enter (within 5% of the 30th score):", enter)
json.dump({"restored_canonical_english": len(docs), "topics": len(topics), "forms": sorted(queries),
           "depth": 30, "margin": 0.05, "would_enter": enter},
          open(f"{ROOT}/data/ecir/checks_restored_bm25.json", "w"), indent=1)
