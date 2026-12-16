#!/usr/bin/env python3
"""Scrape Hindustan Times articles into the database."""

import hashlib
import json
import logging
import sqlite3
import time
from datetime import datetime
from urllib.parse import urljoin

import requests
import trafilatura
from bs4 import BeautifulSoup

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger(__name__)

DB_PATH = "data/news.db"
OUTLET_ID = 4
BASE_URL = "https://www.hindustantimes.com"
SECTIONS = [
    "/india-news",
    "/world-news",
    "/opinion",
    "/business",
    "/sports",
    "/education",
    "/cities",
]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}
RATE_LIMIT = 2
MAX_PAGES_PER_SECTION = 100
MAX_ERRORS = 5


def get_existing_urls(conn: sqlite3.Connection) -> set:
    rows = conn.execute(
        "SELECT canonical_url FROM articles WHERE outlet_id = ?", (OUTLET_ID,)
    ).fetchall()
    return {r[0] for r in rows}


def is_article_url(url: str) -> bool:
    if not url.startswith(BASE_URL):
        return False
    path = url.replace(BASE_URL, "")
    if path.rstrip("/") in SECTIONS:
        return False
    return ".html" in url


def extract_metadata(html: str) -> dict:
    """Extract title, author, date from JSON-LD or meta tags."""
    soup = BeautifulSoup(html, "lxml")
    meta = {}

    # Try JSON-LD first (most reliable)
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            d = json.loads(script.string)
            if isinstance(d, dict) and d.get("@type") == "NewsArticle":
                meta["title"] = d.get("headline", "").strip()
                authors = d.get("author", [])
                if isinstance(authors, list) and authors:
                    meta["author"] = authors[0].get("name", "").strip()
                elif isinstance(authors, dict):
                    meta["author"] = authors.get("name", "").strip()
                meta["published_date"] = d.get("datePublished", "")[:10]
                break
        except (json.JSONDecodeError, TypeError, AttributeError):
            continue

    # Fallback to og:title
    if not meta.get("title"):
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            meta["title"] = og["content"].strip()

    # Fallback to article:published_time
    if not meta.get("published_date"):
        dp = soup.find("meta", property="article:published_time")
        if dp and dp.get("content"):
            meta["published_date"] = dp["content"][:10]

    return meta


def extract_article(url: str, html: str) -> dict | None:
    """Extract full article data."""
    # Get body text via trafilatura
    body = trafilatura.extract(
        html, url=url, include_comments=False, include_tables=False
    )
    if not body or len(body) < 200:
        return None

    # Get metadata from HTML
    meta = extract_metadata(html)
    title = meta.get("title", "")
    if not title:
        return None

    return {
        "title": title,
        "author": meta.get("author", ""),
        "published_date": meta.get("published_date", ""),
        "body_text": body,
        "word_count": len(body.split()),
    }


def url_exists(conn: sqlite3.Connection, url: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, OUTLET_ID),
    ).fetchone()
    return row is not None


def insert_article(conn: sqlite3.Connection, url: str, info: dict, section: str):
    content_hash = hashlib.sha256(info["body_text"].encode()).hexdigest()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # Check for duplicate content hash
    existing = conn.execute(
        "SELECT 1 FROM articles WHERE content_hash = ?", (content_hash,)
    ).fetchone()
    if existing:
        return False

    try:
        conn.execute(
            """INSERT INTO articles
               (canonical_url, content_hash, outlet_id, published_date, published_date_precision,
                title, author, section, article_type, body_text, source_type,
                collection_date, language, word_count, is_complete, quality_score)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                url,
                content_hash,
                OUTLET_ID,
                info["published_date"],
                "day",
                info["title"],
                info["author"],
                section.lstrip("/"),
                "news",
                info["body_text"],
                "direct_scrape",
                now,
                "en",
                info["word_count"],
                1,
                None,
            ),
        )
        return True
    except sqlite3.IntegrityError:
        return False


def scrape_section(
    conn: sqlite3.Connection,
    session: requests.Session,
    section: str,
) -> dict:
    stats = {"found": 0, "new": 0, "skipped": 0, "errors": 0}
    consecutive_errors = 0

    for page in range(1, MAX_PAGES_PER_SECTION + 1):
        if page == 1:
            url = f"{BASE_URL}{section}"
        else:
            url = f"{BASE_URL}{section}/page-{page}"

        log.info(f"Listing: {url}")
        try:
            resp = session.get(url, headers=HEADERS, timeout=30)
            time.sleep(RATE_LIMIT)
        except requests.RequestException as e:
            log.warning(f"Listing failed: {e}")
            consecutive_errors += 1
            stats["errors"] += 1
            if consecutive_errors >= MAX_ERRORS:
                break
            continue

        if resp.status_code != 200:
            log.info(f"Got {resp.status_code}, stopping section")
            break

        soup = BeautifulSoup(resp.text, "lxml")
        seen_urls = set()
        article_urls = []

        for a_tag in soup.find_all("a", href=True):
            href = a_tag["href"]
            full_url = urljoin(BASE_URL, href)
            if is_article_url(full_url) and full_url not in seen_urls:
                seen_urls.add(full_url)
                article_urls.append(full_url)

        if not article_urls:
            log.info(f"No article links, stopping section")
            break

        stats["found"] += len(article_urls)

        for art_url in article_urls:
            if url_exists(conn, art_url):
                stats["skipped"] += 1
                continue

            try:
                art_resp = session.get(art_url, headers=HEADERS, timeout=30)
                time.sleep(RATE_LIMIT)
            except requests.RequestException as e:
                log.debug(f"Article fetch failed: {e}")
                stats["errors"] += 1
                continue

            if art_resp.status_code != 200:
                stats["errors"] += 1
                continue

            info = extract_article(art_url, art_resp.text)
            if not info:
                stats["errors"] += 1
                continue

            if insert_article(conn, art_url, info, section):
                conn.commit()
                stats["new"] += 1
                log.info(f"  [{stats['new']}] {info['title'][:80]}")
            else:
                stats["skipped"] += 1

        consecutive_errors = 0

    return stats


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    existing = get_existing_urls(conn)
    log.info(f"Starting: {len(existing)} existing HT articles")

    session = requests.Session()
    total = {"found": 0, "new": 0, "skipped": 0, "errors": 0}

    for section in SECTIONS:
        log.info(f"=== Section: {section} ===")
        stats = scrape_section(conn, session, section)
        for k in total:
            total[k] += stats[k]
        log.info(f"Section done: {stats}")

    conn.close()
    log.info(f"TOTAL: {total}")


if __name__ == "__main__":
    main()
