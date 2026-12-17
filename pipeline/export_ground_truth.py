"""Export the benchmarks' ground truth and every annotation round as plain files.

Everything from the v1.0 release is read from tareekh-v1.0.sqlite; annotation
rounds made after it (the DeepSeek rounds of paper/scripts/e24_assess_open.py)
are read from data/ecir/tasks/retrieval/judgments/. Tables are JSON Lines, one
object per line, so that the Hugging Face dataset viewer can show each one (the
card declares them as configs); the standard TREC files sit beside them for IR
tools. Story ids are the release's article_id.

  ground_truth/
    retrieval/
      topics.jsonl                       every topic field (event dates, area, source)
      topics.dates_removed.txt           TREC topics as systems read them
      topics.dates_stated.txt            TREC topics as the grades follow
      qrels.jsonl, qrels.txt             the 6,044 graded pairs (JSON Lines, TREC)
      judged_pairs.jsonl                 each pair with its topic, story title, outlet,
                                         date, window flag and every assessor's grade;
                                         Hugging Face only (it carries story openings)
      judgments/claude-haiku-5-5/<round>.jsonl         main, repeat, blind, ...
      judgments/deepseek-v4.1-flash/round<NN>.jsonl    ten independent rounds
      judgments/deepseek-v4.1-flash/majority.jsonl     their plurality vote
      judgments/deepseek-v4.1-flash/raw/round<NN>.jsonl.gz  every request (prompt) and raw
                                         reply of those rounds; Hugging Face only
      runs/<run>.run.gz                  the paper's 13 runs (TREC run format)
    human/relevance.jsonl                five annotators' grades of a stratified sample of qrels pairs
    human/audit.jsonl                    their hand audit of sampled stories against the pages
    human/byline.jsonl                   their check of the wire task's source labels
    human/INSTRUCTIONS.txt               the instructions and guidelines the annotators had
    dating/<split>.jsonl                 article_id, year (gold), outlet
    wire/<split>.jsonl                   article_id, label, outlet, year
    README.md, SHA256SUMS

Each JSON Lines table is also written as Parquet under data/<config>/<split>.parquet
(beside the main tables of export_parquet.py), because the Hugging Face viewer reads
one file format per repository; the card's configs point there.

  python pipeline/export_ground_truth.py [RELEASE_SQLITE] [OUT_DIR]
"""

import collections
import csv
import datetime
import glob
import gzip
import hashlib
import io
import json
import os
import shutil
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "data/release/www/tareekh-v1.0.sqlite")
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, "data/release/www/ground_truth")
EXTRA = os.path.join(ROOT, "data/ecir/tasks/retrieval/judgments")
ANNOTATE = os.path.join(ROOT, "data/ecir/annotate")     # annotate/app.py's store and sheets
OPEN_WORDS = 80          # opening shown in judged_pairs.jsonl, as the assessors saw an opening


def write(rel, text):
    path = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return rel


def jsonl(rel, rows):
    return write(rel, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def in_window(date, ev, end):
    try:
        d = datetime.date.fromisoformat((date or "")[:10])
    except ValueError:
        return None
    a = datetime.date.fromisoformat(ev) - datetime.timedelta(days=3)
    b = datetime.date.fromisoformat(end or ev) + datetime.timedelta(days=30)
    return a <= d <= b            # as in paper/scripts/e18_assess.py


def main():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    for cfg in ("retrieval_topics", "retrieval_qrels", "retrieval_judged_pairs", "judgments_claude_haiku",
                "judgments_deepseek", "judgments_deepseek_majority", "dating", "dating_within_outlet", "wire",
                "human_relevance", "human_audit", "human_byline"):
        shutil.rmtree(os.path.join(os.path.dirname(OUT), "data", cfg), ignore_errors=True)
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    files = []

    # topics
    cols = [r[1] for r in c.execute("PRAGMA table_info(retrieval_topics)")]
    topics = [dict(zip(cols, r)) for r in c.execute("SELECT * FROM retrieval_topics ORDER BY topic_id")]
    files.append(jsonl("retrieval/topics.jsonl", topics))
    art = dict(c.execute("SELECT path, content FROM artefacts WHERE path LIKE 'tasks/retrieval/topics.%'"))
    for form in ("dates_removed", "dates_stated"):
        files.append(write(f"retrieval/topics.{form}.txt", art[f"tasks/retrieval/topics.{form}.txt"]))

    # qrels
    qrels = c.execute("SELECT topic_id, article_id, grade FROM retrieval_qrels ORDER BY topic_id, article_id").fetchall()
    files.append(jsonl("retrieval/qrels.jsonl", ({"topic_id": t, "article_id": d, "grade": g} for t, d, g in qrels)))
    files.append(write("retrieval/qrels.txt", "".join(f"{t} 0 {d} {g}\n" for t, d, g in qrels)))

    # every Claude Haiku round in the release
    haiku = {}
    for (rnd,) in c.execute("SELECT DISTINCT round FROM retrieval_judgments ORDER BY round").fetchall():
        rows = [{"topic_id": t, "article_id": d, "model": m, "grade": g, "unsure": bool(u), "rationale": r,
                 "date_shown": bool(ds), "batch": b, "judged_at": at}
                for t, d, m, g, u, r, ds, b, at in c.execute(
                    """SELECT topic_id, article_id, model, grade, unsure, rationale, date_shown, batch, judged_at
                       FROM retrieval_judgments WHERE round = ? ORDER BY topic_id, article_id""", (rnd,))]
        files.append(jsonl(f"retrieval/judgments/claude-haiku-5-5/{rnd}.jsonl", rows))
        haiku[rnd] = {(r["topic_id"], r["article_id"]): r for r in rows}

    # rounds after v1.0: open models through TokenRouter (paper/scripts/e24_assess_open.py)
    extra = collections.defaultdict(dict)
    for path in sorted(glob.glob(os.path.join(EXTRA, "*.round*.jsonl")) + glob.glob(os.path.join(EXTRA, "*.majority.jsonl"))):
        name, part = os.path.basename(path)[:-len(".jsonl")].rsplit(".", 1)
        rows = []
        for line in open(path):
            r = json.loads(line)
            if part == "majority":
                rows.append({"topic_id": r["topic"], "article_id": r["article_id"], "model": r["model"],
                             "grade": r["grade"], "rounds": r["rounds"], "votes_0": r["votes"].get("0", 0),
                             "votes_1": r["votes"].get("1", 0), "votes_2": r["votes"].get("2", 0),
                             "tie": r["tie"]})
            else:
                rows.append({"topic_id": r["topic"], "article_id": r["article_id"], "model": r["model"],
                             "round": r["round"], "grade": r["grade"], "unsure": r["unsure"], "rationale": r["raw"],
                             "date_shown": r["date_shown"], "batch": r["batch"], "judged_at": r["at"]})
        files.append(jsonl(f"retrieval/judgments/{name}/{part}.jsonl", rows))
        extra[name][part] = {(r["topic_id"], r["article_id"]): r for r in rows}

    # every request and raw reply of those rounds (prompts hold story openings: Hugging Face only)
    raw_base = os.path.join(ROOT, "data/ecir/tasks/retrieval/assess_open")
    for model_dir in sorted(glob.glob(os.path.join(raw_base, "*"))):
        name = os.path.basename(model_dir)
        for rd in sorted(glob.glob(os.path.join(model_dir, "round*"))):
            recs = []
            for f in sorted(os.listdir(rd)):
                if f.endswith(".json") and not f.startswith("_"):
                    r = json.load(open(os.path.join(rd, f)))
                    r.pop("key_slot", None)
                    recs.append(r)
            settings = os.path.join(rd, "_settings.json")
            buf = io.BytesIO()
            with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
                if os.path.exists(settings):
                    gz.write((json.dumps({"settings": json.load(open(settings))}, ensure_ascii=False) + "\n").encode())
                for r in sorted(recs, key=lambda r: (r["topic"], r["batch"])):
                    gz.write((json.dumps(r, ensure_ascii=False) + "\n").encode())
            rel = f"retrieval/judgments/{name}/raw/{os.path.basename(rd)}.jsonl.gz"
            os.makedirs(os.path.dirname(os.path.join(OUT, rel)), exist_ok=True)
            open(os.path.join(OUT, rel), "wb").write(buf.getvalue())
            files.append(rel)

    # judged pairs: one row per pooled pair, everything needed to read a grade
    top = {t["topic_id"]: t for t in topics}
    rows = []
    for t, d, g in qrels:
        s = c.execute("""SELECT o.name, s.published_date, s.title, s.body_text FROM stories s
                         LEFT JOIN outlets o USING(outlet_id) WHERE s.article_id = ?""", (d,)).fetchone()
        tp = top[t]
        h = haiku.get("main", {}).get((t, d), {})
        row = {"topic_id": t, "topic_title": tp["title"], "event_date": tp["event_date"],
               "article_id": d, "outlet": s[0], "published_date": s[1], "title": s[2],
               "opening": " ".join((s[3] or "").split()[:OPEN_WORDS]),
               "in_event_window": in_window(s[1], tp["event_date"], tp["end_date"]),
               "grade": g, "haiku_rationale": h.get("rationale"),
               "haiku_repeat_grade": haiku.get("repeat", {}).get((t, d), {}).get("grade")}
        for name, parts in sorted(extra.items()):
            m = parts.get("majority", {}).get((t, d))
            key = name.replace("-", "_").replace(".", "_")
            row[f"{key}_majority"] = m["grade"] if m else None
            row[f"{key}_votes"] = [m["votes_0"], m["votes_1"], m["votes_2"]] if m else None
        rows.append(row)
    files.append(jsonl("retrieval/judged_pairs.jsonl", rows))

    # the paper's runs
    for (run,) in c.execute("SELECT DISTINCT run FROM retrieval_runs WHERE in_paper = 1 ORDER BY run").fetchall():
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

    # dating and wire labels
    for (split,) in c.execute("SELECT DISTINCT split FROM dating_examples ORDER BY split").fetchall():
        files.append(jsonl(f"dating/{split}.jsonl", ({"article_id": a, "year": y, "outlet": o} for a, y, o in c.execute(
            "SELECT article_id, year, outlet FROM dating_examples WHERE split=? ORDER BY rowid", (split,)))))
    for split in ("train", "dev", "test"):
        files.append(jsonl(f"wire/{split}.jsonl", ({"article_id": a, "label": l, "outlet": o, "year": y}
                                                   for a, l, o, y in c.execute(
            "SELECT article_id, label, outlet, year FROM wire_examples WHERE split=? ORDER BY rowid", (split,)))))

    # the annotators' answers (annotate/app.py import-sheet), one row per answer
    human = human_annotations()
    files += human

    files.append(write("README.md", readme(c, files, extra)))
    viewer_parquet(files)
    sums = "".join(f"{hashlib.sha256(open(os.path.join(OUT, r), 'rb').read()).hexdigest()}  {r}\n"
                   for r in sorted(files))
    write("SHA256SUMS", sums)
    print(f"wrote {len(files)} files under {OUT}")


def human_annotations():
    """human/<task>.jsonl from the annotation store: every answer of the five
    pseudonymous annotators (ann1-ann5), with the item's ids and stratum, whether
    the annotator was the item's first or its blind second, and the notes; no
    story text, so the files can go to GitHub as well."""
    store = os.path.join(ANNOTATE, "annotations.sqlite")
    if not os.path.exists(store):
        return []
    a = sqlite3.connect(f"file:{store}?mode=ro", uri=True)
    names = [n for (n,) in a.execute("SELECT name FROM users ORDER BY ord")]
    role = lambda item, user: "first" if names[(item - 1) % len(names)] == user else "second"
    data = os.path.dirname(ANNOTATE)
    gkey = json.load(open(os.path.join(data, "tasks/retrieval/author_sample_key.json")))
    akey = json.load(open(os.path.join(data, "audit/audit_sample_key.json")))["items"]
    byl = {int(r["item"]): r for r in csv.DictReader(open(os.path.join(data, "tasks/wire/byline_audit.csv"),
                                                          encoding="utf-8"))}

    def answers(task, current):
        """(item, user, answer) for answers made on the story the item holds now."""
        got = []
        for item, user, d in a.execute("SELECT item, user, data FROM ann WHERE task = ?", (task,)):
            d = json.loads(d)
            if d.get("_aid") == current(item):
                got.append((item, user, d))
        return sorted(got, key=lambda x: (x[0], role(x[0], x[1]) != "first", x[1]))

    out = []
    rows = [{"item": i, "topic_id": gkey[str(i)][0], "article_id": int(gkey[str(i)][1]), "stratum": gkey[str(i)][2],
             "annotator": u, "role": role(i, u), "grade": int(d["grade"]), "unsure": bool(d.get("unsure")),
             "notes": d.get("notes", "")}
            for i, u, d in answers("grading", lambda i: ":".join(str(x) for x in gkey[str(i)][:2]) if str(i) in gkey else None)]
    out.append(jsonl("human/relevance.jsonl", rows))
    rows = [{"item": i, "article_id": int(akey[str(i)]["article_id"]), "route": akey[str(i)]["route"],
             "era": akey[str(i)]["era"], "annotator": u, "role": role(i, u), "is_story": d.get("is_story"),
             "title_ok": d.get("title_ok"), "body_ok": d.get("body_ok"), "date_ok": d.get("date_ok"),
             "notes": d.get("notes", ""), "judged_record_sha1": d.get("_rec")}
            for i, u, d in answers("audit", lambda i: str(akey[str(i)]["article_id"]) if str(i) in akey else None)]
    out.append(jsonl("human/audit.jsonl", rows))
    rows = [{"item": i, "article_id": int(byl[i]["article_id"]), "outlet": byl[i]["outlet"], "year": int(byl[i]["year"]),
             "label": byl[i]["label"], "annotator": u, "role": role(i, u), "label_correct": d.get("byline_correct"),
             "true_source": d.get("true_source"), "notes": d.get("notes", "")}
            for i, u, d in answers("byline", lambda i: str(byl[i]["article_id"]) if i in byl else None)]
    out.append(jsonl("human/byline.jsonl", rows))
    out.append(write("human/INSTRUCTIONS.txt", open(os.path.join(ANNOTATE, "sheets/INSTRUCTIONS.txt"),
                                                    encoding="utf-8").read()))
    return out


VIEWER = os.path.join(os.path.dirname(OUT), "data")


def viewer_parquet(files):
    """data/<config>/<split>.parquet for every JSON Lines table, same rows."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    groups = {"retrieval/topics.jsonl": ("retrieval_topics", "test"),
              "retrieval/qrels.jsonl": ("retrieval_qrels", "test"),
              "retrieval/judged_pairs.jsonl": ("retrieval_judged_pairs", "test")}
    for rel in files:
        if not rel.endswith(".jsonl"):
            continue
        if rel in groups:
            cfg, split = groups[rel]
        elif rel.startswith("retrieval/judgments/claude-haiku-5-5/"):
            cfg, split = "judgments_claude_haiku", os.path.basename(rel)[:-6]
        elif rel.startswith("retrieval/judgments/deepseek-v4.1-flash/"):
            part = os.path.basename(rel)[:-6]
            cfg, split = ("judgments_deepseek_majority", "test") if part == "majority" else ("judgments_deepseek", part)
        elif rel.startswith("dating/within_"):
            cfg, split = "dating_within_outlet", os.path.basename(rel)[:-6]
        elif rel.startswith("dating/"):
            cfg, split = "dating", os.path.basename(rel)[:-6]
        elif rel.startswith("wire/"):
            cfg, split = "wire", os.path.basename(rel)[:-6]
        elif rel.startswith("human/"):
            cfg, split = "human_" + os.path.basename(rel)[:-6], "test"
        else:
            continue
        rows = [json.loads(x) for x in open(os.path.join(OUT, rel))]
        d = os.path.join(VIEWER, cfg)
        os.makedirs(d, exist_ok=True)
        pq.write_table(pa.Table.from_pylist(rows), os.path.join(d, f"{split}.parquet"), compression="zstd")


def readme(c, files, extra):
    f = lambda n: f"{n:,}"
    grades = dict(c.execute("SELECT grade, COUNT(*) FROM retrieval_qrels GROUP BY grade"))
    rounds = dict(c.execute("SELECT round, COUNT(*) FROM retrieval_judgments GROUP BY round"))
    nt = c.execute("SELECT COUNT(*) FROM retrieval_topics").fetchone()[0]
    dat = dict(c.execute("SELECT split, COUNT(*) FROM dating_examples GROUP BY split"))
    wire = dict(c.execute("SELECT split, COUNT(*) FROM wire_examples GROUP BY split"))
    labels = [l for (l,) in c.execute("SELECT DISTINCT label FROM wire_examples ORDER BY label")]
    nruns = sum(1 for r in files if r.startswith("retrieval/runs/"))
    ds = extra.get("deepseek-v4.1-flash", {})
    nds = sum(1 for k in ds if k.startswith("round"))
    ds_text = (f"- `retrieval/judgments/deepseek-v4.1-flash/round01.jsonl` ... `round{nds:02d}.jsonl`: {nds} independent "
               "rounds by DeepSeek V4.1 Flash (through TokenRouter), each grading the pooled pairs (a few failed batches "
               "left 10 to 20 pairs ungraded in some rounds) under the same "
               "guidelines, topic text and story openings as the Haiku round, the date withheld, the stories "
               "reshuffled and the answers sampled (temperature 0.7) per round; `majority.jsonl` holds the plurality "
               "grade of the rounds with the vote counts (a tie goes to the lower of the tied grades); `raw/` holds every request "
               "(the prompt as sent) and the model's raw reply, round by round (Hugging Face only). Made after the v1.0 "
               "database file (`paper/scripts/e24_assess_open.py`); not in its tables.\n") if nds else ""
    return f"""# TAREEKH ground truth and annotations

Every gold label and every assessor judgment of the TAREEKH benchmarks, as JSON Lines
(one object per line; the dataset card declares each table so that the Hugging Face
viewer shows it) and, for retrieval, in TREC formats. Written by
`pipeline/export_ground_truth.py`; `SHA256SUMS` checks every file. Story ids are the
release's `article_id`: join them to the `corpus` view of `tareekh-v1.0.sqlite` for text.

The qrels and every assessor round below are made by language models (silver). `human/`
holds what five annotators answered on samples of the qrels, the stories and the wire labels,
with an AI assistant's help (see Human annotations).

## Temporal ad hoc retrieval ({nt} topics)

- `retrieval/topics.jsonl`: every topic field: title, description in both forms (dates
  removed, dates stated), narrative, event start and end dates, subject area, the reference
  source the dates were checked against. TREC forms: `topics.dates_removed.txt` (what
  systems read) and `topics.dates_stated.txt` (what the grades follow).
- `retrieval/qrels.jsonl` and `qrels.txt`: the {f(sum(grades.values()))} graded pairs behind the paper's results:
  {f(grades.get(2, 0))} relevant (2), {f(grades.get(1, 0))} partly relevant (1), {f(grades.get(0, 0))} not relevant (0).
- `retrieval/judged_pairs.jsonl` (Hugging Face only): each pair with its topic, the story's
  outlet, date, title and first {OPEN_WORDS} words, whether it ran inside the event's window, the
  qrels grade and the Haiku rationale, and every other assessor's grade.
- `retrieval/judgments/claude-haiku-5-5/`: every Claude Haiku 5.5 round, one file each:
  `main` ({f(rounds.get('main', 0))}, the qrels), `repeat` ({f(rounds.get('repeat', 0))}, a second assessor on a stratified
  sample), `blind`, `blind_repeat` and `dated` (that sample twice without the date and once with
  it), `predate` ({f(rounds.get('predate', 0))} early stories regraded with the date shown).
{ds_text}- `retrieval/runs/*.run.gz`: the {nruns} runs the paper reports (TREC run format, 1,000 per
  topic). Score one with `python pipeline/evaluate_retrieval.py retrieval/qrels.txt RUN`.

How the pairs were judged: the top 30 stories of each run were pooled; an assessor saw the
judging guidelines (`docs/judging_guidelines.md` on GitHub), the topic, and each story's
outlet, title and opening, not its publication date, and graded it 0-2 against the narrative.

## Document dating

`dating/<split>.jsonl`: `article_id`, gold `year`, `outlet`. Train {f(dat.get('train', 0))}, dev {f(dat.get('dev', 0))},
test {f(dat.get('test', 0))}; `within_<outlet>` are single-outlet test sets. Gold years come only from a
URL date or a sitemap filing, never from the text.

## Wire attribution

`wire/<split>.jsonl`: `article_id`, `label` ({", ".join(labels)}), `outlet`, `year`. Train
{f(wire.get('train', 0))}, dev {f(wire.get('dev', 0))}, test {f(wire.get('test', 0))}. Labels come from typed bylines.
{human_readme(files)}"""


def human_readme(files):
    """The README's section on human/, with its counts read from the files."""
    if "human/relevance.jsonl" not in files:
        return ""
    load = lambda t: [json.loads(x) for x in open(os.path.join(OUT, f"human/{t}.jsonl"), encoding="utf-8")]
    rel, aud, byl = load("relevance"), load("audit"), load("byline")
    def twice(rows, field):
        by = collections.defaultdict(list)
        for r in rows:
            by[r["item"]].append(r[field])
        pairs = [v for v in by.values() if len(v) == 2]
        return sum(v[0] == v[1] for v in pairs), len(pairs)
    items = lambda rows: len({r["item"] for r in rows})
    notes = collections.Counter(r["notes"] for r in rel + aud + byl if r["notes"])
    who = collections.defaultdict(set)
    for r in rel + aud + byl:
        if r["notes"]:
            who[r["notes"]].add(r["annotator"])
    shared = sum(1 for n, u in who.items() if len(u) > 1)
    ag, ng = twice(rel, "grade")
    aa, na = twice(aud, "body_ok")
    ab, nb = twice(byl, "label_correct")
    return f"""
## Human annotations (`human/`)

Five annotators, named here only as `ann1` to `ann5`, each filled a CSV sheet (the instructions
and guidelines they had: `human/INSTRUCTIONS.txt`); the sheets came back on 17 December 2026.
One row per answer; `role` is `first` for the item's own annotator and `second` for the blind
second opinion that every third item received; `notes` are as the sheets returned them.

- `human/relevance.jsonl`: {len(rel)} grades (0-2, against the narrative, with `unsure`) of the
  {items(rel)} qrels pairs of a sample stratified by event window and model grade (`stratum`:
  `inside` the window; `outside_relevant` or `outside_not_relevant` by the qrels grade).
- `human/audit.jsonl`: {len(aud)} checks of {items(aud)} stories, 33 from each route x era stratum
  (`route`, `era`), against their pages: a single story (`is_story`), the headline
  (`title_ok`), the complete text (`body_ok`: y, partial, n) and the publication date
  (`date_ok`); `judged_record_sha1` fingerprints the record shown.
- `human/byline.jsonl`: {len(byl)} checks of {items(byl)} wire-task test stories spread over the
  labels: is the `label` right (`label_correct`), and if not, who wrote it (`true_source`).

**How they were made.** The instructions asked annotators not to use AI tools. Afterwards
they reported that they had used an AI assistant to understand the stories and had decided
each answer themselves. Where two annotators answered the same item they agree on {ag} of
{ng} grades, {aa} of {na} body checks and {ab} of {nb} label checks, and {shared} notes recur
word for word across annotators, so the assistant likely shaped many answers. Read these as
AI-assisted human checks, not independent human judgments.
"""


if __name__ == "__main__":
    main()
