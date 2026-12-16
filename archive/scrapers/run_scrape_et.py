#!/usr/bin/env python3
"""Scrape Economic Times articles and insert into SQLite database."""

import hashlib
import logging
import re
import sqlite3
import time
from datetime import datetime, timedelta
from urllib.parse import urljoin

import requests
import trafilatura
from bs4 import BeautifulSoup

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
BASE_URL = "https://economictimes.indiatimes.com"
OUTLET_SLUG = "economic_times"
SOURCE_TYPE = "direct_scrape"
RATE_LIMIT = 3  # seconds between requests

SECTIONS = [
    "/economy",
    "/industry",
    "/markets",
    "/news",
    "/opinion",
    "/wealth",
    "/tech",
    "/small-biz",
    "/defence",
    "/nri",
    "/magazines",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def get_outlet_id(conn):
    row = conn.execute(
        "SELECT outlet_id FROM outlets WHERE slug = ?", (OUTLET_SLUG,)
    ).fetchone()
    if not row:
        raise RuntimeError(f"Outlet '{OUTLET_SLUG}' not found in database")
    return row[0]


def db_query(conn, sql, params=(), retries=10, delay=5):
    """Query SQL with retry on database lock."""
    for attempt in range(retries):
        try:
            return conn.execute(sql, params).fetchone()
        except sqlite3.OperationalError as e:
            if "locked" in str(e).lower() and attempt < retries - 1:
                logger.debug(f"DB locked, retrying in {delay}s (attempt {attempt+1})")
                time.sleep(delay)
            else:
                raise


def article_exists(conn, url, outlet_id):
    row = db_query(
        conn,
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id),
    )
    return row is not None


def compute_hash(text):
    normalized = re.sub(r"\s+", " ", text.strip().lower())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def hash_exists(conn, content_hash):
    row = db_query(
        conn,
        "SELECT 1 FROM articles WHERE content_hash = ?",
        (content_hash,),
    )
    return row is not None


def db_execute(conn, sql, params=(), retries=10, delay=5):
    """Execute SQL with retry on database lock."""
    for attempt in range(retries):
        try:
            cursor = conn.execute(sql, params)
            conn.commit()
            return cursor
        except sqlite3.OperationalError as e:
            if "locked" in str(e).lower() and attempt < retries - 1:
                logger.debug(f"DB locked, retrying in {delay}s (attempt {attempt+1})")
                time.sleep(delay)
            else:
                raise


def insert_article(conn, article):
    if article_exists(conn, article["canonical_url"], article["outlet_id"]):
        return None
    body = article.get("body_text", "")
    if body:
        article["content_hash"] = compute_hash(body)
        if hash_exists(conn, article["content_hash"]):
            return None
        article["word_count"] = len(body.split())
    article.setdefault("collection_date", datetime.now().isoformat())
    article.setdefault("is_complete", 1)
    article.setdefault("published_date_precision", "day")
    article.setdefault("source_type", SOURCE_TYPE)
    fields = [
        "canonical_url", "content_hash", "outlet_id", "published_date",
        "published_date_precision", "title", "subtitle", "author",
        "section", "article_type", "body_text", "body_html",
        "source_type", "collection_date", "wayback_timestamp",
        "language", "word_count", "is_complete", "quality_score",
    ]
    values = [article.get(f) for f in fields]
    placeholders = ", ".join(["?"] * len(fields))
    field_names = ", ".join(fields)
    try:
        cursor = db_execute(
            conn,
            f"INSERT INTO articles ({field_names}) VALUES ({placeholders})",
            values,
        )
        return cursor.lastrowid
    except sqlite3.IntegrityError:
        return None


def fetch_page(url, session):
    """Fetch a page with retries."""
    for attempt in range(3):
        try:
            resp = session.get(url, headers=HEADERS, timeout=30)
            if resp.status_code == 200:
                return resp
            logger.warning(f"HTTP {resp.status_code} for {url}")
        except requests.RequestException as e:
            logger.warning(f"Request error (attempt {attempt+1}): {e}")
        time.sleep(2)
    return None


def extract_article_links(html, base_url):
    """Extract article links from a section listing page."""
    soup = BeautifulSoup(html, "lxml")
    links = set()

    # ET article URLs typically contain /articleshow/ or /amp_
    for a in soup.find_all("a", href=True):
        href = a["href"]
        full_url = urljoin(base_url, href)
        # Match ET article URL patterns
        if "economictimes.indiatimes.com" in full_url:
            if "/articleshow/" in full_url or "/amp_" in full_url:
                # Clean URL - remove query params and fragments
                clean = full_url.split("?")[0].split("#")[0]
                if clean not in links:
                    links.add(clean)

    return list(links)


def extract_article_content(html, url):
    """Extract article content using trafilatura."""
    # Use trafilatura for main content extraction
    downloaded = trafilatura.extract(
        html,
        include_comments=False,
        include_tables=True,
        include_links=False,
        output_format="txt",
        url=url,
    )

    if not downloaded or len(downloaded.strip()) < 100:
        return None

    # Extract metadata with trafilatura JSON
    metadata = trafilatura.extract(
        html,
        output_format="json",
        url=url,
        include_comments=False,
        include_tables=True,
    )

    title = None
    author = None
    published_date = None

    if metadata:
        import json
        try:
            meta = json.loads(metadata)
            title = meta.get("title")
            author = meta.get("author")
            published_date = meta.get("date")
        except (json.JSONDecodeError, TypeError):
            pass

    # Fallback: extract from HTML
    soup = BeautifulSoup(html, "lxml")

    if not title:
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        else:
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(strip=True)

    if not author:
        for meta_name in ["author", "article:author"]:
            meta = soup.find("meta", attrs={"name": meta_name}) or soup.find(
                "meta", property=meta_name
            )
            if meta and meta.get("content"):
                author = meta["content"].strip()
                break

    if not published_date:
        for meta_name in ["article:published_time", "datePublished"]:
            meta = soup.find("meta", property=meta_name) or soup.find(
                "meta", attrs={"name": meta_name}
            )
            if meta and meta.get("content"):
                published_date = meta["content"][:10]
                break

    # Determine section from URL
    section = None
    for sec in SECTIONS:
        if sec.strip("/") in url:
            section = sec.strip("/")
            break

    # Determine article type
    article_type = "news"
    if "/opinion" in url or "/editorial" in url:
        article_type = "opinion"
    elif "/blogs" in url:
        article_type = "opinion"

    return {
        "title": title,
        "author": author,
        "published_date": published_date,
        "body_text": downloaded.strip(),
        "section": section,
        "article_type": article_type,
        "language": "en",
    }


def scrape_section(section_path, conn, outlet_id, session, stats):
    """Scrape articles from a section listing page."""
    section_url = f"{BASE_URL}{section_path}"
    logger.info(f"Scraping section: {section_url}")

    resp = fetch_page(section_url, session)
    if not resp:
        logger.warning(f"Failed to fetch section: {section_url}")
        return

    links = extract_article_links(resp.text, BASE_URL)
    logger.info(f"  Found {len(links)} article links in {section_path}")

    for link in links:
        stats["found"] += 1

        try:
            if article_exists(conn, link, outlet_id):
                stats["dup"] += 1
                continue
        except sqlite3.OperationalError:
            logger.warning(f"  DB locked checking existence, will retry insert")
            # Continue to insert which has its own retry logic

        time.sleep(RATE_LIMIT)

        resp = fetch_page(link, session)
        if not resp:
            stats["err"] += 1
            continue

        extracted = extract_article_content(resp.text, link)
        if not extracted:
            stats["err"] += 1
            continue

        article_data = {
            "canonical_url": link,
            "outlet_id": outlet_id,
            "title": extracted.get("title"),
            "author": extracted.get("author"),
            "published_date": extracted.get("published_date"),
            "published_date_precision": "day",
            "article_type": extracted.get("article_type", "news"),
            "body_text": extracted.get("body_text"),
            "body_html": resp.text,
            "language": extracted.get("language", "en"),
            "section": extracted.get("section"),
            "source_type": SOURCE_TYPE,
            "is_complete": 1,
        }

        try:
            aid = insert_article(conn, article_data)
            if aid:
                stats["new"] += 1
                if stats["new"] % 10 == 0:
                    logger.info(f"  [{section_path}] {stats['new']} new articles inserted")
            else:
                stats["dup"] += 1
        except sqlite3.OperationalError as e:
            logger.warning(f"  DB locked inserting {link}: {e}")
            stats["err"] += 1


def main():
    conn = get_db()
    outlet_id = get_outlet_id(conn)
    session = requests.Session()

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    logger.info(f"Starting Economic Times scraper (outlet_id={outlet_id})")

    for section in SECTIONS:
        try:
            scrape_section(section, conn, outlet_id, session, stats)
        except Exception as e:
            logger.error(f"Error scraping {section}: {e}")
            stats["err"] += 1

    # Print final stats
    logger.info("=" * 50)
    logger.info("ECONOMIC TIMES SCRAPE COMPLETE")
    logger.info(f"  Links found: {stats['found']}")
    logger.info(f"  New articles: {stats['new']}")
    logger.info(f"  Duplicates skipped: {stats['dup']}")
    logger.info(f"  Errors: {stats['err']}")

    # Show total in DB
    total = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)
    ).fetchone()[0]
    logger.info(f"  Total ET articles in DB: {total}")

    conn.close()


if __name__ == "__main__":
    main()
