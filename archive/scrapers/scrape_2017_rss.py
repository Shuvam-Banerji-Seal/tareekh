"""Scrape 2017 articles via Google News RSS and section archives."""

import sqlite3
import time
import logging
import re
import gc
from datetime import datetime
from urllib.parse import quote_plus, urljoin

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
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

OUTLETS = {
    "the_wire": {"slug": "the_wire", "sections": ["https://thewire.in/politics", "https://thewire.in/india", "https://thewire.in/world", "https://thewire.in/economy", "https://thewire.in/science", "https://thewire.in/culture"]},
    "scroll": {"slug": "scroll", "sections": ["https://scroll.in/category/71/politics", "https://scroll.in/category/69/india", "https://scroll.in/category/70/world"]},
    "the_print": {"slug": "the_print", "sections": ["https://theprint.in/national/", "https://theprint.in/politics/", "https://theprint.in/opinion/"]},
    "ndtv": {"slug": "ndtv", "sections": ["https://www.ndtv.com/india-news", "https://www.ndtv.com/world-news", "https://www.ndtv.com/business"]},
    "the_hindu": {"slug": "the_hindu", "sections": ["https://www.thehindu.com/news/", "https://www.thehindu.com/opinion/"]},
    "indian_express": {"slug": "indian_express", "sections": ["https://indianexpress.com/article/india/", "https://indianexpress.com/article/world/", "https://indianexpress.com/article/opinion/"]},
    "hindustan_times": {"slug": "hindustan_times", "sections": ["https://www.hindustantimes.com/india-news/", "https://www.hindustantimes.com/world-news/"]},
    "toi": {"slug": "toi", "sections": ["https://timesofindia.indiatimes.com/india", "https://timesofindia.indiatimes.com/world"]},
    "firstpost": {"slug": "firstpost", "sections": ["https://www.firstpost.com/category/india", "https://www.firstpost.com/category/world"]},
    "india_today": {"slug": "india_today", "sections": ["https://www.indiatoday.in/india", "https://www.indiatoday.in/world"]},
    "alt_news": {"slug": "alt_news", "sections": ["https://www.altnews.in/fact-check/"]},
}

EVENT_QUERIES = [
    "India 2017 GST",
    "India 2017 demonetization",
    "India 2017 elections",
    "India 2017 Supreme Court",
    "India 2017 parliament",
    "BJP Congress 2017",
    "India economy 2017",
    "India Pakistan 2017",
    "Kashmir 2017",
    "India China 2017 Doklam",
    "India 2017 budget",
    "India 2017 Aadhaar",
    "India 2017 triple talaq",
    "India 2017 Rohingya",
    "India 2017 lynching",
    "India 2017 farmers protest",
    "Gujarat 2017 elections",
    "Himachal Pradesh 2017 elections",
    "UP elections 2017",
    "India 2017 GDP",
]


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def fetch_article(session, url):
    try:
        resp = session.get(url, timeout=20, allow_redirects=True)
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
        }
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
        return None


def insert_article(conn, url, outlet_id, data):
    if url_exists(conn, url):
        return False
    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, published_date, title, author, body_text,
                word_count, is_complete, source_type, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'rss', 'en')
        """, (url, outlet_id, data.get("date"), data.get("title"), data.get("author"),
              data["body_text"], len(data["body_text"].split())))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def is_2017(date_str):
    if not date_str:
        return True  # If no date, assume it might be 2017
    return date_str.startswith("2017")


def scrape_google_news_rss(session, conn, query, outlet_id=None, outlet_slug=None):
    """Scrape Google News RSS for a query."""
    stats = {"found": 0, "inserted": 0}
    encoded = quote_plus(query)
    url = f"https://news.google.com/rss/search?q={encoded}&hl=en-IN&gl=IN&ceid=IN:en"

    try:
        feed = feedparser.parse(url)
        if not feed.entries:
            return stats

        for entry in feed.entries:
            link = entry.get("link", "")
            if not link:
                continue

            # Skip Google redirect URLs
            if "news.google.com" in link:
                continue

            # Check if this is from a specific outlet
            if outlet_slug:
                domain_map = {
                    "the_wire": "thewire.in",
                    "scroll": "scroll.in",
                    "the_print": "theprint.in",
                    "ndtv": "ndtv.com",
                    "the_hindu": "thehindu.com",
                    "indian_express": "indianexpress.com",
                    "hindustan_times": "hindustantimes.com",
                    "toi": "timesofindia.indiatimes.com",
                    "firstpost": "firstpost.com",
                    "india_today": "indiatoday.in",
                    "alt_news": "altnews.in",
                }
                domain = domain_map.get(outlet_slug, "")
                if domain and domain not in link:
                    continue

            stats["found"] += 1
            time.sleep(RATE_LIMIT)

            data = fetch_article(session, link)
            if not data:
                continue

            # Filter for 2017
            if not is_2017(data.get("date")):
                continue

            # Use provided outlet_id or try to determine from URL
            oid = outlet_id
            if not oid:
                for slug, info in OUTLETS.items():
                    for s in info.get("sections", []):
                        if s.split("/")[2] in link:
                            oid = get_outlet_id(conn, slug)
                            break
                if not oid:
                    oid = get_outlet_id(conn, "news_aggregate") or 23

            if insert_article(conn, link, oid, data):
                stats["inserted"] += 1

    except Exception as e:
        logger.debug(f"RSS error for {query}: {e}")

    return stats


def scrape_section_page(session, conn, url, outlet_id, depth=10):
    """Scrape articles from a section page."""
    stats = {"found": 0, "inserted": 0}

    for page in range(1, depth + 1):
        page_url = f"{url}?page={page}" if "?" not in url else f"{url}&page={page}"
        time.sleep(RATE_LIMIT)

        try:
            resp = session.get(page_url, timeout=20)
            if resp.status_code != 200:
                break

            # Extract links from HTML
            links = re.findall(r'href="(https?://[^"]+)"', resp.text)
            article_links = []
            for link in links:
                # Filter for article URLs (not homepages/sections)
                if any(skip in link for skip in ["/tag/", "/category/", "/author/", "/page/", ".css", ".js", ".png", ".jpg"]):
                    continue
                if link not in article_links and len(link) > 40:
                    article_links.append(link)

            if not article_links:
                break

            for link in article_links[:20]:  # Limit per page
                if url_exists(conn, link):
                    continue

                stats["found"] += 1
                time.sleep(RATE_LIMIT)

                data = fetch_article(session, link)
                if not data:
                    continue

                if not is_2017(data.get("date")):
                    continue

                if insert_article(conn, link, outlet_id, data):
                    stats["inserted"] += 1

        except Exception as e:
            logger.debug(f"Section error {page_url}: {e}")
            break

    return stats


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_inserted = 0
    total_found = 0

    # Method 1: Google News RSS for outlet-specific queries
    logger.info("=== Method 1: Google News RSS (outlet-specific) ===")
    for outlet_slug, info in OUTLETS.items():
        outlet_id = get_outlet_id(conn, outlet_slug)
        if not outlet_id:
            continue

        queries = [f"site:{info['sections'][0].split('/')[2]} 2017"]
        for query in queries:
            logger.info(f"  Query: {query}")
            stats = scrape_google_news_rss(session, conn, query, outlet_id=outlet_id, outlet_slug=outlet_slug)
            total_found += stats["found"]
            total_inserted += stats["inserted"]
            if stats["inserted"] > 0:
                logger.info(f"    {outlet_slug}: +{stats['inserted']} articles")

    # Method 2: Google News RSS for event queries
    logger.info("\n=== Method 2: Google News RSS (event queries) ===")
    for query in EVENT_QUERIES:
        logger.info(f"  Query: {query}")
        stats = scrape_google_news_rss(session, conn, query)
        total_found += stats["found"]
        total_inserted += stats["inserted"]
        if stats["inserted"] > 0:
            logger.info(f"    +{stats['inserted']} articles")

    # Method 3: Section archive pages
    logger.info("\n=== Method 3: Section archive pages ===")
    for outlet_slug, info in OUTLETS.items():
        outlet_id = get_outlet_id(conn, outlet_slug)
        if not outlet_id:
            continue

        for section_url in info.get("sections", []):
            logger.info(f"  {outlet_slug}: {section_url}")
            stats = scrape_section_page(session, conn, section_url, outlet_id, depth=5)
            total_found += stats["found"]
            total_inserted += stats["inserted"]
            if stats["inserted"] > 0:
                logger.info(f"    +{stats['inserted']} articles")

    # Final stats
    total_2017 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Found: {total_found}")
    logger.info(f"  Inserted: {total_inserted}")
    logger.info(f"  Total 2017 articles: {total_2017}")
    logger.info(f"  Total articles: {total_articles}")

    conn.close()


if __name__ == "__main__":
    main()
