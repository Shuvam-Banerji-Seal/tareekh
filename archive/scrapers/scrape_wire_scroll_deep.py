"""Deep scraper for The Wire and Scroll - paginate through all archives."""

import sqlite3
import re
import time
import logging
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,*/*",
}

WIRE_SECTIONS = [
    "politics", "india", "world", "economy", "science", "culture",
    "sports", "environment", "health", "education", "media",
]

SCROLL_CATEGORIES = [
    "politics", "india", "world", "culture", "film-and-tv",
    "music", "books-and-ideas", "business-and-economy", "science",
]


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def url_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    return row is not None


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def insert_article(conn, outlet_id, url, title, author, body_text, published_date, section=None):
    if not body_text or len(body_text) < 500:
        return False
    if url_exists(conn, url):
        return False

    word_count = len(body_text.split())
    pub_date = published_date[:10] if published_date else None

    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, published_date, title, author,
               body_text, section, article_type, word_count, source_type, is_complete, language)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'en')""",
            (url, outlet_id, pub_date, title, author, body_text, section, "news", word_count, "direct_scrape")
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def fetch_page(session, url, retries=3):
    for attempt in range(retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code == 200:
                return resp
            logger.debug(f"HTTP {resp.status_code} for {url}")
        except Exception as e:
            logger.debug(f"Attempt {attempt+1} failed: {e}")
            time.sleep(2 ** attempt)
    return None


def extract_article(session, url):
    resp = fetch_page(session, url)
    if not resp:
        return None

    html = resp.text
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=url)
    if not body or len(body) < 500:
        return None

    meta = extract_metadata(html, default_url=url)
    return {
        "body_text": body,
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "date": meta.date if meta else None,
    }


def scrape_wire(conn, session):
    """Scrape The Wire via their paginated API."""
    outlet_id = get_outlet_id(conn, "the_wire")
    if not outlet_id:
        logger.error("the_wire outlet not found")
        return 0

    total_new = 0
    empty_streak = 0

    for page_num in range(1, 2500):
        url = f"https://m.thewire.in/recentnewsdata/page/{page_num}"
        resp = fetch_page(session, url)
        if not resp:
            empty_streak += 1
            if empty_streak > 20:
                logger.info(f"Wire: stopping after {empty_streak} empty pages")
                break
            continue

        html = resp.text
        soup = BeautifulSoup(html, "lxml")
        links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if href.startswith("https://thewire.in/") or href.startswith("/"):
                full = href if href.startswith("http") else f"https://thewire.in{href}"
                if "/20" in full and full not in links:
                    links.append(full)

        if not links:
            empty_streak += 1
            if empty_streak > 20:
                break
            continue

        empty_streak = 0
        page_new = 0

        for link in links:
            # Filter for 2015-2025
            year_match = re.search(r"/20(\d{2})/", link)
            if year_match:
                year = int("20" + year_match.group(1))
                if year < 2015 or year > 2025:
                    continue

            if url_exists(conn, link):
                continue

            result = extract_article(session, link)
            if result and insert_article(conn, outlet_id, link, result["title"],
                                          result["author"], result["body_text"], result["date"]):
                page_new += 1
                total_new += 1

        if total_new % 20 == 0 and total_new > 0:
            logger.info(f"Wire: {total_new} new articles (page {page_num})")

    return total_new


def scrape_scroll(conn, session):
    """Scrape Scroll via section pages."""
    outlet_id = get_outlet_id(conn, "scroll")
    if not outlet_id:
        logger.error("scroll outlet not found")
        return 0

    total_new = 0

    for category in SCROLL_CATEGORIES:
        for page_num in range(1, 300):
            url = f"https://scroll.in/category/{category}/page/{page_num}"
            resp = fetch_page(session, url)
            if not resp:
                break

            soup = BeautifulSoup(resp.text, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "scroll.in/article/" in href and href not in links:
                    full = href if href.startswith("http") else f"https://scroll.in{href}"
                    links.append(full)

            if not links:
                break

            for link in links:
                # Filter for 2014-2025
                year_match = re.search(r"/20(\d{2})/", link)
                if year_match:
                    year = int("20" + year_match.group(1))
                    if year < 2014 or year > 2025:
                        continue

                if url_exists(conn, link):
                    continue

                result = extract_article(session, link)
                if result and insert_article(conn, outlet_id, link, result["title"],
                                              result["author"], result["body_text"], result["date"],
                                              section=category):
                    total_new += 1

            if total_new % 20 == 0 and total_new > 0:
                logger.info(f"Scroll: {total_new} new articles ({category} page {page_num})")

    return total_new


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    logger.info("Starting deep scrape of The Wire and Scroll")

    wire_existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = (SELECT outlet_id FROM outlets WHERE slug = 'the_wire')").fetchone()[0]
    scroll_existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = (SELECT outlet_id FROM outlets WHERE slug = 'scroll')").fetchone()[0]
    logger.info(f"Existing: Wire={wire_existing}, Scroll={scroll_existing}")

    logger.info("\n=== Scraping The Wire ===")
    wire_new = scrape_wire(conn, session)
    logger.info(f"Wire: +{wire_new} new articles")

    logger.info("\n=== Scraping Scroll ===")
    scroll_new = scrape_scroll(conn, session)
    logger.info(f"Scroll: +{scroll_new} new articles")

    wire_total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = (SELECT outlet_id FROM outlets WHERE slug = 'the_wire')").fetchone()[0]
    scroll_total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = (SELECT outlet_id FROM outlets WHERE slug = 'scroll')").fetchone()[0]
    logger.info(f"\nFinal: Wire={wire_total}, Scroll={scroll_total}")
    logger.info(f"Added: Wire +{wire_new}, Scroll +{scroll_new}")

    conn.close()


if __name__ == "__main__":
    main()
