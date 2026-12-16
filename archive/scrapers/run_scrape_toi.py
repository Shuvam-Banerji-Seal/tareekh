#!/usr/bin/env python3
"""Scrape Times of India articles into the news database."""

import sqlite3
import time
import logging
import hashlib
import re
import json
from datetime import datetime, timezone

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
OUTLET_ID = 1  # toi
BASE_URL = "https://timesofindia.indiatimes.com"
SECTIONS = [
    "/india", "/world", "/business", "/sports",
    "/opinion", "/city", "/environment",
]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}
RATE_LIMIT = 2  # seconds between requests


def compute_hash(text: str) -> str:
    normalized = re.sub(r"\s+", " ", text.strip().lower())
    return hashlib.sha256(normalized.encode()).hexdigest()


def article_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, OUTLET_ID),
    ).fetchone()
    return row is not None


def hash_exists(conn, content_hash):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE content_hash = ?",
        (content_hash,),
    ).fetchone()
    return row is not None


def insert_article(conn, article):
    if article_exists(conn, article["canonical_url"]):
        return None
    body = article.get("body_text", "")
    if not body or len(body) < 100:
        return None
    content_hash = compute_hash(body)
    if hash_exists(conn, content_hash):
        return None
    word_count = len(body.split())
    now = datetime.now(timezone.utc).isoformat()
    try:
        cursor = conn.execute(
            """INSERT INTO articles
               (canonical_url, content_hash, outlet_id, published_date,
                published_date_precision, title, author, section,
                article_type, body_text, source_type, collection_date,
                language, word_count, is_complete)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                article["canonical_url"],
                content_hash,
                OUTLET_ID,
                article.get("published_date"),
                article.get("published_date_precision", "day"),
                article.get("title"),
                article.get("author"),
                article.get("section"),
                article.get("article_type", "news"),
                body,
                "direct_scrape",
                now,
                article.get("language", "en"),
                word_count,
                1,
            ),
        )
        conn.commit()
        return cursor.lastrowid
    except sqlite3.IntegrityError:
        return None


def extract_article(html, url):
    """Extract article content from HTML using trafilatura + BeautifulSoup."""
    result = {}
    # Try trafilatura JSON output first for structured metadata
    metadata = trafilatura.extract(
        html, output_format="json", url=url,
        include_comments=False, include_tables=True, include_links=False,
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

    # Fallback for body text
    if not result.get("body_text"):
        result["body_text"] = trafilatura.extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url,
        )

    if not result.get("body_text") or len(result["body_text"]) < 100:
        return None

    soup = BeautifulSoup(html, "lxml")

    # Fallback title
    if not result.get("title"):
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            result["title"] = og["content"].strip()
        else:
            h1 = soup.find("h1")
            if h1:
                result["title"] = h1.get_text(strip=True)

    # Fallback author
    if not result.get("author"):
        for meta_name in ["author", "article:author"]:
            meta = soup.find("meta", attrs={"name": meta_name}) or \
                   soup.find("meta", property=meta_name)
            if meta and meta.get("content"):
                result["author"] = meta["content"].strip()
                break

    # Fallback date
    if not result.get("published_date"):
        for meta_name in ["article:published_time", "datePublished"]:
            meta = soup.find("meta", property=meta_name) or \
                   soup.find("meta", attrs={"name": meta_name})
            if meta and meta.get("content"):
                result["published_date"] = meta["content"][:10]
                break

    # Determine article type from URL
    if "/opinion" in url or "/editorial" in url:
        result["article_type"] = "opinion"
    else:
        result["article_type"] = "news"

    # Section from URL
    for sec in SECTIONS:
        if sec in url:
            result["section"] = sec.lstrip("/")
            break

    return result


def get_article_links(session, section_path, page=1):
    """Get article links from a TOI section listing page."""
    if page == 1:
        url = f"{BASE_URL}{section_path}"
    else:
        url = f"{BASE_URL}{section_path}/{page}"

    try:
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            return []
    except Exception as e:
        logger.debug(f"Error fetching {url}: {e}")
        return []

    soup = BeautifulSoup(resp.text, "lxml")
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href.startswith("http"):
            href = BASE_URL + href
        if BASE_URL in href and re.search(r"/\d{4,}", href):
            href = href.split("?")[0].split("#")[0]
            if href not in links and href != url:
                links.append(href)
    return links


def scrape_section(session, conn, section_path, max_pages=50):
    """Scrape all articles from a TOI section."""
    new_count = 0
    dup_count = 0
    err_count = 0

    for page in range(1, max_pages + 1):
        logger.info(f"  [{section_path}] Fetching page {page}...")
        links = get_article_links(session, section_path, page)
        if not links:
            logger.info(f"  [{section_path}] No links on page {page}, done.")
            break

        logger.info(f"  [{section_path}] Page {page}: {len(links)} links found")

        for i, link in enumerate(links):
            if article_exists(conn, link):
                dup_count += 1
                logger.debug(f"    [{i+1}] EXISTS: {link[-60:]}")
                continue

            try:
                time.sleep(RATE_LIMIT)
                logger.debug(f"    [{i+1}] Fetching: {link[-60:]}")
                resp = session.get(link, timeout=30)
                if resp.status_code != 200:
                    err_count += 1
                    logger.info(f"    [{i+1}] HTTP {resp.status_code}: {link[-60:]}")
                    continue

                logger.debug(f"    [{i+1}] Extracting ({len(resp.text)} bytes)...")
                extracted = extract_article(resp.text, link)
                if not extracted:
                    err_count += 1
                    logger.info(f"    [{i+1}] EXTRACT FAIL: {link[-60:]}")
                    continue

                extracted["canonical_url"] = link
                aid = insert_article(conn, extracted)
                if aid:
                    new_count += 1
                    logger.info(
                        f"    [{new_count} NEW] {extracted.get('title', 'untitled')[:80]}"
                    )
                else:
                    dup_count += 1
                    logger.debug(f"    [{i+1}] DUP (hash): {link[-60:]}")

            except Exception as e:
                err_count += 1
                logger.info(f"    [{i+1}] ERROR: {e} | {link[-60:]}")

            # Periodic summary every 50 links
            if (i + 1) % 50 == 0:
                logger.info(
                    f"  [{section_path}] Page {page} link {i+1}/{len(links)}: "
                    f"{new_count} new, {dup_count} dup, {err_count} err"
                )

    return new_count, dup_count, err_count


def main():
    logger.info(f"Starting TOI scraper, DB: {DB_PATH}")
    conn = sqlite3.connect(DB_PATH)
    session = requests.Session()
    session.headers.update(HEADERS)

    # Show current count
    row = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)
    ).fetchone()
    logger.info(f"Current TOI articles in DB: {row[0]}")

    total_new = 0
    total_dup = 0
    total_err = 0

    for section in SECTIONS:
        logger.info(f"Scraping section: {section}")
        new, dup, err = scrape_section(session, conn, section)
        total_new += new
        total_dup += dup
        total_err += err
        logger.info(
            f"[{section}] Done: {new} new, {dup} dup, {err} err"
        )

    logger.info(
        f"TOTAL: {total_new} new, {total_dup} duplicates, {total_err} errors"
    )

    row = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)
    ).fetchone()
    logger.info(f"Total TOI articles in DB: {row[0]}")

    conn.close()


if __name__ == "__main__":
    main()
