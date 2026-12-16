"""Scrape historical Indian news from GDELT (Global Database of Events, Language, and Tone).

GDELT's DOC API provides access to historical news articles from around the world.
"""

import sqlite3
import re
import time
import logging
from datetime import datetime
from urllib.parse import urlparse

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
GDELT_DOC_API = "https://api.gdeltproject.org/api/v2/doc/doc"
RATE_LIMIT = 2.0
MIN_BODY_LEN = 500

# Indian news domains
NEWS_DOMAINS = [
    "thehindu.com", "indianexpress.com", "hindustantimes.com",
    "timesofindia.indiatimes.com", "ndtv.com", "scroll.in",
    "thewire.in", "theprint.in", "firstpost.com",
    "economictimes.indiatimes.com", "livemint.com", "moneycontrol.com",
    "thequint.com", "altnews.in", "telegraphindia.com",
    "outlookindia.com", "frontline.in", "deccanherald.com",
    "tribuneindia.com", "newindianexpress.com", "asianage.com",
    "dnaindia.com", "tehelka.com", "rediff.com", "sify.com",
]

OUTLET_MAP = {
    "thehindu.com": 2, "indianexpress.com": 3, "hindustantimes.com": 4,
    "timesofindia.indiatimes.com": 1, "ndtv.com": 31, "scroll.in": 14,
    "thewire.in": 13, "theprint.in": 15, "firstpost.com": 20,
    "economictimes.indiatimes.com": 5, "livemint.com": 22,
    "moneycontrol.com": 19, "thequint.com": 21, "altnews.in": 16,
    "telegraphindia.com": 7,
}


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def url_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    return row is not None


def get_outlet_id(url):
    domain = urlparse(url).netloc.lower().replace("www.", "")
    for known_domain, outlet_id in OUTLET_MAP.items():
        if known_domain in domain:
            return outlet_id
    return None


def fetch_article(session, url):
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


def insert_article(conn, url, article_data, outlet_id):
    try:
        cursor = conn.execute("""
            INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, published_date, title, author, body_text,
             word_count, source_type, is_complete, article_type, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'gdelt', 1, 'news', 'en')
        """, (
            url, outlet_id,
            article_data.get("date"),
            article_data.get("title"),
            article_data.get("author"),
            article_data.get("body_text"),
            article_data.get("word_count"),
        ))
        conn.commit()
        return cursor.rowcount > 0
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def search_gdelt(session, query, mode="artlist", maxrecords=50, startdatetime=None, enddatetime=None):
    """Search GDELT DOC API."""
    params = {
        "query": query,
        "mode": mode,
        "maxrecords": maxrecords,
        "format": "json",
    }

    if startdatetime:
        params["startdatetime"] = startdatetime
    if enddatetime:
        params["enddatetime"] = enddatetime

    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(GDELT_DOC_API, params=params, timeout=30)
        if resp.status_code == 200:
            data = resp.json()
            if "articles" in data:
                return data["articles"]
        return []
    except Exception as e:
        logger.debug(f"GDELT search error: {e}")
        return []


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0",
    })

    total_stats = {"found": 0, "new": 0, "fetched": 0, "failed": 0}

    # Search for Indian news articles by domain and year
    for year in range(2010, 2026):
        logger.info(f"\n=== Year {year} ===")

        for domain in NEWS_DOMAINS:
            query = f"domain:{domain} sourcelang:english"
            startdatetime = f"{year}0101000000"
            enddatetime = f"{year}1231235959"

            articles = search_gdelt(session, query, maxrecords=50,
                                     startdatetime=startdatetime, enddatetime=enddatetime)

            for article in articles:
                url = article.get("url", "")
                title = article.get("title", "")
                date = article.get("seendate", "")[:10] if article.get("seendate") else None

                if not url:
                    continue

                total_stats["found"] += 1

                if url_exists(conn, url):
                    continue

                outlet_id = get_outlet_id(url)

                time.sleep(RATE_LIMIT)
                article_data = fetch_article(session, url)

                if not article_data:
                    total_stats["failed"] += 1
                    continue

                total_stats["fetched"] += 1

                if insert_article(conn, url, article_data, outlet_id):
                    total_stats["new"] += 1
                    logger.info(f"  +1 [{domain}] {article_data.get('title', '')[:60]}")

            if total_stats["found"] % 100 == 0:
                logger.info(f"  Progress: {total_stats['found']} found, {total_stats['new']} new")

    # Final stats
    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Total articles in DB: {total_articles}")
    logger.info(f"  This run: {total_stats}")

    conn.close()


if __name__ == "__main__":
    main()
