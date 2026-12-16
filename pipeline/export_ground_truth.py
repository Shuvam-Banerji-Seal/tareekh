"""Export the benchmarks' ground truth from the release file as plain files.

Everything here is already inside tareekh-v1.0.sqlite; this writes the parts an
evaluator needs in the formats IR and NLP tools expect, so that the qrels and
labels can be read, diffed and cited without opening the database:

  ground_truth/retrieval/qrels.txt               TREC qrels: topic 0 article_id grade (0-2)
  ground_truth/retrieval/topics.dates_removed.txt  TREC topics, dates removed (what systems read)
  ground_truth/retrieval/topics.dates_stated.txt   TREC topics, dates stated (what the grades follow)
  ground_truth/retrieval/topics.jsonl            every topic field (event dates, category, source)
  ground_truth/retrieval/judgments.jsonl         every assessor judgment, all rounds, with rationale
  ground_truth/dating/<split>.tsv                article_id, year (the gold label), outlet
  ground_truth/wire/<split>.tsv                  article_id, label (staff or agency), outlet, year
  ground_truth/retrieval/runs/<run>.run.gz       the paper's 13 runs, TREC run format, 1,000 per topic
  ground_truth/README.md                         what each file is, with counts
  ground_truth/SHA256SUMS

  python pipeline/export_ground_truth.py [RELEASE_SQLITE] [OUT_DIR]
"""

import collections
import gzip
import hashlib
import io
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "data/release/www/tareekh-v1.0.sqlite")
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, "data/release/www/ground_truth")


def write(rel, text):
    path = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return rel


def readme(c, runs):
    one = lambda q, *a: c.execute(q, a).fetchone()[0]
    grades = dict(c.execute("SELECT grade, COUNT(*) FROM retrieval_qrels GROUP BY grade"))
    rounds = dict(c.execute("SELECT round, COUNT(*) FROM retrieval_judgments GROUP BY round"))
    dat = dict(c.execute("SELECT split, COUNT(*) FROM dating_examples GROUP BY split"))
    wire = collections.Counter()
    for sp, n in c.execute("SELECT split, COUNT(*) FROM wire_examples GROUP BY split"):
        wire[sp] = n
    labels = [l for (l,) in c.execute("SELECT DISTINCT label FROM wire_examples ORDER BY label")]
    ntop = one("SELECT COUNT(*) FROM retrieval_topics")
    f = lambda n: f"{n:,}"
    return f"""# TAREEKH ground truth

Plain-text copies of the benchmarks' gold labels and relevance judgments, written by
`pipeline/export_ground_truth.py` from `tareekh-v1.0.sqlite` (the same rows are in its
`retrieval_*`, `dating_examples` and `wire_examples` tables). Story ids are the
release's `article_id`; join them to `corpus` for text. `SHA256SUMS` checks every file.

## Temporal ad hoc retrieval

- `retrieval/qrels.txt`: TREC qrels, `topic 0 article_id grade`, {f(sum(grades.values()))} judged
  pairs over {ntop} topics; grade 2 relevant ({f(grades.get(2, 0))}), 1 partly relevant
  ({f(grades.get(1, 0))}), 0 not relevant ({f(grades.get(0, 0))}).
- `retrieval/topics.dates_removed.txt`: the topics as systems read them (the date
  expressions removed); `retrieval/topics.dates_stated.txt`: as written, the form the
  grades follow. `retrieval/topics.jsonl`: every field, including each event's start and
  end dates, subject area and the reference source its dates were checked against.
- `retrieval/judgments.jsonl`: every assessor judgment with its rationale: `main` (the
  {f(rounds.get('main', 0))} grades behind the qrels), `repeat` ({f(rounds.get('repeat', 0))} pairs regraded by a second
  assessor; agreement and Cohen's kappa in the dataset card), `blind`, `blind_repeat`
  and `dated` (the same sample graded twice without each story's date and once with
  it), and `predate` ({f(rounds.get('predate', 0))} early stories regraded with the date shown).
- `retrieval/runs/*.run.gz`: the {len(runs)} runs the paper reports, 1,000 stories per topic
  (`nd_` = dates removed, `td_` and `dense_minilm` = dates stated; `_prior` runs read
  the event's dates and are oracles).

How the pairs were judged: the top 30 stories of each run were pooled, and each pair was
graded 0-2 against the topic's narrative by a Claude Haiku 5.5 assessor shown the topic
and the story's outlet, title and opening, not its date. These are model grades
(silver); a human sample is being graded. Score a run as the paper does with
`python pipeline/evaluate_retrieval.py retrieval/qrels.txt your.run` (nDCG@10 with
grades as gains; it also reports how much of the top ten is judged, which new systems
should report since the pool comes from these runs).

## Document dating

`dating/<split>.tsv`: `article_id`, `year` (gold), `outlet`. Train {f(dat.get('train', 0))}, dev
{f(dat.get('dev', 0))}, test {f(dat.get('test', 0))}; `within_<outlet>` files are single-outlet test sets.
The gold year comes only from a URL date or a sitemap filing, never from the text.

## Wire attribution

`wire/<split>.tsv`: `article_id`, `label` ({", ".join(labels)}), `outlet`, `year`. Train
{f(wire['train'])}, dev {f(wire['dev'])}, test {f(wire['test'])}. Labels come from typed bylines; the masked text
the models read is `wire_examples.masked_text` in the database.
"""


def main():
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    files = []
    files.append(write("retrieval/qrels.txt", "".join(
        f"{t} 0 {d} {g}\n" for t, d, g in c.execute(
            "SELECT topic_id, article_id, grade FROM retrieval_qrels ORDER BY topic_id, article_id"))))
    art = dict(c.execute("SELECT path, content FROM artefacts WHERE path LIKE 'tasks/retrieval/topics.%'"))
    for form in ("dates_removed", "dates_stated"):
        files.append(write(f"retrieval/topics.{form}.txt", art[f"tasks/retrieval/topics.{form}.txt"]))
    cols = [r[1] for r in c.execute("PRAGMA table_info(retrieval_topics)")]
    files.append(write("retrieval/topics.jsonl", "".join(
        json.dumps(dict(zip(cols, r)), ensure_ascii=False) + "\n"
        for r in c.execute("SELECT * FROM retrieval_topics ORDER BY topic_id"))))
    jcols = [r[1] for r in c.execute("PRAGMA table_info(retrieval_judgments)")]
    files.append(write("retrieval/judgments.jsonl", "".join(
        json.dumps(dict(zip(jcols, r)), ensure_ascii=False) + "\n"
        for r in c.execute("SELECT * FROM retrieval_judgments ORDER BY round, topic_id, article_id"))))
    for (split,) in c.execute("SELECT DISTINCT split FROM dating_examples ORDER BY split").fetchall():
        rows = c.execute("SELECT article_id, year, outlet FROM dating_examples WHERE split=? ORDER BY rowid",
                         (split,)).fetchall()
        files.append(write(f"dating/{split}.tsv", "article_id\tyear\toutlet\n" +
                           "".join(f"{a}\t{y}\t{o}\n" for a, y, o in rows)))
    for split in ("train", "dev", "test"):
        rows = c.execute("SELECT article_id, label, outlet, year FROM wire_examples WHERE split=? ORDER BY rowid",
                         (split,)).fetchall()
        files.append(write(f"wire/{split}.tsv", "article_id\tlabel\toutlet\tyear\n" +
                           "".join(f"{a}\t{l}\t{o}\t{y}\n" for a, l, o, y in rows)))
    runs = [r for (r,) in c.execute("SELECT DISTINCT run FROM retrieval_runs WHERE in_paper = 1 ORDER BY run")]
    for run in runs:
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
            for t, d, rank, score in c.execute(
                    "SELECT topic_id, article_id, rank, score FROM retrieval_runs WHERE run=? ORDER BY topic_id, rank",
                    (run,)):
                gz.write(f"{t} Q0 {d} {rank} {score:.6f} {run}\n".encode())
        rel = f"retrieval/runs/{run}.run.gz"
        os.makedirs(os.path.join(OUT, "retrieval/runs"), exist_ok=True)
        open(os.path.join(OUT, rel), "wb").write(buf.getvalue())
        files.append(rel)
    files.append(write("README.md", readme(c, runs)))
    sums = []
    for rel in sorted(files):
        h = hashlib.sha256(open(os.path.join(OUT, rel), "rb").read()).hexdigest()
        sums.append(f"{h}  {rel}\n")
    write("SHA256SUMS", "".join(sums))
    print(f"wrote {len(files)} files under {OUT}")


if __name__ == "__main__":
    main()
