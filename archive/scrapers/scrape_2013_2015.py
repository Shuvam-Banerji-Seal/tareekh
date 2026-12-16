"""Scrape 2013-2015 Indian news articles via Google News RSS."""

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

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}

QUERIES = [
    # Major events
    "India 2013 elections", "India 2013 economy", "India 2013 Supreme Court",
    "India 2013 parliament", "BJP Congress 2013", "India 2013 BJP",
    "India 2014 elections", "India 2014 Lok Sabha", "India 2014 Modi",
    "India 2014 BJP", "India 2014 economy", "India 2014 parliament",
    "India 2015 elections", "India 2015 economy", "India 2015 Supreme Court",
    "India 2015 parliament", "India 2015 BJP Congress", "India 2015 Modi",
    "India 2013 corruption", "India 2014 budget", "India 2015 Make in India",
    # Outlet-specific queries
    "site:thewire.in 2013", "site:thewire.in 2014", "site:thewire.in 2015",
    "site:scroll.in 2013", "site:scroll.in 2014", "site:scroll.in 2015",
    "site:theprint.in 2013", "site:theprint.in 2014", "site:theprint.in 2015",
    "site:ndtv.com 2013", "site:ndtv.com 2014", "site:ndtv.com 2015",
    "site:thehindu.com 2013", "site:thehindu.com 2014", "site:thehindu.com 2015",
    "site:indianexpress.com 2013", "site:indianexpress.com 2014", "site:indianexpress.com 2015",
    "site:hindustantimes.com 2013", "site:hindustantimes.com 2014", "site:hindustantimes.com 2015",
    "site:timesofindia.indiatimes.com 2013", "site:timesofindia.indiatimes.com 2014",
    "site:timesofindia.indiatimes.com 2015",
    "site:firstpost.com 2013", "site:firstpost.com 2014", "site:firstpost.com 2015",
    "site:indiatoday.in 2013", "site:indiatoday.in 2014", "site:indiatoday.in 2015",
    "site:altnews.in 2013", "site:altnews.in 2014", "site:altnews.in 2015",
]

OUTLET_SLUGS = [
    "thewire", "scroll", "the_print", "ndtv", "the_hindu", "indian_express",
    "hindustan_times", "toi", "firstpost", "india_today", "alt_news",
    "economic_times", "moneycontrol", "livemint", "the_quint",
]


def get_outlet_id(conn, url):
    """Find outlet_id from URL."""
    url_lower = url.lower()
    slug_map = {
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
        "economictimes.indiatimes.com": "economic_times",
        "moneycontrol.com": "moneycontrol",
        "livemint.com": "livemint",
        "thequint.com": "the_quint",
    }
    for domain, slug in slug_map.items():
        if domain in url_lower:
            row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
            if row:
                return row[0]
    return None


def extract_article(session, url):
    """Fetch URL and extract article content."""
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None

        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < 500:
            return None

        from trafilatura.metadata import extract_metadata
        meta = extract_metadata(resp.text, default_url=url)

        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
            "word_count": len(body.split()),
        }
    except Exception as e:
        logger.debug(f"Extract error for {url}: {e}")
        return None


def article_exists(conn, url):
    """Check if URL already exists in DB."""
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def insert_article(conn, url, article, outlet_id):
    """Insert an article into the DB."""
    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
                published_date, word_count, is_complete, source_type, collection_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'rss', ?)
        """, (url, outlet_id, article.get("title"), article.get("author"),
              article["body_text"], article.get("date"), article.get("word_count"),
              datetime.utcnow().isoformat()))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_google_news(conn, session, query):
    """Scrape articles from a Google News RSS query."""
    encoded_query = query.replace(" ", "%20")
    rss_url = f"https://news.google.com/rss/search?q={encoded_query}&hl=en-IN&gl=IN&ceid=IN:en"

    try:
        feed = feedparser.parse(rss_url)
    except Exception as e:
        logger.debug(f"RSS parse error for {query}: {e}")
        return 0

    inserted = 0
    for entry in feed.entries:
        url = entry.get("link")
        if not url or article_exists(conn, url):
            continue

        # Check published date
        published = entry.get("published", "")
        if published:
            try:
                from email.utils import parsedate_to_datetime
                pub_date = parsedate_to_datetime(published)
                year = pub_date.year
                if year not in [2013, 2014, 2015]:
                    continue
            except:
                pass

        time.sleep(RATE_LIMIT)
        article = extract_article(session, url)
        if not article:
            continue

        outlet_id = get_outlet_id(conn, url)
        if not outlet_id:
            # Create a generic outlet
            outlet_id = get_or_create_outlet(conn, url)

        if insert_article(conn, url, article, outlet_id):
            inserted += 1

    return inserted


def get_or_create_outlet(conn, url):
    """Get or create outlet for unknown domains."""
    from urllib.parse import urlparse
    domain = urlparse(url).netloc.replace("www.", "")
    row = conn.execute("SELECT outlet_id FROM outlets WHERE base_url LIKE ?", (f"%{domain}%",)).fetchone()
    if row:
        return row[0]

    try:
        cur = conn.execute("""
            INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url)
            VALUES (?, ?, 'digital', 'en', ?)
        """, (domain, domain.replace(".", "_"), f"https://{domain}"))
        conn.commit()
        return cur.lastrowid
    except:
        return None


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_inserted = 0

    for query in QUERIES:
        logger.info(f"Query: {query}")
        inserted = scrape_google_news(conn, session, query)
        total_inserted += inserted
        if inserted > 0:
            logger.info(f"  Inserted: {inserted}")
        gc.collect()

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    y2013 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2013%'").fetchone()[0]
    y2014 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2014%'").fetchone()[0]
    y2015 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2015%'").fetchone()[0]

    logger.info(f"\nDone. Inserted {total_inserted} new articles.")
    logger.info(f"Total: {total}, 2013: {y2013}, 2014: {y2014}, 2015: {y2015}")
    conn.close()


if __name__ == "__main__":
    main()
