#!/usr/bin/env python3
"""Enrich short articles by re-fetching URLs and extracting full body text."""

import sqlite3
import time
import logging
import sys

import requests
from trafilatura import extract
from trafilatura.settings import use_config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("data/logs/enrich_short_v4.log"),
    ],
)
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
BATCH_SIZE = 200
MAX_ARTICLES = 10000
RATE_LIMIT = 2.0

trafilatura_config = use_config()
trafilatura_config.set("DEFAULT", "EXTRACTION_TIMEOUT", "10")

session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
})


def fetch_and_extract(url: str) -> dict | None:
    """Fetch URL and extract article content."""
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None

        html = resp.text
        body = extract(
            html,
            include_comments=False,
            include_tables=True,
            include_links=False,
            url=url,
            config=trafilatura_config,
        )

        if not body or len(body) < 100:
            return None

        # Extract metadata
        from trafilatura.metadata import extract_metadata
        meta = extract_metadata(html, default_url=url)

        result = {"body_text": body}
        if meta:
            if meta.title:
                result["title"] = meta.title
            if meta.author:
                result["author"] = meta.author
            if meta.date:
                result["date"] = meta.date

        return result
    except Exception as e:
        logger.debug(f"Fetch error for {url}: {e}")
        return None


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    # Count eligible articles (skip Kaggle URLs - they're dead)
    total = conn.execute("""
        SELECT COUNT(*) FROM articles
        WHERE LENGTH(body_text) < 500
        AND canonical_url LIKE 'http%'
        AND canonical_url NOT LIKE '%whatsapp%'
        AND canonical_url NOT LIKE '%blogspot%'
        AND canonical_url NOT LIKE '%t.co%'
        AND canonical_url NOT LIKE '%bit.ly%'
        AND canonical_url NOT LIKE '%/kaggle/%'
    """).fetchone()[0]
    logger.info(f"Articles to enrich: {total}")

    processed = 0
    updated = 0
    failed = 0
    unchanged = 0

    while processed < MAX_ARTICLES:
        # Fetch next batch (skip Kaggle URLs - they're dead)
        rows = conn.execute("""
            SELECT article_id, canonical_url, body_text, author, title
            FROM articles
            WHERE LENGTH(body_text) < 500
            AND canonical_url LIKE 'http%'
            AND canonical_url NOT LIKE '%whatsapp%'
            AND canonical_url NOT LIKE '%blogspot%'
            AND canonical_url NOT LIKE '%t.co%'
            AND canonical_url NOT LIKE '%bit.ly%'
            AND canonical_url NOT LIKE '%/kaggle/%'
            ORDER BY article_id
            LIMIT ?
        """, (BATCH_SIZE,)).fetchall()

        if not rows:
            logger.info("No more articles to process")
            break

        for article_id, url, old_body, old_author, old_title in rows:
            if processed >= MAX_ARTICLES:
                break

            time.sleep(RATE_LIMIT)
            processed += 1

            result = fetch_and_extract(url)
            if not result:
                failed += 1
                if processed % 100 == 0:
                    logger.info(f"Progress: {processed}/{MAX_ARTICLES} (updated={updated}, failed={failed}, unchanged={unchanged})")
                continue

            new_body = result["body_text"]
            if len(new_body) <= len(old_body or ""):
                unchanged += 1
                if processed % 100 == 0:
                    logger.info(f"Progress: {processed}/{MAX_ARTICLES} (updated={updated}, failed={failed}, unchanged={unchanged})")
                continue

            # Build update
            updates = ["body_text = ?"]
            params = [new_body]

            # Update author if missing and we found one
            if (not old_author or old_author.strip() == "") and result.get("author"):
                updates.append("author = ?")
                params.append(result["author"])

            # Update title if missing
            if (not old_title or old_title.strip() == "") and result.get("title"):
                updates.append("title = ?")
                params.append(result["title"])

            # Update word_count
            word_count = len(new_body.split())
            updates.append("word_count = ?")
            params.append(word_count)

            params.append(article_id)
            try:
                conn.execute(
                    f"UPDATE articles SET {', '.join(updates)} WHERE article_id = ?",
                    params,
                )
                conn.commit()
                updated += 1
            except Exception as e:
                logger.debug(f"Update error for {article_id}: {e}")
                failed += 1

            if processed % 100 == 0:
                logger.info(f"Progress: {processed}/{MAX_ARTICLES} (updated={updated}, failed={failed}, unchanged={unchanged})")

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
    logger.info(f"  Still short (<500): {short}")
    logger.info(f"  With author: {with_author}")

    conn.close()


if __name__ == "__main__":
    main()
