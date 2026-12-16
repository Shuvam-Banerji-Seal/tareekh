"""Scrape Indian Express deeply via RSS feeds and section pages."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
import feedparser
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
OUTLET_ID = 3  # indian_express
RATE_LIMIT = 2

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
    "https://indianexpress.com/section/entertainment/feed/",
]

SECTION_PAGES = [
    "https://indianexpress.com/section/india/page/{N}",
    "https://indianexpress.com/section/world/page/{N}",
    "https://indianexpress.com/section/opinion/page/{N}",
    "https://indianexpress.com/section/politics/page/{N}",
    "https://indianexpress.com/section/explained/page/{N}",
    "https://indianexpress.com/section/business/page/{N}",
    "https://indianexpress.com/section/sports/page/{N}",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


def fetch_article(session, url):
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=15, headers=HEADERS)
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
        logger.debug(f"Fetch error {url}: {e}")
        return None


def insert_article(conn, url, data):
    try:
        exists = conn.execute(
            "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
        ).fetchone()
        if exists:
            return False
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, published_date, title, author,
                body_text, word_count, is_complete, source_type, collection_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'direct_scrape', datetime('now'))
        """, (url, OUTLET_ID, data.get("date"), data.get("title"),
              data.get("author"), data.get("body_text"), data.get("word_count")))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_rss_feeds(conn, session):
    total_new = 0
    for feed_url in RSS_FEEDS:
        logger.info(f"RSS: {feed_url}")
        try:
            time.sleep(RATE_LIMIT)
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                url = entry.get("link")
                if not url:
                    continue
                data = fetch_article(session, url)
                if data:
                    if insert_article(conn, url, data):
                        total_new += 1
                        if total_new % 10 == 0:
                            logger.info(f"RSS: +{total_new} new articles")
        except Exception as e:
            logger.warning(f"RSS error {feed_url}: {e}")
    logger.info(f"RSS done: +{total_new} new")
    return total_new


def scrape_section_pages(conn, session):
    total_new = 0
    for template in SECTION_PAGES:
        section = template.split("/section/")[1].split("/")[0]
        logger.info(f"Section: {section}")
        consecutive_empty = 0
        for page in range(1, 201):
            url = template.format(N=page)
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, timeout=15, headers=HEADERS)
                if resp.status_code != 200:
                    break
                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if "indianexpress.com/article/" in href and href not in links:
                        links.append(href)
                if not links:
                    consecutive_empty += 1
                    if consecutive_empty >= 3:
                        break
                    continue
                consecutive_empty = 0
                for link in links:
                    data = fetch_article(session, link)
                    if data:
                        if insert_article(conn, link, data):
                            total_new += 1
                            if total_new % 10 == 0:
                                logger.info(f"Sections: +{total_new} new articles")
            except Exception as e:
                logger.warning(f"Section error {url}: {e}")
                break
    logger.info(f"Sections done: +{total_new} new")
    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    logger.info(f"Existing IE articles: {existing}")

    session = requests.Session()
    session.headers.update(HEADERS)

    rss_new = scrape_rss_feeds(conn, session)
    sec_new = scrape_section_pages(conn, session)

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    logger.info(f"\nDONE: RSS +{rss_new}, Sections +{sec_new}, Total IE: {total}")
    conn.close()


if __name__ == "__main__":
    main()
