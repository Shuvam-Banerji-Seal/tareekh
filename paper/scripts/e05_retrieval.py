"""Temporal ad hoc retrieval: runs, judgment pools and evaluation.

Topics (data/ecir_topics.json) describe news events, two a year for
1998-2025, each with an event date, an end date and a TREC-style narrative.
They were written for this task rather than taken from the collection's own
event records, which were built for a study of political coverage and cluster
in its last decade; several titles deliberately share words with other years'
events ("floods", "budget"), since telling them apart is what the task tests.

Runs, over usable English stories (is_complete = 1, duplicate_of IS NULL):
  bm25          BM25 over title and body (SQLite FTS5, title weighted 2),
                all dates; the title words OR'ed
  bm25_window   the same, restricted to the event's window (from three days
                before its start to thirty after its end): the run a system
                that knows the time of interest could make
  bm25_prior    bm25's top 1,000 re-ranked by min-max normalised BM25 plus a
                temporal prior exp(-|days from the window| / 30)
  bm25_td       BM25 over the topic's title and description, whose words
                include the dates a searcher would type ("1999", "July")
  bm25_td_text  bm25_td with the same prior, around a window read from the
                description's own words by text_window(), not from the
                topic's date fields: a system that is given only the topic text

bm25_window and bm25_prior read the topic's event dates and so use time as an
oracle; bm25_td_text uses only what the topic says. Dense and cross-encoder
runs are written by e06_dense.py.

These SQLite FTS5 runs were the first pipeline. The runs the paper reports and
pools come from a standard toolkit (e16_pyserini.py: BM25, RM3 and the temporal
priors, for topics with their dates stated or removed) and from e06_dense.py
(dense_minilm, nd_dense, td_qwen, nd_qwen), all in runs/; the FTS5 runs and the
re-rankings of them are kept in runs/extra, released but not pooled.

Pools: the union of the top POOL_DEPTH per topic of each run in runs/, written with a
judging packet (title, outlet, date, opening text) per pooled story, for
judgment on a 0/1/2 scale against the narrative. Judgments are not made
here.

Evaluation, when data/ecir/tasks/retrieval/qrels.txt exists (TREC format):
nDCG@10, P@10 (grade >= 1) and MAP (grade >= 1), per run, written to
data/ecir_retrieval.json.
"""

import collections
import datetime
import json
import math
import os
import re
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
DB = os.environ.get("NEWS_DB", os.path.join(ROOT, "data", "news.db"))
TOPICS = os.environ.get("ECIR_TOPICS", os.path.join(HERE, "..", "data", "ecir_topics.json"))
TASK = os.environ.get("ECIR_TASK_DIR", os.path.join(ROOT, "data", "ecir", "tasks", "retrieval"))
OUT = os.environ.get("ECIR_RETRIEVAL_OUT", os.path.join(HERE, "..", "data", "ecir_retrieval.json"))
DEPTH, POOL_DEPTH, FETCH = 1000, 30, 4000
STOP = set("a an the of in on at to for and or by with from as is are was were be its it this that".split())
# words of the descriptions' own template ("Find stories about ...")
DESC_STOP = STOP | set("find stories story about including during after before between their his her which who "
                       "when where what how also into over under against than then has had have".split())
MONTHS = {m: i for i, m in enumerate("january february march april may june july august september october "
                                     "november december".split(), 1)}
MONTH_RE = "(" + "|".join(MONTHS) + ")"

EXAMPLE_TOPIC = "T15"      # Mumbai floods, 26 July 2005: the paper's example
USABLE = "is_complete = 1 AND duplicate_of IS NULL AND (language IS NULL OR language LIKE 'en%')"


def fts_query(title, stop=STOP):
    terms = list(dict.fromkeys(t for t in re.findall(r"[a-z0-9]+", title.lower()) if t not in stop))
    return " OR ".join(f'"{t}"' for t in terms)


def month_span(y, m):
    nxt = datetime.date(y + (m == 12), m % 12 + 1, 1)
    return datetime.date(y, m, 1), nxt - datetime.timedelta(days=1)


def text_window(text):
    """The time a topic's words name: full dates ("26 July 1999"), else months
    with a year ("July 1999", or "May" when the text names one year), else
    bare years, as (first day, last day), or None."""
    t = text.lower()
    spans, used = [], []
    # a range of days in one month: "from 19 to 25 March 2000", "on 30 and 31 July 2012"
    for m in re.finditer(rf"\b(\d{{1,2}}) (?:to|and|-|–) (\d{{1,2}}) {MONTH_RE},? (\d{{4}})\b", t):
        y, mo = int(m.group(4)), MONTHS[m.group(3)]
        spans.append((datetime.date(y, mo, int(m.group(1))), datetime.date(y, mo, int(m.group(2)))))
        used.append(m.span())
    for m in re.finditer(rf"\b(\d{{1,2}}) {MONTH_RE},? (\d{{4}})\b", t):
        if any(a <= m.start() < b for a, b in used):
            continue
        d = datetime.date(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1)))
        spans.append((d, d))
        used.append(m.span())
    for m in re.finditer(rf"\b{MONTH_RE} (\d{{1,2}}),? (\d{{4}})\b", t):
        d = datetime.date(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2)))
        spans.append((d, d))
        used.append(m.span())
    for m in re.finditer(rf"\b{MONTH_RE},? (\d{{4}})\b", t):
        if not any(a <= m.start() < b for a, b in used):
            spans.append(month_span(int(m.group(2)), MONTHS[m.group(1)]))
            used.append(m.span())
    years = sorted({int(y) for y in re.findall(r"\b(19[89]\d|20[0-2]\d)\b", t)})
    if len(years) == 1:
        for m in re.finditer(rf"\b{MONTH_RE}\b", t):
            if not any(a <= m.start() < b for a, b in used):
                spans.append(month_span(years[0], MONTHS[m.group(1)]))
    if not spans and years:
        spans = [(datetime.date(y, 1, 1), datetime.date(y, 12, 31)) for y in years]
    if not spans:
        return None
    return min(a for a, _ in spans), max(b for _, b in spans)


YEAR_RE = r"(?:19[89]\d|20[0-2]\d)"
DAY_RE = r"\d{1,2}(?:st|nd|rd|th)?"
DAYS_RE = rf"{DAY_RE}(?:\s*(?:to|-|–)\s*{DAY_RE})?(?:\s*(?:and|,)\s*{DAY_RE}(?:\s*(?:to|-|–)\s*{DAY_RE})?)*"
DATE_RE = (rf"(?:(?:early|mid|late|mid-)\s*-?\s*)?"
           rf"(?:{DAYS_RE}\s+{MONTH_RE}(?:,?\s+{YEAR_RE})?"
           rf"|{MONTH_RE}\s+{DAY_RE}(?:,?\s+{YEAR_RE})?"
           rf"|{MONTH_RE}(?:\s*(?:to|and|-|–)\s*{MONTH_RE})?(?:,?\s+{YEAR_RE})?"
           rf"|{YEAR_RE}(?:\s*(?:to|-|–)\s*{YEAR_RE})?)")


def strip_dates(text):
    """The text with every date expression removed (days, months, years, with
    the preposition before them), for the implicit-time condition, in which a
    system must find when an event happened from what the topic says of it."""
    t = re.sub(rf"(?:,\s*)?(?:\b(?:on|in|of|from|to|until|by|during|between|since|and)\s+)?\b{DATE_RE}\b(?:'s)?",
               "", text, flags=re.I)
    t = re.sub(r"\s+([,.;:])", r"\1", t)
    t = re.sub(r",\s*,", ",", t)
    return re.sub(r"\s{2,}", " ", t).strip()


def day(s):
    try:
        return datetime.date.fromisoformat(s[:10])
    except (TypeError, ValueError):
        return None


def retrieve(conn, q, start=None, end=None):
    """[(article_id, bm25, date)] best first; FTS5's bm25 is lower-is-better."""
    hits = conn.execute(
        """SELECT rowid, bm25(articles_fts, 2.0, 1.0, 1.0) AS s FROM articles_fts
           WHERE articles_fts MATCH ? ORDER BY s LIMIT ?""", (q, FETCH)).fetchall()
    if not hits:
        return []
    ids = ",".join(str(h[0]) for h in hits)
    meta = dict(conn.execute(f"SELECT article_id, published_date FROM articles WHERE article_id IN ({ids}) AND {USABLE}"))
    out = []
    for aid, s in hits:
        if aid not in meta:
            continue
        d = day(meta[aid])
        if start and (not d or d < start or d > end):
            continue
        out.append((aid, -s, d))
    return out[:DEPTH]


def window_retrieve(conn, q, start, end):
    """Within the window, retrieved directly so that recall is not capped by the
    all-time top FETCH."""
    rows = conn.execute(
        """SELECT f.rowid, bm25(articles_fts, 2.0, 1.0, 1.0) AS s FROM articles_fts f
            JOIN articles a ON a.article_id = f.rowid
            WHERE articles_fts MATCH ? AND a.is_complete = 1 AND a.duplicate_of IS NULL
              AND (a.language IS NULL OR a.language LIKE 'en%')
              AND a.published_date BETWEEN ? AND ?
            ORDER BY s LIMIT ?""", (q, start.isoformat(), end.isoformat() + "~", DEPTH)).fetchall()
    return [(aid, -s, None) for aid, s in rows]


def prior_rerank(run, start, end, tau=30.0):
    if not run:
        return []
    lo, hi = min(r[1] for r in run), max(r[1] for r in run)
    scored = []
    for aid, s, d in run:
        norm = (s - lo) / (hi - lo) if hi > lo else 0.0
        gap = 0 if d and start <= d <= end else (min(abs((d - start).days), abs((d - end).days)) if d else None)
        prior = math.exp(-gap / tau) if gap is not None else 0.0
        scored.append((aid, norm + prior, d))
    return sorted(scored, key=lambda r: -r[1])


def write_run(path, name, results):
    with open(path, "w") as f:
        for tid, run in results.items():
            for rank, (aid, s, _) in enumerate(run, 1):
                f.write(f"{tid} Q0 {aid} {rank} {s:.6f} {name}\n")


def load_qrels(path):
    q = collections.defaultdict(dict)
    for line in open(path):
        parts = line.split()
        if len(parts) >= 4:
            q[parts[0]][int(parts[2])] = int(parts[3])
    return q


def evaluate(results, qrels):
    # linear gain, as in e11_eval_retrieval.py, which reports the paper's scores
    def ndcg10(run, rel):
        dcg = sum(rel.get(a, 0) / math.log2(i + 2) for i, (a, _, _) in enumerate(run[:10]))
        ideal = sorted(rel.values(), reverse=True)[:10]
        idcg = sum(g / math.log2(i + 2) for i, g in enumerate(ideal))
        return dcg / idcg if idcg else 0.0

    def ap(run, rel):
        n_rel = sum(1 for g in rel.values() if g >= 1)
        hits, s = 0, 0.0
        for i, (a, _, _) in enumerate(run, 1):
            if rel.get(a, 0) >= 1:
                hits += 1
                s += hits / i
        return s / n_rel if n_rel else 0.0

    topics = [t for t in results if t in qrels]
    return {"ndcg10": round(100 * sum(ndcg10(results[t], qrels[t]) for t in topics) / len(topics), 1),
            "p10": round(100 * sum(sum(1 for a, _, _ in results[t][:10] if qrels[t].get(a, 0) >= 1) / 10
                                   for t in topics) / len(topics), 1),
            "map": round(100 * sum(ap(results[t], qrels[t]) for t in topics) / len(topics), 1),
            "topics": len(topics)}


def main():
    topics = json.load(open(TOPICS))
    conn = sqlite3.connect(f"file:{os.path.abspath(DB)}?mode=ro", uri=True)
    if "--pool" in sys.argv:          # after e06_dense.py: pool and score every run
        return pool_and_evaluate(conn, topics)
    os.makedirs(os.path.join(TASK, "runs", "extra"), exist_ok=True)
    runs = {"bm25": {}, "bm25_window": {}, "bm25_prior": {}, "bm25_td": {}, "bm25_td_text": {}}
    windows = {}
    for t in topics:
        q = fts_query(t["title"])
        start = day(t["event_date"]) - datetime.timedelta(days=3)
        end = day(t["end_date"]) + datetime.timedelta(days=30)
        base = retrieve(conn, q)
        runs["bm25"][t["id"]] = base
        runs["bm25_window"][t["id"]] = window_retrieve(conn, q, start, end)
        runs["bm25_prior"][t["id"]] = prior_rerank(base, start, end)
        td = retrieve(conn, fts_query(t["title"] + " " + t["description"], DESC_STOP))
        runs["bm25_td"][t["id"]] = td
        w = text_window(t["description"])
        windows[t["id"]] = w
        runs["bm25_td_text"][t["id"]] = (prior_rerank(td, w[0] - datetime.timedelta(days=3),
                                                      w[1] + datetime.timedelta(days=30)) if w else td)
    for name, res in runs.items():
        write_run(os.path.join(TASK, "runs", "extra", f"{name}.run"), name, res)
    # how well the topic text alone locates the event
    hit = sum(1 for t in topics if windows[t["id"]] and windows[t["id"]][0] <= day(t["event_date"]) <= windows[t["id"]][1])
    exact = sum(1 for t in topics if windows[t["id"]] == (day(t["event_date"]), day(t["end_date"])))
    text_dates = {"topics_with_text_window": sum(1 for w in windows.values() if w),
                  "text_window_contains_event": hit, "text_window_exact": exact,
                  "windows": {k: [str(w[0]), str(w[1])] if w else None for k, w in windows.items()}}
    pool_and_evaluate(conn, topics, None, text_dates)


def read_runs():
    """Every run in TASK/runs (BM25 from here, dense from e06_dense.py)."""
    runs = {}
    for fn in sorted(os.listdir(os.path.join(TASK, "runs"))):
        if not fn.endswith(".run"):
            continue
        res = collections.defaultdict(list)
        for line in open(os.path.join(TASK, "runs", fn)):
            t, _, a, _, s, _ = line.split()
            res[t].append((int(a), float(s), None))
        runs[fn[:-4]] = dict(res)
    return runs


def pool_and_evaluate(conn, topics, runs=None, text_dates=None):
    runs = read_runs() if runs is None else {**read_runs(), **runs}
    pool = collections.defaultdict(set)
    for res in runs.values():
        for tid, run in res.items():
            pool[tid].update(a for a, _, _ in run[:POOL_DEPTH])
    # a story excluded since the runs were made (a later audit pass) is not judged
    ids = sorted({a for s in pool.values() for a in s})
    usable = set()
    for i in range(0, len(ids), 900):
        chunk = ",".join(map(str, ids[i:i + 900]))
        usable.update(a for (a,) in conn.execute(f"SELECT article_id FROM articles WHERE article_id IN ({chunk}) AND {USABLE}"))
    pool = {t: {a for a in s if a in usable} for t, s in pool.items()}
    ids = sorted(usable)
    meta = {}
    for i in range(0, len(ids), 900):
        chunk = ",".join(map(str, ids[i:i + 900]))
        for aid, title, d, o, body in conn.execute(
                f"""SELECT a.article_id, a.title, a.published_date, o.name, substr(a.body_text, 1, 1500)
                    FROM articles a JOIN outlets o USING(outlet_id) WHERE a.article_id IN ({chunk})"""):
            meta[aid] = {"title": title, "date": d, "outlet": o, "text": body}
    with open(os.path.join(TASK, "pool.jsonl"), "w") as f:
        for t in topics:
            for aid in sorted(pool[t["id"]]):
                f.write(json.dumps({"topic": t["id"], "article_id": aid, **meta.get(aid, {})}, ensure_ascii=False) + "\n")
    res = {"topics": len(topics), "pool_depth": POOL_DEPTH, "runs": sorted(runs),
           "pooled": sum(len(s) for s in pool.values()), "pooled_unique": len(ids),
           "categories": dict(collections.Counter(t["category"] for t in topics))}
    # how many stories BM25 finds inside each event's window (the unpooled window run)
    wpath = os.path.join(TASK, "runs", "extra", "bm25_window.run")
    if os.path.exists(wpath):
        window = collections.Counter(line.split()[0] for line in open(wpath))
        res["topics_with_window_hits"] = sum(1 for t in topics if window.get(t["id"]))
        res["mean_window_hits"] = round(sum(window.get(t["id"], 0) for t in topics) / len(topics), 1)
    if text_dates is None and os.path.exists(OUT):     # --pool keeps what the BM25 pass measured
        text_dates = json.load(open(OUT)).get("text_dates")
    if text_dates:
        res["text_dates"] = text_dates
    fb = os.path.join(TASK, "feedback_windows.json")      # e16_pyserini.py
    if os.path.exists(fb):
        w = json.load(open(fb))["windows"]
        # the estimated window meets the event's (three days before to thirty after)
        hit = sum(1 for t in topics if w.get(t["id"]) and day(w[t["id"]][0]) <= day(t["end_date"]) + datetime.timedelta(days=30)
                  and day(w[t["id"]][1]) >= day(t["event_date"]) - datetime.timedelta(days=3))
        res["feedback_windows"] = {"overlaps_event": hit, "topics": len(topics)}
    lw = os.path.join(TASK, "llm_windows.json")         # e19_query_dating.py
    if os.path.exists(lw):
        w = json.load(open(lw))
        res["llm_windows"] = {k: w[k] for k in ("model", "topics", "meets_event_window", "year_right", "unparsed")}
    # the paper's example of a topic whose words other years' events share: the
    # stories of the dates-stated BM25 top ten published in another year
    t = next((t for t in topics if t["id"] == EXAMPLE_TOPIC), None)
    top = [a for a, _, _ in runs.get("td_bm25", {}).get(EXAMPLE_TOPIC, [])[:10]]
    if t and top:
        own = {day(t["event_date"]).year, day(t["end_date"]).year}
        q = ",".join(map(str, top))
        dated = dict(conn.execute(f"SELECT article_id, published_date FROM articles WHERE article_id IN ({q})"))
        years = [day(dated.get(a)).year for a in top if day(dated.get(a)) and day(dated[a]).year not in own]
        res["example"] = {"topic": t["id"], "title": t["title"], "run": "td_bm25", "top": len(top),
                          "outside": len(years), "outside_years": sorted(set(years))}
    qrels_path = os.path.join(TASK, "qrels.txt")
    if os.path.exists(qrels_path):
        qrels = load_qrels(qrels_path)
        res["evaluation"] = {name: evaluate(r, qrels) for name, r in runs.items()}
    with open(OUT, "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps({k: v for k, v in res.items() if k != "categories"}, indent=1))


if __name__ == "__main__":
    sys.exit(main())
