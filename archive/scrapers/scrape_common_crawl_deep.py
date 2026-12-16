"""Scrape historical Indian news articles from Common Crawl index (2008-2025)."""

import sqlite3
import re
import time
import logging
import requests
import json
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 3

CC_INDEX_BASE = "https://index.commoncrawl.org"
CC_COLLECTIONS = {
    2008: "CC-MAIN-2008-2009", 2009: "CC-MAIN-2009-2010",
    2010: "CC-MAIN-2010-2011", 2011: "CC-MAIN-2011-2012",
    2012: "CC-MAIN-2012-2013", 2013: "CC-MAIN-2013-2014",
    2014: "CC-MAIN-2014-2015", 2015: "CC-MAIN-2015-14",
    2016: "CC-MAIN-2016-18", 2017: "CC-MAIN-2017-13",
    2018: "CC-MAIN-2018-13", 2019: "CC-MAIN-2019-13",
    2020: "CC-MAIN-2020-10", 2021: "CC-MAIN-2021-10",
    2022: "CC-MAIN-2022-05", 2023: "CC-MAIN-2023-06",
    2024: "CC-MAIN-2024-10", 2025: "CC-MAIN-2025-08",
}

# Known working CC index endpoints
CC_INDEXES = [
    "https://index.commoncrawl.org/CC-MAIN-2024-10-index",
    "https://index.commoncrawl.org/CC-MAIN-2023-06-index",
    "https://index.commoncrawl.org/CC-MAIN-2022-05-index",
    "https://index.commoncrawl.org/CC-MAIN-2021-10-index",
    "https://index.commoncrawl.org/CC-MAIN-2020-10-index",
    "https://index.commoncrawl.org/CC-MAIN-2019-13-index",
    "https://index.commoncrawl.org/CC-MAIN-2018-13-index",
    "https://index.commoncrawl.org/CC-MAIN-2017-13-index",
    "https://index.commoncrawl.org/CC-MAIN-2016-18-index",
    "https://index.commoncrawl.org/CC-MAIN-2015-14-index",
]

DOMAINS = [
    "timesofindia.indiatimes.com",
    "thehindu.com",
    "indianexpress.com",
    "hindustantimes.com",
    "ndtv.com",
    "thewire.in",
    "scroll.in",
    "theprint.in",
    "firstpost.com",
    "indiatoday.in",
    "economictimes.indiatimes.com",
    "moneycontrol.com",
    "livemint.com",
    "altnews.in",
]

ARTICLE_PATTERNS = re.compile(
    r'/\d{4}/\d{2}/\d{2}/|/\d{5,}|/article|/news/|/story/|/india/|/world/|/politics/',
    re.IGNORECASE
)

SKIP_PATTERNS = re.compile(
    r'/tag/|/category/|/author/|/page/|/search|/login|/signup|/subscribe|/rss|/feed|/sitemap',
    re.IGNORECASE
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


def get_outlet_id(conn, domain):
    """Get outlet_id from domain."""
    slug_map = {
        "timesofindia.indiatimes.com": "toi",
        "thehindu.com": "the_hindu",
        "indianexpress.com": "indian_express",
        "hindustantimes.com": "hindustan_times",
        "ndtv.com": "ndtv",
        "thewire.in": "the_wire",
        "scroll.in": "scroll",
        "theprint.in": "the_print",
        "firstpost.com": "firstpost",
        "indiatoday.in": "india_today",
        "economictimes.indiatimes.com": "economic_times",
        "moneycontrol.com": "moneycontrol",
        "livemint.com": "livemint",
        "altnews.in": "alt_news",
    }
    slug = slug_map.get(domain)
    if slug:
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
        if row:
            return row[0]
    return None


def is_article_url(url):
    """Check if URL looks like an article."""
    if SKIP_PATTERNS.search(url):
        return False
    if ARTICLE_PATTERNS.search(url):
        return True
    path = url.split("/", 3)[-1] if "/" in url else ""
    return len(path) > 20


def article_exists(conn, url):
    """Check if article already exists."""
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def fetch_article(session, url):
    """Fetch and extract article content."""
    try:
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True, url=url)
        if not body or len(body) < 500:
            return None
        return body
    except Exception:
        return None


def insert_article(conn, outlet_id, url, body_text):
    """Insert article into database."""
    try:
        word_count = len(body_text.split())
        conn.execute(
            "INSERT OR IGNORE INTO articles (canonical_url, outlet_id, body_text, word_count, source_type, is_complete, collection_date) "
            "VALUES (?, ?, ?, ?, 'common_crawl', 1, datetime('now'))",
            (url, outlet_id, body_text, word_count)
        )
        conn.commit()
        return True
    except Exception:
        return False


def query_cc_index(session, index_url, domain, limit=100):
    """Query Common Crawl index for a domain."""
    url = f"{index_url}?url={domain}/*&output=json&limit={limit}"
    try:
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            return []
        results = []
        for line in resp.text.strip().split("\n"):
            if not line:
                continue
            try:
                data = json.loads(line)
                results.append(data)
            except json.JSONDecodeError:
                continue
        return results
    except Exception as e:
        logger.debug(f"CC index error: {e}")
        return []


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_inserted = 0
    total_skipped = 0
    total_errors = 0

    for index_url in CC_INDEXES:
        year_match = re.search(r'CC-MAIN-(\d{4})', index_url)
        if not year_match:
            continue
        year = int(year_match.group(1))

        logger.info(f"\n=== {year} ({index_url.split('/')[-1]}) ===")

        for domain in DOMAINS:
            outlet_id = get_outlet_id(conn, domain)
            if not outlet_id:
                continue

            logger.info(f"  {domain}...")
            time.sleep(RATE_LIMIT)

            results = query_cc_index(session, index_url, domain, limit=200)
            if not results:
                logger.info(f"    No results")
                continue

            urls_found = 0
            for data in results:
                url = data.get("url", "")
                if not url:
                    continue
                if not is_article_url(url):
                    continue
                if article_exists(conn, url):
                    total_skipped += 1
                    continue

                urls_found += 1
                time.sleep(RATE_LIMIT)

                body = fetch_article(session, url)
                if not body:
                    total_errors += 1
                    continue

                if insert_article(conn, outlet_id, url, body):
                    total_inserted += 1
                    if total_inserted % 10 == 0:
                        logger.info(f"    Inserted: {total_inserted} total")

            logger.info(f"    {urls_found} article URLs, {total_inserted} inserted so far")

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_inserted} inserted, {total_skipped} skipped, {total_errors} errors")
    logger.info(f"Total articles in DB: {total}")

    conn.close()


if __name__ == "__main__":
    main()
