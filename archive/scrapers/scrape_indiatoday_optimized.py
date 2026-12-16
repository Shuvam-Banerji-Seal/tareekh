"""Optimized India Today scraper - RSS feeds + section page pagination."""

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
OUTLET_ID = 8  # india_today
RATE_LIMIT = 2
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}

RSS_FEEDS = [
    "https://www.indiatoday.in/rss/home",
    "https://www.indiatoday.in/rss/india",
    "https://www.indiatoday.in/rss/world",
    "https://www.indiatoday.in/rss/business",
    "https://www.indiatoday.in/rss/science",
    "https://www.indiatoday.in/rss/opinion",
    "https://www.indiatoday.in/rss/technology",
    "https://www.indiatoday.in/rss/entertainment",
    "https://www.indiatoday.in/rss/sports",
]

SECTIONS = [
    ("india", "https://www.indiatoday.in/india"),
    ("world", "https://www.indiatoday.in/world"),
    ("business", "https://www.indiatoday.in/business"),
    ("science", "https://www.indiatoday.in/science"),
    ("opinion", "https://www.indiatoday.in/opinion"),
    ("technology", "https://www.indiatoday.in/technology"),
    ("entertainment", "https://www.indiatoday.in/entertainment"),
    ("sports", "https://www.indiatoday.in/sports"),
]


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def article_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    return row is not None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < MIN_BODY:
        return None

    meta = extract_metadata(html, default_url=url)

    title = meta.title if meta and meta.title else None
    author = meta.author if meta and meta.author else None
    date = meta.date if meta and meta.date else None

    if not title:
        m = re.search(r'<title[^>]*>(.*?)</title>', html, re.DOTALL | re.IGNORECASE)
        if m:
            title = m.group(1).strip()

    return {
        "title": title,
        "author": author,
        "published_date": date,
        "body_text": body,
        "word_count": len(body.split()),
    }


def insert_article(conn, url, data):
    if article_exists(conn, url):
        return False
    try:
        conn.execute(
            """INSERT INTO articles
            (canonical_url, outlet_id, published_date, title, author, body_text, word_count,
             source_type, is_complete, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, 'en')""",
            (url, OUTLET_ID, data.get("published_date"), data.get("title"),
             data.get("author"), data.get("body_text"), data.get("word_count"))
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def scrape_rss(session, conn):
    total = 0
    for feed_url in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                url = entry.get("link")
                if not url or article_exists(conn, url):
                    continue

                # Try to get body from RSS content first
                body = None
                if hasattr(entry, 'content') and entry.content:
                    body = entry.content[0].get('value', '')

                if body and len(body) >= MIN_BODY:
                    title = entry.get("title")
                    author = entry.get("author")
                    date = entry.get("published") or entry.get("updated")
                    data = {
                        "title": title,
                        "author": author,
                        "published_date": date,
                        "body_text": body,
                        "word_count": len(body.split()),
                    }
                    if insert_article(conn, url, data):
                        total += 1
                        if total % 10 == 0:
                            logger.info(f"RSS total: +{total}")
                else:
                    # Fetch the article URL
                    time.sleep(RATE_LIMIT)
                    try:
                        resp = session.get(url, timeout=20)
                        if resp.status_code == 200:
                            data = extract_article(resp.text, url)
                            if data and insert_article(conn, url, data):
                                total += 1
                                if total % 10 == 0:
                                    logger.info(f"RSS total: +{total}")
                    except Exception as e:
                        logger.debug(f"Fetch error: {e}")
        except Exception as e:
            logger.warning(f"RSS error for {feed_url}: {e}")

    logger.info(f"RSS done: +{total}")
    return total


def scrape_sections(session, conn):
    total = 0
    for section_name, base_url in SECTIONS:
        for page in range(1, 201):
            url = f"{base_url}?page={page}"
            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(url, timeout=20)
                if resp.status_code != 200:
                    break

                # Extract article links from section page
                links = re.findall(
                    r'href="(https://www\.indiatoday\.in/[a-z\-]+/[^"]+)"',
                    resp.text
                )
                links = list(dict.fromkeys(links))  # dedupe preserving order

                if not links:
                    break

                for link in links:
                    if article_exists(conn, link):
                        continue
                    time.sleep(RATE_LIMIT)
                    try:
                        resp2 = session.get(link, timeout=20)
                        if resp2.status_code == 200:
                            data = extract_article(resp2.text, link)
                            if data and insert_article(conn, link, data):
                                total += 1
                                if total % 10 == 0:
                                    logger.info(f"[{section_name}] p{page}: +{total}")
                    except Exception as e:
                        logger.debug(f"Fetch error: {e}")
            except Exception as e:
                logger.warning(f"Section error [{section_name}] p{page}: {e}")
                break

    logger.info(f"Sections done: +{total}")
    return total


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    existing = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)
    ).fetchone()[0]
    logger.info(f"Starting: {existing} India Today articles in DB")

    logger.info("=== RSS Feeds ===")
    rss_total = scrape_rss(session, conn)

    logger.info("=== Section Pages ===")
    section_total = scrape_sections(session, conn)

    final = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)
    ).fetchone()[0]
    logger.info(f"DONE: +{rss_total + section_total} new, {final} total India Today articles")
    conn.close()


if __name__ == "__main__":
    main()
