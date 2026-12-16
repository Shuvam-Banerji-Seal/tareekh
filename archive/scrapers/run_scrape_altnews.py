"""Scrape Alt News (altnews.in) articles via WordPress REST API.

Fetches all 5,600+ articles with full content, author, date, and metadata.
Uses the WP REST API which is faster and more reliable than HTML scraping.
"""

import sys
import time
import logging
import sqlite3
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

import requests
import trafilatura
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "data" / "news.db"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0",
    "Accept": "application/json",
}

API_BASE = "https://www.altnews.in/wp-json/wp/v2"
PER_PAGE = 100
RATE_LIMIT = 1.5  # seconds between requests


def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def compute_hash(text: str) -> str:
    normalized = " ".join(text.lower().split())
    return hashlib.sha256(normalized.encode()).hexdigest()


def article_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id)
    ).fetchone()
    return row is not None


def hash_exists(conn, content_hash):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE content_hash = ?",
        (content_hash,)
    ).fetchone()
    return row is not None


def insert_article(conn, article):
    """Insert article, return article_id or None."""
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

    # Compute quality score
    wc = article.get("word_count", 0) or 0
    has_author = 1 if article.get("author") else 0
    is_complete = article.get("is_complete", 0)
    atype = article.get("article_type", "news")
    precision = article.get("published_date_precision", "day")

    score = 0.0
    score += 0.3 if wc >= 500 else (0.2 if wc >= 200 else (0.1 if wc >= 100 else 0.0))
    score += 0.2 if has_author else 0.0
    score += 0.2 if precision == "exact" else (0.15 if precision == "day" else 0.05)
    score += 0.15 if is_complete else 0.0
    score += 0.15 if atype in ("opinion", "editorial", "analysis") else (0.1 if atype == "news" else 0.05)
    article["quality_score"] = round(score, 2)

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
            f"INSERT INTO articles ({field_names}) VALUES ({placeholders})",
            values
        )
        conn.commit()
        return cursor.lastrowid
    except sqlite3.IntegrityError:
        return None


def fetch_api(endpoint, params=None, session=None):
    """Fetch from WP REST API with rate limiting and retries."""
    s = session or requests.Session()
    url = f"{API_BASE}/{endpoint}"
    for attempt in range(3):
        try:
            time.sleep(RATE_LIMIT)
            resp = s.get(url, headers=HEADERS, params=params, timeout=30)
            if resp.status_code == 400:
                return None  # Past last page
            resp.raise_for_status()
            return resp
        except requests.RequestException as e:
            logger.warning(f"API request failed (attempt {attempt+1}): {e}")
            time.sleep(5 * (attempt + 1))
    return None


def get_author_map(session):
    """Build author_id -> name mapping."""
    author_map = {}
    page = 1
    while True:
        resp = fetch_api("users", {"per_page": 100, "page": page}, session)
        if not resp:
            break
        users = resp.json()
        if not users:
            break
        for u in users:
            author_map[u["id"]] = u.get("name", "")
        page += 1
    logger.info(f"Loaded {len(author_map)} authors")
    return author_map


def get_category_map(session):
    """Build category_id -> name mapping."""
    cat_map = {}
    page = 1
    while True:
        resp = fetch_api("categories", {"per_page": 100, "page": page}, session)
        if not resp:
            break
        cats = resp.json()
        if not cats:
            break
        for c in cats:
            cat_map[c["id"]] = c.get("name", "")
        page += 1
    logger.info(f"Loaded {len(cat_map)} categories")
    return cat_map


def extract_text_from_html(html_content):
    """Extract clean text from WP HTML content."""
    if not html_content:
        return ""

    # Try trafilatura first
    text = trafilatura.extract(
        html_content,
        include_comments=False,
        include_tables=True,
        include_links=False,
    )
    if text and len(text) >= 100:
        return text

    # Fallback to BeautifulSoup
    soup = BeautifulSoup(html_content, "lxml")
    for tag in soup.select("script, style, .ad, .advertisement"):
        tag.decompose()
    text = soup.get_text(separator="\n", strip=True)
    return text if len(text) >= 100 else ""


def classify_article_type(title, link):
    """Classify article type from title and URL."""
    title_lower = (title or "").lower()
    link_lower = (link or "").lower()
    if any(kw in link_lower for kw in ["/opinion", "/editorial", "/column"]):
        return "opinion"
    if any(kw in title_lower for kw in ["opinion", "editorial", "column"]):
        return "opinion"
    if "analysis" in link_lower or "analysis" in title_lower:
        return "analysis"
    return "news"


def process_post(post, author_map, cat_map, outlet_id):
    """Convert WP API post to article dict."""
    title_html = post.get("title", {}).get("rendered", "")
    title = BeautifulSoup(title_html, "lxml").get_text(strip=True) if title_html else ""

    content_html = post.get("content", {}).get("rendered", "")
    body_text = extract_text_from_html(content_html)

    if not body_text or len(body_text) < 100:
        return None

    author_id = post.get("author")
    author = author_map.get(author_id, "")

    date_str = post.get("date", "")
    published_date = date_str[:10] if date_str else None

    # Get section from categories
    cat_ids = post.get("categories", [])
    section = cat_map.get(cat_ids[0], "") if cat_ids else ""

    link = post.get("link", "")
    article_type = classify_article_type(title, link)

    # Language detection
    language = "en"
    try:
        from langdetect import detect
        language = detect(body_text[:1000])
    except Exception:
        pass

    return {
        "canonical_url": link,
        "outlet_id": outlet_id,
        "title": title,
        "author": author,
        "published_date": published_date,
        "published_date_precision": "day",
        "section": section,
        "article_type": article_type,
        "body_text": body_text,
        "body_html": content_html,
        "source_type": "direct_scrape",
        "language": language,
        "is_complete": 1,
    }


def main():
    conn = get_db()

    # Get outlet_id
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'alt_news'").fetchone()
    if not row:
        logger.error("Outlet 'alt_news' not found in database")
        sys.exit(1)
    outlet_id = row[0]
    logger.info(f"Outlet ID for alt_news: {outlet_id}")

    session = requests.Session()

    # Load metadata maps
    author_map = get_author_map(session)
    category_map = get_category_map(session)

    # Get total count
    resp = fetch_api("posts", {"per_page": 1, "page": 1}, session)
    if not resp:
        logger.error("Failed to reach Alt News API")
        sys.exit(1)
    total = int(resp.headers.get("X-WP-Total", 0))
    total_pages = (total + PER_PAGE - 1) // PER_PAGE
    logger.info(f"Total articles available: {total} ({total_pages} pages)")

    stats = {"fetched": 0, "inserted": 0, "skipped": 0, "errors": 0}

    for page in range(1, total_pages + 1):
        logger.info(f"Fetching page {page}/{total_pages}...")
        resp = fetch_api("posts", {"per_page": PER_PAGE, "page": page}, session)
        if not resp:
            logger.error(f"Failed to fetch page {page}")
            stats["errors"] += 1
            continue

        posts = resp.json()
        if not posts:
            break

        for post in posts:
            stats["fetched"] += 1
            article = process_post(post, author_map, category_map, outlet_id)
            if not article:
                stats["skipped"] += 1
                continue

            article_id = insert_article(conn, article)
            if article_id:
                stats["inserted"] += 1
                if stats["inserted"] % 100 == 0:
                    logger.info(f"Progress: {stats['inserted']} inserted, {stats['skipped']} skipped")
            else:
                stats["skipped"] += 1

    logger.info(f"Complete! Stats: {stats}")

    # Verify
    count = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)
    ).fetchone()[0]
    logger.info(f"Total alt_news articles in DB: {count}")

    conn.close()


if __name__ == "__main__":
    main()
