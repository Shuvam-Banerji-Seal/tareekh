"""Profile the public release file, so the WWW paper, its figures and the
dataset card all quote the file a reader downloads.

Reads data/release/www/tareekh-v1.0.sqlite (built by pipeline/build_www_release.py)
and writes paper/data/www_release.json. The route of a story is defined as in
e01_ecir_profile.py: an archived capture if it has a capture time or came from the
Wayback Machine, else a publisher-sitemap story if collect_live read it, else a
publisher page read directly (or from Common Crawl) by an earlier crawl.
"""

import collections
import hashlib
import json
import os
import sqlite3
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
REL = os.path.join(ROOT, "data/release/www")
DB = os.environ.get("INDB_RELEASE", os.path.join(REL, "tareekh-v1.0.sqlite"))
OUT = os.path.join(HERE, "..", "data", "www_release.json")
FIRST, LAST = 1997, 2026


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def main():
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    one = lambda q, *a: c.execute(q, a).fetchone()[0]
    p = {"file": os.path.basename(DB), "sqlite_bytes": os.path.getsize(DB)}
    zst = DB + ".zst"
    if os.path.exists(zst):
        # Only profile a finished compression: SHA256SUMS is written after zstd
        # completes, must be newer than the database, and must match the file
        # (a profile taken mid-compression once printed a 0.01 GB release).
        sums = os.path.join(REL, "SHA256SUMS")
        if not os.path.exists(sums) or os.path.getmtime(sums) < os.path.getmtime(DB):
            raise SystemExit("SHA256SUMS missing or older than the database: finish `zstd` and `sha256sum` first")
        known = {}
        for line in open(sums):
            h, f = line.split()
            known[os.path.basename(f)] = h
        actual = sha256(zst)
        if known.get(os.path.basename(zst)) != actual:
            raise SystemExit(f"{os.path.basename(zst)} does not match SHA256SUMS: compression unfinished or stale")
        p["zst_file"] = os.path.basename(zst)
        p["zst_bytes"] = os.path.getsize(zst)
        p["zst_sha256"] = actual

    p["tables"] = {t: one(f'SELECT COUNT(*) FROM "{t}"') for (t,) in c.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")}
    p["meta"] = dict(c.execute("SELECT key, value FROM meta"))
    p["stories_rows"] = p["tables"]["stories"]
    p["stories"] = one("SELECT COUNT(*) FROM corpus")
    p["excluded_rows"] = one("SELECT COUNT(*) FROM stories WHERE is_complete = 0")
    p["duplicate_rows"] = one("SELECT COUNT(*) FROM stories WHERE is_complete = 1 AND duplicate_of IS NOT NULL")
    p["exclusion_reasons"] = dict(c.execute(
        "SELECT exclusion_reason, COUNT(*) FROM stories WHERE is_complete = 0 GROUP BY 1 ORDER BY 2 DESC"))
    p["text_withheld"] = dict(c.execute(
        "SELECT text_withheld, COUNT(*) FROM stories WHERE text_withheld IS NOT NULL GROUP BY 1"))
    p["languages"] = dict(c.execute("SELECT language, COUNT(*) FROM corpus GROUP BY 1 ORDER BY 2 DESC"))
    p["byline_types"] = dict(c.execute("SELECT byline_type, COUNT(*) FROM corpus GROUP BY 1 ORDER BY 2 DESC"))
    p["date_evidence"] = {k or "undated": v for k, v in c.execute(
        "SELECT date_evidence, COUNT(*) FROM corpus GROUP BY 1 ORDER BY 2 DESC")}
    p["sensitive_topic_stories"] = one("SELECT COUNT(*) FROM corpus WHERE sensitive_topic = 1")

    words = [w for (w,) in c.execute("SELECT word_count FROM corpus WHERE word_count IS NOT NULL")]
    p["words_total"], p["words_median"] = sum(words), int(statistics.median(words))

    year_route = collections.defaultdict(collections.Counter)
    year_ev = collections.defaultdict(collections.Counter)
    route_tot = collections.Counter()
    for y, has_ts, live, ev in c.execute("""
            SELECT CAST(substr(s.published_date, 1, 4) AS INT),
                   s.wayback_timestamp IS NOT NULL OR s.source_type = 'wayback',
                   EXISTS (SELECT 1 FROM provenance pv WHERE pv.article_id = s.article_id
                           AND pv.parser_version LIKE 'collect_live/%'),
                   s.date_evidence
            FROM corpus s"""):
        route = "archive" if has_ts else ("sitemap" if live else "publisher")
        route_tot[route] += 1
        if y and FIRST <= y <= LAST:
            year_route[y][route] += 1
            year_ev[y][ev or "undated"] += 1
    p["route_totals"] = dict(route_tot)
    p["by_year_route"] = {y: dict(year_route[y]) for y in range(FIRST, LAST + 1)}
    p["by_year_evidence"] = {y: dict(year_ev[y]) for y in range(FIRST, LAST + 1)}
    p["by_year"] = {y: sum(year_route[y].values()) for y in range(FIRST, LAST + 1)}
    p["dated_outside_span"] = one(f"""SELECT COUNT(*) FROM corpus WHERE published_date IS NOT NULL
        AND (CAST(substr(published_date,1,4) AS INT) < {FIRST} OR CAST(substr(published_date,1,4) AS INT) > {LAST})""")

    outlets = []
    for oid, name, n, y0, y1 in c.execute("""
            SELECT o.outlet_id, o.name, COUNT(*), MIN(substr(s.published_date,1,4)), MAX(substr(s.published_date,1,4))
            FROM corpus s JOIN outlets o USING(outlet_id) GROUP BY o.outlet_id ORDER BY 3 DESC"""):
        dense = one(f"""SELECT COUNT(*) FROM (SELECT substr(published_date,1,4) y FROM corpus
                        WHERE outlet_id = ? AND published_date IS NOT NULL
                        AND CAST(substr(published_date,1,4) AS INT) BETWEEN {FIRST} AND {LAST}
                        GROUP BY y HAVING COUNT(*) >= 30)""", oid)
        outlets.append({"outlet": name, "stories": n, "first": y0, "last": y1, "years_ge30": dense})
    p["outlets"] = outlets
    p["outlets_with_stories"] = len(outlets)

    p["dating"] = {s: n for s, n in c.execute(
        "SELECT split, COUNT(*) FROM dating_examples GROUP BY 1 ORDER BY 1")}
    p["wire"] = {s: n for s, n in c.execute("SELECT split, COUNT(*) FROM wire_examples GROUP BY 1")}
    p["wire_labels_test"] = dict(c.execute(
        "SELECT label, COUNT(*) FROM wire_examples WHERE split='test' GROUP BY 1 ORDER BY 2 DESC"))
    p["retrieval"] = {
        "topics": one("SELECT COUNT(*) FROM retrieval_topics"),
        "topics_collected_for_event": one("SELECT COUNT(*) FROM retrieval_topics WHERE collected_for_event IS NOT NULL"),
        "categories": dict(c.execute("SELECT category, COUNT(*) FROM retrieval_topics GROUP BY 1 ORDER BY 2 DESC")),
        "qrels": one("SELECT COUNT(*) FROM retrieval_qrels"),
        "grades": {str(g): n for g, n in c.execute("SELECT grade, COUNT(*) FROM retrieval_qrels GROUP BY 1")},
        "pool": one("SELECT COUNT(*) FROM retrieval_pool"),
        "runs_in_paper": one("SELECT COUNT(DISTINCT run) FROM retrieval_runs WHERE in_paper = 1"),
        "runs_extra": one("SELECT COUNT(DISTINCT run) FROM retrieval_runs WHERE in_paper = 0"),
        "run_rows": one("SELECT COUNT(*) FROM retrieval_runs"),
        "judgments": dict(c.execute("SELECT round, COUNT(*) FROM retrieval_judgments GROUP BY 1")),
        "rel_per_topic_min": one("SELECT MIN(n) FROM (SELECT COUNT(*) n FROM retrieval_qrels WHERE grade > 0 GROUP BY topic_id)"),
        "rel_per_topic_max": one("SELECT MAX(n) FROM (SELECT COUNT(*) n FROM retrieval_qrels WHERE grade > 0 GROUP BY topic_id)"),
    }
    p["artefacts"] = one("SELECT COUNT(*) FROM artefacts")
    p["provenance_by_kind"] = dict(c.execute(
        "SELECT source_type, COUNT(*) FROM provenance GROUP BY 1 ORDER BY 2 DESC"))

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump(p, fh, indent=1, sort_keys=False)
    print("wrote", OUT, "| stories", p["stories"], "| routes", p["route_totals"])


if __name__ == "__main__":
    main()
