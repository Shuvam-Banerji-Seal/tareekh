"""Scrape old Indian news articles via Google News RSS.

Targets gap years 2000-2015 for major Indian outlets.
"""

import sqlite3
import time
import logging
import re
from datetime import datetime
from urllib.parse import quote

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2.0

OUTLETS = {
    "thehindu.com": 2,
    "indianexpress.com": 3,
    "ndtv.com": 31,
    "hindustantimes.com": 4,
    "timesofindia.indiatimes.com": 1,
    "theprint.in": 15,
    "firstpost.com": 20,
    "scroll.in": 14,
    "thequint.com": 21,
    "altnews.in": 16,
    "moneycontrol.com": 19,
    "livemint.com": 22,
    "economictimes.indiatimes.com": 5,
}

YEARS = list(range(2000, 2016))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
}


def url_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    return row is not None


def insert_article(conn, article):
    try:
        conn.execute(
            """INSERT INTO articles
            (canonical_url, outlet_id, published_date, published_date_precision,
             title, author, body_text, source_type, language, word_count, is_complete, quality_score)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                article["url"], article["outlet_id"], article.get("date"), "day",
                article.get("title"), article.get("author"), article["body_text"],
                "google_news", article.get("language", "en"),
                len(article["body_text"].split()), 1,
                compute_quality(article),
            ),
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def compute_quality(article):
    score = 0.0
    body = article.get("body_text", "")
    wc = len(body.split())
    if wc >= 500:
        score += 0.3
    elif wc >= 200:
        score += 0.2
    elif wc >= 100:
        score += 0.1
    if article.get("author"):
        score += 0.2
    score += 0.15  # day precision
    score += 0.15  # complete
    score += 0.1   # news type
    return round(score, 2)


def fetch_article(session, url):
    """Fetch URL and extract article text."""
    try:
        resp = session.get(url, timeout=30, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )
        if not body or len(body) < 500:
            return None
        meta = extract_metadata(html, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
            "language": "en",
        }
    except Exception as e:
        logger.debug(f"Fetch error for {url}: {e}")
        return None


def resolve_google_news_url(session, gn_url):
    """Resolve Google News redirect to actual article URL."""
    try:
        resp = session.get(gn_url, timeout=15, allow_redirects=True, stream=True)
        resp.close()
        # The final URL after redirects is the actual article
        final_url = resp.url
        if "news.google.com" in final_url:
            return None
        return final_url
    except Exception as e:
        logger.debug(f"Resolve error: {e}")
        return None


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_inserted = 0
    total_skipped = 0
    total_failed = 0

    for outlet_domain, outlet_id in OUTLETS.items():
        for year in YEARS:
            # Search for articles from this outlet and year
            query = f"site:{outlet_domain} {year}"
            rss_url = f"https://news.google.com/rss/search?q={quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"

            try:
                time.sleep(RATE_LIMIT)
                feed = feedparser.parse(rss_url)

                if not feed.entries:
                    logger.info(f"  {outlet_domain} {year}: 0 entries from RSS")
                    continue

                entries = feed.entries
                logger.info(f"  {outlet_domain} {year}: {len(entries)} RSS entries")

                for entry in entries:
                    # Get the actual article URL
                    article_url = entry.get("link", "")
                    if not article_url:
                        continue

                    # Resolve Google News redirect
                    actual_url = resolve_google_news_url(session, article_url)
                    if not actual_url:
                        actual_url = article_url

                    # Skip if already in DB
                    if url_exists(conn, actual_url):
                        total_skipped += 1
                        continue

                    # Skip if URL is not from the target outlet
                    if outlet_domain not in actual_url:
                        continue

                    time.sleep(RATE_LIMIT)

                    # Fetch and extract article
                    result = fetch_article(session, actual_url)
                    if not result:
                        total_failed += 1
                        continue

                    article = {
                        "url": actual_url,
                        "outlet_id": outlet_id,
                        "body_text": result["body_text"],
                        "title": result.get("title") or entry.get("title"),
                        "author": result.get("author"),
                        "date": result.get("date"),
                        "language": "en",
                    }

                    if insert_article(conn, article):
                        total_inserted += 1
                        if total_inserted % 10 == 0:
                            logger.info(f"  Progress: {total_inserted} inserted, {total_skipped} skipped, {total_failed} failed")
                    else:
                        total_failed += 1

            except Exception as e:
                logger.warning(f"Error for {outlet_domain} {year}: {e}")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Inserted: {total_inserted}")
    logger.info(f"  Skipped (dupe): {total_skipped}")
    logger.info(f"  Failed: {total_failed}")
    logger.info(f"  Total in DB: {total}")

    conn.close()


if __name__ == "__main__":
    main()
