"""Scrape The Hindu via RSS feeds and section pages."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2
OUTLET_SLUG = "the_hindu"
BASE_URL = "https://www.thehindu.com"

RSS_FEEDS = [
    "https://www.thehindu.com/feeder/default.rss",
    "https://www.thehindu.com/news/feeder/default.rss",
    "https://www.thehindu.com/opinion/feeder/default.rss",
    "https://www.thehindu.com/business/feeder/default.rss",
    "https://www.thehindu.com/sport/feeder/default.rss",
    "https://www.thehindu.com/sci-tech/feeder/default.rss",
    "https://www.thehindu.com/society/feeder/default.rss",
    "https://www.thehindu.com/entertainment/feeder/default.rss",
]

SECTIONS = [
    "/news/national/",
    "/news/international/",
    "/opinion/",
    "/editorial/",
    "/business/",
    "/sport/",
    "/sci-tech/",
    "/society/",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (OUTLET_SLUG,)).fetchone()
    return row[0] if row else None


def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def insert_article(conn, url, title, author, body_text, published_date, word_count, outlet_id):
    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, title, author, body_text, published_date,
                published_date_precision, article_type, source_type, language, word_count, is_complete,
                collection_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (url, outlet_id, title, author, body_text, published_date, "day", "news",
              "direct_scrape", "en", word_count, 1, datetime.utcnow().isoformat()))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def fetch_article(session, url):
    """Fetch and extract article content."""
    try:
        resp = session.get(url, timeout=15, headers=HEADERS)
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

        if not title:
            soup = BeautifulSoup(html, "lxml")
            og = soup.find("meta", property="og:title")
            if og and og.get("content"):
                title = og["content"].strip()
            else:
                h1 = soup.find("h1")
                if h1:
                    title = h1.get_text(strip=True)

        if not author:
            soup = BeautifulSoup(html, "lxml")
            for meta_name in ["author", "article:author"]:
                m = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
                if m and m.get("content"):
                    author = m["content"].strip()
                    break

        word_count = len(body.split())

        return {
            "title": title,
            "author": author,
            "body_text": body,
            "published_date": date,
            "word_count": word_count,
        }
    except Exception as e:
        logger.debug(f"Fetch error for {url}: {e}")
        return None


def scrape_rss_feeds(session, conn, outlet_id):
    """Scrape articles from RSS feeds."""
    total_new = 0

    for feed_url in RSS_FEEDS:
        logger.info(f"RSS: {feed_url}")
        try:
            feed = feedparser.parse(feed_url)
            if not feed.entries:
                logger.info(f"  No entries")
                continue

            logger.info(f"  {len(feed.entries)} entries")
            new = 0

            for entry in feed.entries:
                url = entry.get("link", "")
                if not url or url_exists(conn, url):
                    continue

                time.sleep(RATE_LIMIT)
                result = fetch_article(session, url)
                if not result:
                    continue

                if insert_article(conn, url, result["title"], result["author"],
                                  result["body_text"], result["published_date"],
                                  result["word_count"], outlet_id):
                    new += 1
                    total_new += 1
                    if total_new % 10 == 0:
                        logger.info(f"  Progress: {total_new} new articles")

            logger.info(f"  {new} new from this feed")
        except Exception as e:
            logger.warning(f"  RSS error: {e}")

    return total_new


def scrape_section_pages(session, conn, outlet_id):
    """Scrape articles from section pages."""
    total_new = 0

    for section in SECTIONS:
        logger.info(f"Section: {section}")
        page = 1
        section_new = 0

        while page <= 100:
            if page == 1:
                url = f"{BASE_URL}{section}"
            else:
                url = f"{BASE_URL}{section}?page={page}"

            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, timeout=15, headers=HEADERS)
                if resp.status_code != 200:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if "/article" in href or "/news/" in href:
                        if href.startswith("/"):
                            href = f"{BASE_URL}{href}"
                        if href.startswith(BASE_URL) and href not in links:
                            links.append(href)

                if not links:
                    break

                for link in links:
                    if url_exists(conn, link):
                        continue

                    time.sleep(RATE_LIMIT)
                    result = fetch_article(session, link)
                    if not result:
                        continue

                    if insert_article(conn, link, result["title"], result["author"],
                                      result["body_text"], result["published_date"],
                                      result["word_count"], outlet_id):
                        section_new += 1
                        total_new += 1
                        if total_new % 10 == 0:
                            logger.info(f"  Progress: {total_new} new articles")

                page += 1
            except Exception as e:
                logger.warning(f"  Section error: {e}")
                break

        logger.info(f"  {section_new} new from {section}")

    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    if not outlet_id:
        logger.error(f"Outlet '{OUTLET_SLUG}' not found")
        return

    existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"Existing The Hindu articles: {existing}")

    session = requests.Session()

    # Scrape RSS feeds
    logger.info("=== RSS Feeds ===")
    rss_new = scrape_rss_feeds(session, conn, outlet_id)
    logger.info(f"RSS total: {rss_new} new")

    # Scrape section pages
    logger.info("=== Section Pages ===")
    section_new = scrape_section_pages(session, conn, outlet_id)
    logger.info(f"Sections total: {section_new} new")

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"\nDONE: {existing} -> {total} (+{total - existing})")

    conn.close()


if __name__ == "__main__":
    main()
