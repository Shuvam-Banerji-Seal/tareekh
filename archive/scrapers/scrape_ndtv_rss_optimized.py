"""Optimized NDTV scraper using RSS feeds and section pages."""

import sqlite3
import re
import time
import logging
import sys

import requests
import feedparser
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2.0

RSS_FEEDS = [
    "https://feeds.feedburner.com/ndtvnews-top-stories",
    "https://feeds.feedburner.com/ndtvnews-latest",
    "https://feeds.feedburner.com/ndtvnews-india-news",
    "https://feeds.feedburner.com/ndtvnews-world-news",
    "https://feeds.feedburner.com/ndtvnews-business",
    "https://feeds.feedburner.com/ndtvnews-sports",
    "https://feeds.feedburner.com/ndtvnews-science",
    "https://feeds.feedburner.com/ndtvnews-offbeat",
    "https://feeds.feedburner.com/ndtvnews-opinion",
    "https://feeds.feedburner.com/ndtvnews-movies",
    "https://feeds.feedburner.com/ndtvnews-latest",
]

SECTIONS = [
    "india-news", "world-news", "business", "science", "sports",
    "opinion", "cities", "offbeat", "movies", "education", "health",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'ndtv'").fetchone()
    if row:
        return row[0]
    # Create outlet
    conn.execute(
        "INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, ?, ?, ?)",
        ("NDTV", "ndtv", "tv", "en", "https://www.ndtv.com")
    )
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'ndtv'").fetchone()[0]


def article_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    return row is not None


def insert_article(conn, outlet_id, url, title, author, body_text, published_date):
    if not body_text or len(body_text) < 500:
        return False
    if article_exists(conn, url):
        return False
    word_count = len(body_text.split())
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
               published_date, word_count, is_complete, source_type, collection_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'rss', datetime('now'))""",
            (url, outlet_id, title, author, body_text, published_date, word_count)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def extract_article(session, url):
    """Fetch URL and extract article content."""
    try:
        resp = session.get(url, timeout=20)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True, url=url)
        meta = extract_metadata(resp.text, default_url=url)
        return {
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "body_text": body,
            "published_date": meta.date if meta else None,
        }
    except Exception as e:
        logger.debug(f"Extract error for {url}: {e}")
        return None


def scrape_rss_feeds(session, conn, outlet_id):
    """Scrape NDTV RSS feeds for articles."""
    total_new = 0
    seen_urls = set()

    for feed_url in RSS_FEEDS:
        logger.info(f"RSS: {feed_url}")
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                url = entry.get("link")
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)

                if article_exists(conn, url):
                    continue

                # Try to get body from RSS content first
                body_text = None
                if hasattr(entry, 'content') and entry.content:
                    content_html = entry.content[0].value
                    soup = BeautifulSoup(content_html, 'html.parser')
                    body_text = soup.get_text(strip=True)

                title = entry.get("title")
                author = entry.get("author")
                published = entry.get("published")

                # If RSS body is too short, fetch the article
                if not body_text or len(body_text) < 500:
                    time.sleep(RATE_LIMIT)
                    article = extract_article(session, url)
                    if article:
                        body_text = article.get("body_text")
                        if not title:
                            title = article.get("title")
                        if not author:
                            author = article.get("author")
                        if not published:
                            published = article.get("published_date")

                if insert_article(conn, outlet_id, url, title, author, body_text, published):
                    total_new += 1
                    if total_new % 10 == 0:
                        logger.info(f"  RSS progress: +{total_new} new")

        except Exception as e:
            logger.warning(f"RSS error for {feed_url}: {e}")

    return total_new


def scrape_section_pages(session, conn, outlet_id):
    """Scrape NDTV section pages."""
    total_new = 0

    for section in SECTIONS:
        for page in range(1, 301):
            url = f"https://www.ndtv.com/{section}/page-{page}"
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, timeout=20)
                if resp.status_code != 200:
                    break

                soup = BeautifulSoup(resp.text, 'html.parser')
                links = []
                for a in soup.find_all('a', href=True):
                    href = a['href']
                    if 'ndtv.com' in href and re.search(r'/\d{5,}', href):
                        if href not in links:
                            links.append(href)

                if not links:
                    break

                for link in links:
                    if article_exists(conn, link):
                        continue

                    time.sleep(RATE_LIMIT)
                    article = extract_article(session, link)
                    if article and insert_article(conn, outlet_id, link,
                                                  article.get("title"),
                                                  article.get("author"),
                                                  article.get("body_text"),
                                                  article.get("published_date")):
                        total_new += 1
                        if total_new % 10 == 0:
                            logger.info(f"  [{section}] p{page}: +{total_new} total")

            except Exception as e:
                logger.warning(f"[{section}] p{page} error: {e}")
                break

    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    outlet_id = get_outlet_id(conn)
    logger.info(f"NDTV outlet_id: {outlet_id}")

    # Phase 1: RSS feeds
    logger.info("=== Phase 1: RSS Feeds ===")
    rss_new = scrape_rss_feeds(session, conn, outlet_id)
    logger.info(f"RSS done: +{rss_new} new")

    # Phase 2: Section pages
    logger.info("=== Phase 2: Section Pages ===")
    section_new = scrape_section_pages(session, conn, outlet_id)
    logger.info(f"Sections done: +{section_new} new")

    # Final count
    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"NDTV total: {total} articles")

    conn.close()


if __name__ == "__main__":
    main()
