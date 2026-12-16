"""Optimized Tribune India scraper."""

import sqlite3
import time
import logging
import re
import sys

import requests
from bs4 import BeautifulSoup
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
BASE = "https://www.tribuneindia.com"
RATE = 2.0
MIN_BODY = 500

RSS_FEEDS = [
    "/feed",
    "/news/national/feed",
    "/news/world/feed",
    "/news/punjab/feed",
    "/news/haryana/feed",
    "/news/himachal/feed",
    "/news/jammu-kashmir/feed",
    "/news/sports/feed",
    "/news/business/feed",
    "/news/punjab-chandigarh/feed",
    "/news/education/feed",
    "/news/cities/feed",
]

SECTIONS = [
    "national", "world", "punjab", "haryana", "himachal",
    "jammu-kashmir", "sports", "business", "education",
    "cities", "opinion", "editorial",
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug='the_tribune'").fetchone()
    if row:
        return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, ?, ?, ?)",
                 ("The Tribune", "the_tribune", "print", "en", BASE))
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug='the_tribune'").fetchone()[0]


def article_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=24", (url,)).fetchone()
    return row is not None


def insert_article(conn, outlet_id, url, title, author, date_str, body, word_count):
    try:
        conn.execute("""
            INSERT OR IGNORE INTO articles (canonical_url, outlet_id, published_date, title, author, body_text, word_count, is_complete, source_type, quality_score)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'direct_scrape', NULL)
        """, (url, outlet_id, date_str, title, author, body, word_count))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True, include_links=False, url=url)
    if not body or len(body) < MIN_BODY:
        return None

    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta else None
    author = meta.author if meta else None
    date_str = meta.date if meta else None

    if not title:
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()

    return {"title": title, "author": author, "date": date_str, "body": body, "word_count": len(body.split())}


def scrape_rss(conn, outlet_id, session):
    total_new = 0
    for feed_path in RSS_FEEDS:
        feed_url = f"{BASE}{feed_path}"
        try:
            feed = feedparser.parse(feed_url)
            if not feed.entries:
                continue
            logger.info(f"  RSS {feed_path}: {len(feed.entries)} entries")
            for entry in feed.entries:
                url = entry.get("link", "")
                if not url or article_exists(conn, url):
                    continue
                time.sleep(RATE)
                try:
                    resp = session.get(url, timeout=15)
                    if resp.status_code != 200:
                        continue
                    result = extract_article(resp.text, url)
                    if result:
                        if insert_article(conn, outlet_id, url, result["title"], result["author"], result["date"], result["body"], result["word_count"]):
                            total_new += 1
                            if total_new % 10 == 0:
                                logger.info(f"  RSS total: +{total_new}")
                except Exception as e:
                    logger.debug(f"  Error: {e}")
        except Exception as e:
            logger.debug(f"  RSS error {feed_path}: {e}")
    logger.info(f"RSS done: +{total_new}")
    return total_new


def scrape_sections(conn, outlet_id, session):
    total_new = 0
    for section in SECTIONS:
        logger.info(f"  [{section}] Starting")
        for page in range(1, 201):
            url = f"{BASE}/news/{section}/page/{page}"
            try:
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    break
                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if "/news/" in href and href not in links:
                        full = href if href.startswith("http") else f"{BASE}{href}"
                        if "/news/" in full and "/page/" not in full and full not in links:
                            links.append(full)
                if not links:
                    break
                for link in links[:40]:
                    if article_exists(conn, link):
                        continue
                    time.sleep(RATE)
                    try:
                        resp2 = session.get(link, timeout=15)
                        if resp2.status_code != 200:
                            continue
                        result = extract_article(resp2.text, link)
                        if result:
                            if insert_article(conn, outlet_id, link, result["title"], result["author"], result["date"], result["body"], result["word_count"]):
                                total_new += 1
                                if total_new % 10 == 0:
                                    logger.info(f"  [{section}] +{total_new} total")
                    except Exception as e:
                        logger.debug(f"  Error: {e}")
            except Exception as e:
                logger.debug(f"  Page error: {e}")
                break
    logger.info(f"Sections done: +{total_new}")
    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    outlet_id = get_outlet_id(conn)
    logger.info(f"Tribune outlet_id: {outlet_id}")

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"})

    rss_new = scrape_rss(conn, outlet_id, session)
    sec_new = scrape_sections(conn, outlet_id, session)

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"DONE: +{rss_new + sec_new} new. Total Tribune: {total}")
    conn.close()


if __name__ == "__main__":
    main()
