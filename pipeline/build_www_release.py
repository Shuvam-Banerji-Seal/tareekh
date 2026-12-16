"""Pack the TAREEKH release into ONE SQLite file for the public Hugging Face repo.

The ECIR export (pipeline/export_ecir_release.py) leaves a directory: indb.sqlite
(stories, outlets, provenance, plus a full-text index) and the task files under
tasks/ and checks/. Users asked for a single file, so this script copies the three
data tables without the full-text index (rebuildable with one statement, see the
card) and loads every task file into tables of the same database:

  stories, outlets, provenance        the collection, as exported
  corpus (view)                       the usable distinct stories
  dating_examples, wire_examples      task splits, with the text the models read
  retrieval_topics, retrieval_qrels, retrieval_runs, retrieval_judgments,
  retrieval_windows, retrieval_pool   temporal ad hoc retrieval
  artefacts                           every other release file, verbatim
                                      (guidelines, prompts, assessor batches and
                                      outputs, checks, results, datasheet)
  meta                                version, licence, build provenance, counts

Nothing is recomputed: every row comes from the export, so the counts in the
paper (made from the same export) hold for this file. Run from the repo root:

  python pipeline/build_www_release.py [--out data/release/www/tareekh-v1.0.sqlite]

then compress with zstd (see Makefile target `www-release`).
"""

import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
import sqlite3
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data/release/ecir")
VERSION = "1.0"

CORE_TABLES = ("outlets", "stories", "provenance")


def git_head(path):
    try:
        out = subprocess.run(["git", "-C", path, "rev-parse", "HEAD"],
                             capture_output=True, text=True, check=True)
        return out.stdout.strip()
    except subprocess.CalledProcessError:
        return None


def read_jsonl(path):
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)


def copy_core(dst, src_path):
    dst.execute("ATTACH DATABASE ? AS src", (f"file:{src_path}?mode=ro",))
    for t in CORE_TABLES:
        (sql,) = dst.execute(
            "SELECT sql FROM src.sqlite_master WHERE type='table' AND name=?", (t,)
        ).fetchone()
        dst.execute(sql)
        dst.execute(f"INSERT INTO main.{t} SELECT * FROM src.{t}")
        print(f"  {t}: {dst.execute(f'SELECT COUNT(*) FROM main.{t}').fetchone()[0]:,}",
              flush=True)
    for (sql,) in dst.execute(
            "SELECT sql FROM src.sqlite_master WHERE type='index' AND sql IS NOT NULL "
            "AND tbl_name IN ('outlets','stories','provenance')").fetchall():
        dst.execute(sql)
    dst.commit()
    dst.execute("DETACH DATABASE src")


def load_dating(dst):
    d = os.path.join(SRC, "tasks/dating")
    dst.execute("""CREATE TABLE dating_examples (
        article_id INTEGER NOT NULL, split TEXT NOT NULL, year INTEGER NOT NULL,
        outlet TEXT, masked_text TEXT,
        PRIMARY KEY (split, article_id))""")
    masked = {}
    for split in ("train", "dev", "test"):
        for r in read_jsonl(os.path.join(d, f"{split}_masked.jsonl")):
            masked[(split, r["article_id"])] = r["text"]
    n = 0
    for f in sorted(os.listdir(d)):
        if not f.endswith(".jsonl") or f.endswith("_masked.jsonl"):
            continue
        split = f[:-len(".jsonl")]
        for r in read_jsonl(os.path.join(d, f)):
            dst.execute("INSERT INTO dating_examples VALUES (?,?,?,?,?)",
                        (r["article_id"], split, r["year"], r.get("outlet"),
                         masked.get((split, r["article_id"]))))
            n += 1
    print(f"  dating_examples: {n:,}", flush=True)


def load_wire(dst):
    d = os.path.join(SRC, "tasks/wire")
    dst.execute("""CREATE TABLE wire_examples (
        article_id INTEGER NOT NULL, split TEXT NOT NULL, outlet TEXT, year INTEGER,
        label TEXT NOT NULL, author TEXT, url TEXT, text TEXT, masked_text TEXT,
        PRIMARY KEY (split, article_id))""")
    n = 0
    for split in ("train", "dev", "test"):
        for r in read_jsonl(os.path.join(d, f"{split}.jsonl")):
            dst.execute("INSERT INTO wire_examples VALUES (?,?,?,?,?,?,?,?,?)",
                        (int(r["id"]), split, r.get("outlet"), r.get("year"), r["label"],
                         r.get("author"), r.get("url"), r.get("text"), r.get("masked")))
            n += 1
    print(f"  wire_examples: {n:,}", flush=True)


def parse_trec_topics(path):
    """topic id -> (description) from a TREC-format topic file."""
    out, cur, field = {}, None, None
    buf = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            s = line.rstrip("\n")
            if s.startswith("<num>"):
                cur = s.split(":", 1)[1].strip()
                buf = {"desc": [], "narr": []}
                field = None
            elif s.startswith("<title>"):
                buf["title"] = s[len("<title>"):].strip()
                field = None
            elif s.startswith("<desc>"):
                field = "desc"
            elif s.startswith("<narr>"):
                field = "narr"
            elif s.startswith("</top>"):
                out[cur] = {"title": buf.get("title"),
                            "desc": " ".join(x for x in buf["desc"] if x).strip(),
                            "narr": " ".join(x for x in buf["narr"] if x).strip()}
                cur, field = None, None
            elif cur and field:
                buf[field].append(s.strip())
    return out


def load_retrieval(dst):
    d = os.path.join(SRC, "tasks/retrieval")
    topics = json.load(open(os.path.join(d, "topics.json"), encoding="utf-8"))
    removed = parse_trec_topics(os.path.join(d, "topics.dates_removed.txt"))
    stated = parse_trec_topics(os.path.join(d, "topics.dates_stated.txt"))
    dst.execute("""CREATE TABLE retrieval_topics (
        topic_id TEXT PRIMARY KEY, year INTEGER, event_date TEXT, end_date TEXT,
        category TEXT, title TEXT, description TEXT, narrative TEXT,
        description_dates_removed TEXT, description_dates_stated TEXT,
        date_source TEXT, collected_for_event TEXT)""")
    for t in topics:
        dst.execute("INSERT INTO retrieval_topics VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (t["id"], t["year"], t["event_date"], t["end_date"], t["category"],
                     t["title"], t["description"], t["narrative"],
                     removed.get(t["id"], {}).get("desc"),
                     stated.get(t["id"], {}).get("desc"),
                     json.dumps(t.get("source"), ensure_ascii=False)
                     if not isinstance(t.get("source"), str) else t.get("source"),
                     t.get("collected_for_event") or None))
    print(f"  retrieval_topics: {len(topics)}", flush=True)

    dst.execute("""CREATE TABLE retrieval_qrels (
        topic_id TEXT NOT NULL, article_id INTEGER NOT NULL, grade INTEGER NOT NULL,
        PRIMARY KEY (topic_id, article_id))""")
    n = 0
    with open(os.path.join(d, "qrels.txt"), encoding="utf-8") as fh:
        for line in fh:
            p = line.split()
            if len(p) == 4:
                dst.execute("INSERT INTO retrieval_qrels VALUES (?,?,?)",
                            (p[0], int(p[2]), int(p[3])))
                n += 1
    print(f"  retrieval_qrels: {n:,}", flush=True)

    dst.execute("""CREATE TABLE retrieval_runs (
        run TEXT NOT NULL, topic_id TEXT NOT NULL, article_id INTEGER NOT NULL,
        rank INTEGER NOT NULL, score REAL, in_paper INTEGER NOT NULL,
        PRIMARY KEY (run, topic_id, rank))""")
    n = 0
    for sub, in_paper in (("runs", 1), ("runs/extra", 0)):
        rd = os.path.join(d, sub)
        for f in sorted(os.listdir(rd)):
            if not f.endswith(".run"):
                continue
            name = f[:-4] if in_paper else "extra/" + f[:-4]
            with open(os.path.join(rd, f), encoding="utf-8") as fh:
                for line in fh:
                    p = line.split()
                    if len(p) >= 5:
                        dst.execute("INSERT INTO retrieval_runs VALUES (?,?,?,?,?,?)",
                                    (name, p[0], int(p[2]), int(p[3]), float(p[4]),
                                     in_paper))
                        n += 1
    print(f"  retrieval_runs: {n:,}", flush=True)

    dst.execute("""CREATE TABLE retrieval_judgments (
        round TEXT NOT NULL, topic_id TEXT NOT NULL, article_id INTEGER NOT NULL,
        model TEXT, grade INTEGER, unsure INTEGER, rationale TEXT, date_shown INTEGER,
        batch TEXT, judged_at TEXT)""")
    n = 0
    jd = os.path.join(d, "judgments")
    for f in sorted(os.listdir(jd)):
        if not f.endswith(".jsonl"):
            continue
        rnd = f[:-len(".jsonl")].split(".", 1)
        rnd = rnd[1] if len(rnd) == 2 else "main"
        for r in read_jsonl(os.path.join(jd, f)):
            dst.execute("INSERT INTO retrieval_judgments VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (rnd, r["topic"], r["article_id"], r.get("model"), r.get("grade"),
                         int(bool(r.get("unsure"))), r.get("raw"),
                         int(bool(r.get("date_shown"))), r.get("batch"), r.get("at")))
            n += 1
    print(f"  retrieval_judgments: {n:,}", flush=True)

    dst.execute("""CREATE TABLE retrieval_windows (
        topic_id TEXT NOT NULL, source TEXT NOT NULL, start_date TEXT, end_date TEXT,
        PRIMARY KEY (topic_id, source))""")
    llm = json.load(open(os.path.join(d, "llm_windows.json"), encoding="utf-8"))
    for tid, v in llm["per_topic"].items():
        w = v.get("window") or [None, None]
        dst.execute("INSERT INTO retrieval_windows VALUES (?,?,?,?)",
                    (tid, "llm", w[0], w[1]))
    fb = json.load(open(os.path.join(d, "feedback_windows.json"), encoding="utf-8"))
    for tid, w in fb["windows"].items():
        w = w or [None, None]
        dst.execute("INSERT INTO retrieval_windows VALUES (?,?,?,?)",
                    (tid, "feedback", w[0], w[1]))

    dst.execute("""CREATE TABLE retrieval_pool (
        topic_id TEXT NOT NULL, article_id INTEGER NOT NULL,
        PRIMARY KEY (topic_id, article_id))""")
    n = 0
    for r in read_jsonl(os.path.join(d, "pool.jsonl")):
        dst.execute("INSERT OR IGNORE INTO retrieval_pool VALUES (?,?)",
                    (r["topic"], r["article_id"]))
        n += 1
    print(f"  retrieval_pool: {n:,}", flush=True)


# Files whose content is already in a table above are not duplicated.
SKIP = {
    "indb.sqlite", "stories.jsonl.gz", "provenance.jsonl.gz", "outlets.jsonl",
    "tasks/retrieval/pool.jsonl", "tasks/retrieval/qrels.txt",
}
SKIP_PREFIX = ("tasks/dating/", "tasks/wire/train.jsonl", "tasks/wire/dev.jsonl",
               "tasks/wire/test.jsonl", "tasks/retrieval/runs/",
               "tasks/retrieval/judgments/", "code/")


def load_artefacts(dst):
    dst.execute("""CREATE TABLE artefacts (
        path TEXT PRIMARY KEY, bytes INTEGER NOT NULL, sha256 TEXT NOT NULL,
        content TEXT NOT NULL)""")
    n = 0
    for base, _, files in os.walk(SRC):
        for f in sorted(files):
            full = os.path.join(base, f)
            rel = os.path.relpath(full, SRC)
            if rel in SKIP or rel.startswith(SKIP_PREFIX):
                # dating results are not in a table; keep them
                if not (rel.startswith("tasks/dating/") and rel.endswith("results.json")):
                    continue
            raw = open(full, "rb").read()
            if rel.endswith(".gz"):
                raw = gzip.decompress(raw)
                rel = rel[:-3]
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                print(f"  skip binary artefact {rel}", file=sys.stderr)
                continue
            dst.execute("INSERT INTO artefacts VALUES (?,?,?,?)",
                        (rel, len(raw), hashlib.sha256(raw).hexdigest(), text))
            n += 1
    print(f"  artefacts: {n}", flush=True)


def write_meta(dst, src_manifest):
    dst.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    counts = dict(dst.execute("""SELECT 'stories_rows', COUNT(*) FROM stories UNION ALL
        SELECT 'stories', COUNT(*) FROM corpus UNION ALL
        SELECT 'outlets', COUNT(*) FROM outlets UNION ALL
        SELECT 'provenance_rows', COUNT(*) FROM provenance""").fetchall())
    meta = {
        "name": "TAREEKH: three decades of the Indian English-language press, dated with evidence",
        "version": VERSION,
        "homepage": "https://huggingface.co/datasets/ShuvBan/tareekh",
        "code": "https://github.com/Shuvam-Banerji-Seal/tareekh",
        "built_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "licence_data": "CC BY-NC-SA 4.0 for metadata, date evidence, provenance, exclusion labels, task files, "
                        "topics, runs, grades and documentation; story text remains its publishers' copyright, "
                        "redistributed for non-commercial research and text-and-data mining only",
        "licence_code": "MIT",
        "export_manifest_code": json.dumps(src_manifest.get("code")),
        "build_commit": git_head(ROOT) or "",
        "counts": json.dumps(counts),
        "usable_story_filter": "is_complete = 1 AND duplicate_of IS NULL",
    }
    for k, v in meta.items():
        dst.execute("INSERT INTO meta VALUES (?,?)", (k, str(v)))
    return counts


def check_fresh(src_manifest):
    """Refuse to build from a release folder whose copies have gone stale: every
    file the export copied must still equal its source in the working repository
    (a missing source is allowed: the copy is then the only one)."""
    import hashlib as _h
    h = lambda p: _h.sha256(open(p, "rb").read()).hexdigest()
    stale = []
    for rel, src in src_manifest.get("sources", {}).items():
        a, b = os.path.join(SRC, rel), os.path.join(ROOT, src)
        pairs = []
        if os.path.isdir(a):
            for base, _, files in os.walk(a):
                for f in files:
                    pa = os.path.join(base, f)
                    pairs.append((pa, os.path.join(b, os.path.relpath(pa, a))))
        elif os.path.exists(a):
            pairs.append((a, b))
        stale += [x for x, y in pairs if os.path.exists(y) and h(x) != h(y)]
    if stale:
        sys.exit("stale copies in the release folder (re-run the export or refresh them): "
                 + ", ".join(os.path.relpath(x, ROOT) for x in stale[:10]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "data/release/www/tareekh-v1.0.sqlite"))
    a = ap.parse_args()
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    if os.path.exists(a.out):
        os.remove(a.out)
    src_manifest = json.load(open(os.path.join(SRC, "manifest.json"), encoding="utf-8"))
    check_fresh(src_manifest)

    dst = sqlite3.connect(a.out)
    dst.execute("PRAGMA journal_mode=OFF")
    dst.execute("PRAGMA synchronous=OFF")
    dst.execute("PRAGMA page_size=4096")
    print("core tables", flush=True)
    copy_core(dst, os.path.join(SRC, "indb.sqlite"))
    dst.execute("""CREATE VIEW corpus AS SELECT * FROM stories
                   WHERE is_complete = 1 AND duplicate_of IS NULL""")
    print("tasks", flush=True)
    load_dating(dst)
    load_wire(dst)
    load_retrieval(dst)
    load_artefacts(dst)
    counts = write_meta(dst, src_manifest)
    dst.commit()

    want = src_manifest["counts"]
    for k in ("stories_rows", "stories", "outlets", "provenance_rows"):
        if counts[k] != want[k]:
            sys.exit(f"count mismatch for {k}: {counts[k]} vs export {want[k]}")
    print("counts match the export:", counts, flush=True)
    dst.execute("ANALYZE")
    dst.commit()
    dst.execute("VACUUM")
    dst.close()
    print("wrote", a.out, f"{os.path.getsize(a.out)/1e9:.2f} GB")


if __name__ == "__main__":
    main()
