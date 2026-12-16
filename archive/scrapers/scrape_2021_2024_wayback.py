"""Scrape 2021-2024 articles from Wayback Machine for major Indian outlets."""

import sqlite3
import time
import logging
import re
import json

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
CDX_API = "https://web.archive.org/cdx/search/cdx"
WAYBACK_BASE = "https://web.archive.org/web"
RATE_LIMIT = 3
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
}

DOMAINS = [
    "thewire.in",
    "scroll.in",
    "theprint.in",
    "altnews.in",
    "ndtv.com",
    "firstpost.com",
    "indiatoday.in",
    "thehindu.com",
    "indianexpress.com",
    "hindustantimes.com",
    "timesofindia.indiatimes.com",
    "newslaundry.com",
    "boomlive.in",
    "caravanmagazine.in",
    "frontline.in",
    "countercurrents.org",
]

YEARS = [2021, 2022, 2023, 2024]

OUTLET_MAP = {
    "thewire.in": 13,
    "scroll.in": 14,
    "theprint.in": 15,
    "altnews.in": 16,
    "ndtv.com": 7,
    "firstpost.com": 20,
    "indiatoday.in": 8,
    "thehindu.com": 2,
    "indianexpress.com": 3,
    "hindustantimes.com": 4,
    "timesofindia.indiatimes.com": 1,
    "newslaundry.com": 137,
    "boomlive.in": 180,
    "caravanmagazine.in": 138,
    "frontline.in": 133,
    "countercurrents.org": 134,
}


def article_exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone() is not None


def insert_article(conn, url, outlet_id, title, author, body, date, word_count, year):
    if not body or len(body) < MIN_BODY:
        return False
    if not title:
        return False
    if article_exists(conn, url):
        return False
    if date and date[:4] != str(year):
        return False
    try:
        conn.execute(
            "INSERT INTO articles (canonical_url, outlet_id, title, author, body_text, published_date, word_count, is_complete, source_type) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'wayback')",
            (url, outlet_id, title, author, body, date, word_count)
        )
        conn.commit()
        return True
    except:
        return False


def query_cdx(domain, year, session, limit=50):
    """Query CDX API for archived URLs."""
    params = {
        "url": f"{domain}/*",
        "output": "json",
        "from": f"{year}0101",
        "to": f"{year}1231",
        "filter": "statuscode:200",
        "limit": limit,
        "fl": "timestamp,original",
    }
    try:
        resp = session.get(CDX_API, params=params, timeout=30)
        if resp.status_code != 200:
            return []
        data = resp.json()
        if len(data) <= 1:  # Header row only
            return []
        return data[1:]  # Skip header
    except Exception as e:
        logger.debug(f"CDX error for {domain}/{year}: {e}")
        return []


def fetch_wayback(timestamp, url, session):
    """Fetch archived page from Wayback Machine."""
    wb_url = f"{WAYBACK_BASE}/{timestamp}id_/{url}"
    try:
        resp = session.get(wb_url, timeout=30, allow_redirects=True)
        if resp.status_code != 200:
            return None
        # Remove Wayback toolbar
        html = resp.text
        html = re.sub(r'<!-- BEGIN WAYBACK TOOLBAR INSERT -->.*?<!-- END WAYBACK TOOLBAR INSERT -->', '', html, flags=re.DOTALL)
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < MIN_BODY:
            return None
        meta = extract_metadata(html, default_url=url)
        return {
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
            "body": body,
            "word_count": len(body.split()),
        }
    except Exception as e:
        logger.debug(f"Wayback fetch error: {e}")
        return None


def is_article_url(url, domain):
    """Check if URL looks like an article (not homepage/section)."""
    skip = ["/tag/", "/category/", "/author/", "/page/", "/search",
            "/about", "/contact", "/privacy", "/terms", "/login",
            "/subscribe", "/newsletter", "/feed", "/rss", "/sitemap",
            "/wp-admin", "/wp-content", "/wp-includes"]
    if any(s in url.lower() for s in skip):
        return False
    # Must have some path depth
    path = url.split(domain)[-1] if domain in url else ""
    if path in ["", "/", "/index.html", "/index.php"]:
        return False
    return True


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0

    for domain in DOMAINS:
        outlet_id = OUTLET_MAP.get(domain)
        if not outlet_id:
            continue

        existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
        logger.info(f"\n=== {domain} (existing: {existing}) ===")

        for year in YEARS:
            year_count = conn.execute(
                "SELECT COUNT(*) FROM articles WHERE outlet_id = ? AND published_date LIKE ?",
                (outlet_id, f"{year}%")
            ).fetchone()[0]
            if year_count > 50:
                logger.info(f"  {year}: {year_count} articles (skip)")
                continue

            logger.info(f"  {year}: querying CDX...")
            entries = query_cdx(domain, year, session, limit=50)
            logger.info(f"  {year}: found {len(entries)} snapshots")

            year_new = 0
            for entry in entries:
                timestamp = entry[0]
                url = entry[1]

                if not is_article_url(url, domain):
                    continue
                if article_exists(conn, url):
                    continue

                time.sleep(RATE_LIMIT)
                result = fetch_wayback(timestamp, url, session)
                if not result:
                    continue

                if insert_article(conn, url, outlet_id, result["title"], result["author"],
                                  result["body"], result["date"], result["word_count"], year):
                    year_new += 1
                    total_new += 1
                    logger.info(f"    NEW [{year}]: {result['title'][:60]}...")

            logger.info(f"  {year}: +{year_new} articles")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: +{total_new} new articles. Total: {total}")

    conn.close()


if __name__ == "__main__":
    main()
