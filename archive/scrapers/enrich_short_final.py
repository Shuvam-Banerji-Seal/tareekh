"""Enrich short articles by fetching full body text from their URLs."""

import sqlite3
import time
import logging
import gc

import requests
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
BATCH_SIZE = 200
MAX_ARTICLES = 10000
RATE_LIMIT = 2
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def fetch_and_extract(session, url):
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if body and len(body) > 50:
            return body
    except Exception:
        pass
    return None


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=OFF")

    total = conn.execute("""
        SELECT COUNT(*) FROM articles
        WHERE LENGTH(body_text) < ?
        AND canonical_url LIKE 'http%'
        AND canonical_url NOT LIKE '%whatsapp%'
        AND canonical_url NOT LIKE '%blogspot%'
        AND canonical_url NOT LIKE '%t.co%'
        AND canonical_url NOT LIKE '%bit.ly%'
        AND canonical_url NOT LIKE '%goo.gl%'
    """, (MIN_BODY,)).fetchone()[0]
    logger.info(f"Articles to process: {min(total, MAX_ARTICLES)}")

    session = requests.Session()
    session.headers.update(HEADERS)

    updated = 0
    failed = 0
    unchanged = 0
    processed = 0

    while processed < MAX_ARTICLES:
        rows = conn.execute("""
            SELECT article_id, canonical_url, body_text FROM articles
            WHERE LENGTH(body_text) < ?
            AND canonical_url LIKE 'http%'
            AND canonical_url NOT LIKE '%whatsapp%'
            AND canonical_url NOT LIKE '%blogspot%'
            AND canonical_url NOT LIKE '%t.co%'
            AND canonical_url NOT LIKE '%bit.ly%'
            AND canonical_url NOT LIKE '%goo.gl%'
            ORDER BY article_id LIMIT ?
        """, (MIN_BODY, BATCH_SIZE)).fetchall()

        if not rows:
            break

        for article_id, url, old_body in rows:
            processed += 1
            time.sleep(RATE_LIMIT)

            new_body = fetch_and_extract(session, url)
            if not new_body:
                failed += 1
                continue

            if len(new_body) <= len(old_body or ""):
                unchanged += 1
                continue

            word_count = len(new_body.split())
            try:
                conn.execute("""
                    UPDATE articles SET body_text = ?, word_count = ?
                    WHERE article_id = ?
                """, (new_body, word_count, article_id))
                conn.commit()
                updated += 1
            except Exception as e:
                failed += 1

            if processed % 100 == 0:
                logger.info(f"Progress: {processed} (updated: {updated}, failed: {failed}, unchanged: {unchanged})")

        gc.collect()

    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    short = conn.execute("SELECT COUNT(*) FROM articles WHERE LENGTH(body_text) < 500").fetchone()[0]
    with_author = conn.execute("SELECT COUNT(*) FROM articles WHERE author IS NOT NULL AND author != ''").fetchone()[0]

    conn.close()

    logger.info(f"\nDONE: updated={updated}, failed={failed}, unchanged={unchanged}")
    logger.info(f"Total: {total_articles}, Still short: {short}, With author: {with_author}")


if __name__ == "__main__":
    main()
