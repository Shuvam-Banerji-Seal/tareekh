"""Scrape Indian Express articles from 2005-2025."""

import sqlite3
import time
import re
import logging
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
BASE = "https://indianexpress.com"
SECTIONS = ["india", "opinion", "explained", "business", "sports", "technology", "cities"]
RATE_LIMIT = 2
OUTLET_ID = 3
MAX_PAGES = 200

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def url_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    return row is not None


def extract_date_from_url(url):
    """Extract date from Indian Express URL pattern /article/YYYY/MM/DD/"""
    m = re.search(r"/article/(\d{4})/(\d{2})/(\d{2})/", url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


def insert_article(conn, url, title, body_text, author, pub_date, section):
    if url_exists(conn, url):
        return False
    if not body_text or len(body_text) < 100:
        return False

    word_count = len(body_text.split())
    now = datetime.utcnow().isoformat()

    try:
        conn.execute(
            """INSERT INTO articles
            (canonical_url, outlet_id, published_date, published_date_precision,
             title, author, section, article_type, body_text, source_type,
             collection_date, language, word_count, is_complete, quality_score)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                url, OUTLET_ID, pub_date, "day" if pub_date else None,
                title, author, section, "news", body_text, "direct_scrape",
                now, "en", word_count, 1,
                compute_quality(word_count, author, pub_date, body_text),
            ),
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def compute_quality(word_count, author, pub_date, body_text):
    score = 0.0
    if word_count >= 500:
        score += 0.3
    elif word_count >= 200:
        score += 0.2
    elif word_count >= 100:
        score += 0.1
    if author:
        score += 0.2
    if pub_date:
        score += 0.15
    if body_text and len(body_text) >= 500:
        score += 0.15
    score += 0.1  # news type
    return round(score, 2)


def scrape_article(session, url, section):
    """Fetch and extract a single article."""
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            return None

        html = resp.text
        body = trafilatura_extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )
        if not body or len(body) < 100:
            return None

        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta else None
        author = meta.author if meta else None
        pub_date = meta.date if meta else extract_date_from_url(url)

        return {
            "title": title,
            "body_text": body,
            "author": author,
            "pub_date": pub_date,
            "section": section,
        }
    except Exception as e:
        logger.debug(f"Article fetch error {url}: {e}")
        return None


def scrape_section_page(session, section, page_num):
    """Get article URLs from a section listing page."""
    if page_num == 1:
        url = f"{BASE}/section/{section}/"
    else:
        url = f"{BASE}/section/{section}/page/{page_num}/"

    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            return []

        soup = BeautifulSoup(resp.text, "lxml")
        links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "/article/" in href:
                full = href if href.startswith("http") else f"{BASE}{href}"
                if full not in links:
                    links.append(full)
        return links
    except Exception as e:
        logger.debug(f"Section page error {url}: {e}")
        return []


def year_in_range(url):
    """Check if article URL year is 2005-2025."""
    date = extract_date_from_url(url)
    if not date:
        return True  # include if we can't determine
    try:
        year = int(date[:4])
        return 2005 <= year <= 2025
    except:
        return True


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = get_session()
    total_new = 0
    total_skipped = 0
    total_errors = 0

    for section in SECTIONS:
        logger.info(f"\n=== Section: {section} ===")
        section_new = 0
        consecutive_empty = 0

        for page_num in range(1, MAX_PAGES + 1):
            links = scrape_section_page(session, section, page_num)

            if not links:
                consecutive_empty += 1
                if consecutive_empty >= 3:
                    logger.info(f"  No more pages after {page_num}")
                    break
                continue
            else:
                consecutive_empty = 0

            # Filter to 2005-2025
            filtered = [l for l in links if year_in_range(l)]
            if not filtered and not links:
                continue

            page_new = 0
            for url in (filtered or links):
                data = scrape_article(session, url, section)
                if data and insert_article(
                    conn, url, data["title"], data["body_text"],
                    data["author"], data["pub_date"], data["section"]
                ):
                    page_new += 1
                    section_new += 1
                    total_new += 1
                elif data:
                    total_skipped += 1
                else:
                    total_errors += 1

            if page_num % 10 == 0:
                logger.info(f"  Page {page_num}: {section_new} new so far")

        logger.info(f"  {section} done: {section_new} new articles")

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = 3").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"Done: {total_new} new, {total_skipped} skipped, {total_errors} errors")
    logger.info(f"Total Indian Express articles in DB: {total}")

    conn.close()


if __name__ == "__main__":
    main()
