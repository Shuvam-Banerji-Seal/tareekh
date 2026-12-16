"""Enrich short articles by re-fetching their URLs for full body text."""

import sqlite3
import time
import logging

import requests
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
BATCH_SIZE = 200
MAX_ARTICLES = 10000
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
}


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    count = conn.execute("""
        SELECT COUNT(*) FROM articles
        WHERE LENGTH(body_text) < ?
        AND canonical_url LIKE 'http%'
        AND canonical_url NOT LIKE '%whatsapp%'
        AND canonical_url NOT LIKE '%blogspot%'
        AND canonical_url NOT LIKE '%t.co%'
        AND canonical_url NOT LIKE '%bit.ly%'
        AND canonical_url NOT LIKE '%goo.gl%'
        AND canonical_url NOT LIKE '%kaggle%'
    """, (MIN_BODY,)).fetchone()[0]
    logger.info(f"Articles to enrich: {count}")

    session = requests.Session()
    session.headers.update(HEADERS)

    updated = 0
    failed = 0
    unchanged = 0
    processed = 0

    while processed < MAX_ARTICLES:
        rows = conn.execute("""
            SELECT article_id, canonical_url, body_text, author FROM articles
            WHERE LENGTH(body_text) < ?
            AND canonical_url LIKE 'http%'
            AND canonical_url NOT LIKE '%whatsapp%'
            AND canonical_url NOT LIKE '%blogspot%'
            AND canonical_url NOT LIKE '%t.co%'
            AND canonical_url NOT LIKE '%bit.ly%'
            AND canonical_url NOT LIKE '%goo.gl%'
            AND canonical_url NOT LIKE '%kaggle%'
            ORDER BY article_id
            LIMIT ?
        """, (MIN_BODY, BATCH_SIZE)).fetchall()

        if not rows:
            break

        for article_id, url, old_body, old_author in rows:
            processed += 1
            time.sleep(RATE_LIMIT)

            try:
                resp = session.get(url, timeout=15, allow_redirects=True)
                if resp.status_code != 200:
                    failed += 1
                    continue

                new_body = trafilatura_extract(resp.text, include_comments=False,
                                               include_tables=True, include_links=False, url=url)
                if not new_body or len(new_body) <= len(old_body or ""):
                    unchanged += 1
                    continue

                word_count = len(new_body.split())
                conn.execute("""
                    UPDATE articles SET body_text = ?, word_count = ?
                    WHERE article_id = ?
                """, (new_body, word_count, article_id))
                conn.commit()
                updated += 1

            except Exception:
                failed += 1

            if processed % 100 == 0:
                logger.info(f"Progress: {processed}/{MAX_ARTICLES} (updated={updated}, failed={failed}, unchanged={unchanged})")

        if processed >= MAX_ARTICLES:
            break

    logger.info(f"DONE: processed={processed}, updated={updated}, failed={failed}, unchanged={unchanged}")
    conn.close()


if __name__ == "__main__":
    main()
