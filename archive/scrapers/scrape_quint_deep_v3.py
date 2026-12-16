"""Deep scraper for The Quint (thequint.com) — RSS + API + section pages."""

import sqlite3
import time
import logging
import re
import sys
from datetime import datetime

import requests
import feedparser
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500
OUTLET_SLUG = "the_quint"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

RSS_FEEDS = [
    "https://www.thequint.com/feed",
    "https://www.thequint.com/news/feed",
    "https://www.thequint.com/politics/feed",
    "https://www.thequint.com/opinion/feed",
    "https://www.thequint.com/business/feed",
    "https://www.thequint.com/technology/feed",
    "https://www.thequint.com/health/feed",
    "https://www.thequint.com/entertainment/feed",
    "https://www.thequint.com/sports/feed",
]

SECTIONS = [
    "/news/", "/politics/", "/opinion/", "/business/",
    "/technology/", "/health/", "/entertainment/", "/sports/",
]

BASE = "https://www.thequint.com"


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (OUTLET_SLUG,)).fetchone()
    return row[0] if row else None


def url_exists(conn, url, outlet_id):
    return conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, outlet_id)
    ).fetchone() is not None


def insert_article(conn, outlet_id, url, title, author, body_text, published_date, section=None):
    if len(body_text) < MIN_BODY:
        return False
    if url_exists(conn, url, outlet_id):
        return False

    wc = len(body_text.split())
    lang = "en"

    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
                published_date, published_date_precision, article_type, source_type,
                language, word_count, is_complete, section)
            VALUES (?, ?, ?, ?, ?, ?, 'day', 'news', 'direct_scrape', ?, ?, 1, ?)
        """, (url, outlet_id, title, author, body_text, published_date, lang, wc, section))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def extract_article(session, url):
    """Fetch URL and extract article content."""
    try:
        resp = session.get(url, timeout=15)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        meta = extract_metadata(html, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
        }
    except Exception as e:
        logger.debug(f"Extract error for {url}: {e}")
        return None


def scrape_rss(conn, session, outlet_id):
    """Scrape RSS feeds."""
    total = 0
    for feed_url in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            entries = feed.entries
            logger.info(f"RSS {feed_url}: {len(entries)} entries")
            for entry in entries:
                url = entry.get("link", "")
                if not url or not url.startswith("http"):
                    continue
                if url_exists(conn, url, outlet_id):
                    continue

                time.sleep(RATE_LIMIT)
                data = extract_article(session, url)
                if not data or not data.get("body_text"):
                    continue

                title = data.get("title") or entry.get("title", "")
                author = data.get("author") or ""
                pub_date = data.get("date") or entry.get("published", "")
                if insert_article(conn, outlet_id, url, title, author, data["body_text"], pub_date):
                    total += 1
                    if total % 10 == 0:
                        logger.info(f"  RSS: +{total} new")
        except Exception as e:
            logger.debug(f"RSS error {feed_url}: {e}")
    return total


def scrape_api(conn, session, outlet_id):
    """Scrape Quint API for stories."""
    total = 0
    for offset in range(0, 5000, 20):
        api_url = f"https://www.thequint.com/api/stories?offset={offset}&limit=20"
        try:
            time.sleep(RATE_LIMIT)
            resp = session.get(api_url, timeout=15)
            if resp.status_code != 200:
                logger.info(f"  API offset={offset}: HTTP {resp.status_code}, stopping")
                break
            data = resp.json()
            stories = data if isinstance(data, list) else data.get("stories", data.get("items", []))
            if not stories:
                logger.info(f"  API offset={offset}: no stories, stopping")
                break

            for story in stories:
                slug = story.get("slug", "")
                if not slug:
                    continue
                url = f"{BASE}/{slug}" if not slug.startswith("http") else slug
                if url_exists(conn, url, outlet_id):
                    continue

                time.sleep(RATE_LIMIT)
                article = extract_article(session, url)
                if not article or not article.get("body_text"):
                    continue

                title = article.get("title") or story.get("headline", "")
                author = article.get("author") or story.get("author-name", "")
                pub_date = article.get("date") or story.get("published-at", "")
                section = story.get("section", "")
                if insert_article(conn, outlet_id, url, title, author, article["body_text"], pub_date, section):
                    total += 1
                    if total % 10 == 0:
                        logger.info(f"  API: +{total} new")
        except Exception as e:
            logger.debug(f"API error offset={offset}: {e}")
    return total


def scrape_sections(conn, session, outlet_id):
    """Scrape section pages."""
    total = 0
    for section in SECTIONS:
        for page in range(1, 200):
            url = f"{BASE}{section}" if page == 1 else f"{BASE}{section}page/{page}/"
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("/"):
                        href = BASE + href
                    if BASE in href and href not in links:
                        # Filter for article URLs (not section pages)
                        parts = href.split("/")
                        if len(parts) > 4 and not href.endswith("/page/") and "page" not in parts[-1]:
                            links.append(href)

                if not links:
                    break

                found = 0
                for link in links:
                    if url_exists(conn, link, outlet_id):
                        continue
                    time.sleep(RATE_LIMIT)
                    data = extract_article(session, link)
                    if not data or not data.get("body_text"):
                        continue
                    title = data.get("title", "")
                    author = data.get("author", "")
                    pub_date = data.get("date", "")
                    if insert_article(conn, outlet_id, link, title, author, data["body_text"], pub_date, section):
                        total += 1
                        found += 1
                        if total % 10 == 0:
                            logger.info(f"  Section {section} p{page}: +{total} total")

                if found == 0 and page > 5:
                    break

            except Exception as e:
                logger.debug(f"Section error {section} p{page}: {e}")
                break
    return total


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    if not outlet_id:
        logger.error(f"Outlet '{OUTLET_SLUG}' not found in DB")
        conn.close()
        return

    session = requests.Session()
    session.headers.update(HEADERS)

    total = 0

    # Phase 1: RSS
    logger.info("=== Phase 1: RSS feeds ===")
    n = scrape_rss(conn, session, outlet_id)
    total += n
    logger.info(f"RSS done: +{n}")

    # Phase 2: API
    logger.info("=== Phase 2: API ===")
    n = scrape_api(conn, session, outlet_id)
    total += n
    logger.info(f"API done: +{n}")

    # Phase 3: Section pages
    logger.info("=== Phase 3: Section pages ===")
    n = scrape_sections(conn, session, outlet_id)
    total += n
    logger.info(f"Sections done: +{n}")

    db_count = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"\nDONE: +{total} new articles. Total Quint in DB: {db_count}")

    conn.close()


if __name__ == "__main__":
    main()
