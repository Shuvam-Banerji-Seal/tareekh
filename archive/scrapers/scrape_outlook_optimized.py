"""Optimized scraper for Outlook (outlookindia.com) - 2000-2026."""

import sqlite3
import time
import logging
from datetime import datetime

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}

RSS_FEEDS = [
    "https://www.outlookindia.com/rss",
    "https://www.outlookindia.com/national/rss",
    "https://www.outlookindia.com/politics/rss",
    "https://www.outlookindia.com/business/rss",
    "https://www.outlookindia.com/technology/rss",
]

# Google News RSS queries to find Outlook articles
GOOGLE_NEWS_QUERIES = [
    "site:outlookindia.com",
    "site:outlookindia.com national",
    "site:outlookindia.com world",
    "site:outlookindia.com politics",
    "site:outlookindia.com opinion",
    "site:outlookindia.com business",
    "site:outlookindia.com society",
    "site:outlookindia.com sports",
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug='outlook'").fetchone()
    if row:
        return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES ('Outlook', 'outlook', 'digital', 'en', 'https://www.outlookindia.com')")
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug='outlook'").fetchone()[0]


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


def fetch_article(session, url):
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, timeout=20, headers=HEADERS)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True, url=url)
        meta = extract_metadata(resp.text, default_url=url)
        title = meta.title if meta else None
        author = meta.author if meta else None
        date = meta.date if meta and meta.date else None
        if date and hasattr(date, "strftime"):
            date = date.strftime("%Y-%m-%d")
        elif date:
            date = str(date)[:10]
        return {"title": title, "author": author, "date": date, "body": body}
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
        return None


def scrape_google_news(conn, session, outlet_id):
    """Use Google News RSS to find Outlook articles."""
    total = 0
    for query in GOOGLE_NEWS_QUERIES:
        url = f"https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"
        logger.info(f"Google News: {query}")
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries:
                link = entry.get("link", "")
                if not link:
                    continue
                # Google News redirects - try to get the actual URL
                final_url = link
                try:
                    resp = session.get(link, allow_redirects=True, timeout=10)
                    final_url = resp.url
                except:
                    pass

                if "outlookindia.com" not in final_url:
                    continue
                if article_exists(conn, final_url):
                    continue

                result = fetch_article(session, final_url)
                if not result or not result["body"] or len(result["body"]) < MIN_BODY:
                    continue
                title = entry.get("title") or result["title"]
                author = result["author"]
                if insert_article(conn, outlet_id, final_url, title, author, result["date"], result["body"]):
                    total += 1
                    if total % 10 == 0:
                        logger.info(f"  Google News total: {total}")
        except Exception as e:
            logger.debug(f"Google News error {query}: {e}")
    return total


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"Existing Outlook articles: {existing}")

    session = requests.Session()
    total = 0

    # Try direct RSS feeds first
    for feed_url in RSS_FEEDS:
        logger.info(f"RSS: {feed_url}")
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                url = entry.get("link")
                if not url or article_exists(conn, url):
                    continue
                result = fetch_article(session, url)
                if not result or not result["body"] or len(result["body"]) < MIN_BODY:
                    continue
                title = entry.get("title") or result["title"]
                author = getattr(entry, "author", None) or result["author"]
                if insert_article(conn, outlet_id, url, title, author, result["date"], result["body"]):
                    total += 1
                    if total % 10 == 0:
                        logger.info(f"  RSS total: {total}")
        except Exception as e:
            logger.debug(f"RSS error {feed_url}: {e}")

    # Use Google News RSS to find more articles
    gn_total = scrape_google_news(conn, session, outlet_id)
    total += gn_total

    final = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"Outlook total: {final} (+{final - existing})")
    conn.close()


if __name__ == "__main__":
    main()
