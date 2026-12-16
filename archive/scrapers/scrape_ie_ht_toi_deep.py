"""Deep scrape Indian Express, Hindustan Times, and Times of India archives."""

import sqlite3
import re
import time
import logging

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from urllib.parse import urljoin

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2

OUTLETS = {
    "indian_express": {
        "outlet_id": 3,
        "base": "https://indianexpress.com",
        "sections": [
            "/article/india/", "/article/world/", "/article/opinion/",
            "/article/politics/", "/article/explained/",
            "/india-news/", "/world-news/", "/opinion-news/",
            "/article/business/", "/article/sports/",
        ],
    },
    "hindustan_times": {
        "outlet_id": 4,
        "base": "https://www.hindustantimes.com",
        "sections": [
            "/india-news/", "/world-news/", "/opinion/",
            "/business/", "/sports/", "/education/",
            "/cities/", "/environment/", "/science/",
        ],
    },
    "times_of_india": {
        "outlet_id": 1,
        "base": "https://timesofindia.indiatimes.com",
        "sections": [
            "/india/", "/world/", "/business/", "/sports/",
            "/opinion/", "/elections/", "/city/",
            "/education/", "/environment/",
        ],
    },
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def extract_article_links(soup, base_url, outlet_slug):
    """Extract article links from a section page."""
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        full = href if href.startswith("http") else urljoin(base_url, href)

        # Filter for article URLs based on outlet
        if outlet_slug == "indian_express":
            if "/article/" in full and full not in links:
                links.append(full)
        elif outlet_slug == "hindustan_times":
            if re.search(r"/[a-z]+-news/", full) and full not in links:
                links.append(full)
        elif outlet_slug == "times_of_india":
            if re.search(r"/articleshow/\d+", full) and full not in links:
                links.append(full)

    return links


def extract_next_page(soup, base_url, outlet_slug):
    """Find next page link."""
    for a in soup.find_all("a", href=True):
        text = a.get_text(strip=True).lower()
        href = a["href"]
        if "next" in text or ">>" in text or text == "next page":
            return urljoin(base_url, href)
    return None


def fetch_and_extract(session, url):
    """Fetch URL and extract article content."""
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None

        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < 500:
            return None

        meta = extract_metadata(resp.text, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
        }
    except Exception as e:
        logger.debug(f"Fetch error for {url}: {e}")
        return None


def insert_article(conn, url, outlet_id, data):
    """Insert article into database."""
    # Check for existing URL
    existing = conn.execute(
        "SELECT article_id FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id)
    ).fetchone()
    if existing:
        return False

    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
                published_date, word_count, is_complete, source_type, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'direct_scrape', 'en')
        """, (
            url, outlet_id,
            data.get("title"),
            data.get("author"),
            data["body_text"],
            data.get("date"),
            len(data["body_text"].split()),
        ))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_outlet(conn, session, slug, config):
    """Scrape all sections of an outlet."""
    outlet_id = config["outlet_id"]
    base = config["base"]
    stats = {"found": 0, "new": 0, "errors": 0}

    for section in config["sections"]:
        page = 1
        consecutive_empty = 0

        while page <= 500 and consecutive_empty < 5:
            if page == 1:
                url = f"{base}{section}"
            else:
                url = f"{base}{section}?page={page}"

            logger.info(f"  [{slug}] {url}")

            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, timeout=20)
                if resp.status_code != 200:
                    consecutive_empty += 1
                    page += 1
                    continue

                soup = BeautifulSoup(resp.text, "lxml")
                links = extract_article_links(soup, base, slug)

                if not links:
                    consecutive_empty += 1
                    page += 1
                    continue

                consecutive_empty = 0
                stats["found"] += len(links)

                for link in links:
                    data = fetch_and_extract(session, link)
                    if data:
                        if insert_article(conn, link, outlet_id, data):
                            stats["new"] += 1
                            if stats["new"] % 20 == 0:
                                logger.info(f"  [{slug}] {stats['new']} new articles")

            except Exception as e:
                logger.debug(f"  Error on {url}: {e}")
                stats["errors"] += 1

            page += 1

    return stats


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = get_session()

    total_stats = {"found": 0, "new": 0, "errors": 0}

    for slug, config in OUTLETS.items():
        logger.info(f"\n=== {slug} ===")
        stats = scrape_outlet(conn, session, slug, config)
        total_stats["found"] += stats["found"]
        total_stats["new"] += stats["new"]
        total_stats["errors"] += stats["errors"]
        logger.info(f"{slug}: {stats['found']} found, {stats['new']} new, {stats['errors']} errors")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_stats}")
    logger.info(f"Total articles in DB: {total}")

    conn.close()


if __name__ == "__main__":
    main()
