"""Scrape Moneycontrol articles via Google News RSS (2010-2025)."""

import sqlite3
import re
import time
import logging

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
OUTLET_ID = 19
RATE_LIMIT = 2.0

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


def resolve_google_url(google_url):
    """Resolve Google News redirect URL to actual article URL."""
    try:
        resp = requests.get(google_url, headers=HEADERS, timeout=15, allow_redirects=True)
        final_url = resp.url
        if "moneycontrol.com" in final_url:
            return final_url
    except Exception:
        pass
    return None


def article_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, OUTLET_ID)
    ).fetchone()
    return row is not None


def fetch_and_insert(conn, session, url):
    """Fetch article and insert into DB."""
    try:
        resp = session.get(url, timeout=20)
        if resp.status_code != 200:
            return False

        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                   include_links=False, url=url)
        if not body or len(body) < 100:
            return False

        meta = extract_metadata(resp.text, default_url=url)
        date_str = None
        if meta and meta.date:
            date_str = meta.date[:10]
            year = int(date_str[:4])
            if year < 2010 or year > 2025:
                return False

        conn.execute(
            """INSERT INTO articles
               (canonical_url, outlet_id, published_date, title, author, body_text,
                word_count, source_type, is_complete, language)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, 'en')""",
            (url, OUTLET_ID, date_str, meta.title if meta else None,
             meta.author if meta else None, body, len(body.split()))
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Error: {url}: {e}")
        return False


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0
    total_dup = 0
    total_err = 0

    years = range(2010, 2026)
    months = range(1, 13)

    for year in years:
        for month in months:
            # Calculate next month for date range
            next_month = month + 1
            next_year = year
            if next_month > 12:
                next_month = 1
                next_year = year + 1

            after = f"{year}-{month:02d}-01"
            before = f"{next_year}-{next_month:02d}-01"

            url = f"https://news.google.com/rss/search?q=site:moneycontrol.com/news+after:{after}+before:{before}&hl=en-IN&gl=IN&ceid=IN:en"
            feed = feedparser.parse(url)

            logger.info(f"{year}-{month:02d}: {len(feed.entries)} entries")

            for entry in feed.entries:
                time.sleep(RATE_LIMIT)

                # Resolve Google redirect to get actual URL
                actual_url = resolve_google_url(entry.link)
                if not actual_url:
                    total_err += 1
                    continue

                if article_exists(conn, actual_url):
                    total_dup += 1
                    continue

                if fetch_and_insert(conn, session, actual_url):
                    total_new += 1
                    if total_new % 20 == 0:
                        logger.info(f"  Progress: {total_new} new articles")
                else:
                    total_err += 1

    logger.info(f"\n{'='*60}")
    logger.info(f"TOTAL: {total_new} new, {total_dup} dup, {total_err} errors")

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=19").fetchone()[0]
    by_year = conn.execute(
        "SELECT SUBSTR(published_date,1,4) as year, COUNT(*) FROM articles WHERE outlet_id=19 GROUP BY year ORDER BY year"
    ).fetchall()
    logger.info(f"Moneycontrol total: {total}")
    for year, cnt in by_year:
        logger.info(f"  {year}: {cnt}")

    conn.close()


if __name__ == "__main__":
    main()
