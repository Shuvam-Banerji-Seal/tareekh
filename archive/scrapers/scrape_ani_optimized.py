"""Optimized ANI wire service scraper."""

import sqlite3
import time
import logging
import re
import gc

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
import feedparser

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

RSS_FEEDS = [
    ("https://aninews.in/feed", "main"),
    ("https://aninews.in/category/national/feed", "national"),
    ("https://aninews.in/category/world/feed", "world"),
    ("https://aninews.in/category/sports/feed", "sports"),
    ("https://aninews.in/category/business/feed", "business"),
    ("https://aninews.in/category/entertainment/feed", "entertainment"),
    ("https://aninews.in/category/national/politics/feed", "politics"),
    ("https://aninews.in/category/national/crime/feed", "crime"),
]

SECTIONS = [
    "national", "world", "sports", "business", "entertainment",
    "national/politics", "national/crime", "national/defence",
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'ani'").fetchone()
    if row:
        return row[0]
    conn.execute(
        "INSERT INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, ?, ?, ?)",
        ("ANI", "ani", "wire_service", "en", "https://aninews.in"),
    )
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'ani'").fetchone()[0]


def url_exists(conn, url, outlet_id):
    return conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id),
    ).fetchone() is not None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True, url=url)
    if not body or len(body) < MIN_BODY:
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

    return {
        "title": title,
        "author": author,
        "published_date": date,
        "body_text": body,
        "word_count": len(body.split()),
    }


def insert_article(conn, url, outlet_id, data):
    try:
        conn.execute(
            """INSERT INTO articles
            (canonical_url, outlet_id, title, author, published_date, body_text, word_count,
             source_type, collection_date, is_complete)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', datetime('now'), 1)""",
            (url, outlet_id, data.get("title"), data.get("author"),
             data.get("published_date"), data.get("body_text"), data.get("word_count")),
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_via_rss(conn, session, outlet_id):
    new = 0
    for feed_url, name in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            entries = feed.entries or []
            logger.info(f"  RSS [{name}]: {len(entries)} entries")
            for entry in entries:
                url = entry.get("link", "")
                if not url or url_exists(conn, url, outlet_id):
                    continue

                # Try RSS content first
                body = ""
                if entry.get("content"):
                    body = entry.content[0].get("value", "")
                if len(body) < MIN_BODY:
                    time.sleep(RATE_LIMIT)
                    resp = session.get(url, timeout=20)
                    if resp.status_code == 200:
                        data = extract_article(resp.text, url)
                        if data:
                            if insert_article(conn, url, outlet_id, data):
                                new += 1
                                if new % 10 == 0:
                                    logger.info(f"  RSS total: +{new}")
                else:
                    # Use RSS content directly
                    data = {
                        "title": entry.get("title"),
                        "author": entry.get("author"),
                        "published_date": entry.get("published"),
                        "body_text": body,
                        "word_count": len(body.split()),
                    }
                    if insert_article(conn, url, outlet_id, data):
                        new += 1
                        if new % 10 == 0:
                            logger.info(f"  RSS total: +{new}")
        except Exception as e:
            logger.debug(f"  RSS [{name}] error: {e}")
    return new


def scrape_via_sections(conn, session, outlet_id):
    new = 0
    for section in SECTIONS:
        for page in range(1, 501):
            url = f"https://aninews.in/category/{section}/page/{page}/"
            try:
                resp = session.get(url, timeout=20)
                if resp.status_code != 200:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if "aninews.in/news/" in href and href not in links:
                        links.append(href)

                if not links:
                    break

                for link in links:
                    if url_exists(conn, link, outlet_id):
                        continue
                    time.sleep(RATE_LIMIT)
                    try:
                        resp2 = session.get(link, timeout=20)
                        if resp2.status_code == 200:
                            data = extract_article(resp2.text, link)
                            if data:
                                if insert_article(conn, link, outlet_id, data):
                                    new += 1
                                    if new % 10 == 0:
                                        logger.info(f"  [{section}] p{page}: +{new}")
                    except Exception as e:
                        logger.debug(f"    Error: {e}")
            except Exception as e:
                logger.debug(f"  [{section}] p{page} error: {e}")
                break
    return new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    session = requests.Session()
    session.headers.update(HEADERS)

    existing = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)
    ).fetchone()[0]
    logger.info(f"Starting ANI scrape. Existing: {existing}")

    # Phase 1: RSS feeds
    logger.info("=== Phase 1: RSS feeds ===")
    rss_new = scrape_via_sections(conn, session, outlet_id)
    logger.info(f"RSS: +{rss_new}")

    # Phase 2: Section pages
    logger.info("=== Phase 2: Section pages ===")
    section_new = scrape_via_sections(conn, session, outlet_id)
    logger.info(f"Sections: +{section_new}")

    total = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)
    ).fetchone()[0]
    logger.info(f"DONE: +{rss_new + section_new} new. Total ANI articles: {total}")
    conn.close()


if __name__ == "__main__":
    main()
