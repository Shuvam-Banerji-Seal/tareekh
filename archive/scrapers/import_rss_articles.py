#!/usr/bin/env python3
"""Import scraped RSS articles from JSON files into the database."""

import json
import logging
import sqlite3
import sys
from pathlib import Path

DATA_DIR = Path("data/rss_scraped")
DB_PATH = "data/news.db"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def get_outlet_ids(conn):
    """Get mapping of outlet slug to outlet_id."""
    rows = conn.execute("SELECT outlet_id, slug FROM outlets").fetchall()
    return {slug: oid for oid, slug in rows}


def article_exists(conn, url, outlet_id):
    """Check if article already exists."""
    for attempt in range(10):
        try:
            row = conn.execute(
                "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
                (url, outlet_id),
            ).fetchone()
            return row is not None
        except sqlite3.OperationalError as e:
            if "locked" in str(e):
                import time
                time.sleep(5)
            else:
                raise


def compute_quality(word_count, author, published_date, precision, body_text):
    """Compute quality score 0.0-1.0."""
    score = 0.0
    wc = word_count or (len(body_text.split()) if body_text else 0)
    if wc >= 500:
        score += 0.3
    elif wc >= 200:
        score += 0.2
    elif wc >= 100:
        score += 0.1
    if author:
        score += 0.2
    if precision == "exact":
        score += 0.2
    elif precision == "day":
        score += 0.15
    elif precision == "month":
        score += 0.05
    score += 0.15  # is_complete
    score += 0.1   # news type
    return round(score, 2)


def import_outlet(conn, outlet_slug, outlet_id, articles):
    """Import articles for one outlet."""
    new = 0
    dup = 0
    err = 0

    for art in articles:
        url = art.get("canonical_url")
        if not url:
            continue

        if article_exists(conn, url, outlet_id):
            dup += 1
            continue

        body = art.get("body_text", "")
        if not body or len(body) < 100:
            continue

        word_count = art.get("word_count") or len(body.split())
        precision = art.get("published_date_precision", "day")
        published_date = art.get("published_date")
        # Normalize date to YYYY-MM-DD
        if published_date and len(published_date) > 10:
            published_date = published_date[:10]

        quality = compute_quality(
            word_count,
            art.get("author"),
            published_date,
            precision,
            body,
        )

        try:
            for attempt in range(10):
                try:
                    conn.execute(
                        """INSERT INTO articles
                           (canonical_url, outlet_id, published_date, published_date_precision,
                            title, author, body_text, source_type, collection_date,
                            language, word_count, is_complete, quality_score)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            url,
                            outlet_id,
                            published_date,
                            precision,
                            art.get("title"),
                            art.get("author"),
                            body,
                            art.get("source_type", "rss"),
                            art.get("collection_date"),
                            art.get("language", "en"),
                            word_count,
                            1,
                            quality,
                        ),
                    )
                    conn.commit()
                    new += 1
                    break
                except sqlite3.OperationalError as e:
                    if "locked" in str(e) and attempt < 9:
                        import time
                        time.sleep(5)
                    else:
                        raise
        except Exception as e:
            logger.debug(f"Error inserting {url}: {e}")
            err += 1

    return new, dup, err


def main():
    if not DATA_DIR.exists():
        logger.error(f"No scraped data directory at {DATA_DIR}")
        return

    json_files = list(DATA_DIR.glob("*.json"))
    if not json_files:
        logger.error(f"No JSON files in {DATA_DIR}")
        return

    logger.info(f"Found {len(json_files)} outlet files to import")

    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    outlet_ids = get_outlet_ids(conn)

    total_new = 0
    total_dup = 0
    total_err = 0

    for jf in sorted(json_files):
        outlet_slug = jf.stem
        if outlet_slug not in outlet_ids:
            logger.warning(f"Outlet '{outlet_slug}' not in database, skipping")
            continue

        with open(jf) as f:
            articles = json.load(f)

        if not articles:
            continue

        logger.info(f"Importing {outlet_slug}: {len(articles)} articles")
        new, dup, err = import_outlet(conn, outlet_slug, outlet_ids[outlet_slug], articles)
        total_new += new
        total_dup += dup
        total_err += err
        logger.info(f"  {outlet_slug}: +{new} new, {dup} dup, {err} err")

    # Report
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"=== Import complete: +{total_new} new, {total_dup} dup, {total_err} err ===")
    logger.info(f"Total articles in DB: {total}")

    conn.close()


if __name__ == "__main__":
    main()
