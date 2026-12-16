"""Scrape 2016 articles via Google News RSS and outlet archives."""

import sqlite3
import time
import logging
import re
import gc
from datetime import datetime

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 3

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}

EVENT_QUERIES = [
    "India 2016 demonetization",
    "India 2016 surgical strike",
    "India 2016 elections",
    "India 2016 Supreme Court",
    "India 2016 GST",
    "India 2016 parliament",
    "BJP Congress 2016",
    "India 2016 economy",
    "India 2016 Pakistan",
    "India 2016 Kashmir",
    "India 2016 Modi",
    "India 2016 budget",
    "India 2016 terrorism",
    "India 2016 NDTV",
    "India 2016 Indian Express",
    "India 2016 Times of India",
    "India 2016 The Hindu",
    "India 2016 Hindustan Times",
    "India 2016 Economic Times",
    "India 2016 The Wire",
    "India 2016 Scroll",
    "India 2016 Firstpost",
]

OUTLET_QUERIES = [
    "site:thewire.in 2016",
    "site:scroll.in 2016",
    "site:theprint.in 2016",
    "site:ndtv.com 2016",
    "site:thehindu.com 2016",
    "site:indianexpress.com 2016",
    "site:hindustantimes.com 2016",
    "site:timesofindia.indiatimes.com 2016",
    "site:firstpost.com 2016",
    "site:indiatoday.in 2016",
    "site:altnews.in 2016",
    "site:moneycontrol.com 2016",
    "site:economictimes.indiatimes.com 2016",
    "site:livemint.com 2016",
    "site:thequint.com 2016",
    "site:newslaundry.com 2016",
    "site:thehoot.org 2016",
    "site:caravanmagazine.in 2016",
    "site:frontline.in 2016",
    "site:kafila.org 2016",
]


def get_outlet_id(conn, url):
    """Determine outlet_id from URL."""
    url_lower = url.lower()
    mappings = {
        "thewire.in": "the_wire",
        "scroll.in": "scroll",
        "theprint.in": "the_print",
        "ndtv.com": "ndtv",
        "thehindu.com": "the_hindu",
        "indianexpress.com": "indian_express",
        "hindustantimes.com": "hindustan_times",
        "timesofindia.indiatimes.com": "toi",
        "firstpost.com": "firstpost",
        "indiatoday.in": "india_today",
        "altnews.in": "alt_news",
        "moneycontrol.com": "moneycontrol",
        "economictimes.indiatimes.com": "economic_times",
        "livemint.com": "livemint",
        "thequint.com": "the_quint",
        "newslaundry.com": "newslaundry",
        "thehoot.org": "the_hoot",
        "caravanmagazine.in": "caravan",
        "frontline.in": "frontline",
        "kafila.org": "kafila",
    }
    for domain, slug in mappings.items():
        if domain in url_lower:
            row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
            if row:
                return row[0]
    return None


def insert_article(conn, url, outlet_id, title, author, body_text, published_date):
    """Insert article if not duplicate and body >= 500 chars."""
    if not body_text or len(body_text) < 500:
        return False

    # Check duplicate
    existing = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    if existing:
        return False

    word_count = len(body_text.split())

    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
               published_date, published_date_precision, word_count, is_complete,
               source_type, language)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 'rss', 'en')""",
            (url, outlet_id, title, author, body_text,
             published_date[:10] if published_date else None,
             "day" if published_date else None,
             word_count)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def fetch_article(session, url):
    """Fetch URL and extract article content."""
    try:
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None

        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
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


def resolve_google_news_url(session, url):
    """Follow Google News redirect to get actual article URL."""
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        return resp.url
    except:
        return url


def scrape_google_news_rss(session, conn, query):
    """Scrape articles from a Google News RSS query."""
    rss_url = f"https://news.google.com/rss/search?q={query.replace(' ', '+')}&hl=en-IN&gl=IN&ceid=IN:en"

    try:
        feed = feedparser.parse(rss_url)
    except Exception as e:
        logger.debug(f"RSS parse error for {query}: {e}")
        return 0

    inserted = 0
    for entry in feed.entries:
        url = entry.get("link", "")
        if not url:
            continue

        # Resolve Google News redirect
        real_url = resolve_google_news_url(session, url)
        if not real_url or "news.google.com" in real_url:
            real_url = url

        # Check if already in DB
        existing = conn.execute(
            "SELECT 1 FROM articles WHERE canonical_url = ?", (real_url,)
        ).fetchone()
        if existing:
            continue

        time.sleep(RATE_LIMIT)

        # Fetch article
        result = fetch_article(session, real_url)
        if not result or not result.get("body_text"):
            continue

        # Check date is 2016
        date_str = result.get("date", "")
        if date_str and not date_str.startswith("2016"):
            continue

        outlet_id = get_outlet_id(conn, real_url)
        if not outlet_id:
            continue

        if insert_article(conn, real_url, outlet_id, result.get("title"),
                          result.get("author"), result["body_text"], date_str):
            inserted += 1

    return inserted


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_inserted = 0
    total_queries = 0

    # Event-based queries
    logger.info(f"Processing {len(EVENT_QUERIES)} event queries...")
    for query in EVENT_QUERIES:
        inserted = scrape_google_news_rss(session, conn, query)
        total_inserted += inserted
        total_queries += 1
        logger.info(f"  [{total_queries}/{len(EVENT_QUERIES)+len(OUTLET_QUERIES)}] '{query}': +{inserted} articles")
        gc.collect()

    # Outlet-based queries
    logger.info(f"\nProcessing {len(OUTLET_QUERIES)} outlet queries...")
    for query in OUTLET_QUERIES:
        inserted = scrape_google_news_rss(session, conn, query)
        total_inserted += inserted
        total_queries += 1
        logger.info(f"  [{total_queries}/{len(EVENT_QUERIES)+len(OUTLET_QUERIES)}] '{query}': +{inserted} articles")
        gc.collect()

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    count_2016 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2016%'").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: +{total_inserted} new 2016 articles")
    logger.info(f"Total articles: {total}")
    logger.info(f"2016 articles: {count_2016}")

    conn.close()


if __name__ == "__main__":
    main()
