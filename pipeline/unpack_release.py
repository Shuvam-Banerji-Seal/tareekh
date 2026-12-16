"""Lay out the public TAREEKH release so the paper's scripts run on it.

The release is one SQLite file (tareekh-v1.0.sqlite, after `zstd -d`). The
analysis scripts in paper/scripts/ were written against the working repository's
layout: they read the database through a view called `articles` and the task
files from data/ecir/... . This script, run once from the repository root,

  1. adds the view `articles` (all rows of `stories`) to the database, and
  2. writes every task file the release stores back to the path the scripts read
     (the `sources` map of the stored manifest.json), and every stored artefact
     under data/release/ecir/ as in the original release folder.

  python pipeline/unpack_release.py data/release/www/tareekh-v1.0.sqlite

then, for instance:
  make -C paper www-verify                       # recompute the paper's numbers from the file
  cd paper && make ecir DB=$PWD/../data/release/www/tareekh-v1.0.sqlite   # the full analysis
"""

import argparse
import json
import os
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("db", help="the decompressed release file")
    a = ap.parse_args()
    c = sqlite3.connect(a.db)
    c.execute("CREATE VIEW IF NOT EXISTS articles AS SELECT * FROM stories")
    c.commit()
    print("view `articles` ready")

    rel = os.path.join(ROOT, "data/release/ecir")
    arts = dict(c.execute("SELECT path, content FROM artefacts"))
    for path, text in arts.items():
        write(os.path.join(rel, path), text)
    print(f"{len(arts)} artefacts written under {os.path.relpath(rel, ROOT)}/")

    # task tables back to their files, in the formats the scripts read
    tasks = os.path.join(rel, "tasks")
    for split in [s for (s,) in c.execute("SELECT DISTINCT split FROM dating_examples")]:
        rows = c.execute("SELECT article_id, year, outlet, masked_text FROM dating_examples WHERE split=? ORDER BY rowid",
                         (split,)).fetchall()
        write(os.path.join(tasks, "dating", f"{split}.jsonl"),
              "".join(json.dumps({"article_id": i, "year": y, "outlet": o}) + "\n" for i, y, o, _ in rows))
        if split in ("train", "dev", "test"):
            write(os.path.join(tasks, "dating", f"{split}_masked.jsonl"),
                  "".join(json.dumps({"article_id": i, "year": y, "text": t}, ensure_ascii=False) + "\n"
                          for i, y, _, t in rows))
    for split in ("train", "dev", "test"):
        rows = c.execute("""SELECT article_id, outlet, year, label, url, author, text, masked_text
                            FROM wire_examples WHERE split=? ORDER BY rowid""", (split,)).fetchall()
        write(os.path.join(tasks, "wire", f"{split}.jsonl"),
              "".join(json.dumps({"id": i, "outlet": o, "year": y, "label": l, "url": u, "author": au,
                                  "text": t, "masked": m}, ensure_ascii=False) + "\n"
                      for i, o, y, l, u, au, t, m in rows))
    ret = os.path.join(tasks, "retrieval")
    write(os.path.join(ret, "qrels.txt"),
          "".join(f"{t} 0 {d} {g}\n" for t, d, g in c.execute(
              "SELECT topic_id, article_id, grade FROM retrieval_qrels ORDER BY topic_id, article_id")))
    runs = {}
    for r, t, d, k, s in c.execute("SELECT run, topic_id, article_id, rank, score FROM retrieval_runs ORDER BY run, topic_id, rank"):
        runs.setdefault(r, []).append(f"{t} Q0 {d} {k} {s:.6f} {r.split('/')[-1]}\n")
    for r, lines in runs.items():
        write(os.path.join(ret, "runs", r + ".run"), "".join(lines))
    for rnd in [x for (x,) in c.execute("SELECT DISTINCT round FROM retrieval_judgments")]:
        name = "claude-haiku-5-5" + ("" if rnd == "main" else "." + rnd) + ".jsonl"
        rows = c.execute("""SELECT topic_id, article_id, model, grade, unsure, rationale, date_shown, batch, judged_at
                            FROM retrieval_judgments WHERE round=? ORDER BY rowid""", (rnd,)).fetchall()
        write(os.path.join(ret, "judgments", name),
              "".join(json.dumps({"topic": t, "article_id": d, "model": m, "grade": g, "unsure": bool(u), "raw": r,
                                  "date_shown": bool(ds), "at": at, "batch": b}, ensure_ascii=False) + "\n"
                      for t, d, m, g, u, r, ds, b, at in rows))
    print("task files written under", os.path.relpath(tasks, ROOT))

    # the same files at the working-repository paths the scripts read
    manifest = json.loads(arts.get("manifest.json", "{}"))
    n = 0
    for rel_path, src in manifest.get("sources", {}).items():
        a_path = os.path.join(rel, rel_path)
        dst = os.path.join(ROOT, src)
        if os.path.isdir(a_path):
            for base, _, files in os.walk(a_path):
                for f in files:
                    full = os.path.join(base, f)
                    write(os.path.join(dst, os.path.relpath(full, a_path)), open(full, encoding="utf-8").read())
                    n += 1
        elif os.path.exists(a_path):
            write(dst, open(a_path, encoding="utf-8").read())
            n += 1
    print(f"{n} files placed at their working-repository paths (manifest `sources`)")


if __name__ == "__main__":
    main()
