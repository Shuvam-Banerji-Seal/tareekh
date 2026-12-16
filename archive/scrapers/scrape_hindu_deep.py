"""Deep scraper for The Hindu - RSS, section pages, archives, Google News."""

import sqlite3
import time
import logging
import re
import sys
from datetime import datetime, timedelta

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
import feedparser

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
BASE = "https://www.thehindu.com"
RATE = 2
OUTLET_SLUG = "the_hindu"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

RSS_FEEDS = [
    "https://www.thehindu.com/feeder/default.rss",
    "https://www.thehindu.com/news/feeder/default.rss",
    "https://www.thehindu.com/opinion/feeder/default.rss",
    "https://www.thehindu.com/business/feeder/default.rss",
    "https://www.thehindu.com/sport/feeder/default.rss",
    "https://www.thehindu.com/sci-tech/feeder/default.rss",
    "https://www.thehindu.com/society/feeder/default.rss",
    "https://www.thehindu.com/international/feeder/default.rss",
]

SECTIONS = [
    "/news/national/", "/news/international/", "/opinion/", "/editorial/",
    "/business/", "/sport/", "/sci-tech/", "/society/", "/books/",
    "/cinema/", "/music/", "/art/", "/education/", "/health/",
]


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (OUTLET_SLUG,)).fetchone()
    if row:
        return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, ?, ?, ?)",
                 ("The Hindu", OUTLET_SLUG, "print", "en", BASE))
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (OUTLET_SLUG,)).fetchone()[0]


def url_exists(conn, url, outlet_id):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, outlet_id)).fetchone()
    return row is not None


def insert_article(conn, outlet_id, url, title, author, date, body, section=None):
    if not body or len(body) < 500:
        return False
    if url_exists(conn, url, outlet_id):
        return False
    wc = len(body.split())
    try:
        conn.execute(
            "INSERT INTO articles (canonical_url, outlet_id, title, author, published_date, body_text, section, word_count, source_type, is_complete, language) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, 'en')",
            (url, outlet_id, title, author, date, body, section, wc)
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def fetch_url(session, url, retries=2):
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=15, allow_redirects=True)
            if resp.status_code == 200:
                return resp
        except Exception:
            pass
        time.sleep(1)
    return None


def extract_article(session, url):
    resp = fetch_url(session, url)
    if not resp:
        return None
    html = resp.text
    body = trafilatura_extract(html, include_comments=False, include_tables=True, include_links=False, url=url)
    if not body or len(body) < 500:
        return None
    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta else None
    author = meta.author if meta else None
    date = meta.date if meta else None
    return {"title": title, "author": author, "date": date, "body": body}


def scrape_rss(conn, session, outlet_id):
    count = 0
    for feed_url in RSS_FEEDS:
        logger.info(f"RSS: {feed_url}")
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                url = entry.get("link")
                if not url or url_exists(conn, url, outlet_id):
                    continue
                time.sleep(RATE)
                data = extract_article(session, url)
                if not data:
                    continue
                if insert_article(conn, outlet_id, url, data["title"], data["author"], data["date"], data["body"]):
                    count += 1
                    if count % 10 == 0:
                        logger.info(f"  RSS: {count} articles")
        except Exception as e:
            logger.debug(f"RSS error: {e}")
    return count


def scrape_sections(conn, session, outlet_id):
    count = 0
    for section in SECTIONS:
        for page in range(1, 300):
            url = f"{BASE}{section}?page={page}"
            resp = fetch_url(session, url)
            if not resp:
                break
            soup = BeautifulSoup(resp.text, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if href.startswith("/"):
                    href = BASE + href
                if BASE in href and "/article" in href and href not in links:
                    links.append(href)
            if not links:
                break
            for link in links:
                if url_exists(conn, link, outlet_id):
                    continue
                time.sleep(RATE)
                data = extract_article(session, link)
                if not data:
                    continue
                if insert_article(conn, outlet_id, link, data["title"], data["author"], data["date"], data["body"], section.rstrip("/")):
                    count += 1
                    if count % 10 == 0:
                        logger.info(f"  Sections: {count} articles")
    return count


def scrape_google_news(conn, session, outlet_id):
    count = 0
    for year in range(2006, 2026):
        queries = [
            f"site:thehindu.com {year}",
            f"site:thehindu.com politics {year}",
            f"site:thehindu.com election {year}",
        ]
        for q in queries:
            rss_url = f"https://news.google.com/rss/search?q={q.replace(' ', '+')}&hl=en-IN&gl=IN&ceid=IN:en"
            try:
                feed = feedparser.parse(rss_url)
                for entry in feed.entries:
                    url = entry.get("link")
                    if not url or url_exists(conn, url, outlet_id):
                        continue
                    time.sleep(RATE)
                    data = extract_article(session, url)
                    if not data:
                        continue
                    if insert_article(conn, outlet_id, url, data["title"], data["author"], data["date"], data["body"]):
                        count += 1
                        if count % 10 == 0:
                            logger.info(f"  Google News {year}: {count} articles")
            except Exception as e:
                logger.debug(f"Google News error: {e}")
    return count


def scrape_archives(conn, session, outlet_id):
    count = 0
    start = datetime(2006, 1, 1)
    end = datetime(2025, 12, 31)
    current = start
    while current <= end:
        archive_url = f"{BASE}/archive/{current.strftime('%Y/%m/%d')}/"
        resp = fetch_url(session, archive_url)
        if resp and resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "lxml")
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if href.startswith("/"):
                    href = BASE + href
                if BASE in href and "/article" in href:
                    if url_exists(conn, href, outlet_id):
                        continue
                    time.sleep(RATE)
                    data = extract_article(session, href)
                    if data:
                        if insert_article(conn, outlet_id, href, data["title"], data["author"], data["date"], data["body"]):
                            count += 1
                            if count % 10 == 0:
                                logger.info(f"  Archive: {count} articles")
        current += timedelta(days=1)
        time.sleep(0.5)
    return count


def main():
    conn = get_db()
    outlet_id = get_outlet_id(conn)
    session = requests.Session()
    session.headers.update(HEADERS)

    existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"Starting: {existing} existing The Hindu articles")

    total = 0
    total += scrape_rss(conn, session, outlet_id)
    logger.info(f"RSS done: +{total}")
    total += scrape_sections(conn, session, outlet_id)
    logger.info(f"Sections done: +{total}")
    total += scrape_google_news(conn, session, outlet_id)
    logger.info(f"Google News done: +{total}")
    total += scrape_archives(conn, session, outlet_id)
    logger.info(f"Archives done: +{total}")

    final = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"DONE: +{total} new articles. Total The Hindu: {final}")
    conn.close()


if __name__ == "__main__":
    main()
