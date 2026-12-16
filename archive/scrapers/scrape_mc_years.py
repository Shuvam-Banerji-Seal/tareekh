"""Scrape Moneycontrol articles from 2010-2025 by section and page."""

import sqlite3
import re
import time
import logging
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
OUTLET_ID = 19
RATE_LIMIT = 2.0
BASE = "https://www.moneycontrol.com"

SECTIONS = [
    "business",
    "business/economy",
    "business/markets",
    "business/companies",
    "business/mutual-funds",
    "business/personal-finance",
    "business/ipo",
    "business/startup",
    "business/real-estate",
    "india",
    "politics",
    "world",
    "tech",
    "sports",
]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch(session, url, retries=2):
    for attempt in range(retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=20)
            if resp.status_code == 200:
                return resp
            logger.debug(f"HTTP {resp.status_code}: {url}")
        except Exception as e:
            logger.debug(f"Attempt {attempt+1} failed: {url}: {e}")
    return None


def extract_article_links(soup):
    """Extract article links from a section page."""
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href:
            continue
        full = href if href.startswith("http") else urljoin(BASE, href)
        # Moneycontrol article URLs end with a numeric ID like -13919964.html
        if "moneycontrol.com/news/" in full and re.search(r"-\d+\.html$", full):
            links.add(full)
    return list(links)


def extract_date_from_url(url):
    """Try to extract year from URL."""
    match = re.search(r"/(\d{4})/", url)
    if match:
        return int(match.group(1))
    return None


def extract_article(session, url):
    """Fetch and extract article content."""
    resp = fetch(session, url)
    if not resp:
        return None

    html = resp.text
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < 100:
        return None

    meta = extract_metadata(html, default_url=url)

    # Extract date
    date_str = None
    if meta and meta.date:
        date_str = meta.date[:10]
    else:
        # Try from URL
        match = re.search(r"/(\d{4})/(\d{2})/(\d{2})/", url)
        if match:
            date_str = f"{match.group(1)}-{match.group(2)}-{match.group(3)}"

    return {
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "date": date_str,
        "body": body,
        "word_count": len(body.split()),
    }


def article_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, OUTLET_ID)
    ).fetchone()
    return row is not None


def insert_article(conn, url, data):
    try:
        conn.execute(
            """INSERT INTO articles
               (canonical_url, outlet_id, published_date, title, author, body_text,
                word_count, source_type, is_complete, language)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, 'en')""",
            (url, OUTLET_ID, data["date"], data["title"], data["author"],
             data["body"], data["word_count"])
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = get_session()
    total_new = 0
    total_dup = 0
    total_err = 0

    for section in SECTIONS:
        logger.info(f"\n=== Section: {section} ===")
        section_new = 0
        page = 1
        empty_streak = 0

        while page <= 500 and empty_streak < 5:
            if page == 1:
                url = f"{BASE}/news/{section}/"
            else:
                url = f"{BASE}/news/{section}/page-{page}/"
            logger.info(f"  [{section}] Page {page}: {url}")

            resp = fetch(session, url)
            if not resp:
                empty_streak += 1
                page += 1
                continue

            soup = BeautifulSoup(resp.text, "lxml")
            links = extract_article_links(soup)

            if not links:
                empty_streak += 1
                page += 1
                continue

            empty_streak = 0
            logger.info(f"    Found {len(links)} article links")

            for link in links:
                # Filter by year
                year = extract_date_from_url(link)
                if year and (year < 2010 or year > 2025):
                    continue

                if article_exists(conn, link):
                    total_dup += 1
                    continue

                data = extract_article(session, link)
                if not data:
                    total_err += 1
                    continue

                # Verify year from extracted date
                if data["date"]:
                    try:
                        art_year = int(data["date"][:4])
                        if art_year < 2010 or art_year > 2025:
                            continue
                    except (ValueError, TypeError):
                        pass

                if insert_article(conn, link, data):
                    total_new += 1
                    section_new += 1
                    if total_new % 50 == 0:
                        logger.info(f"    Progress: {total_new} new articles")
                else:
                    total_err += 1

            page += 1

        logger.info(f"  [{section}] Done: {section_new} new articles")

    logger.info(f"\n{'='*60}")
    logger.info(f"TOTAL: {total_new} new, {total_dup} dup, {total_err} errors")

    # Verify
    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=19").fetchone()[0]
    by_year = conn.execute(
        "SELECT SUBSTR(published_date,1,4) as year, COUNT(*) FROM articles WHERE outlet_id=19 GROUP BY year"
    ).fetchall()
    logger.info(f"Moneycontrol total: {total}")
    for year, cnt in by_year:
        logger.info(f"  {year}: {cnt}")

    conn.close()


if __name__ == "__main__":
    main()
