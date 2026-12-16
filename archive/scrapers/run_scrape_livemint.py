#!/usr/bin/env python3
"""Scrape Livemint articles and store in SQLite database."""

import sqlite3
import time
import logging
import hashlib
import re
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
SECTIONS = [
    "/news", "/opinion", "/politics", "/companies", "/industry",
    "/economy", "/technology", "/science",
    "/education", "/entertainment", "/sports", "/auto-news",
    "/companies/start-ups", "/companies/people",
]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0"
}
RATE_LIMIT = 3

def compute_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def article_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, OUTLET_ID)
    ).fetchone()
    return row is not None

def insert_article(conn, url, title, author, published_date, section, body_text):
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
                source_type, collection_date, language, word_count, is_complete, quality_score)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                url, content_hash, OUTLET_ID, published_date, "day" if published_date else None,
                title, author, section, "news", body_text,
                "direct_scrape", datetime.now().isoformat(), "en", word_count, 1, None
            )
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False

def extract_article(html, url, section):
    text = trafilatura.extract(html, include_comments=False, include_tables=True, include_links=False, url=url)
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

    result["section"] = section
    return result

def get_article_links(html_text):
    """Extract article links using regex on raw HTML."""
    links = set()
    # Match any href containing livemint.com and ending in .html with a numeric ID
    for match in re.finditer(r'href=.(https?://www\.livemint\.com/[^"\'>\s]+?-\d+\.html)', html_text):
        links.add(match.group(1))
    # Also match relative links
    for match in re.finditer(r'href=.(/[^"\'>\s]+?-\d+\.html)', html_text):
        links.add(urljoin(BASE_URL, match.group(1)))
    return links

def scrape_section_page(conn, section_path, session):
    url = f"{BASE_URL}{section_path}"
    try:
        resp = session.get(url, headers=HEADERS, timeout=30)
        if resp.status_code != 200:
            logger.warning(f"Failed to fetch {url}: HTTP {resp.status_code}")
            return 0

        links = get_article_links(resp.text)
        logger.info(f"[{section_path}] Found {len(links)} article links")

        inserted = 0
        for article_url in links:
            if article_exists(conn, article_url):
                continue

            time.sleep(RATE_LIMIT)
            try:
                art_resp = session.get(article_url, headers=HEADERS, timeout=30)
                if art_resp.status_code != 200:
                    continue

                data = extract_article(art_resp.text, article_url, section_path.lstrip("/"))
                if data and data.get("body_text"):
                    if insert_article(
                        conn, article_url,
                        data.get("title"), data.get("author"),
                        data.get("published_date"), data.get("section"),
                        data["body_text"]
                    ):
                        inserted += 1
                        logger.info(f"[{section_path}] Inserted #{inserted}: {data.get('title', 'untitled')[:60]}")
            except Exception as e:
                logger.debug(f"Error fetching {article_url}: {e}")

        return inserted
    except Exception as e:
        logger.warning(f"Error scraping {url}: {e}")
        return 0

def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    session = requests.Session()

    total_inserted = 0
    for section in SECTIONS:
        logger.info(f"Scraping section: {section}")
        inserted = scrape_section_page(conn, section, session)
        total_inserted += inserted
        logger.info(f"Section {section}: {inserted} new articles")
        time.sleep(RATE_LIMIT)

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    logger.info(f"Total livemint articles in DB: {total}")
    logger.info(f"New articles scraped this run: {total_inserted}")
    conn.close()

if __name__ == "__main__":
    main()
