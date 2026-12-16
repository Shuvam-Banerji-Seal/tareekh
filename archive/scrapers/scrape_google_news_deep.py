"""Scrape Indian news articles via Google News RSS for years 2000-2020."""

import sqlite3
import time
import logging
import re
from datetime import datetime
from urllib.parse import unquote

import feedparser
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 3

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}

SITE_QUERIES = [
    "site:timesofindia.indiatimes.com",
    "site:thehindu.com",
    "site:indianexpress.com",
    "site:ndtv.com",
    "site:hindustantimes.com",
    "site:scroll.in",
    "site:thewire.in",
    "site:theprint.in",
    "site:firstpost.com",
    "site:indiatoday.in",
    "site:economictimes.indiatimes.com",
    "site:moneycontrol.com",
    "site:livemint.com",
]

TOPIC_QUERIES = [
    "Indian politics",
    "Indian elections",
    "India parliament",
    "Indian Supreme Court",
    "India economy",
    "BJP Congress",
    "India Pakistan",
    "Indian budget",
    "India China",
    "Indian cricket",
]

SLUG_MAP = {
    "timesofindia.indiatimes.com": "toi",
    "thehindu.com": "the_hindu",
    "indianexpress.com": "indian_express",
    "ndtv.com": "ndtv",
    "hindustantimes.com": "hindustan_times",
    "scroll.in": "scroll",
    "thewire.in": "the_wire",
    "theprint.in": "the_print",
    "firstpost.com": "firstpost",
    "indiatoday.in": "india_today",
    "economictimes.indiatimes.com": "economic_times",
    "moneycontrol.com": "moneycontrol",
    "livemint.com": "livemint",
}


def get_outlet_id(conn, url):
    """Find outlet_id from URL domain."""
    for domain, slug in SLUG_MAP.items():
        if domain in url:
            row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
            if row:
                return row[0]
            # Create outlet if missing
            try:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO outlets (name, slug, type, language) VALUES (?, ?, 'digital', 'en')",
                    (slug.replace("_", " ").title(), slug)
                )
                conn.commit()
                return cur.lastrowid
            except:
                pass
    return None


def follow_google_redirect(url):
    """Follow Google News redirect to get actual article URL."""
    if "news.google.com" not in url:
        return url
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15, allow_redirects=True)
        return resp.url
    except:
        return url


def extract_article(session, url):
    """Fetch and extract article content."""
    try:
        resp = session.get(url, timeout=30, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < 500:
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
        logger.debug(f"Extract error {url}: {e}")
        return None


def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def insert_article(conn, url, data, outlet_id):
    """Insert article into DB."""
    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
                published_date, published_date_precision, article_type, source_type,
                language, word_count, is_complete, collection_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            url, outlet_id,
            data.get("title"), data.get("author"), data.get("body_text"),
            data.get("date"), "day", "news", "rss",
            "en", data.get("word_count"), 1,
            datetime.utcnow().isoformat()
        ))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_inserted = 0
    total_skipped = 0
    total_failed = 0

    years = range(2000, 2021)

    for year in years:
        logger.info(f"\n=== Year {year} ===")
        year_inserted = 0

        # Site-specific queries
        for site_query in SITE_QUERIES:
            query = f"{site_query} {year}"
            rss_url = f"https://news.google.com/rss/search?q={requests.utils.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"

            time.sleep(RATE_LIMIT)
            try:
                feed = feedparser.parse(rss_url)
            except Exception as e:
                logger.debug(f"Feed error for {query}: {e}")
                continue

            if not feed.entries:
                continue

            for entry in feed.entries:
                # Parse published date
                pub_date = None
                if hasattr(entry, "published_parsed") and entry.published_parsed:
                    try:
                        pub_date = datetime(*entry.published_parsed[:3]).strftime("%Y-%m-%d")
                    except:
                        pass

                # Filter by year
                if pub_date and not pub_date.startswith(str(year)):
                    continue

                # Get actual URL
                article_url = entry.get("link", "")
                if not article_url:
                    continue
                article_url = follow_google_redirect(article_url)

                # Skip if already exists
                if url_exists(conn, article_url):
                    total_skipped += 1
                    continue

                # Find outlet
                outlet_id = get_outlet_id(conn, article_url)
                if not outlet_id:
                    continue

                # Extract article
                time.sleep(RATE_LIMIT)
                data = extract_article(session, article_url)
                if not data:
                    total_failed += 1
                    continue

                # Use entry date if metadata date is missing
                if not data.get("date") and pub_date:
                    data["date"] = pub_date

                # Insert
                if insert_article(conn, article_url, data, outlet_id):
                    total_inserted += 1
                    year_inserted += 1
                    if total_inserted % 10 == 0:
                        logger.info(f"  {total_inserted} inserted total, {year_inserted} this year")

        # Topic queries
        for topic_query in TOPIC_QUERIES:
            query = f"{topic_query} {year}"
            rss_url = f"https://news.google.com/rss/search?q={requests.utils.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"

            time.sleep(RATE_LIMIT)
            try:
                feed = feedparser.parse(rss_url)
            except:
                continue

            if not feed.entries:
                continue

            for entry in feed.entries:
                pub_date = None
                if hasattr(entry, "published_parsed") and entry.published_parsed:
                    try:
                        pub_date = datetime(*entry.published_parsed[:3]).strftime("%Y-%m-%d")
                    except:
                        pass

                if pub_date and not pub_date.startswith(str(year)):
                    continue

                article_url = entry.get("link", "")
                if not article_url:
                    continue
                article_url = follow_google_redirect(article_url)

                if url_exists(conn, article_url):
                    total_skipped += 1
                    continue

                outlet_id = get_outlet_id(conn, article_url)
                if not outlet_id:
                    # Try generic insertion
                    outlet_id = 1  # Will be filtered later if no match

                time.sleep(RATE_LIMIT)
                data = extract_article(session, article_url)
                if not data:
                    total_failed += 1
                    continue

                if not data.get("date") and pub_date:
                    data["date"] = pub_date

                if insert_article(conn, article_url, data, outlet_id):
                    total_inserted += 1
                    year_inserted += 1
                    if total_inserted % 10 == 0:
                        logger.info(f"  {total_inserted} inserted total, {year_inserted} this year")

        logger.info(f"Year {year}: {year_inserted} new articles")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_year = conn.execute("""
        SELECT SUBSTR(published_date, 1, 4) as y, COUNT(*)
        FROM articles WHERE y BETWEEN '1996' AND '2026'
        GROUP BY y ORDER BY y
    """).fetchall()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_inserted} inserted, {total_skipped} skipped, {total_failed} failed")
    logger.info(f"Total articles in DB: {total}")
    logger.info("By year:")
    for y, c in by_year:
        logger.info(f"  {y}: {c}")

    conn.close()


if __name__ == "__main__":
    main()
