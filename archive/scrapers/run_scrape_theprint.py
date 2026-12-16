#!/usr/bin/env python3
"""Scrape The Print (theprint.in) articles into the database."""

import sqlite3
import time
import logging
import hashlib
import re
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from src.parsers.article_extractor import ArticleExtractor

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
OUTLET_SLUG = "the_print"
BASE_URL = "https://theprint.in"
SECTIONS = [
    "/india",
    "/politics",
    "/economy",
    "/science",
    "/opinion",
    "/world",
]
RATE_LIMIT = 3  # seconds between requests
MAX_PAGES_PER_SECTION = 50
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}


def get_outlet_id(conn):
    row = conn.execute(
        "SELECT outlet_id FROM outlets WHERE slug = ?", (OUTLET_SLUG,)
    ).fetchone()
    if not row:
        raise RuntimeError(f"Outlet '{OUTLET_SLUG}' not found in database")
    return row[0]


def article_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id),
    ).fetchone()
    return row is not None


def compute_hash(text):
    normalized = re.sub(r"\s+", " ", text.strip().lower())
    return hashlib.sha256(normalized.encode()).hexdigest()


def hash_exists(conn, content_hash):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE content_hash = ?", (content_hash,)
    ).fetchone()
    return row is not None


def insert_article(conn, article, outlet_id):
    if article_exists(conn, article["canonical_url"], outlet_id):
        return None

    body = article.get("body_text", "")
    if not body or len(body) < 100:
        return None

    content_hash = compute_hash(body)
    if hash_exists(conn, content_hash):
        return None

    word_count = len(body.split())

    try:
        cursor = conn.execute(
            """INSERT INTO articles
               (canonical_url, content_hash, outlet_id, published_date,
                published_date_precision, title, subtitle, author, section,
                article_type, body_text, body_html, source_type, collection_date,
                language, word_count, is_complete, quality_score)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                article["canonical_url"],
                content_hash,
                outlet_id,
                article.get("published_date"),
                article.get("published_date_precision", "day"),
                article.get("title"),
                article.get("subtitle"),
                article.get("author"),
                article.get("section"),
                article.get("article_type", "news"),
                body,
                article.get("body_html"),
                "direct_scrape",
                datetime.utcnow().isoformat(),
                article.get("language", "en"),
                word_count,
                1,
                None,  # quality_score computed later
            ),
        )
        conn.commit()
        return cursor.lastrowid
    except sqlite3.IntegrityError:
        return None


def extract_links(soup, section_path):
    """Extract article links from a listing page."""
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        full_url = urljoin(BASE_URL, href)
        # The Print article URLs typically have a slug with date pattern
        if BASE_URL in full_url and full_url not in links:
            # Filter out section index pages and non-article pages
            path = full_url.replace(BASE_URL, "")
            # Skip pagination, category pages, tag pages
            if any(
                skip in path
                for skip in [
                    "/page/",
                    "/tag/",
                    "/category/",
                    "/author/",
                    "/search",
                    "/about",
                    "/contact",
                    "/privacy",
                    "/terms",
                ]
            ):
                continue
            # Article URLs usually have enough path segments
            segments = [s for s in path.split("/") if s]
            if len(segments) >= 2:
                links.append(full_url)
    return links


def extract_date_from_url(url):
    """Try to extract date from The Print URL patterns like /2023/05/..."""
    match = re.search(r"/(\d{4})/(\d{2})/", url)
    if match:
        try:
            year, month = int(match.group(1)), int(match.group(2))
            if 2017 <= year <= 2026 and 1 <= month <= 12:
                return f"{year}-{month:02d}-15", "month"
        except ValueError:
            pass
    return None, None


def scrape_section(session, conn, outlet_id, extractor, section_path):
    """Scrape articles from a section's listing pages."""
    inserted = 0
    skipped = 0
    errors = 0

    for page_num in range(1, MAX_PAGES_PER_SECTION + 1):
        if page_num == 1:
            url = f"{BASE_URL}{section_path}"
        else:
            url = f"{BASE_URL}{section_path}/page/{page_num}"

        logger.info(f"Fetching {url}")
        try:
            resp = session.get(url, headers=HEADERS, timeout=30)
            if resp.status_code == 404:
                logger.info(f"  Page {page_num} returned 404, done with section")
                break
            if resp.status_code != 200:
                logger.warning(f"  HTTP {resp.status_code}, skipping")
                errors += 1
                if errors > 5:
                    break
                continue
        except requests.RequestException as e:
            logger.warning(f"  Request failed: {e}")
            errors += 1
            if errors > 5:
                break
            time.sleep(RATE_LIMIT)
            continue

        soup = BeautifulSoup(resp.text, "lxml")
        links = extract_links(soup, section_path)

        if not links:
            logger.info(f"  No article links found on page {page_num}, done with section")
            break

        for article_url in links:
            if article_exists(conn, article_url, outlet_id):
                skipped += 1
                continue

            time.sleep(RATE_LIMIT)
            try:
                art_resp = session.get(article_url, headers=HEADERS, timeout=30)
                if art_resp.status_code != 200:
                    errors += 1
                    continue

                extracted = extractor.extract(art_resp.text, article_url)
                if not extracted or not extracted.get("body_text"):
                    errors += 1
                    continue

                if len(extracted["body_text"]) < 100:
                    errors += 1
                    continue

                # Determine date from URL or extracted metadata
                pub_date = extracted.get("published_date")
                precision = "day"
                if not pub_date:
                    pub_date, precision = extract_date_from_url(article_url)
                    if not pub_date:
                        pub_date = datetime.now().strftime("%Y-%m-%d")
                        precision = "day"

                # Determine section from URL
                section_name = section_path.strip("/").split("/")[0]

                # Determine article type
                art_type = "news"
                if "/opinion" in article_url:
                    art_type = "opinion"
                elif "/editorial" in article_url:
                    art_type = "editorial"

                article_data = {
                    "canonical_url": article_url,
                    "title": extracted.get("title"),
                    "author": extracted.get("author"),
                    "published_date": pub_date,
                    "published_date_precision": precision,
                    "section": section_name,
                    "article_type": art_type,
                    "body_text": extracted.get("body_text"),
                    "body_html": art_resp.text,
                    "language": extracted.get("language", "en"),
                }

                result = insert_article(conn, article_data, outlet_id)
                if result:
                    inserted += 1
                    if inserted % 10 == 0:
                        logger.info(f"  Progress: {inserted} articles inserted")
                else:
                    skipped += 1

            except requests.RequestException as e:
                logger.warning(f"  Failed to fetch {article_url}: {e}")
                errors += 1
            except Exception as e:
                logger.warning(f"  Error processing {article_url}: {e}")
                errors += 1

        time.sleep(RATE_LIMIT)

    return inserted, skipped, errors


def main():
    conn = sqlite3.connect(DB_PATH)
    outlet_id = get_outlet_id(conn)
    extractor = ArticleExtractor()
    session = requests.Session()

    total_inserted = 0
    total_skipped = 0
    total_errors = 0

    for section in SECTIONS:
        logger.info(f"=== Scraping section: {section} ===")
        inserted, skipped, errors = scrape_section(
            session, conn, outlet_id, extractor, section
        )
        total_inserted += inserted
        total_skipped += skipped
        total_errors += errors
        logger.info(
            f"Section {section}: +{inserted} new, {skipped} skipped, {errors} errors"
        )

    conn.close()
    logger.info(
        f"=== DONE: {total_inserted} inserted, {total_skipped} skipped, {total_errors} errors ==="
    )


if __name__ == "__main__":
    main()
