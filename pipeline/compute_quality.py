#!/usr/bin/env python3
"""Recompute quality scores and fix is_complete flags for all articles."""

import sqlite3
import time
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"


def db_execute(conn, sql, params=(), retries=30, delay=5):
    for attempt in range(retries):
        try:
            cursor = conn.execute(sql, params)
            conn.commit()
            return cursor
        except sqlite3.OperationalError as e:
            if "locked" in str(e).lower() and attempt < retries - 1:
                logger.info(f"DB locked, retrying in {delay}s...")
                time.sleep(delay)
            else:
                raise


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")

    # Step 1: Update word_count where missing
    logger.info("Step 1: Updating word_count...")
    db_execute(conn, """
        UPDATE articles SET word_count = (
            LENGTH(body_text) - LENGTH(REPLACE(body_text, ' ', '')) + 1
        ) WHERE (word_count IS NULL OR word_count = 0) AND body_text IS NOT NULL
    """)
    logger.info("  word_count updated")

    # Step 2: make is_complete agree with exclusion_reason.
    #
    # The integrity passes (flag_junk_articles, flag_nonarticle_rows) own the
    # decision to exclude a row and record why in exclusion_reason. This step
    # used to re-derive is_complete from body length and title alone, which on
    # 2 October 2026 put 21,103 flagged rows back into the corpus (6,011
    # Cloudflare decoy essays among them) and silently dropped 16,966 short
    # but genuine briefs. Now a row is usable exactly when it has a body and no
    # recorded reason; a row with no body gets the reason 'no_body'. Length
    # is reflected in quality_score, not in exclusion.
    logger.info("Step 2: Aligning is_complete with exclusion_reason...")
    db_execute(conn, """
        UPDATE articles SET exclusion_reason = 'no_body'
        WHERE exclusion_reason IS NULL AND (body_text IS NULL OR TRIM(body_text) = '')
    """)
    db_execute(conn, """
        UPDATE articles SET is_complete = 0
        WHERE exclusion_reason IS NOT NULL AND (is_complete IS NULL OR is_complete <> 0)
    """)
    db_execute(conn, """
        UPDATE articles SET is_complete = 1
        WHERE exclusion_reason IS NULL AND (is_complete IS NULL OR is_complete <> 1)
    """)
    logger.info("  is_complete aligned")

    # Step 3: Compute quality_score
    logger.info("Step 3: Computing quality_score...")
    db_execute(conn, """
        UPDATE articles SET quality_score = ROUND(
            (CASE WHEN word_count >= 500 THEN 0.3
                  WHEN word_count >= 200 THEN 0.2
                  WHEN word_count >= 100 THEN 0.1
                  ELSE 0.0 END) +
            (CASE WHEN author IS NOT NULL AND author != '' THEN 0.2 ELSE 0.0 END) +
            (CASE WHEN published_date_precision = 'exact' THEN 0.2
                  WHEN published_date_precision = 'day' THEN 0.15
                  WHEN published_date_precision = 'month' THEN 0.05
                  ELSE 0.0 END) +
            (CASE WHEN is_complete = 1 THEN 0.15 ELSE 0.0 END) +
            (CASE WHEN article_type IN ('opinion', 'editorial', 'analysis') THEN 0.15
                  WHEN article_type = 'news' THEN 0.1
                  ELSE 0.05 END),
            2
        )
    """)
    logger.info("  quality_score computed")

    # Step 4: Rebuild FTS
    logger.info("Step 4: Rebuilding FTS index...")
    db_execute(conn, "INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")
    logger.info("  FTS rebuilt")

    # Step 5: Verify
    logger.info("Step 5: Verification...")
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    with_quality = conn.execute("SELECT COUNT(*) FROM articles WHERE quality_score IS NOT NULL").fetchone()[0]
    complete = conn.execute("SELECT COUNT(*) FROM articles WHERE is_complete = 1").fetchone()[0]
    avg_q = conn.execute("SELECT ROUND(AVG(quality_score), 3) FROM articles WHERE quality_score IS NOT NULL").fetchone()[0]

    logger.info(f"  Total articles: {total}")
    logger.info(f"  With quality_score: {with_quality}")
    logger.info(f"  is_complete=1: {complete}")
    logger.info(f"  Avg quality_score: {avg_q}")

    # By outlet
    logger.info("\nBy outlet:")
    rows = conn.execute("""
        SELECT o.slug, COUNT(*) as cnt, ROUND(AVG(a.quality_score), 3) as avg_q
        FROM articles a JOIN outlets o ON a.outlet_id = o.outlet_id
        GROUP BY o.slug ORDER BY cnt DESC
    """).fetchall()
    for slug, cnt, avg_q in rows:
        logger.info(f"  {slug}: {cnt} articles, avg quality={avg_q}")

    conn.close()
    logger.info("DONE")


if __name__ == "__main__":
    main()
