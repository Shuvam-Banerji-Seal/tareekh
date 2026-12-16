"""Scrape The Print (theprint.in) articles from 2017-2025."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
OUTLET_ID = 15
BASE_URL = "https://theprint.in"
SECTIONS = ["india", "politics", "economy", "opinion", "world", "science", "sports"]
RATE_LIMIT = 2
MAX_PAGES_PER_SECTION = 200
YEAR_MIN = 2017
YEAR_MAX = 2025

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml",
}


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def url_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, OUTLET_ID)
    ).fetchone()
    return row is not None


def extract_date_from_url(url):
    """Try to extract date from The Print URL patterns."""
    # https://theprint.in/india/some-title/1234567/
    # Some URLs have dates embedded
    match = re.search(r"/(\d{4})/(\d{2})/(\d{2})/", url)
    if match:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    return None


def extract_article_links(html):
    """Extract article links from a section page."""
    soup = BeautifulSoup(html, "lxml")
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("/"):
            href = BASE_URL + href
        if BASE_URL in href and href != BASE_URL and href not in links:
            # Filter out non-article pages
            skip_patterns = ["/page/", "/category/", "/tag/", "/author/", "/search",
                             "/about", "/contact", "/privacy", "/terms", "/subscribe",
                             "#", "javascript:", ".jpg", ".png", ".pdf"]
            if any(p in href.lower() for p in skip_patterns):
                continue
            # Must be a proper article URL (has path segments)
            path = href.replace(BASE_URL, "")
            if path.count("/") >= 2:
                links.append(href)
    return links


def extract_date_from_page(soup):
    """Extract publication date from the article page."""
    # Try meta tags
    for meta_name in ["article:published_time", "datePublished", "publish-date"]:
        meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
        if meta and meta.get("content"):
            return meta["content"][:10]
    # Try time tag
    time_tag = soup.find("time")
    if time_tag and time_tag.get("datetime"):
        return time_tag["datetime"][:10]
    return None


def fetch_article(session, conn, url):
    """Fetch and insert a single article."""
    if url_exists(conn, url):
        return "dup"

    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            return "err"

        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < 100:
            return "short"

        # Check date - only keep 2017-2025
        soup = BeautifulSoup(html, "lxml")
        pub_date = extract_date_from_page(soup)
        if pub_date:
            year = int(pub_date[:4])
            if year < YEAR_MIN or year > YEAR_MAX:
                return "year"

        # Extract metadata
        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta and meta.title else None
        author = meta.author if meta and meta.author else None
        if not title:
            og = soup.find("meta", property="og:title")
            if og and og.get("content"):
                title = og["content"].strip()

        word_count = len(body.split())

        conn.execute("""
            INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, title, author, published_date, body_text,
             article_type, source_type, language, word_count, is_complete)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (url, OUTLET_ID, title, author, pub_date, body, "news",
              "direct_scrape", "en", word_count, 1))
        conn.commit()
        return "ok"

    except Exception as e:
        logger.debug(f"Error fetching {url}: {e}")
        return "err"


def scrape_section(session, conn, section):
    """Scrape all articles from a section, paginating."""
    section_new = 0
    section_dup = 0
    section_err = 0
    consecutive_old = 0

    for page_num in range(1, MAX_PAGES_PER_SECTION + 1):
        if page_num == 1:
            url = f"{BASE_URL}/{section}/"
        else:
            url = f"{BASE_URL}/{section}/page/{page_num}/"

        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code != 200:
                logger.info(f"  [{section}] page {page_num}: HTTP {resp.status_code}, stopping")
                break
        except Exception as e:
            logger.warning(f"  [{section}] page {page_num} error: {e}")
            break

        links = extract_article_links(resp.text)
        if not links:
            logger.info(f"  [{section}] page {page_num}: no links, stopping")
            break

        page_new = 0
        for link in links:
            result = fetch_article(session, conn, link)
            if result == "ok":
                section_new += 1
                page_new += 1
                consecutive_old = 0
            elif result == "dup":
                section_dup += 1
                consecutive_old += 1
            elif result == "year":
                consecutive_old += 1
            else:
                section_err += 1

        logger.info(f"  [{section}] page {page_num}: {page_new} new, {len(links)} links")

        # If too many consecutive old/duplicate articles, stop
        if consecutive_old > 100:
            logger.info(f"  [{section}] stopping: {consecutive_old} consecutive old/dup articles")
            break

    return section_new, section_dup, section_err


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = get_session()

    total_new = 0
    total_dup = 0
    total_err = 0

    for section in SECTIONS:
        logger.info(f"\n=== Scraping /{section} ===")
        new, dup, err = scrape_section(session, conn, section)
        total_new += new
        total_dup += dup
        total_err += err
        logger.info(f"  /{section}: +{new} new, {dup} dup, {err} err")

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    conn.close()

    logger.info(f"\n{'='*50}")
    logger.info(f"The Print scraping complete")
    logger.info(f"  New articles: {total_new}")
    logger.info(f"  Duplicates: {total_dup}")
    logger.info(f"  Errors: {total_err}")
    logger.info(f"  Total The Print articles in DB: {total}")


if __name__ == "__main__":
    main()
