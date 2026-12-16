#!/usr/bin/env python3
"""Scrape India Today (indiatoday.in) articles into the database."""

import sqlite3
import time
import logging
import re
import hashlib
import json
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
OUTLET_SLUG = "india_today"
BASE_URL = "https://www.indiatoday.in"
SECTIONS = ["/india", "/world", "/business", "/science", "/sports", "/opinion"]
RATE_LIMIT = 3  # seconds between requests
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (OUTLET_SLUG,)).fetchone()
    if not row:
        raise ValueError(f"Outlet '{OUTLET_SLUG}' not found in database")
    return row[0]


def article_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id)
    ).fetchone()
    return row is not None


def compute_hash(text):
    normalized = " ".join(text.split()).lower()
    return hashlib.sha256(normalized.encode()).hexdigest()


def hash_exists(conn, content_hash):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE content_hash = ?",
        (content_hash,)
    ).fetchone()
    return row is not None


def insert_article(conn, article):
    if article_exists(conn, article["canonical_url"], article["outlet_id"]):
        return None
    body = article.get("body_text", "")
    if body:
        article["content_hash"] = compute_hash(body)
        if hash_exists(conn, article["content_hash"]):
            return None
        article["word_count"] = len(body.split())
    article.setdefault("collection_date", datetime.utcnow().isoformat())
    article.setdefault("is_complete", 1)
    article.setdefault("published_date_precision", "day")
    article.setdefault("source_type", "direct_scrape")

    fields = [
        "canonical_url", "content_hash", "outlet_id", "published_date",
        "published_date_precision", "title", "subtitle", "author",
        "section", "article_type", "body_text", "body_html",
        "source_type", "collection_date", "wayback_timestamp",
        "language", "word_count", "is_complete", "quality_score"
    ]
    values = [article.get(f) for f in fields]
    placeholders = ", ".join(["?"] * len(fields))
    field_names = ", ".join(fields)
    try:
        cursor = conn.execute(
            f"INSERT INTO articles ({field_names}) VALUES ({placeholders})", values
        )
        conn.commit()
        return cursor.lastrowid
    except sqlite3.IntegrityError:
        return None


def extract_article(html, url):
    """Extract article data from HTML using trafilatura."""
    result = {}

    metadata = trafilatura.extract(
        html, output_format="json", url=url, include_comments=False,
        include_tables=True, include_links=False
    )
    if metadata:
        try:
            meta = json.loads(metadata)
            result["title"] = meta.get("title")
            result["author"] = meta.get("author")
            result["published_date"] = meta.get("date")
            result["body_text"] = meta.get("text")
        except (json.JSONDecodeError, TypeError):
            pass

    if not result.get("body_text"):
        result["body_text"] = trafilatura.extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )

    if not result.get("body_text") or len(result["body_text"]) < 100:
        return None

    # Fallback for title
    if not result.get("title"):
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            result["title"] = og["content"].strip()
        else:
            h1 = soup.find("h1")
            if h1:
                result["title"] = h1.get_text(strip=True)

    # Fallback for author
    if not result.get("author"):
        soup = BeautifulSoup(html, "lxml")
        for meta_name in ["author", "article:author"]:
            meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if meta and meta.get("content"):
                result["author"] = meta["content"].strip()
                break

    # Fallback for date
    if not result.get("published_date"):
        soup = BeautifulSoup(html, "lxml")
        for meta_name in ["article:published_time", "datePublished"]:
            meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
            if meta and meta.get("content"):
                result["published_date"] = meta["content"][:10]
                break

    # Detect article type from URL
    if "/opinion" in url or "/editorial" in url:
        result["article_type"] = "opinion"
    else:
        result["article_type"] = "news"

    # Language detection
    try:
        from langdetect import detect
        result["language"] = detect(result["body_text"][:1000])
    except Exception:
        result["language"] = "en"

    return result


def get_article_links_from_page(session, section_url):
    """Extract article links from a section listing page."""
    links = set()
    try:
        resp = session.get(section_url, headers=HEADERS, timeout=30)
        if resp.status_code != 200:
            return links
        soup = BeautifulSoup(resp.text, "lxml")

        # India Today article links typically contain /story/ in the path
        for a in soup.find_all("a", href=True):
            href = a["href"]
            full_url = urljoin(BASE_URL, href)
            if "/story/" in full_url and "indiatoday.in" in full_url:
                # Clean URL - remove query params and fragments
                clean = full_url.split("?")[0].split("#")[0]
                if clean not in links:
                    links.add(clean)
    except Exception as e:
        logger.debug(f"Error fetching {section_url}: {e}")
    return links


def get_section_page_urls(section, max_pages=50):
    """Generate pagination URLs for a section."""
    urls = []
    # India Today uses /section/page-N pattern or ?page=N
    for page in range(1, max_pages + 1):
        if page == 1:
            urls.append(f"{BASE_URL}{section}")
        else:
            urls.append(f"{BASE_URL}{section}/page-{page}")
    return urls


def scrape_section(session, conn, outlet_id, section, stats):
    """Scrape all articles from a section."""
    page_urls = get_section_page_urls(section)
    empty_pages = 0

    for page_url in page_urls:
        time.sleep(RATE_LIMIT)
        links = get_article_links_from_page(session, page_url)

        if not links:
            empty_pages += 1
            if empty_pages >= 3:
                break
            continue
        empty_pages = 0

        for link in links:
            if article_exists(conn, link, outlet_id):
                stats["dup"] += 1
                continue

            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(link, headers=HEADERS, timeout=30)
                if resp.status_code != 200:
                    stats["err"] += 1
                    logger.warning(f"HTTP {resp.status_code} for {link}")
                    continue

                extracted = extract_article(resp.text, link)
                if not extracted:
                    stats["err"] += 1
                    logger.warning(f"Extraction failed for {link} (html len={len(resp.text)})")
                    continue

                article_data = {
                    "canonical_url": link,
                    "outlet_id": outlet_id,
                    "title": extracted.get("title"),
                    "subtitle": extracted.get("subtitle"),
                    "author": extracted.get("author"),
                    "published_date": extracted.get("published_date"),
                    "published_date_precision": "day",
                    "section": section.lstrip("/"),
                    "article_type": extracted.get("article_type", "news"),
                    "body_text": extracted.get("body_text"),
                    "body_html": resp.text,
                    "language": extracted.get("language", "en"),
                    "source_type": "direct_scrape",
                    "is_complete": 1,
                }

                aid = insert_article(conn, article_data)
                if aid:
                    stats["new"] += 1
                    logger.info(f"[{section}] #{stats['new']}: {extracted.get('title', 'NO TITLE')[:60]}")
                else:
                    stats["dup"] += 1
                    logger.info(f"[{section}] DUP: {link[:80]}")

            except Exception as e:
                stats["err"] += 1
                logger.warning(f"Error processing {link}: {e}")

    logger.info(f"[{section}] Done. new={stats['new']} dup={stats['dup']} err={stats['err']}")


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")

    outlet_id = get_outlet_id(conn)
    logger.info(f"Outlet ID for '{OUTLET_SLUG}': {outlet_id}")

    session = requests.Session()

    stats = {"new": 0, "dup": 0, "err": 0}

    for section in SECTIONS:
        logger.info(f"Scraping section: {section}")
        scrape_section(session, conn, outlet_id, section, stats)

    # Print final stats
    total = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)
    ).fetchone()[0]
    logger.info(f"\n=== FINAL STATS ===")
    logger.info(f"New articles inserted: {stats['new']}")
    logger.info(f"Duplicates skipped: {stats['dup']}")
    logger.info(f"Errors: {stats['err']}")
    logger.info(f"Total india_today articles in DB: {total}")

    conn.close()


if __name__ == "__main__":
    main()
