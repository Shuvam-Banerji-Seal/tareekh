"""Enrich Economic Times Kaggle articles with full body text by fetching URLs."""

import sqlite3
import time
import logging
import gc

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2.0
BATCH_SIZE = 200
MAX_ARTICLES = 8000

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def fetch_article(session, url):
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True, include_links=False, url=url)
        meta = extract_metadata(html, default_url=url)
        return {
            "body_text": body,
            "author": meta.author if meta else None,
            "word_count": len(body.split()) if body else 0,
        }
    except Exception as e:
        return None


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total = conn.execute("""
        SELECT COUNT(*) FROM articles
        WHERE outlet_id = 5 AND LENGTH(body_text) < 500
        AND canonical_url LIKE 'http%'
        AND canonical_url NOT LIKE '%whatsapp%'
        AND canonical_url NOT LIKE '%blogspot%'
    """).fetchone()[0]
    logger.info(f"ET articles to enrich: {min(total, MAX_ARTICLES)}")

    updated = 0
    failed = 0
    unchanged = 0
    processed = 0
    offset = 0

    while processed < MAX_ARTICLES:
        rows = conn.execute("""
            SELECT article_id, canonical_url, body_text FROM articles
            WHERE outlet_id = 5 AND LENGTH(body_text) < 500
            AND canonical_url LIKE 'http%'
            AND canonical_url NOT LIKE '%whatsapp%'
            AND canonical_url NOT LIKE '%blogspot%'
            ORDER BY article_id LIMIT ? OFFSET ?
        """, (BATCH_SIZE, offset)).fetchall()

        if not rows:
            break

        for article_id, url, old_body in rows:
            if processed >= MAX_ARTICLES:
                break
            time.sleep(RATE_LIMIT)
            processed += 1

            result = fetch_article(session, url)
            if not result or not result.get("body_text"):
                failed += 1
                continue

            new_body = result["body_text"]
            if len(new_body) <= len(old_body or ""):
                unchanged += 1
                continue

            updates = ["body_text = ?", "word_count = ?"]
            params = [new_body, result["word_count"]]

            if result.get("author"):
                updates.append("author = ?")
                params.append(result["author"])

            params.append(article_id)
            try:
                conn.execute(f"UPDATE articles SET {', '.join(updates)} WHERE article_id = ?", params)
                conn.commit()
                updated += 1
            except Exception as e:
                failed += 1

        offset += BATCH_SIZE
        if processed % 100 == 0:
            logger.info(f"Progress: {processed}/{min(total, MAX_ARTICLES)} (updated: {updated}, failed: {failed}, unchanged: {unchanged})")
        gc.collect()

    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    short = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = 5 AND LENGTH(body_text) < 500").fetchone()[0]
    with_author = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = 5 AND author IS NOT NULL AND author != ''").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Processed: {processed}")
    logger.info(f"  Updated: {updated}")
    logger.info(f"  Failed: {failed}")
    logger.info(f"  Unchanged: {unchanged}")
    logger.info(f"  ET still short: {short}")
    logger.info(f"  ET with author: {with_author}")

    conn.close()


if __name__ == "__main__":
    main()
