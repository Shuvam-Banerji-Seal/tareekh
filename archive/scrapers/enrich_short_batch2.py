"""Enrich short articles (non-ET, non-Moneycontrol) by re-fetching full body text."""

import sqlite3
import time
import logging
import gc

import requests
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
BATCH_SIZE = 200
MAX_ARTICLES = 8000

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
}


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    total = conn.execute("""
        SELECT COUNT(*) FROM articles
        WHERE LENGTH(body_text) < 500
        AND canonical_url LIKE 'http%'
        AND canonical_url NOT LIKE '%whatsapp%'
        AND canonical_url NOT LIKE '%blogspot%'
        AND canonical_url NOT LIKE '%t.co%'
        AND canonical_url NOT LIKE '%bit.ly%'
        AND outlet_id NOT IN (5, 19)
    """).fetchone()[0]
    logger.info(f"Articles to process: {min(total, MAX_ARTICLES)}")

    session = requests.Session()
    session.headers.update(HEADERS)

    updated = 0
    failed = 0
    unchanged = 0
    processed = 0
    offset = 0

    while processed < MAX_ARTICLES:
        rows = conn.execute("""
            SELECT article_id, canonical_url, body_text, author FROM articles
            WHERE LENGTH(body_text) < 500
            AND canonical_url LIKE 'http%'
            AND canonical_url NOT LIKE '%whatsapp%'
            AND canonical_url NOT LIKE '%blogspot%'
            AND canonical_url NOT LIKE '%t.co%'
            AND canonical_url NOT LIKE '%bit.ly%'
            AND outlet_id NOT IN (5, 19)
            ORDER BY article_id
            LIMIT ? OFFSET ?
        """, (BATCH_SIZE, offset)).fetchall()

        if not rows:
            break

        for article_id, url, old_body, old_author in rows:
            if processed >= MAX_ARTICLES:
                break
            processed += 1
            time.sleep(RATE_LIMIT)

            try:
                resp = session.get(url, timeout=15, allow_redirects=True)
                if resp.status_code != 200:
                    failed += 1
                    continue

                new_body = trafilatura_extract(
                    resp.text, include_comments=False, include_tables=True,
                    include_links=False, url=url
                )

                if not new_body or len(new_body) <= len(old_body or ""):
                    unchanged += 1
                    continue

                word_count = len(new_body.split())
                updates = ["body_text = ?", "word_count = ?"]
                params = [new_body, word_count]

                if not old_author:
                    from trafilatura.metadata import extract_metadata
                    meta = extract_metadata(resp.text, default_url=url)
                    if meta and meta.author:
                        updates.append("author = ?")
                        params.append(meta.author)

                params.append(article_id)
                conn.execute(f"UPDATE articles SET {', '.join(updates)} WHERE article_id = ?", params)
                conn.commit()
                updated += 1

            except Exception as e:
                failed += 1

            if processed % 100 == 0:
                logger.info(f"Progress: {processed}/{min(total, MAX_ARTICLES)} | updated: {updated} | failed: {failed} | unchanged: {unchanged}")

        offset += BATCH_SIZE
        gc.collect()

    # Final stats
    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    short = conn.execute("SELECT COUNT(*) FROM articles WHERE LENGTH(body_text) < 500").fetchone()[0]
    with_author = conn.execute("SELECT COUNT(*) FROM articles WHERE author IS NOT NULL AND author != ''").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Processed: {processed}")
    logger.info(f"  Updated: {updated}")
    logger.info(f"  Failed: {failed}")
    logger.info(f"  Unchanged: {unchanged}")
    logger.info(f"  Total articles: {total_articles}")
    logger.info(f"  Still short: {short}")
    logger.info(f"  With author: {with_author}")

    conn.close()


if __name__ == "__main__":
    main()
