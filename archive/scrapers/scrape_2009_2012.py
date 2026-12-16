"""Scrape 2009-2012 articles via Google News RSS and direct archive pages."""

import sqlite3
import time
import logging
import re
import gc

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from datetime import datetime

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 3

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}

EVENT_QUERIES = {
    2009: [
        "India 2009 elections",
        "India 2009 Lok Sabha",
        "India 2009 economy",
        "India 2009 Congress BJP",
        "India 2009 budget",
        "India 2009 terrorism Mumbai",
    ],
    2010: [
        "India 2010 Commonwealth Games",
        "India 2010 economy",
        "India 2010 elections",
        "India 2010 Supreme Court",
        "India 2010 corruption",
        "India 2010 Kashmir",
    ],
    2011: [
        "India 2011 Anna Hazare",
        "India 2011 anti-corruption",
        "India 2011 economy",
        "India 2011 elections",
        "India 2011 Lokpal Bill",
        "India 2011 Supreme Court",
    ],
    2012: [
        "India 2012 elections",
        "India 2012 economy",
        "India 2012 Supreme Court",
        "India 2012 BJP Congress",
        "India 2012 FDI retail",
        "India 2012 budget",
    ],
}

OUTLET_QUERIES = [
    "site:timesofindia.indiatimes.com",
    "site:thehindu.com",
    "site:indianexpress.com",
    "site:ndtv.com",
    "site:hindustantimes.com",
    "site:economictimes.indiatimes.com",
    "site:rediff.com",
    "site:indiatoday.in",
    "site:dnaindia.com",
    "site:deccanherald.com",
    "site:telegraphindia.com",
]


def get_outlet_id(conn, url):
    """Determine outlet_id from URL."""
    url_lower = url.lower()
    mapping = {
        "timesofindia.indiatimes.com": "toi",
        "thehindu.com": "the_hindu",
        "indianexpress.com": "indian_express",
        "ndtv.com": "ndtv",
        "hindustantimes.com": "hindustan_times",
        "economictimes.indiatimes.com": "economic_times",
        "rediff.com": "rediff",
        "indiatoday.in": "india_today",
        "dnaindia.com": "dna_india",
        "deccanherald.com": "deccan_herald",
        "telegraphindia.com": "the_telegraph",
        "thewire.in": "the_wire",
        "scroll.in": "scroll",
        "theprint.in": "the_print",
        "firstpost.com": "firstpost",
        "altnews.in": "alt_news",
    }
    for domain, slug in mapping.items():
        if domain in url_lower:
            row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
            if row:
                return row[0]
            # Create outlet if missing
            try:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, 'digital', 'en', ?)",
                    (slug.replace("_", " ").title(), slug, f"https://{domain}")
                )
                conn.commit()
                return cur.lastrowid or conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()[0]
            except:
                pass
    return None


def url_exists(conn, url):
    """Check if URL already exists in DB."""
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def fetch_article(session, url):
    """Fetch URL and extract full article."""
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < 500:
            return None
        meta = extract_metadata(resp.text, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
            "word_count": len(body.split()),
        }
    except Exception as e:
        logger.debug(f"Fetch error: {e}")
        return None


def insert_article(conn, url, outlet_id, data):
    """Insert article into DB."""
    try:
        conn.execute("""
            INSERT OR IGNORE INTO articles (canonical_url, outlet_id, title, author, body_text,
                published_date, published_date_precision, word_count, source_type, is_complete, language)
            VALUES (?, ?, ?, ?, ?, ?, 'day', ?, 'rss', 1, 'en')
        """, (url, outlet_id, data.get("title"), data.get("author"), data.get("body_text"),
              data.get("date"), data.get("word_count")))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_google_news_rss(session, query, year, conn):
    """Scrape articles from Google News RSS for a query."""
    rss_url = f"https://news.google.com/rss/search?q={requests.utils.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
    count = 0

    try:
        resp = session.get(rss_url, timeout=15)
        if resp.status_code != 200:
            return 0
        feed = feedparser.parse(resp.text)
    except Exception as e:
        logger.debug(f"RSS error for {query}: {e}")
        return 0

    for entry in feed.entries:
        link = entry.get("link", "")
        if not link or "news.google.com" in link:
            # Google News redirects through their domain
            # Try to extract actual URL from the entry
            actual_link = entry.get("links", [{}])[0].get("href", "") if entry.get("links") else ""
            if actual_link and "news.google.com" not in actual_link:
                link = actual_link
            else:
                continue

        if url_exists(conn, link):
            continue

        time.sleep(RATE_LIMIT)
        data = fetch_article(session, link)
        if not data:
            continue

        # Check date is in target year
        pub_date = data.get("date", "")
        if pub_date and not pub_date.startswith(str(year)):
            continue

        outlet_id = get_outlet_id(conn, link)
        if not outlet_id:
            outlet_id = 1  # Default to TOI if unknown

        if insert_article(conn, link, outlet_id, data):
            count += 1
            if count % 10 == 0:
                logger.info(f"  [{year}] {query}: {count} articles so far")

    return count


def scrape_outlet_archives(session, conn, year):
    """Scrape outlet archive pages directly."""
    archives = {
        "toi": f"https://timesofindia.indiatimes.com/year/{year}/",
        "the_hindu": f"https://www.thehindu.com/archive/{year}/",
        "indian_express": f"https://indianexpress.com/archive/{year}/",
        "ndtv": f"https://www.ndtv.com/india-news?page=1",
        "hindustan_times": f"https://www.hindustantimes.com/india-news/",
        "economic_times": f"https://economictimes.indiatimes.com/news/economy",
    }

    count = 0
    for slug, url in archives.items():
        try:
            time.sleep(RATE_LIMIT)
            resp = session.get(url, timeout=15)
            if resp.status_code != 200:
                continue

            # Extract article links from page
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(resp.text, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "/article/" in href or "/news/" in href:
                    if href.startswith("/"):
                        from urllib.parse import urljoin
                        href = urljoin(url, href)
                    if href not in links:
                        links.append(href)

            for link in links[:50]:  # Limit per page
                if url_exists(conn, link):
                    continue
                time.sleep(RATE_LIMIT)
                data = fetch_article(session, link)
                if not data:
                    continue
                outlet_id = get_outlet_id(conn, link)
                if outlet_id and insert_article(conn, link, outlet_id, data):
                    count += 1
        except Exception as e:
            logger.debug(f"Archive error for {slug}/{year}: {e}")

    return count


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total = 0

    for year in [2009, 2010, 2011, 2012]:
        logger.info(f"\n=== {year} ===")
        year_total = 0

        # Event-based queries
        for query in EVENT_QUERIES.get(year, []):
            full_query = f"{query} site:timesofindia.indiatimes.com OR site:thehindu.com OR site:indianexpress.com OR site:ndtv.com"
            time.sleep(RATE_LIMIT)
            count = scrape_google_news_rss(session, full_query, year, conn)
            year_total += count
            gc.collect()

        # Outlet-specific queries
        for outlet_query in OUTLET_QUERIES:
            full_query = f"{outlet_query} {year}"
            time.sleep(RATE_LIMIT)
            count = scrape_google_news_rss(session, full_query, year, conn)
            year_total += count
            gc.collect()

        # Direct archive scraping
        count = scrape_outlet_archives(session, conn, year)
        year_total += count

        total += year_total
        logger.info(f"{year} total: {year_total} new articles")

    final_count = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total} new articles added")
    logger.info(f"Total articles in DB: {final_count}")

    conn.close()


if __name__ == "__main__":
    main()
