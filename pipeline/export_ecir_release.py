"""Build the ECIR release of INDB: the stories, their outlets and their
provenance, and the task files, and nothing else from the working database.

The working database (data/news.db) also holds tables that serve other
projects, among them politicians, their criminal cases and election results.
None of them is part of this release: it is written into a new database from
three tables only.

  indb.sqlite     stories       every row of the collection, with its outlet,
                                URL, dates and their evidence, title, byline
                                and byline type, section, language, text,
                                and, for a row that is not a story, the reason;
                                no raw HTML
                  outlets       name, type, language, city, owner, base URL
                  provenance    every collection and every later change, with
                                the value it replaced
                  articles      a view of stories under the working database's
                                name, so that the paper's scripts run on the
                                release unchanged (NEWS_DB=indb.sqlite)
                  articles_fts  a full-text index of title, subtitle and text,
                                over the stories only (excluded rows and copies
                                are kept in `stories` but not indexed)
  stories.jsonl.gz, outlets.jsonl, provenance.jsonl.gz   the same as JSON Lines
  tasks/          topics (JSON, and TREC format for each topic form), runs
                  (TREC run files, pooled and extra), pool, grades (JSON Lines,
                  and the primary grades as TREC qrels), the assessors' batches,
                  prompts and outputs, the authors' sample, dating and wire
                  splits, judging guidelines
  code/           indb.tar.gz (the collection and repair passes, the
                  datasheet template, CODE.md) and paper.tar.gz (the paper's
                  scripts, their result files under data/, its LaTeX source
                  and the build), each at the
                  commit manifest.json records; manifest.json also maps each
                  copied file to its path in the repositories
  datasheet.md, manifest.json (counts and SHA-256 of every file)

Two columns are added. text_withheld: "robots" where the publisher's
robots.txt now disallows the story's URL to a generic crawler
(check_robots.py), "fabricated" for rows that scripts wrote under real
outlets' URLs, "decoy" for a bot defence's machine-written essays; their
text is left out and metadata kept. sensitive_topic:
1 where the title or text concerns a sexual offence or a child in conflict with
the law, whom Indian law forbids naming; an advisory flag for users, set by a
word list, not a check that no such name is printed.

Reads the working database without writing to it. Writes data/release/ecir/.
Usage: python3 pipeline/export_ecir_release.py [--out data/release/ecir]
"""

import argparse
import gzip
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import sys

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("export_ecir_release")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# rows whose text is withheld because it is not news at all: script-written
# stories under real outlets' URLs, and a bot defence's machine-written decoys
WITHHELD_REASONS = {"fabricated": "fabricated", "cloudflare_labyrinth": "decoy"}
STORY_COLS = ["article_id", "outlet_id", "canonical_url", "published_date", "published_date_precision",
              "date_evidence", "title", "subtitle", "author", "byline_type", "section", "article_type",
              "language", "word_count", "source_type", "wayback_timestamp", "collection_date", "content_hash",
              "body_text", "is_complete", "exclusion_reason", "duplicate_of"]
OUTLET_COLS = ["outlet_id", "name", "slug", "type", "language", "city", "owner_group", "base_url",
               "country", "founded_year"]
PROV_COLS = ["article_id", "source_url", "source_type", "crawl_id", "raw_response_code", "content_type",
             "fetched_at", "parser_version", "notes"]
SENSITIVE = re.compile(r"\b(?:rap(?:e|ed|es|ing|ist)|gang-?raped?|sexual(?:ly)? (?:assault|abuse)\w*|molest\w*|"
                       r"POCSO|child sexual|juvenile (?:accused|offender|in conflict)|minor (?:accused|offender))\b",
                       re.I)
TASK_FILES = [  # (source, path in the release)
    ("paper/data/ecir_topics.json", "tasks/retrieval/topics.json"),
    ("data/ecir/tasks/retrieval/runs", "tasks/retrieval/runs"),
    ("data/ecir/tasks/retrieval/pool.jsonl", "tasks/retrieval/pool.jsonl"),
    ("data/ecir/tasks/retrieval/judgments", "tasks/retrieval/judgments"),
    ("data/ecir/tasks/retrieval/assess", "tasks/retrieval/assess"),
    ("data/ecir/tasks/retrieval/llm_windows.json", "tasks/retrieval/llm_windows.json"),
    ("data/ecir/tasks/retrieval/feedback_windows.json", "tasks/retrieval/feedback_windows.json"),
    ("data/ecir/tasks/retrieval/author_sample.csv", "tasks/retrieval/author_sample.csv"),
    ("docs/ecir/judging_guidelines.md", "tasks/retrieval/judging_guidelines.md"),
    # the splits, their masked text and the within-outlet sets (e03_dating.py)
    ("data/ecir/tasks/dating", "tasks/dating"),
    ("data/ecir/tasks/wire/train.jsonl", "tasks/wire/train.jsonl"),
    ("data/ecir/tasks/wire/dev.jsonl", "tasks/wire/dev.jsonl"),
    ("data/ecir/tasks/wire/test.jsonl", "tasks/wire/test.jsonl"),
    ("data/ecir/tasks/wire/byline_audit.csv", "tasks/wire/byline_audit.csv"),
    # the per-story and per-host results behind the paper's checks and baselines
    ("data/ecir/refetch_sample.jsonl", "checks/refetch_sample.jsonl"),
    ("data/ecir/robots_check.json", "checks/robots_check.json"),
    # the event counts of the paper's Section 5, with the patterns that made them
    ("paper/data/ecir_events.json", "checks/events.json"),
    ("paper/data/ecir_dating.json", "tasks/dating/results.json"),
    ("paper/data/ecir_wire.json", "tasks/wire/results.json"),
    ("paper/data/ecir_transformer.json", "tasks/transformer_results.json"),
    ("docs/ecir/datasheet.md", "datasheet.md"),
]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def trec_files(out):
    """The primary grades as TREC qrels, and each topic form as TREC topics."""
    sys.path.insert(0, os.path.join(ROOT, "paper", "scripts"))
    from e05_retrieval import strip_dates
    with open(os.path.join(out, "qrels.txt"), "w") as f:
        for line in open(os.path.join(ROOT, "data/ecir/tasks/retrieval/judgments/claude-haiku-5-5.jsonl")):
            r = json.loads(line)
            f.write(f"{r['topic']} 0 {r['article_id']} {r['grade']}\n")
    topics = json.load(open(os.path.join(ROOT, "paper/data/ecir_topics.json")))
    # the dates-removed form holds the title and description exactly as the nd_
    # runs queried them; its narrative is not stripped mechanically (that left
    # contradictions), but points to the dates-stated narrative the grades follow
    for form, fix in (("dates_stated", lambda x: x), ("dates_removed", strip_dates)):
        with open(os.path.join(out, f"topics.{form}.txt"), "w") as f:
            for t in topics:
                narr = (t["narrative"] if form == "dates_stated" else
                        "Judged against the narrative of this topic in topics.dates_stated.txt, "
                        "which states the event's dates; systems should not read it.")
                f.write(f"<top>\n<num> Number: {t['id']}\n<title> {fix(t['title'])}\n\n"
                        f"<desc> Description:\n{fix(t['description'])}\n\n<narr> Narrative:\n"
                        f"{narr}\n</top>\n\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(ROOT, "data", "news.db"))
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "release", "ecir"))
    args = ap.parse_args()
    # the code that builds the release, taken before the datasheet below is re-rendered
    code = code_version()
    src = sqlite3.connect(f"file:{os.path.abspath(args.db)}?mode=ro", uri=True)
    robots = os.path.join(ROOT, "data", "ecir", "robots_check.json")
    if not os.path.exists(robots):
        raise SystemExit("run pipeline/check_robots.py first")
    withheld = set(json.load(open(robots))["disallowed_ids"])
    os.makedirs(args.out, exist_ok=True)
    db_path = os.path.join(args.out, "indb.sqlite")
    if os.path.exists(db_path):
        os.remove(db_path)
    dst = sqlite3.connect(db_path)
    dst.execute("PRAGMA journal_mode=OFF")
    dst.execute("PRAGMA synchronous=OFF")
    dst.execute(f"""CREATE TABLE stories ({", ".join(STORY_COLS)}, text_withheld TEXT, sensitive_topic INTEGER,
                    PRIMARY KEY (article_id))""")
    dst.execute(f"CREATE TABLE outlets ({', '.join(OUTLET_COLS)}, PRIMARY KEY (outlet_id))")
    dst.execute(f"CREATE TABLE provenance ({', '.join(PROV_COLS)})")

    counts = {"stories_rows": 0, "stories": 0, "text_withheld_robots": 0, "sensitive_topic": 0,
              "sensitive_topic_stories": 0}
    with gzip.open(os.path.join(args.out, "stories.jsonl.gz"), "wt", encoding="utf-8") as js:
        batch = []
        for row in src.execute(f"SELECT {', '.join(STORY_COLS)} FROM articles ORDER BY article_id"):
            r = dict(zip(STORY_COLS, row))
            # an undated story's date is NULL in the release (a few rows hold '')
            if not r["published_date"]:
                r["published_date"], r["published_date_precision"] = None, None
            # word_count from the stored text: not every text repair updated the
            # working column (round-25 review)
            if r["body_text"] is not None:
                r["word_count"] = len(r["body_text"].split())
            r["text_withheld"] = ("robots" if r["article_id"] in withheld else
                                  WITHHELD_REASONS.get(r["exclusion_reason"]))
            if r["text_withheld"]:
                r["body_text"] = None
                counts["text_withheld_" + r["text_withheld"]] = counts.get("text_withheld_" + r["text_withheld"], 0) + 1
            r["sensitive_topic"] = int(bool(SENSITIVE.search((r["title"] or "") + "\n" + (r["body_text"] or ""))))
            counts["stories_rows"] += 1
            story = r["is_complete"] == 1 and r["duplicate_of"] is None
            counts["stories"] += story
            counts["sensitive_topic"] += r["sensitive_topic"]
            counts["sensitive_topic_stories"] += r["sensitive_topic"] and story
            js.write(json.dumps(r, ensure_ascii=False) + "\n")
            batch.append(tuple(r[c] for c in STORY_COLS) + (r["text_withheld"], r["sensitive_topic"]))
            if len(batch) >= 5000:
                dst.executemany(f"INSERT INTO stories VALUES ({', '.join('?' * (len(STORY_COLS) + 2))})", batch)
                batch = []
        if batch:
            dst.executemany(f"INSERT INTO stories VALUES ({', '.join('?' * (len(STORY_COLS) + 2))})", batch)
    logger.info("stories written: %s", counts)

    outlets = [dict(zip(OUTLET_COLS, r)) for r in src.execute(f"SELECT {', '.join(OUTLET_COLS)} FROM outlets")]
    dst.executemany(f"INSERT INTO outlets VALUES ({', '.join('?' * len(OUTLET_COLS))})",
                    [tuple(o[c] for c in OUTLET_COLS) for o in outlets])
    with open(os.path.join(args.out, "outlets.jsonl"), "w") as f:
        for o in outlets:
            f.write(json.dumps(o, ensure_ascii=False) + "\n")
    counts["outlets"] = len(outlets)

    n = 0
    with gzip.open(os.path.join(args.out, "provenance.jsonl.gz"), "wt", encoding="utf-8") as js:
        batch = []
        for row in src.execute(f"SELECT {', '.join(PROV_COLS)} FROM provenance ORDER BY rowid"):
            js.write(json.dumps(dict(zip(PROV_COLS, row)), ensure_ascii=False) + "\n")
            batch.append(row)
            n += 1
            if len(batch) >= 20000:
                dst.executemany(f"INSERT INTO provenance VALUES ({', '.join('?' * len(PROV_COLS))})", batch)
                batch = []
        if batch:
            dst.executemany(f"INSERT INTO provenance VALUES ({', '.join('?' * len(PROV_COLS))})", batch)
    counts["provenance_rows"] = n
    dst.execute("CREATE INDEX provenance_article ON provenance(article_id)")
    dst.execute("CREATE INDEX stories_outlet_date ON stories(outlet_id, published_date)")
    dst.execute("CREATE VIEW articles AS SELECT * FROM stories")
    dst.execute("""CREATE VIRTUAL TABLE articles_fts USING fts5(title, subtitle, body_text,
                   content='stories', content_rowid='article_id')""")
    # stories only: an excluded row is kept for the record, not for search
    dst.execute("""INSERT INTO articles_fts(rowid, title, subtitle, body_text)
                   SELECT article_id, title, subtitle, body_text FROM stories
                   WHERE is_complete = 1 AND duplicate_of IS NULL""")
    dst.commit()
    tables = [t for (t,) in dst.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    # every pass that wrote a provenance record, its record count and its script
    # in code/indb.tar.gz (None where the code was not kept: see CODE.md)
    writers = {}
    for w, n in dst.execute("""SELECT CASE WHEN instr(parser_version, '/') > 0
                                           THEN substr(parser_version, 1, instr(parser_version, '/') - 1)
                                           ELSE parser_version END, COUNT(*) FROM provenance GROUP BY 1 ORDER BY 2 DESC"""):
        script = SCRIPT_OF.get(w, f"pipeline/{w}.py")
        writers[w] = {"records": n, "script": script if script and os.path.exists(os.path.join(ROOT, script)) else None}
    dst.close()
    logger.info("database tables: %s", tables)

    # a release directory left from an earlier export would otherwise keep files
    # this one no longer ships
    shutil.rmtree(os.path.join(args.out, "tasks"), ignore_errors=True)
    for s, d in TASK_FILES:
        s, d = os.path.join(ROOT, s), os.path.join(args.out, d)
        if not os.path.exists(s):
            logger.warning("missing %s", s)
            continue
        os.makedirs(os.path.dirname(d), exist_ok=True)
        if os.path.isdir(s):
            # grades from an earlier protocol (judgments/earlier) are not part of the release
            shutil.copytree(s, d, ignore=shutil.ignore_patterns("earlier"))
        else:
            shutil.copy2(s, d)
    trec_files(os.path.join(args.out, "tasks", "retrieval"))
    code_archives(args.out, code)
    # the datasheet quotes this export's counts: write them, render the datasheet
    # from them (e15_datasheet.py), and ship that rendering, so the copy in the
    # release always agrees with the release
    rel_json = os.path.join(ROOT, "paper", "data", "ecir_release.json")
    prev_bytes = json.load(open(rel_json)).get("bytes") if os.path.exists(rel_json) else None
    with open(rel_json, "w") as f:
        json.dump({"counts": counts, "database_tables": tables, "bytes": prev_bytes}, f, indent=1)
    import subprocess
    subprocess.run([sys.executable, os.path.join(ROOT, "paper", "scripts", "e15_datasheet.py")], check=True)
    shutil.copy2(os.path.join(ROOT, "docs", "ecir", "datasheet.md"), os.path.join(args.out, "datasheet.md"))
    files = {}
    for dirpath, _, names in os.walk(args.out):
        for name in sorted(names):
            if name == "manifest.json" and dirpath == args.out:     # this file itself
                continue
            p = os.path.join(dirpath, name)
            files[os.path.relpath(p, args.out)] = {"bytes": os.path.getsize(p), "sha256": sha256(p)}
    with open(os.path.join(args.out, "manifest.json"), "w") as f:
        # where each copied file comes from in the repositories (the datasheet cites those paths)
        sources = {d: s for s, d in TASK_FILES}
        json.dump({"code": code, "counts": counts, "database_tables": tables, "sources": sources,
                   "provenance_writers": writers, "files": files}, f, indent=1)
    with open(os.path.join(ROOT, "paper", "data", "ecir_release.json"), "w") as f:
        json.dump({"counts": counts, "database_tables": tables,
                   "bytes": sum(v["bytes"] for v in files.values())}, f, indent=1)
    logger.info("release written to %s: %s", args.out, counts)


# the code behind the release and the paper's numbers, shipped with them: the
# collection and repair passes, and the paper's scripts (the ICWSM-era analysis
# scripts, a0*.py, are not part of this release)
CODE_PATHS = {
    # the repository README and db/ describe the working database and an earlier
    # paper (round-22 review), so they stay out; docs/ecir/CODE.md describes the bundle
    "indb": (ROOT, ["pipeline", "docs/ecir/*.md", "Makefile", "requirements.txt", "pyproject.toml", "LICENSE",
                  # the earlier crawls' scripts, which document how those rows were made (round-40 review)
                  "archive/scrapers", "archive/README.md",
                  # the site on which the authors fill the hand-check sheets
                  "annotate/app.py"]),
    "paper": (os.path.join(ROOT, "paper"), ["scripts/e*.py", "scripts/gen_diagram.py", "data/ecir_*.json",
                                            "latex/ecir", "docs/datasheet.md", "Makefile"]),
}


# provenance writers whose name is not their script's
SCRIPT_OF = {"recover_dates": "pipeline/recover_missing_dates.py", "normalize_sections": None}


def code_archives(out, code):
    """code/<repo>.tar.gz: each repository's tracked files at the commit the
    manifest records (git archive, so uncommitted changes are not in it; the
    manifest says whether there were any)."""
    import subprocess
    os.makedirs(os.path.join(out, "code"), exist_ok=True)
    for name, (path, paths) in CODE_PATHS.items():
        if not code.get(name):
            logger.warning("no commit for %s: code not archived", name)
            continue
        dest = os.path.abspath(os.path.join(out, "code", f"{name}.tar.gz"))   # git -C moves the cwd
        subprocess.run(["git", "-C", path, "archive", "--format=tar.gz", f"--prefix={name}/", "-o", dest,
                        code[name]["commit"], "--", *paths], check=True)


def code_version():
    """The commits of the code that built this release (this repository and its
    paper submodule), and whether either had uncommitted changes."""
    import subprocess
    out = {}
    for name, path in (("indb", ROOT), ("paper", os.path.join(ROOT, "paper"))):
        try:
            sha = subprocess.run(["git", "-C", path, "rev-parse", "HEAD"], capture_output=True,
                                 text=True, check=True).stdout.strip()
            dirty = subprocess.run(["git", "-C", path, "status", "--porcelain", "--untracked-files=no"],
                                   capture_output=True, text=True, check=True).stdout.strip()
            out[name] = {"commit": sha, "uncommitted_changes": bool(dirty)}
        except (OSError, subprocess.CalledProcessError):
            out[name] = None
    return out


if __name__ == "__main__":
    main()
