"""Compute stable SHA-256 content hashes and report duplicate article bodies.

Most articles had no hash at all, and a few hundred carry values from Python's
built-in hash(), which is salted per process and therefore useless for dedup.
Both cases are recomputed with the same normalisation the scrapers use, so
duplicates become detectable across the whole corpus.
"""

import argparse
import collections
import hashlib
import logging
import multiprocessing as mp
import re
import sqlite3

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
RECOMPUTE_ALL = False   # set by --all; read by the worker processes after fork


def compute_hash(text):
    normalized = re.sub(r"\s+", " ", text.strip().lower())
    return hashlib.sha256(normalized.encode()).hexdigest()


def process_chunk(bounds):
    lo, hi = bounds
    conn = sqlite3.connect(DB_PATH, timeout=300)
    rows = conn.execute(
        """SELECT article_id, body_text, content_hash FROM articles
           WHERE article_id >= ? AND article_id < ?
             AND body_text IS NOT NULL AND body_text != ''"""
        + ("" if RECOMPUTE_ALL else " AND (content_hash IS NULL OR length(content_hash) != 64)"),
        (lo, hi),
    ).fetchall()
    conn.close()
    # with --all, return only rows whose stored hash no longer matches the body,
    # so a body repaired after hashing gets a hash of what it now says
    out = []
    for article_id, body, stored in rows:
        h = compute_hash(body)
        if h != stored:
            out.append((h, article_id))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=max(mp.cpu_count() - 2, 2))
    ap.add_argument("--chunk", type=int, default=10000)
    ap.add_argument("--all", action="store_true",
                    help="recompute every hash and rewrite those that differ; needed after "
                         "any pass that edits body_text, such as repair_text.py")
    args = ap.parse_args()
    global RECOMPUTE_ALL
    RECOMPUTE_ALL = args.all

    conn = sqlite3.connect(DB_PATH, timeout=300)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    max_id = conn.execute("SELECT MAX(article_id) FROM articles").fetchone()[0]
    todo = conn.execute(
        """SELECT COUNT(*) FROM articles
           WHERE body_text IS NOT NULL AND body_text != ''
             AND (content_hash IS NULL OR length(content_hash) != 64)"""
    ).fetchone()[0]
    logger.info("articles needing a stable hash: %d", todo)

    bounds = [(lo, lo + args.chunk) for lo in range(0, max_id + 1, args.chunk)]
    written = 0
    with mp.Pool(args.workers) as pool:
        for i, updates in enumerate(pool.imap_unordered(process_chunk, bounds), 1):
            if updates:
                with conn:
                    conn.executemany(
                        "UPDATE articles SET content_hash = ? WHERE article_id = ?", updates
                    )
                written += len(updates)
            if i % 20 == 0:
                logger.info("%d/%d chunks, %d hashed", i, len(bounds), written)
    logger.info("hashed %d articles", written)

    dupes = conn.execute(
        """SELECT content_hash, COUNT(*) c FROM articles
           WHERE content_hash IS NOT NULL AND length(content_hash) = 64
           GROUP BY content_hash HAVING c > 1 ORDER BY c DESC"""
    ).fetchall()
    extra = sum(c - 1 for _h, c in dupes)
    logger.info("duplicate bodies: %d groups covering %d redundant articles", len(dupes), extra)

    if dupes:
        by_outlet = collections.Counter()
        for content_hash, _c in dupes[:500]:
            for (outlet,) in conn.execute(
                """SELECT o.name FROM articles a JOIN outlets o ON o.outlet_id = a.outlet_id
                   WHERE a.content_hash = ?""",
                (content_hash,),
            ):
                by_outlet[outlet] += 1
        logger.info("outlets most involved (top 500 groups): %s", by_outlet.most_common(8))
        logger.info(
            "largest duplicate group: %d copies of hash %s", dupes[0][1], dupes[0][0][:16]
        )
    conn.close()


if __name__ == "__main__":
    main()
