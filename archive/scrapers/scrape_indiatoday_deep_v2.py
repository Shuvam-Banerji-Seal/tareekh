#!/usr/bin/env python3
"""Deep India Today scraper: RSS feeds + section page pagination."""

import sqlite3
import time
import logging
import re
import sys
import feedparser
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
BASE = "https://www.indiatoday.in"

RSS_FEEDS = [
    "/rss/home", "/rss/india", "/rss/world", "/rss/business",
    "/rss/science", "/rss/opinion", "/rss/technology",
    "/rss/entertainment", "/rss/sports",
]

SECTIONS = [
    "/india", "/world", "/business", "/science", "/opinion",
    "/technology", "/entertainment", "/sports",
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug='india_today'").fetchone()
    if row:
        return row[0]
    conn.execute("INSERT INTO outlets (name, slug, type, language, city, owner_group, base_url) VALUES (?,?,?,?,?,?,?)",
                 ("India Today", "india_today", "tv", "en", "Delhi", "TV Today Network", BASE))
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug='india_today'").fetchone()[0]


def url_exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url=?", (url,)).fetchone() is not None


def insert_article(conn, outlet_id, url, title, author, body, date_str):
    if not body or len(body) < 500:
        return False
    if url_exists(conn, url):
        return False
    wc = len(body.split())
    try:
        conn.execute(
            "INSERT INTO articles (canonical_url, outlet_id, title, author, body_text, published_date, published_date_precision, word_count, source_type, language, article_type, is_complete) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (url, outlet_id, title, author, body, date_str, "day", wc, "direct_scrape", "en", "news", 1))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def fetch_article(session, url):
    try:
        resp = session.get(url, timeout=15, headers=HEADERS)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True, include_links=False, url=url)
        meta = extract_metadata(html, default_url=url)
        return {
            "body": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
        }
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
        return None


def scrape_rss(conn, outlet_id, session):
    new = 0
    for feed_path in RSS_FEEDS:
        feed_url = f"{BASE}{feed_path}"
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                url = entry.get("link")
                if not url or url_exists(conn, url):
                    continue
                time.sleep(RATE_LIMIT)
                data = fetch_article(session, url)
                if data and insert_article(conn, outlet_id, url, data["title"], data["author"], data["body"], data["date"]):
                    new += 1
                    if new % 10 == 0:
                        logger.info(f"RSS: {new} new articles so far")
        except Exception as e:
            logger.debug(f"RSS error {feed_path}: {e}")
    logger.info(f"RSS done: {new} new articles")
    return new


def scrape_sections(conn, outlet_id, session):
    new = 0
    for section in SECTIONS:
        for page in range(1, 201):
            url = f"{BASE}{section}?page={page}"
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, timeout=15, headers=HEADERS)
                if resp.status_code != 200:
                    break
                links = re.findall(r'href="(https://www\.indiatoday\.in/[^"]+/\d{4}/[^"]+)"', resp.text)
                if not links:
                    break
                old_count = 0
                for link in links:
                    if url_exists(conn, link):
                        old_count += 1
                        continue
                    time.sleep(RATE_LIMIT)
                    data = fetch_article(session, link)
                    if data and insert_article(conn, outlet_id, link, data["title"], data["author"], data["body"], data["date"]):
                        new += 1
                        if new % 10 == 0:
                            logger.info(f"Sections: {new} new articles so far")
                if old_count > len(links) * 0.8:
                    break
            except Exception as e:
                logger.debug(f"Section error {section} p{page}: {e}")
                break
    logger.info(f"Sections done: {new} new articles")
    return new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    session = requests.Session()

    outlet_id = get_outlet_id(conn)
    start = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"Starting: {start} India Today articles in DB")

    rss_new = scrape_rss(conn, outlet_id, session)
    sec_new = scrape_sections(conn, outlet_id, session)

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"DONE: +{rss_new + sec_new} new articles. Total India Today: {total}")
    conn.close()


if __name__ == "__main__":
    main()
