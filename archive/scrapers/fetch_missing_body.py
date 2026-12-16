"""Fetch full body text for articles with short/incomplete body_text.

Re-fetches the article URL, extracts full text with trafilatura,
and updates the database.
"""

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
BATCH_SIZE = 500
MIN_BODY_LEN = 500  # Articles shorter than this get re-fetched

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def fetch_article(session, url):
    """Fetch URL and extract full article text."""
    try:
        resp = session.get(url, timeout=30, allow_redirects=True)
        if resp.status_code != 200:
            return None

        html = resp.text

        # Extract body text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)

        # Extract metadata
        meta = extract_metadata(html, default_url=url)

        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
        }
    except Exception as e:
        logger.debug(f"Fetch error for {url}: {e}")
        return None


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    # Find articles with short body text that have URLs
    total = conn.execute("""
        SELECT COUNT(*) FROM articles
        WHERE LENGTH(body_text) < ?
        AND canonical_url IS NOT NULL AND canonical_url != ''
        AND canonical_url NOT LIKE '%blogspot%'
        AND canonical_url NOT LIKE '%wordpress%'
    """, (MIN_BODY_LEN,)).fetchone()[0]

    logger.info(f"Articles needing full text: {total}")

    updated = 0
    failed = 0
    unchanged = 0
    offset = 0

    while True:
        rows = conn.execute("""
            SELECT article_id, canonical_url, body_text FROM articles
            WHERE LENGTH(body_text) < ?
            AND canonical_url IS NOT NULL AND canonical_url != ''
            AND canonical_url NOT LIKE '%blogspot%'
            AND canonical_url NOT LIKE '%wordpress%'
            ORDER BY article_id
            LIMIT ? OFFSET ?
        """, (MIN_BODY_LEN, BATCH_SIZE, offset)).fetchall()

        if not rows:
            break

        for article_id, url, old_body in rows:
            time.sleep(RATE_LIMIT)

            result = fetch_article(session, url)
            if not result or not result.get("body_text"):
                failed += 1
                continue

            new_body = result["body_text"]
            if len(new_body) <= len(old_body or ""):
                unchanged += 1
                continue

            # Update the article
            updates = ["body_text = ?"]
            params = [new_body]

            if result.get("title") and not conn.execute(
                "SELECT title FROM articles WHERE article_id = ? AND title IS NOT NULL AND title != ''",
                (article_id,)
            ).fetchone():
                updates.append("title = ?")
                params.append(result["title"])

            if result.get("author"):
                updates.append("author = ?")
                params.append(result["author"])

            # Update word_count
            word_count = len(new_body.split())
            updates.append("word_count = ?")
            params.append(word_count)

            params.append(article_id)
            try:
                conn.execute(f"UPDATE articles SET {', '.join(updates)} WHERE article_id = ?", params)
                conn.commit()
                updated += 1
            except Exception as e:
                logger.debug(f"Update error for {article_id}: {e}")
                failed += 1

        offset += BATCH_SIZE
        total_done = updated + failed + unchanged
        if total_done % 100 == 0:
            logger.info(f"Progress: {total_done}/{total} (updated: {updated}, failed: {failed}, unchanged: {unchanged})")

        gc.collect()

    # Final quality stats
    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    short = conn.execute("SELECT COUNT(*) FROM articles WHERE LENGTH(body_text) < 500").fetchone()[0]
    with_author = conn.execute("SELECT COUNT(*) FROM articles WHERE author IS NOT NULL AND author != ''").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Updated: {updated}")
    logger.info(f"  Failed: {failed}")
    logger.info(f"  Unchanged: {unchanged}")
    logger.info(f"  Total articles: {total_articles}")
    logger.info(f"  Still short (<500): {short}")
    logger.info(f"  With author: {with_author}")

    conn.close()


if __name__ == "__main__":
    main()
