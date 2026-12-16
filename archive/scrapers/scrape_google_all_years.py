"""Scrape Google News RSS for Indian news articles across all years 1996-2025."""

import sqlite3
import time
import logging
import re
import gc
from datetime import datetime

import requests
import feedparser
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 3
GOOGLE_NEWS_RSS = "https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"

OUTLETS = [
    "timesofindia.indiatimes.com",
    "thehindu.com",
    "indianexpress.com",
    "ndtv.com",
    "hindustantimes.com",
    "thewire.in",
    "scroll.in",
    "theprint.in",
    "firstpost.com",
    "indiatoday.in",
    "economictimes.indiatimes.com",
    "moneycontrol.com",
    "livemint.com",
]

EVENT_QUERIES = [
    "Indian politics {year}",
    "India elections {year}",
    "India parliament {year}",
    "India Supreme Court {year}",
    "India economy {year}",
    "BJP Congress {year}",
    "India budget {year}",
    "India Pakistan {year}",
    "India China {year}",
    "Kashmir India {year}",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
}


def get_outlet_id(conn, url):
    """Determine outlet_id from URL."""
    url_lower = url.lower()
    mapping = {
        "timesofindia.indiatimes.com": 1,
        "thehindu.com": 2,
        "indianexpress.com": 3,
        "hindustantimes.com": 4,
        "economictimes.indiatimes.com": 5,
        "ndtv.com": 31,
        "thewire.in": 13,
        "scroll.in": 14,
        "theprint.in": 15,
        "altnews.in": 16,
        "firstpost.com": 20,
        "indiatoday.in": 6,
        "moneycontrol.com": 19,
        "livemint.com": 22,
        "thequint.com": 21,
    }
    for domain, oid in mapping.items():
        if domain in url_lower:
            return oid
    return None


def insert_article(conn, url, outlet_id, title, author, body_text, published_date, word_count):
    """Insert article if not duplicate and body >= 500 chars."""
    if not body_text or len(body_text) < 500:
        return False

    # Check duplicate
    existing = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    if existing:
        return False

    # Check outlet duplicate
    if outlet_id:
        existing = conn.execute(
            "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
            (url, outlet_id)
        ).fetchone()
        if existing:
            return False

    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
               published_date, word_count, source_type, is_complete, published_date_precision)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'rss', 1, 'day')""",
            (url, outlet_id, title, author, body_text, published_date, word_count)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def fetch_article(session, url):
    """Fetch URL and extract article content."""
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None

        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < 500:
            return None

        return body
    except Exception as e:
        logger.debug(f"Fetch error: {e}")
        return None


def scrape_google_news_rss(session, conn, query):
    """Scrape a Google News RSS feed."""
    url = GOOGLE_NEWS_RSS.format(query=query.replace(" ", "%20"))
    articles_found = 0
    articles_inserted = 0

    try:
        feed = feedparser.parse(url)
        if not feed.entries:
            return 0, 0

        for entry in feed.entries:
            articles_found += 1

            # Get article URL (Google redirects through news.google.com)
            article_url = entry.get("link", "")
            if not article_url:
                continue

            # Try to resolve Google redirect
            try:
                resp = session.get(article_url, timeout=10, allow_redirects=True)
                if resp.status_code == 200:
                    article_url = resp.url
            except:
                pass

            # Skip if not a real article URL
            if "news.google.com" in article_url:
                continue

            # Get outlet_id
            outlet_id = get_outlet_id(conn, article_url)
            if not outlet_id:
                continue

            # Extract metadata from RSS entry
            title = entry.get("title", "")
            published = entry.get("published", "")

            # Parse date
            published_date = None
            if published:
                try:
                    dt = datetime(*entry.published_parsed[:6])
                    published_date = dt.strftime("%Y-%m-%d")
                except:
                    pass

            # Fetch full article
            body = fetch_article(session, article_url)
            if not body:
                continue

            # Calculate word count
            word_count = len(body.split())

            # Insert
            if insert_article(conn, article_url, outlet_id, title, None, body, published_date, word_count):
                articles_inserted += 1

            time.sleep(RATE_LIMIT)

    except Exception as e:
        logger.debug(f"RSS error for {query}: {e}")

    return articles_found, articles_inserted


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_found = 0
    total_inserted = 0

    for year in range(1996, 2026):
        year_found = 0
        year_inserted = 0

        # Search for each outlet
        for outlet in OUTLETS:
            query = f"site:{outlet} {year}"
            found, inserted = scrape_google_news_rss(session, conn, query)
            year_found += found
            year_inserted += inserted

            if inserted > 0:
                logger.info(f"  {outlet} {year}: +{inserted}")

            time.sleep(RATE_LIMIT)

        # Search for major events
        for event_template in EVENT_QUERIES:
            query = event_template.format(year=year)
            found, inserted = scrape_google_news_rss(session, conn, query)
            year_found += found
            year_inserted += inserted

            if inserted > 0:
                logger.info(f"  Event '{query}': +{inserted}")

            time.sleep(RATE_LIMIT)

        total_found += year_found
        total_inserted += year_inserted

        if year_inserted > 0:
            logger.info(f"Year {year}: +{year_inserted} articles (total found: {year_found})")
        else:
            logger.info(f"Year {year}: 0 new (found: {year_found})")

        gc.collect()

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Total articles in DB: {total}")
    logger.info(f"  This run: {total_inserted} inserted from {total_found} found")

    conn.close()


if __name__ == "__main__":
    main()
