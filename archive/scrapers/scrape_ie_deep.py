"""Deep scraper for Indian Express (indianexpress.com) articles."""

import sqlite3
import time
import logging
import re
import gc
import feedparser
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2
OUTLET_SLUG = "indian_express"
BASE_URL = "https://indianexpress.com"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

RSS_FEEDS = [
    "https://indianexpress.com/feed/",
    "https://indianexpress.com/section/india/feed/",
    "https://indianexpress.com/section/world/feed/",
    "https://indianexpress.com/section/opinion/feed/",
    "https://indianexpress.com/section/politics/feed/",
    "https://indianexpress.com/section/explained/feed/",
    "https://indianexpress.com/section/business/feed/",
    "https://indianexpress.com/section/sports/feed/",
    "https://indianexpress.com/section/technology/feed/",
    "https://indianexpress.com/section/education/feed/",
]

SECTIONS = [
    "india", "world", "opinion", "politics", "explained",
    "business", "sports", "technology", "education", "lifestyle",
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (OUTLET_SLUG,)).fetchone()
    if row:
        return row[0]
    conn.execute(
        "INSERT OR IGNORE INTO outlets (name, slug, type, language, city, owner_group, base_url) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("Indian Express", OUTLET_SLUG, "print", "en", "Mumbai", "Indian Express Group", BASE_URL)
    )
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (OUTLET_SLUG,)).fetchone()[0]


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, outlet_id)
    ).fetchone()
    return row is not None


def insert_article(conn, outlet_id, url, title, author, body_text, published_date, word_count):
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text, published_date,
               word_count, source_type, is_complete, collection_date, article_type, language)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, datetime('now'), 'news', 'en')""",
            (url, outlet_id, title, author, body_text, published_date, word_count)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def extract_article(session, url):
    """Fetch URL and extract article data."""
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
        title = meta.title if meta else None
        author = meta.author if meta else None
        date = meta.date if meta else None
        word_count = len(body.split())

        return {
            "title": title,
            "author": author,
            "body_text": body,
            "published_date": date,
            "word_count": word_count,
        }
    except Exception as e:
        logger.debug(f"Extract error for {url}: {e}")
        return None


def scrape_rss_feeds(session, conn, outlet_id):
    """Scrape articles from RSS feeds."""
    total_new = 0
    for feed_url in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            if not feed.entries:
                continue
            logger.info(f"  RSS: {feed_url} ({len(feed)} entries)")
            for entry in feed.entries:
                url = entry.get("link")
                if not url or url_exists(conn, url, outlet_id):
                    continue
                time.sleep(RATE_LIMIT)
                data = extract_article(session, url)
                if data:
                    if insert_article(conn, outlet_id, url, data["title"], data["author"],
                                     data["body_text"], data["published_date"], data["word_count"]):
                        total_new += 1
                        if total_new % 10 == 0:
                            logger.info(f"    RSS progress: {total_new} new articles")
        except Exception as e:
            logger.debug(f"RSS error for {feed_url}: {e}")
    return total_new


def scrape_section_pages(session, conn, outlet_id):
    """Scrape articles from section pages with pagination."""
    total_new = 0
    for section in SECTIONS:
        for page in range(1, 501):
            url = f"{BASE_URL}/section/{section}/page/{page}"
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, timeout=30)
                if resp.status_code != 200:
                    break

                # Extract article links from the page
                links = re.findall(r'href="(https://indianexpress\.com/article/[^"]+)"', resp.text)
                if not links:
                    break

                for link in links:
                    if url_exists(conn, link, outlet_id):
                        continue
                    time.sleep(RATE_LIMIT)
                    data = extract_article(session, link)
                    if data:
                        if insert_article(conn, outlet_id, link, data["title"], data["author"],
                                         data["body_text"], data["published_date"], data["word_count"]):
                            total_new += 1
                            if total_new % 10 == 0:
                                logger.info(f"    Section progress: {total_new} new articles")
            except Exception as e:
                logger.debug(f"Section error for {section} page {page}: {e}")
                break
    return total_new


def scrape_google_news(session, conn, outlet_id):
    """Scrape articles via Google News RSS."""
    total_new = 0
    for year in range(2005, 2026):
        query = f"site:indianexpress.com {year}"
        feed_url = f"https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            feed = feedparser.parse(feed_url)
            if not feed.entries:
                continue
            logger.info(f"  Google News {year}: {len(feed.entries)} entries")
            for entry in feed.entries:
                url = entry.get("link")
                if not url or url_exists(conn, url, outlet_id):
                    continue
                time.sleep(RATE_LIMIT)
                data = extract_article(session, url)
                if data:
                    if insert_article(conn, outlet_id, url, data["title"], data["author"],
                                     data["body_text"], data["published_date"], data["word_count"]):
                        total_new += 1
                        if total_new % 10 == 0:
                            logger.info(f"    Google News progress: {total_new} new articles")
        except Exception as e:
            logger.debug(f"Google News error for {year}: {e}")
    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    outlet_id = get_outlet_id(conn)

    existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"Existing Indian Express articles: {existing}")

    session = requests.Session()
    session.headers.update(HEADERS)

    # Method 1: RSS feeds
    logger.info("=== RSS Feeds ===")
    rss_new = scrape_rss_feeds(session, conn, outlet_id)
    logger.info(f"RSS done: +{rss_new} new articles")

    # Method 2: Section pages
    logger.info("=== Section Pages ===")
    section_new = scrape_section_pages(session, conn, outlet_id)
    logger.info(f"Sections done: +{section_new} new articles")

    # Method 3: Google News
    logger.info("=== Google News ===")
    google_new = scrape_google_news(session, conn, outlet_id)
    logger.info(f"Google News done: +{google_new} new articles")

    total_new = rss_new + section_new + google_new
    final = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: +{total_new} new articles. Total Indian Express articles: {final}")
    conn.close()


if __name__ == "__main__":
    main()
