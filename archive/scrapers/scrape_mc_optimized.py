"""Optimized Moneycontrol scraper - RSS feeds + section page pagination."""

import sqlite3
import time
import logging
import re
import gc

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
BASE = "https://www.moneycontrol.com"
RATE = 2

RSS_FEEDS = [
    f"{BASE}/rss/latestnews.xml",
    f"{BASE}/rss/business.xml",
    f"{BASE}/rss/economy.xml",
    f"{BASE}/rss/markets.xml",
    f"{BASE}/rss/ipo.xml",
    f"{BASE}/rss/commodities.xml",
    f"{BASE}/rss/mutual-funds.xml",
    f"{BASE}/rss/technology.xml",
    f"{BASE}/rss/politics.xml",
    f"{BASE}/rss/world.xml",
]

SECTIONS = [
    "/news/business",
    "/news/economy",
    "/news/markets",
    "/news/ipo",
    "/news/commodities",
    "/news/mutual-funds",
    "/news/technology",
    "/news/politics",
    "/news/world",
    "/news/stocks",
    "/news/currency",
    "/news/personal-finance",
    "/news/industry",
    "/news/banking",
    "/news/insurance",
    "/news/tax",
    "/news/real-estate",
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'moneycontrol'").fetchone()
    if row:
        return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language) VALUES ('Moneycontrol', 'moneycontrol', 'digital', 'en')")
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'moneycontrol'").fetchone()[0]


def url_exists(conn, url, outlet_id):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, outlet_id)).fetchone()
    return row is not None


def insert_article(conn, url, title, author, body_text, published_date, outlet_id, source_type="direct_scrape"):
    if not body_text or len(body_text) < 500:
        return False
    if url_exists(conn, url, outlet_id):
        return False
    word_count = len(body_text.split())
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text, published_date,
               published_date_precision, article_type, source_type, language, word_count, is_complete, collection_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))""",
            (url, outlet_id, title, author, body_text, published_date, "day", "news", source_type, "en", word_count, 1)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def fetch_article(session, url):
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True, include_links=False, url=url)
        meta = extract_metadata(html, default_url=url)
        if not body or len(body) < 500:
            return None
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
        }
    except Exception as e:
        logger.debug(f"Fetch error for {url}: {e}")
        return None


def scrape_rss(conn, session, outlet_id):
    total = 0
    for feed_url in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            if not feed.entries:
                continue
            for entry in feed.entries:
                url = entry.get("link")
                if not url or url_exists(conn, url, outlet_id):
                    continue
                time.sleep(RATE)
                result = fetch_article(session, url)
                if not result:
                    continue
                title = result["title"] or entry.get("title")
                author = result["author"]
                body = result["body_text"]
                date = result["date"] or entry.get("published")
                if insert_article(conn, url, title, author, body, date, outlet_id, "rss"):
                    total += 1
                    if total % 10 == 0:
                        logger.info(f"RSS total: +{total}")
                gc.collect()
        except Exception as e:
            logger.debug(f"RSS error for {feed_url}: {e}")
    logger.info(f"RSS done: +{total}")
    return total


def scrape_sections(conn, session, outlet_id):
    total = 0
    for section in SECTIONS:
        for page in range(1, 501):
            page_url = f"{BASE}{section}/page/{page}"
            time.sleep(RATE)
            try:
                resp = session.get(page_url, timeout=15)
                if resp.status_code != 200:
                    break
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if "/news/" in href and href not in links:
                        full = href if href.startswith("http") else BASE + href
                        if "moneycontrol.com" in full and "/news/" in full:
                            links.append(full)
                if not links:
                    break
                for link in links:
                    if url_exists(conn, link, outlet_id):
                        continue
                    time.sleep(RATE)
                    result = fetch_article(session, link)
                    if not result:
                        continue
                    if insert_article(conn, link, result["title"], result["author"], result["body_text"], result["date"], outlet_id):
                        total += 1
                        if total % 10 == 0:
                            logger.info(f"[{section}] p{page}: +{total}")
                    gc.collect()
            except Exception as e:
                logger.debug(f"[{section}] p{page} error: {e}")
                break
    logger.info(f"Sections done: +{total}")
    return total


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    outlet_id = get_outlet_id(conn)

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"})

    total_rss = scrape_rss(conn, session, outlet_id)
    total_sections = scrape_sections(conn, session, outlet_id)

    final = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"DONE: RSS +{total_rss}, Sections +{total_sections}, Total MC: {final}")
    conn.close()


if __name__ == "__main__":
    main()
