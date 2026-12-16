#!/usr/bin/env python3
"""Scrape Livemint articles from 2007-2025 using Wayback Machine CDX API."""

import sqlite3
import time
import logging
import hashlib
import re
import json
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
OUTLET_ID = 22
BASE_URL = "https://www.livemint.com"
CDX_API = "https://web.archive.org/cdx/search/cdx"
WAYBACK_BASE = "https://web.archive.org/web"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0",
}
RATE_LIMIT = 2


def compute_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def article_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, OUTLET_ID)
    ).fetchone()
    return row is not None


def insert_article(conn, url, title, author, published_date, section, body_text, wayback_ts=None):
    content_hash = compute_hash(body_text) if body_text else None
    word_count = len(body_text.split()) if body_text else 0

    if content_hash:
        row = conn.execute("SELECT 1 FROM articles WHERE content_hash = ?", (content_hash,)).fetchone()
        if row:
            return False

    try:
        conn.execute(
            """INSERT INTO articles
               (canonical_url, content_hash, outlet_id, published_date, published_date_precision,
                title, author, section, article_type, body_text,
                source_type, collection_date, wayback_timestamp, language, word_count, is_complete, quality_score)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                url, content_hash, OUTLET_ID, published_date, "day" if published_date else None,
                title, author, section, "news", body_text,
                "wayback", datetime.now().isoformat(), wayback_ts, "en", word_count, 1, None
            )
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def extract_article(html, url):
    text = trafilatura.extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not text or len(text) < 100:
        return None

    result = {"body_text": text}
    soup = BeautifulSoup(html, "lxml")

    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        result["title"] = og["content"].strip()
    else:
        h1 = soup.find("h1")
        if h1:
            result["title"] = h1.get_text(strip=True)

    for meta_name in ["author", "article:author"]:
        meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
        if meta and meta.get("content"):
            result["author"] = meta["content"].strip()
            break

    for meta_name in ["article:published_time", "datePublished"]:
        meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
        if meta and meta.get("content"):
            result["published_date"] = meta["content"][:10]
            break

    return result


def get_cdx_urls(session, year, limit=5000):
    """Query CDX API for Livemint article URLs for a given year."""
    params = {
        "url": "livemint.com/*.html",
        "from": f"{year}0101",
        "to": f"{year}1231",
        "output": "json",
        "fl": "original,timestamp",
        "filter": "statuscode:200",
        "collapse": "urlkey",
        "limit": limit,
    }
    try:
        resp = session.get(CDX_API, params=params, headers=HEADERS, timeout=120)
        if resp.status_code != 200:
            logger.warning(f"CDX API error for {year}: HTTP {resp.status_code}")
            return []

        data = resp.json()
        if len(data) <= 1:
            return []

        urls = []
        for row in data[1:]:
            url = row[0]
            ts = row[1]
            if url.endswith(".html") and "-s" not in url and "/amp-" not in url:
                urls.append((url, ts))
        return urls
    except Exception as e:
        logger.warning(f"CDX API error for {year}: {e}")
        return []


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    session = requests.Session()

    total_inserted = 0

    for year in range(2025, 2006, -1):
        logger.info(f"=== Year {year} ===")
        cdx_urls = get_cdx_urls(session, year)
        logger.info(f"  Found {len(cdx_urls)} URLs from CDX")

        year_inserted = 0
        for url, ts in cdx_urls:
            if article_exists(conn, url):
                continue

            time.sleep(RATE_LIMIT)
            wayback_url = f"{WAYBACK_BASE}/{ts}id_/{url}"
            try:
                resp = session.get(wayback_url, headers=HEADERS, timeout=30)
                if resp.status_code != 200:
                    continue

                data = extract_article(resp.text, url)
                if data and data.get("body_text"):
                    if insert_article(
                        conn, url,
                        data.get("title"), data.get("author"),
                        data.get("published_date"), None,
                        data["body_text"], wayback_ts=ts
                    ):
                        year_inserted += 1
                        logger.info(f"  [{year}] #{year_inserted}: {data.get('title', '')[:60]}")
            except Exception as e:
                logger.debug(f"  Error fetching {url}: {e}")

        total_inserted += year_inserted
        logger.info(f"  Year {year}: {year_inserted} new articles")

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    logger.info(f"Total livemint articles in DB: {total}")
    logger.info(f"New articles scraped this run: {total_inserted}")
    conn.close()


if __name__ == "__main__":
    main()
