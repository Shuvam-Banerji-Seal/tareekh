"""Enrich articles with short body text by re-fetching their URLs."""

import sqlite3
import time
import logging

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0",
}


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    rows = conn.execute("""
        SELECT article_id, canonical_url, body_text FROM articles
        WHERE LENGTH(body_text) BETWEEN 100 AND ?
        AND canonical_url IS NOT NULL AND canonical_url != ''
        AND canonical_url LIKE 'http%'
        AND canonical_url NOT LIKE '%whatsapp%'
        AND canonical_url NOT LIKE '%blogspot%'
        AND canonical_url NOT LIKE '%t.co/%'
        AND canonical_url NOT LIKE '%bit.ly%'
        ORDER BY article_id
        LIMIT 500
    """, (MIN_BODY,)).fetchall()

    logger.info(f"Articles to enrich: {len(rows)}")

    updated = 0
    failed = 0

    for article_id, url, old_body in rows:
        time.sleep(RATE_LIMIT)

        try:
            resp = session.get(url, timeout=30, allow_redirects=True)
            if resp.status_code != 200:
                failed += 1
                continue

            body = trafilatura_extract(resp.text, include_comments=False,
                                       include_tables=True, url=url)
            if not body or len(body) <= len(old_body or ""):
                failed += 1
                continue

            meta = extract_metadata(resp.text, default_url=url)
            word_count = len(body.split())

            conn.execute("""
                UPDATE articles SET body_text = ?, word_count = ?,
                COALESCE(author, ?) = author
                WHERE article_id = ?
            """, (body, word_count, meta.author if meta else None, article_id))

            # Simpler update
            conn.execute("UPDATE articles SET body_text = ?, word_count = ? WHERE article_id = ?",
                         (body, word_count, article_id))
            if meta and meta.author:
                conn.execute("UPDATE articles SET author = ? WHERE article_id = ? AND (author IS NULL OR author = '')",
                             (meta.author, article_id))
            conn.commit()
            updated += 1

        except Exception as e:
            failed += 1

        if (updated + failed) % 50 == 0:
            logger.info(f"Progress: {updated + failed}/500 (updated: {updated}, failed: {failed})")

    logger.info(f"DONE: {updated} updated, {failed} failed out of {len(rows)}")
    conn.close()


if __name__ == "__main__":
    main()
