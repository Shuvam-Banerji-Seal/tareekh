"""Optimized scraper for The Print (theprint.in) - 2017-2026.

The Print blocks RSS (403) and section pages (403), but individual articles
are accessible. Uses Google News RSS to discover URLs, then fetches directly.
"""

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
RATE_LIMIT = 2
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

GOOGLE_NEWS_QUERIES = [
    "site:theprint.in",
    "site:theprint.in politics",
    "site:theprint.in opinion",
    "site:theprint.in national",
    "site:theprint.in world",
    "site:theprint.in economy",
    "site:theprint.in defence",
    "site:theprint.in explained",
    "site:theprint.in science",
    "site:theprint.in health",
    "site:theprint.in india",
    "site:theprint.in 2024",
    "site:theprint.in 2023",
    "site:theprint.in 2022",
    "site:theprint.in 2021",
    "site:theprint.in 2020",
    "site:theprint.in 2019",
    "site:theprint.in 2018",
    "site:theprint.in 2017",
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug='the_print'").fetchone()
    if row:
        return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES ('The Print', 'the_print', 'digital', 'en', 'https://theprint.in')")
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug='the_print'").fetchone()[0]


def article_exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url=?", (url,)).fetchone() is not None


def insert_article(conn, outlet_id, url, title, author, date, body):
    if not body or len(body) < MIN_BODY:
        return False
    if article_exists(conn, url):
        return False
    wc = len(body.split())
    try:
        conn.execute(
            "INSERT INTO articles (canonical_url, outlet_id, title, author, published_date, body_text, word_count, source_type, is_complete, collection_date) VALUES (?,?,?,?,?,?,?,?,1,?)",
            (url, outlet_id, title, author, date, body, wc, "direct_scrape", datetime.utcnow().isoformat())
        )
        conn.commit()
        return True
    except Exception:
        return False


def resolve_google_news_url(google_url):
    """Follow Google News redirect to get actual article URL."""
    try:
        resp = requests.get(google_url, timeout=15, headers=HEADERS, allow_redirects=True)
        return resp.url
    except Exception:
        return None


def fetch_article(session, url):
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, timeout=20, headers=HEADERS)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True, url=url)
        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta else None
        author = meta.author if meta else None
        date = meta.date if meta and meta.date else None
        if not title:
            soup = BeautifulSoup(html, "lxml")
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(strip=True)
        if not author:
            soup = BeautifulSoup(html, "lxml")
            for cls in ["author-name", "byline", "writer-name", "author"]:
                el = soup.find(class_=cls) or soup.find(attrs={"rel": "author"})
                if el:
                    author = el.get_text(strip=True)
                    break
        if date and hasattr(date, "strftime"):
            date = date.strftime("%Y-%m-%d")
        elif date:
            date = str(date)[:10]
        return {"title": title, "author": author, "date": date, "body": body}
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
        return None


def scrape_google_news(conn, session, outlet_id):
    """Use Google News RSS to find The Print articles."""
    total = 0
    seen_urls = set()

    for query in GOOGLE_NEWS_QUERIES:
        feed_url = f"https://news.google.com/rss/search?q={requests.utils.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
        logger.info(f"Google News: {query}")
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                gn_url = entry.get("link", "")
                if not gn_url:
                    continue
                # Resolve Google News URL to actual article URL
                actual_url = resolve_google_news_url(gn_url)
                if not actual_url or "theprint.in" not in actual_url:
                    continue
                if actual_url in seen_urls or article_exists(conn, actual_url):
                    continue
                seen_urls.add(actual_url)

                result = fetch_article(session, actual_url)
                if not result or not result["body"] or len(result["body"]) < MIN_BODY:
                    continue
                if insert_article(conn, outlet_id, actual_url, result["title"], result["author"], result["date"], result["body"]):
                    total += 1
                    if total % 10 == 0:
                        logger.info(f"  Total: {total}")
        except Exception as e:
            logger.debug(f"Google News error {query}: {e}")
    return total


def scrape_main_page(conn, session, outlet_id):
    """Scrape The Print main page for article links."""
    total = 0
    try:
        resp = session.get("https://theprint.in/", timeout=20, headers=HEADERS)
        if resp.status_code != 200:
            return total
        soup = BeautifulSoup(resp.text, "lxml")
        links = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "theprint.in" in href and re.search(r"/\d{4,}", href) and "/page/" not in href:
                links.add(href)
        logger.info(f"Main page: {len(links)} links found")
        for link in links:
            if article_exists(conn, link):
                continue
            result = fetch_article(session, link)
            if not result or not result["body"] or len(result["body"]) < MIN_BODY:
                continue
            if insert_article(conn, outlet_id, link, result["title"], result["author"], result["date"], result["body"]):
                total += 1
                if total % 10 == 0:
                    logger.info(f"  Main page total: {total}")
    except Exception as e:
        logger.debug(f"Main page error: {e}")
    return total


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"Existing The Print articles: {existing}")

    session = requests.Session()

    main_total = scrape_main_page(conn, session, outlet_id)
    logger.info(f"Main page done: +{main_total}")

    gn_total = scrape_google_news(conn, session, outlet_id)
    logger.info(f"Google News done: +{gn_total}")

    final = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"The Print total: {final} (+{final - existing})")
    conn.close()


if __name__ == "__main__":
    main()
