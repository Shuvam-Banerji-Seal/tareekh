"""Lexical runs from a standard toolkit, and the implicit-time condition.

Pyserini (Lucene; English analyzer with Porter stemming and stopwords), over
the same usable English stories as e05_retrieval.py, title and full body in
one field. BM25 with Anserini's defaults (k1 = 0.9, b = 0.4) and BM25 with
RM3 query expansion (10 feedback documents, 10 terms, original query weight
0.5), each for two forms of the topic:

  td   the title and description as written, whose words include the dates a
       searcher would type ("26 July 2005"): the explicit-time condition
  nd   the title and description with every date expression removed
       (e05_retrieval.strip_dates): the implicit-time condition, in which a
       system has to find when the event happened from what the topic says

and the RM3 runs re-ranked with e05's temporal prior (exp(-d/30) for a story
d days outside a window, added to the min-max normalised score) around a
window found in three ways:

  nd_rm3_tfb    from the publication dates of nd_rm3's own top 50 stories
                (each weighted by 1/rank, smoothed with a Gaussian of ten
                days; the window from three days before the densest day to
                thirty after it), as Kanhabua and Norvag determine a query's
                time from the documents it retrieves
  td_rm3_text   from the dates the description names (e05.text_window)
  nd_rm3_prior, td_rm3_prior
                from the topic's event dates (three days before the start to
                thirty after the end): oracles, the gap a system that finds the
                time could close

Runs in the pyserini environment (.venv-pyserini: Java 21 and pyserini), with
JAVA_HOME pointing at its JDK; pyserini builds an OpenAI client on import, so
OPENAI_API_KEY must be set, to any value (no call is made).
Writes runs/<name>.run; e05_retrieval.py --pool then pools every run present.
The corpus export and the index go to TASK/lucene (about 6 GB, not released;
rebuilt by this script).

Usage: python3 e16_pyserini.py [--export-only]
"""

import datetime
import json
import math
import os
import sqlite3
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from e05_retrieval import DB, TASK, TOPICS, USABLE, day, prior_rerank, strip_dates, text_window, write_run  # noqa: E402

LUCENE = os.path.join(TASK, "lucene")
CORPUS, INDEX = os.path.join(LUCENE, "corpus"), os.path.join(LUCENE, "index")
DEPTH, FB_DEPTH, FB_SIGMA = 1000, 50, 10.0


def export(conn):
    """One JSON line per usable English story: id and contents (title, body)."""
    os.makedirs(CORPUS, exist_ok=True)
    path = os.path.join(CORPUS, "stories.jsonl")
    n = 0
    with open(path + ".part", "w") as f:
        for aid, title, body in conn.execute(
                f"SELECT article_id, title, body_text FROM articles WHERE {USABLE} ORDER BY article_id"):
            f.write(json.dumps({"id": str(aid), "contents": f"{title or ''}\n{body or ''}"}, ensure_ascii=False) + "\n")
            n += 1
    os.replace(path + ".part", path)
    print(f"exported {n:,} stories", flush=True)
    return n


def build_index():
    subprocess.run([sys.executable, "-m", "pyserini.index.lucene", "--collection", "JsonCollection",
                    "--input", CORPUS, "--index", INDEX, "--generator", "DefaultLuceneDocumentGenerator",
                    "--threads", "8", "--storePositions", "--storeDocvectors"], check=True)


def time_from_feedback(run, dates):
    """The window around the densest day among the run's top stories' dates."""
    pts = [(dates[a], 1.0 / r) for r, (a, _, _) in enumerate(run[:FB_DEPTH], 1) if dates.get(a)]
    if not pts:
        return None
    ords = [d.toordinal() for d, _ in pts]
    best = max(range(min(ords), max(ords) + 1),
               key=lambda x: sum(w * math.exp(-((x - o) / FB_SIGMA) ** 2 / 2) for o, (_, w) in zip(ords, pts)))
    peak = datetime.date.fromordinal(best)
    return peak - datetime.timedelta(days=3), peak + datetime.timedelta(days=30)


def main():
    conn = sqlite3.connect(f"file:{os.path.abspath(DB)}?mode=ro", uri=True)
    if not os.path.exists(os.path.join(CORPUS, "stories.jsonl")):
        export(conn)
    if "--export-only" in sys.argv:
        return
    if not os.path.isdir(INDEX) or not any(f.startswith("segments_") for f in os.listdir(INDEX)):
        build_index()
    from pyserini.search.lucene import LuceneSearcher
    topics = json.load(open(TOPICS))
    queries = {"td": {t["id"]: t["title"] + " " + t["description"] for t in topics},
               "nd": {t["id"]: strip_dates(t["title"]) + " " + strip_dates(t["description"]) for t in topics}}
    searcher = LuceneSearcher(INDEX)
    runs = {}
    for form, qs in queries.items():
        for model in ("bm25", "rm3"):
            searcher.set_bm25(0.9, 0.4)
            if model == "rm3":
                searcher.set_rm3(fb_terms=10, fb_docs=10, original_query_weight=0.5)
            else:
                searcher.unset_rm3()
            hits = searcher.batch_search(list(qs.values()), list(qs), k=DEPTH, threads=8)
            runs[f"{form}_{model}"] = {tid: [(int(h.docid), h.score, None) for h in hits[tid]] for tid in qs}
            print(f"{form}_{model}: {sum(len(r) for r in runs[f'{form}_{model}'].values()):,} results", flush=True)
    # the implicit-time run that finds its own window
    ids = sorted({a for k in ("nd_rm3", "td_rm3") for r in runs[k].values() for a, _, _ in r})
    dates = {}
    for i in range(0, len(ids), 900):
        chunk = ",".join(map(str, ids[i:i + 900]))
        for aid, d in conn.execute(f"SELECT article_id, published_date FROM articles WHERE article_id IN ({chunk})"):
            dates[aid] = day(d)
    tfb, windows = {}, {}
    for tid, run in runs["nd_rm3"].items():
        run = [(a, s, dates.get(a)) for a, s, _ in run]
        w = time_from_feedback(run, dates)
        windows[tid] = [str(w[0]), str(w[1])] if w else None
        tfb[tid] = prior_rerank(run, *w) if w else run
    runs["nd_rm3_tfb"] = tfb
    by_id = {t["id"]: t for t in topics}
    for form in ("td", "nd"):
        oracle = {}
        for tid, run in runs[f"{form}_rm3"].items():
            t = by_id[tid]
            run = [(a, s, dates.get(a)) for a, s, _ in run]
            oracle[tid] = prior_rerank(run, day(t["event_date"]) - datetime.timedelta(days=3),
                                       day(t["end_date"]) + datetime.timedelta(days=30))
        runs[f"{form}_rm3_prior"] = oracle
    text = {}
    for tid, run in runs["td_rm3"].items():
        w = text_window(by_id[tid]["description"])
        run = [(a, s, dates.get(a)) for a, s, _ in run]
        text[tid] = prior_rerank(run, w[0] - datetime.timedelta(days=3), w[1] + datetime.timedelta(days=30)) if w else run
    runs["td_rm3_text"] = text
    for name, res in runs.items():
        write_run(os.path.join(TASK, "runs", f"{name}.run"), name, res)
    # how often the estimated window overlaps the event's own (as the prior uses it)
    found = sum(1 for t in topics if windows.get(t["id"]) and overlaps(windows[t["id"]], t))
    with open(os.path.join(TASK, "feedback_windows.json"), "w") as f:
        json.dump({"windows": windows, "overlaps_event": found, "topics": len(topics),
                   "queries_nd": queries["nd"]}, f, indent=1)
    print(f"feedback windows overlap the event's window for {found} of {len(topics)} topics", flush=True)


def overlaps(w, t):
    """Whether window w (two ISO dates) meets the event's window: three days
    before its start to thirty after its end."""
    start = day(t["event_date"]) - datetime.timedelta(days=3)
    end = day(t["end_date"]) + datetime.timedelta(days=30)
    return day(w[0]) <= end and day(w[1]) >= start


if __name__ == "__main__":
    main()
