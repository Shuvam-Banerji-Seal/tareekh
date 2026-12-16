"""Fetch full article text for articles with short/incomplete body_text.

Targets articles from good outlets (not Kaggle junk) and fetches the full text
from the original URL or from Internet Archive if the original is dead.
"""

import sqlite3
import re
import time
import logging
import gc

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2.0
MIN_BODY_LEN = 500
BATCH_SIZE = 100


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def fetch_article(session, url):
    """Fetch URL and extract full article text."""
    try:
        resp = session.get(url, timeout=30, allow_redirects=True)
        if resp.status_code != 200:
            return None

        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < MIN_BODY_LEN:
            return None

        meta = extract_metadata(html, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
            "word_count": len(body.split()),
        }
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
        return None


def fetch_from_archive(session, url):
    """Try to fetch from Internet Archive."""
    try:
        archive_url = f"https://web.archive.org/web/2020/{url}"
        resp = session.get(archive_url, timeout=30, allow_redirects=True)
        if resp.status_code == 200 and "web.archive.org" not in resp.url:
            return fetch_article(session, resp.url)
    except Exception as e:
        logger.debug(f"Archive fetch error: {e}")
    return None


def update_article(conn, article_id, article_data):
    """Update article with full text."""
    try:
        conn.execute("""
            UPDATE articles SET
                body_text = COALESCE(?, body_text),
                title = COALESCE(NULLIF(?, ''), title),
                author = COALESCE(NULLIF(?, ''), author),
                published_date = COALESCE(NULLIF(?, ''), published_date),
                word_count = ?
            WHERE article_id = ?
        """, (
            article_data.get("body_text"),
            article_data.get("title"),
            article_data.get("author"),
            article_data.get("date"),
            article_data.get("word_count"),
            article_id,
        ))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Update error: {e}")
        return False


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0",
    })

    # Find articles with short body text from good outlets
    total = conn.execute("""
        SELECT COUNT(*) FROM articles
        WHERE LENGTH(body_text) < ?
        AND outlet_id NOT IN (23)  -- Skip news_aggregate
        AND canonical_url IS NOT NULL AND canonical_url != ''
        AND canonical_url NOT LIKE '%blogspot%'
        AND canonical_url NOT LIKE '%whatsapp%'
        AND canonical_url NOT LIKE '%t.co/%'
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
            AND outlet_id NOT IN (23)
            AND canonical_url IS NOT NULL AND canonical_url != ''
            AND canonical_url NOT LIKE '%blogspot%'
            AND canonical_url NOT LIKE '%whatsapp%'
            AND canonical_url NOT LIKE '%t.co/%'
            ORDER BY article_id
            LIMIT ? OFFSET ?
        """, (MIN_BODY_LEN, BATCH_SIZE, offset)).fetchall()

        if not rows:
            break

        for article_id, url, old_body in rows:
            time.sleep(RATE_LIMIT)

            # Try original URL first
            result = fetch_article(session, url)

            # If failed, try Internet Archive
            if not result:
                result = fetch_from_archive(session, url)

            if not result or not result.get("body_text"):
                failed += 1
                continue

            new_body = result["body_text"]
            if len(new_body) <= len(old_body or ""):
                unchanged += 1
                continue

            if update_article(conn, article_id, result):
                updated += 1
                logger.info(f"  +{len(new_body) - len(old_body or '')} chars: {result.get('title', '')[:60]}")
            else:
                failed += 1

        offset += BATCH_SIZE
        total_done = updated + failed + unchanged
        if total_done % 100 == 0:
            logger.info(f"Progress: {total_done}/{total} (updated: {updated}, failed: {failed}, unchanged: {unchanged})")

        gc.collect()

    # Final stats
    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    short = conn.execute("SELECT COUNT(*) FROM articles WHERE LENGTH(body_text) < 500 AND outlet_id != 23").fetchone()[0]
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
