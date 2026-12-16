"""Deep scraper for The Print (theprint.in) - RSS feeds + section page pagination."""

import sqlite3
import time
import logging
import re
import sys

import requests
import feedparser
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
BASE = "https://theprint.in"
RATE_LIMIT = 2

RSS_FEEDS = [
    "/feed/",
    "/national/feed/",
    "/politics/feed/",
    "/opinion/feed/",
    "/explained/feed/",
    "/world/feed/",
    "/economy/feed/",
    "/defence/feed/",
    "/science/feed/",
    "/health/feed/",
]

SECTIONS = [
    "/national/",
    "/politics/",
    "/opinion/",
    "/explained/",
    "/world/",
    "/economy/",
    "/defence/",
    "/science/",
    "/health/",
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug='the_print'").fetchone()
    if row:
        return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language) VALUES ('The Print', 'the_print', 'digital', 'en')")
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug='the_print'").fetchone()[0]


def insert_article(conn, outlet_id, url, title, author, body_text, published_date):
    if not body_text or len(body_text) < 500:
        return False
    if not title:
        return False
    exists = conn.execute("SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?", (url, outlet_id)).fetchone()
    if exists:
        return False
    word_count = len(body_text.split())
    try:
        conn.execute(
            "INSERT INTO articles (canonical_url, outlet_id, title, author, body_text, published_date, word_count, is_complete, source_type, language, article_type) VALUES (?,?,?,?,?,?,?,1,'direct_scrape','en','news')",
            (url, outlet_id, title, author, body_text, published_date, word_count)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def extract_article(session, url):
    try:
        resp = session.get(url, timeout=15)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True, url=url)
        if not body or len(body) < 500:
            return None
        soup = BeautifulSoup(resp.text, "lxml")
        title = soup.find("h1")
        title = title.get_text(strip=True) if title else None
        author = None
        author_el = soup.find("span", class_=re.compile(r"author|byline", re.I))
        if author_el:
            author = author_el.get_text(strip=True)
        if not author:
            meta = soup.find("meta", attrs={"name": "author"})
            if meta and meta.get("content"):
                author = meta["content"].strip()
        pub_date = None
        meta_date = soup.find("meta", property="article:published_time")
        if meta_date and meta_date.get("content"):
            pub_date = meta_date["content"][:10]
        return {"title": title, "author": author, "body_text": body, "published_date": pub_date}
    except Exception as e:
        logger.debug(f"Extract error {url}: {e}")
        return None


def scrape_rss(session, conn, outlet_id):
    total_new = 0
    for feed_path in RSS_FEEDS:
        feed_url = BASE + feed_path
        logger.info(f"RSS: {feed_url}")
        try:
            feed = feedparser.parse(feed_url)
            if not feed.entries:
                logger.info(f"  0 entries")
                continue
            logger.info(f"  {len(feed.entries)} entries")
            for entry in feed.entries:
                url = entry.get("link")
                if not url:
                    continue
                time.sleep(RATE_LIMIT)
                data = extract_article(session, url)
                if data and insert_article(conn, outlet_id, url, data["title"], data["author"], data["body_text"], data["published_date"]):
                    total_new += 1
                    logger.info(f"  +1: {data['title'][:60]}")
        except Exception as e:
            logger.debug(f"RSS error {feed_url}: {e}")
    logger.info(f"RSS total: +{total_new}")
    return total_new


def scrape_sections(session, conn, outlet_id):
    total_new = 0
    for section in SECTIONS:
        logger.info(f"Section: {section}")
        for page in range(1, 301):
            url = f"{BASE}{section}page/{page}/" if page > 1 else f"{BASE}{section}"
            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    break
                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("/"):
                        href = BASE + href
                    if "theprint.in/" in href and "/feed" not in href and "/page/" not in href and href != BASE + "/" and href not in links:
                        links.append(href)
                if not links:
                    break
                page_new = 0
                for link in links:
                    time.sleep(RATE_LIMIT)
                    data = extract_article(session, link)
                    if data and insert_article(conn, outlet_id, link, data["title"], data["author"], data["body_text"], data["published_date"]):
                        page_new += 1
                        total_new += 1
                logger.info(f"  p{page}: +{page_new} ({total_new} total)")
                if page_new == 0:
                    break
            except Exception as e:
                logger.debug(f"Section error {url}: {e}")
                break
    logger.info(f"Sections total: +{total_new}")
    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"})

    rss_new = scrape_rss(session, conn, outlet_id)
    sec_new = scrape_sections(session, conn, outlet_id)

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"DONE: RSS +{rss_new}, sections +{sec_new}, total The Print articles: {total}")
    conn.close()


if __name__ == "__main__":
    main()
