#!/usr/bin/env python3
"""Scrape The Quint using daily sitemaps and store articles in the database."""

import sqlite3
import time
import logging
import hashlib
import json
from datetime import datetime, date, timedelta

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
OUTLET_ID = 19
SITEMAP_BASE = "https://www.thequint.com/sitemap/sitemap-daily-"
RATE_LIMIT = 1.5
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}


def compute_hash(text):
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def article_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, OUTLET_ID),
    ).fetchone()
    return row is not None


def hash_exists(conn, content_hash):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE content_hash = ?", (content_hash,)
    ).fetchone()
    return row is not None


def quality_score(word_count, author, pub_date):
    score = 0.0
    if word_count >= 500:
        score += 0.3
    elif word_count >= 200:
        score += 0.2
    elif word_count >= 100:
        score += 0.1
    if author:
        score += 0.2
    if pub_date:
        score += 0.15
    score += 0.15
    score += 0.1
    return round(score, 2)


def insert_article(conn, url, title, author, pub_date, section, body_text):
    if article_exists(conn, url):
        return False
    content_hash = compute_hash(body_text)
    if hash_exists(conn, content_hash):
        return False
    word_count = len(body_text.split())
    conn.execute(
        """INSERT INTO articles
           (canonical_url, content_hash, outlet_id, published_date, published_date_precision,
            title, author, section, article_type, body_text, body_html,
            source_type, collection_date, language, word_count, is_complete, quality_score)
           VALUES (?, ?, ?, ?, 'day', ?, ?, ?, 'news', ?, '', 'direct_scrape', ?, 'en', ?, 1, ?)""",
        (url, content_hash, OUTLET_ID, pub_date, title, author, section,
         body_text, datetime.now().isoformat(), word_count,
         quality_score(word_count, author, pub_date)),
    )
    conn.commit()
    return True


def extract_article(html, url):
    """Extract article content and metadata from HTML."""
    soup = BeautifulSoup(html, "lxml")

    # Extract body text via trafilatura
    body_text = None
    try:
        metadata = trafilatura.extract(
            html, output_format="json", url=url,
            include_comments=False, include_tables=True, include_links=False
        )
        if metadata:
            meta = json.loads(metadata)
            body_text = meta.get("text")
    except Exception:
        pass

    if not body_text or len(body_text) < 100:
        body_text = trafilatura.extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )
    if not body_text or len(body_text) < 100:
        return None

    # Extract metadata from JSON-LD first, then meta tags
    title = None
    author = None
    pub_date = None

    # JSON-LD
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            d = json.loads(script.string)
            if isinstance(d, dict) and d.get("@type") == "NewsArticle":
                title = d.get("headline")
                author_data = d.get("author")
                if isinstance(author_data, dict):
                    author = author_data.get("name")
                elif isinstance(author_data, list) and author_data:
                    author = ", ".join(a.get("name", "") for a in author_data if a.get("name"))
                date_str = d.get("datePublished", "")
                if date_str:
                    pub_date = date_str[:10]
                break
        except Exception:
            pass

    # Fallback: meta tags
    if not title:
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        else:
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(strip=True)

    if not author:
        m = soup.find("meta", attrs={"name": "author"})
        if m and m.get("content"):
            author = m["content"].strip()

    if not pub_date:
        m = soup.find("meta", property="article:published_time")
        if m and m.get("content"):
            pub_date = m["content"][:10]

    return {"title": title, "author": author, "pub_date": pub_date, "body_text": body_text}


def get_sitemap_urls(session, date_str):
    sm_url = f"{SITEMAP_BASE}{date_str}.xml"
    try:
        resp = session.get(sm_url, headers=HEADERS, timeout=30)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "lxml-xml")
        urls = []
        for loc in soup.find_all("loc"):
            u = loc.text.strip()
            if "thequint.com" in u and not u.endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
                urls.append(u)
        return urls
    except Exception as e:
        logger.debug(f"Sitemap error {sm_url}: {e}")
        return []


def main():
    conn = sqlite3.connect(DB_PATH)
    session = requests.Session()

    total_new = 0
    total_dup = 0
    total_err = 0
    days_processed = 0

    current = date(2016, 1, 1)
    end_date = date.today()

    while current <= end_date:
        date_str = current.strftime("%Y-%m-%d")
        urls = get_sitemap_urls(session, date_str)

        for url in urls:
            if article_exists(conn, url):
                total_dup += 1
                continue
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, headers=HEADERS, timeout=30)
                if resp.status_code != 200:
                    total_err += 1
                    continue
                extracted = extract_article(resp.text, url)
                if not extracted:
                    total_err += 1
                    continue
                inserted = insert_article(
                    conn, url, extracted["title"], extracted["author"],
                    extracted["pub_date"], None, extracted["body_text"],
                )
                if inserted:
                    total_new += 1
                    if total_new % 25 == 0:
                        logger.info(f"[{date_str}] {total_new} new articles")
                else:
                    total_dup += 1
            except Exception as e:
                total_err += 1
                logger.debug(f"Error: {url}: {e}")

        days_processed += 1
        if days_processed % 30 == 0:
            logger.info(f"Days: {days_processed} to {date_str} | new={total_new} dup={total_dup} err={total_err}")
        current += timedelta(days=1)

    logger.info(f"Done. Days={days_processed} New={total_new} Dup={total_dup} Err={total_err}")
    count = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    logger.info(f"Total the_quint in DB: {count}")
    conn.close()


if __name__ == "__main__":
    main()
