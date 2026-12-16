#!/usr/bin/env python3
"""Scrape Inshorts articles and store in the database."""

import json
import logging
import re
import sqlite3
import time
from datetime import datetime

import requests
from bs4 import BeautifulSoup

DB_PATH = "data/news.db"
BASE_URL = "https://inshorts.com"
SECTIONS = ["news", "national", "business", "sports", "technology", "politics"]
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
RATE_LIMIT = 3  # seconds between requests
MAX_PAGES_PER_SECTION = 50  # safety limit

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'inshorts'").fetchone()
    if not row:
        raise RuntimeError("Outlet 'inshorts' not found in database")
    return row[0]


def article_exists(conn, url, outlet_id):
    for attempt in range(5):
        try:
            row = conn.execute(
                "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
                (url, outlet_id),
            ).fetchone()
            return row is not None
        except sqlite3.OperationalError as e:
            if "locked" in str(e) and attempt < 4:
                time.sleep(10)
            else:
                raise


def parse_state(html):
    """Extract __STATE__ JSON from page HTML."""
    soup = BeautifulSoup(html, "html.parser")
    for script in soup.find_all("script"):
        text = script.string or ""
        if "__STATE__" in text:
            match = re.search(r"window\.__STATE__\s*=\s*(\{.*\})\s*;?\s*$", text, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(1))
                except json.JSONDecodeError:
                    pass
    return None


def extract_articles_from_state(state):
    """Extract article data from __STATE__."""
    articles = []
    news_list = state.get("news_list", {}).get("list", [])
    for item in news_list:
        obj = item.get("news_obj", {})
        if not obj.get("title") or not obj.get("content"):
            continue
        created_at = obj.get("created_at")
        if created_at:
            # Unix timestamp in milliseconds
            dt = datetime.fromtimestamp(created_at / 1000)
            published_date = dt.strftime("%Y-%m-%d")
        else:
            published_date = None
        articles.append(
            {
                "hash_id": obj.get("hash_id"),
                "title": obj.get("title"),
                "author": obj.get("author_name"),
                "content": obj.get("content"),
                "published_date": published_date,
                "category": obj.get("category_names", []),
                "source_name": obj.get("source_name"),
                "source_url": obj.get("source_url"),
                "image_url": obj.get("image_url"),
            }
        )
    return articles


def fetch_section_page(session, section, page=1):
    """Fetch a section page and extract articles."""
    url = f"{BASE_URL}/en/{section}"
    try:
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            logger.warning(f"Section {section} page {page}: HTTP {resp.status_code}")
            return [], None
        state = parse_state(resp.text)
        if not state:
            return [], None
        articles = extract_articles_from_state(state)
        offset = state.get("news_list", {}).get("news_offset")
        return articles, offset
    except Exception as e:
        logger.error(f"Error fetching {section} page {page}: {e}")
        return [], None


def fetch_more_articles(session, section, offset, page):
    """Fetch more articles using the API."""
    try:
        resp = session.get(
            f"{BASE_URL}/api/en/news",
            params={"category": section, "news_offset": offset, "page": page},
            timeout=30,
        )
        if resp.status_code != 200:
            return [], None
        data = resp.json()
        news_items = data.get("data", {}).get("news_list", [])
        # API returns minimal data, need to fetch individual pages
        hash_ids = [item["hash_id"] for item in news_items if item.get("hash_id")]
        articles = []
        for hash_id in hash_ids:
            time.sleep(RATE_LIMIT)
            article = fetch_article_page(session, hash_id)
            if article:
                articles.append(article)
        new_offset = data.get("data", {}).get("news_offset")
        return articles, new_offset
    except Exception as e:
        logger.error(f"Error fetching more {section} page {page}: {e}")
        return [], None


def fetch_article_page(session, hash_id):
    """Fetch an individual article page."""
    url = f"{BASE_URL}/en/news/{hash_id}"
    try:
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            return None
        state = parse_state(resp.text)
        if not state:
            return None
        articles = extract_articles_from_state(state)
        return articles[0] if articles else None
    except Exception as e:
        logger.debug(f"Error fetching article {hash_id}: {e}")
        return None


def insert_article(conn, article, outlet_id):
    """Insert an article into the database."""
    url = f"{BASE_URL}/en/news/{article['hash_id']}"
    if article_exists(conn, url, outlet_id):
        return False

    body_text = article.get("content", "")
    if not body_text or len(body_text) < 50:
        return False

    word_count = len(body_text.split())
    published_date = article.get("published_date")
    categories = article.get("category", [])
    section = categories[0] if categories else None
    article_type = "news"

    for attempt in range(5):
        try:
            conn.execute(
                """INSERT INTO articles
                   (canonical_url, outlet_id, published_date, published_date_precision,
                    title, author, section, article_type, body_text, source_type,
                    collection_date, language, word_count, is_complete, quality_score)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    url,
                    outlet_id,
                    published_date,
                    "day" if published_date else None,
                    article.get("title"),
                    article.get("author"),
                    section,
                    article_type,
                    body_text,
                    "direct_scrape",
                    datetime.now().isoformat(),
                    "en",
                    word_count,
                    1,
                    compute_quality(word_count, article.get("author"), published_date),
                ),
            )
            conn.commit()
            return True
        except sqlite3.OperationalError as e:
            if "locked" in str(e) and attempt < 4:
                logger.info(f"DB locked, retrying in 10s (attempt {attempt+1}/5)")
                time.sleep(10)
            else:
                raise


def compute_quality(word_count, author, published_date):
    """Compute a simple quality score."""
    score = 0.0
    if word_count and word_count >= 50:
        score += 0.3
    if author:
        score += 0.2
    if published_date:
        score += 0.2
    score += 0.15  # is_complete=1
    score += 0.1   # news type
    return round(score, 2)


def main():
    conn = get_db()
    outlet_id = get_outlet_id(conn)
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    total_new = 0
    total_dup = 0
    total_err = 0

    for section in SECTIONS:
        logger.info(f"Scraping section: {section}")
        section_new = 0

        # Fetch first page
        articles, offset = fetch_section_page(session, section, 1)
        for article in articles:
            if insert_article(conn, article, outlet_id):
                section_new += 1
                total_new += 1
            else:
                total_dup += 1

        # Fetch more pages
        page = 2
        while offset and page <= MAX_PAGES_PER_SECTION:
            time.sleep(RATE_LIMIT)
            articles, new_offset = fetch_more_articles(session, section, offset, page)
            if not articles:
                break
            for article in articles:
                if insert_article(conn, article, outlet_id):
                    section_new += 1
                    total_new += 1
                else:
                    total_dup += 1
            offset = new_offset
            page += 1
            logger.info(f"  {section} page {page}: {section_new} new so far")

        logger.info(f"Section {section}: {section_new} new articles")

    # Summary
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    inshorts_total = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)
    ).fetchone()[0]
    logger.info(f"Done. New: {total_new}, Duplicates: {total_dup}, Errors: {total_err}")
    logger.info(f"Inshorts articles in DB: {inshorts_total}")
    logger.info(f"Total articles in DB: {total}")
    conn.close()


if __name__ == "__main__":
    main()
