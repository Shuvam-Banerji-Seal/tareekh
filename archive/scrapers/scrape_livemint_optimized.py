"""Optimized Livemint scraper - RSS feeds + section page pagination."""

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

DB_PATH = "data/news.db"
BASE_URL = "https://www.livemint.com"
RATE_LIMIT = 2.0
OUTLET_SLUG = "livemint"

RSS_FEEDS = [
    "/rss/news",
    "/rss/politics",
    "/rss/opinion",
    "/rss/industry",
    "/rss/markets",
    "/rss/companies",
    "/rss/technology",
    "/rss/money",
    "/rss/budget",
    "/rss/insurance",
    "/rss/mutual-funds",
    "/rss/real-estate",
]

SECTIONS = [
    "industry",
    "politics",
    "opinion",
    "markets",
    "companies",
    "technology",
    "money",
    "budget",
    "insurance",
    "mutual-funds",
    "real-estate",
    "economy",
    "banking",
    "personal-finance",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (OUTLET_SLUG,)).fetchone()
    if row:
        return row[0]
    conn.execute(
        "INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, ?, ?, ?)",
        ("Livemint", OUTLET_SLUG, "digital", "en", BASE_URL),
    )
    conn.commit()
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (OUTLET_SLUG,)).fetchone()
    return row[0]


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?", (url, outlet_id)
    ).fetchone()
    return row is not None


def extract_article(html, url):
    """Extract article content using trafilatura."""
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=url)
    if not body or len(body) < 500:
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
        h1 = soup.find("h1")
        if h1 and not title:
            title = h1.get_text(strip=True)

    if not author:
        soup = BeautifulSoup(html, "lxml")
        for attr in [{"name": "author"}, {"property": "article:author"}, {"class": "author"}]:
            el = soup.find("meta", attrs=attr) or soup.find("span", attrs=attr)
            if el and el.get("content"):
                author = el["content"].strip()
                break
            elif el:
                author = el.get_text(strip=True)
                break

    word_count = len(body.split())

    return {
        "title": title,
        "author": author,
        "published_date": date,
        "body_text": body,
        "word_count": word_count,
    }


def insert_article(conn, outlet_id, url, data):
    """Insert article into database."""
    if url_exists(conn, url, outlet_id):
        return False

    conn.execute(
        """INSERT INTO articles (canonical_url, outlet_id, published_date, title, author,
           body_text, word_count, source_type, is_complete, quality_score)
           VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, ?)""",
        (
            url,
            outlet_id,
            data.get("published_date"),
            data.get("title"),
            data.get("author"),
            data.get("body_text"),
            data.get("word_count"),
            round(min(1.0, (data.get("word_count", 0) or 0) / 500), 2),
        ),
    )
    conn.commit()
    return True


def scrape_rss(session, conn, outlet_id):
    """Scrape articles from RSS feeds."""
    total_new = 0

    for feed_path in RSS_FEEDS:
        feed_url = BASE_URL + feed_path
        logger.info(f"RSS: {feed_url}")

        try:
            feed = feedparser.parse(feed_url)
            if not feed.entries:
                continue

            new = 0
            for entry in feed.entries:
                url = entry.get("link", "")
                if not url or url_exists(conn, url, outlet_id):
                    continue

                time.sleep(RATE_LIMIT)

                try:
                    resp = session.get(url, timeout=15, headers=HEADERS)
                    if resp.status_code != 200:
                        continue

                    data = extract_article(resp.text, url)
                    if data and insert_article(conn, outlet_id, url, data):
                        new += 1
                        logger.info(f"  +1 {data.get('title', '')[:60]}")

                except Exception as e:
                    logger.debug(f"  Error: {e}")

            logger.info(f"  RSS {feed_path}: +{new}")
            total_new += new

        except Exception as e:
            logger.debug(f"  RSS error: {e}")

    return total_new


def scrape_sections(session, conn, outlet_id):
    """Scrape articles from section pages."""
    total_new = 0

    for section in SECTIONS:
        logger.info(f"Section: {section}")

        for page in range(1, 201):
            url = f"{BASE_URL}/{section}/page/{page}"
            logger.info(f"  Page {page}")

            time.sleep(RATE_LIMIT)

            try:
                resp = session.get(url, timeout=15, headers=HEADERS)
                if resp.status_code != 200:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("/"):
                        href = BASE_URL + href
                    if BASE_URL in href and href not in links:
                        # Filter for article URLs (not section/home pages)
                        if re.search(r"/\d{4}/\d{2}/\d{2}/", href) or re.search(r"/[a-z-]+/[a-z-]+-\d+\.html", href):
                            links.append(href)

                if not links:
                    break

                new = 0
                for link in links:
                    if url_exists(conn, link, outlet_id):
                        continue

                    time.sleep(RATE_LIMIT)

                    try:
                        resp2 = session.get(link, timeout=15, headers=HEADERS)
                        if resp2.status_code != 200:
                            continue

                        data = extract_article(resp2.text, link)
                        if data and insert_article(conn, outlet_id, link, data):
                            new += 1
                            logger.info(f"    +1 {data.get('title', '')[:60]}")

                    except Exception as e:
                        logger.debug(f"    Error: {e}")

                logger.info(f"  Page {page}: +{new}")
                total_new += new

            except Exception as e:
                logger.debug(f"  Page error: {e}")
                break

    return total_new


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    session = requests.Session()
    session.headers.update(HEADERS)

    # Phase 1: RSS feeds
    logger.info("=== Phase 1: RSS Feeds ===")
    rss_new = scrape_rss(session, conn, outlet_id)

    # Phase 2: Section pages
    logger.info("=== Phase 2: Section Pages ===")
    section_new = scrape_sections(session, conn, outlet_id)

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"\nDONE: +{rss_new} from RSS, +{section_new} from sections. Total Livemint articles: {total}")

    conn.close()


if __name__ == "__main__":
    main()
