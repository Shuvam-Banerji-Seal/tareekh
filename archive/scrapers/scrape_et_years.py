"""Scrape Economic Times articles from 2020-2025."""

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

DB = "data/news.db"
OUTLET_ID = 5
RATE_LIMIT = 2.0
BASE = "https://economictimes.indiatimes.com"

SECTIONS = [
    "news/economy", "news/industry", "news/markets", "news/politics-and-nation",
    "industry", "markets", "opinion",
]
TARGET_YEARS = set(range(2020, 2026))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch(session, url, retries=2):
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code == 200:
                return resp
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
        time.sleep(1)
    return None


def extract_article_links(soup, base=BASE):
    """Extract article links from a listing page."""
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/articleshow/" in href:
            full = href if href.startswith("http") else f"{base}{href}"
            # Only keep ET links, not mobile
            if "economictimes" in full:
                links.add(full)
    return list(links)


def parse_article(session, url):
    """Fetch and parse a single article."""
    time.sleep(RATE_LIMIT)
    resp = fetch(session, url)
    if not resp:
        return None

    html = resp.text
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < 100:
        return None

    meta = extract_metadata(html, default_url=url)

    pub_date = None
    if meta and meta.date:
        pub_date = meta.date[:10] if len(meta.date) >= 10 else meta.date
    if not pub_date:
        match = re.search(r"/(\d{4})-(\d{2})-(\d{2})/", url)
        if match:
            try:
                pub_date = f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
            except:
                pass

    return {
        "canonical_url": url,
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "published_date": pub_date,
        "body_text": body,
        "word_count": len(body.split()),
    }


def article_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, OUTLET_ID)
    ).fetchone()
    return row is not None


def insert_article(conn, article):
    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, title, author, published_date,
                body_text, word_count, language, source_type, is_complete, article_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'news')
        """, (
            article["canonical_url"], OUTLET_ID, article["title"],
            article["author"], article["published_date"], article["body_text"],
            article["word_count"], "en", "direct_scrape", 1
        ))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_section(session, conn, section, max_pages=200):
    """Scrape all pages of a section."""
    stats = {"found": 0, "new": 0, "skipped": 0, "failed": 0, "wrong_year": 0}
    seen = set()

    for page_num in range(1, max_pages + 1):
        if page_num == 1:
            url = f"{BASE}/{section}"
        else:
            url = f"{BASE}/{section}?page={page_num}"

        logger.info(f"[{section}] Page {page_num}: {url}")
        resp = fetch(session, url)
        if not resp:
            break

        soup = BeautifulSoup(resp.text, "lxml")
        links = extract_article_links(soup)

        # Filter out already-seen links to detect end of pagination
        new_links = [l for l in links if l not in seen]
        if not new_links:
            break

        seen.update(links)
        stats["found"] += len(new_links)

        for link in new_links:
            if article_exists(conn, link):
                stats["skipped"] += 1
                continue

            article = parse_article(session, link)
            if not article:
                stats["failed"] += 1
                continue

            if article["published_date"]:
                try:
                    year = int(article["published_date"][:4])
                    if year not in TARGET_YEARS:
                        stats["wrong_year"] += 1
                        continue
                except (ValueError, TypeError):
                    pass

            if insert_article(conn, article):
                stats["new"] += 1
            else:
                stats["skipped"] += 1

    return stats


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = get_session()
    total_stats = {"found": 0, "new": 0, "skipped": 0, "failed": 0, "wrong_year": 0}

    for section in SECTIONS:
        logger.info(f"\n=== Section: {section} ===")
        stats = scrape_section(session, conn, section)
        for k in total_stats:
            total_stats[k] += stats[k]
        logger.info(f"[{section}] Found: {stats['found']}, New: {stats['new']}, "
                     f"Skipped: {stats['skipped']}, Failed: {stats['failed']}, "
                     f"Wrong year: {stats['wrong_year']}")

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE. ET articles in DB: {total}")
    logger.info(f"This run: {total_stats}")

    conn.close()


if __name__ == "__main__":
    main()
