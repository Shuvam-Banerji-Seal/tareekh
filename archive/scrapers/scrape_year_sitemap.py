#!/usr/bin/env python3
"""Scrape full articles for a specific year using sitemaps.

Usage: python scrape_year_sitemap.py <year> [--outlets indian_express]

Uses daily sitemaps from Indian Express to find article URLs,
then fetches and extracts full article content.
"""

import sys
import time
import logging
import sqlite3
import hashlib
import json
import argparse
import re
from datetime import datetime, timedelta
from pathlib import Path

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "data" / "news.db"
RATE_LIMIT = 2.0

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Outlets with sitemap patterns
OUTLETS = {
    "indian_express": {
        "outlet_id": 3,
        "sitemap_url": "https://indianexpress.com/sitemap.xml?yyyy={year}&mm={month:02d}&dd={day:02d}",
        "url_pattern": re.compile(r"indianexpress\.com/article/"),
    },
}


def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=60000")
    return conn


def compute_hash(text: str) -> str:
    normalized = " ".join(text.split())
    return hashlib.sha256(normalized.encode()).hexdigest()


def article_exists(conn, url, outlet_id):
    for attempt in range(3):
        try:
            row = conn.execute(
                "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
                (url, outlet_id),
            ).fetchone()
            return row is not None
        except sqlite3.OperationalError as e:
            if "locked" in str(e) and attempt < 2:
                time.sleep(1)
                continue
            raise
    return False


def hash_exists(conn, content_hash):
    for attempt in range(3):
        try:
            row = conn.execute(
                "SELECT 1 FROM articles WHERE content_hash = ?",
                (content_hash,),
            ).fetchone()
            return row is not None
        except sqlite3.OperationalError as e:
            if "locked" in str(e) and attempt < 2:
                time.sleep(1)
                continue
            raise
    return False


def insert_article(conn, article):
    if article_exists(conn, article["canonical_url"], article["outlet_id"]):
        return None
    body = article.get("body_text", "")
    if not body or len(body) < 200:
        return None
    article["content_hash"] = compute_hash(body)
    if hash_exists(conn, article["content_hash"]):
        return None
    article["word_count"] = len(body.split())
    if article["word_count"] < 50:
        return None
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
    for attempt in range(5):
        try:
            cursor = conn.execute(
                f"INSERT INTO articles ({field_names}) VALUES ({placeholders})", values
            )
            conn.commit()
            return cursor.lastrowid
        except sqlite3.IntegrityError:
            return None
        except sqlite3.OperationalError as e:
            if "locked" in str(e) and attempt < 4:
                time.sleep(2 * (attempt + 1))
                continue
            raise
    return None


def extract_article(html, url):
    """Extract article content from HTML using trafilatura + BeautifulSoup."""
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
    if not result.get("body_text") or len(result["body_text"]) < 200:
        return None
    soup = BeautifulSoup(html, "lxml")
    if not result.get("title"):
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            result["title"] = og["content"].strip()
        else:
            h1 = soup.find("h1")
            if h1:
                result["title"] = h1.get_text(strip=True)
    if not result.get("author"):
        for meta_name in ["author", "article:author"]:
            meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if meta and meta.get("content"):
                result["author"] = meta["content"].strip()
                break
    if not result.get("published_date"):
        for meta_name in ["article:published_time", "datePublished"]:
            meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
            if meta and meta.get("content"):
                result["published_date"] = meta["content"][:10]
                break
    if "/opinion" in url or "/editorial" in url:
        result["article_type"] = "opinion"
    elif "/analysis" in url:
        result["article_type"] = "analysis"
    else:
        result["article_type"] = "news"
    # Extract section from URL
    section_match = re.search(r"indianexpress\.com/article/([^/]+)/", url)
    if section_match:
        result["section"] = section_match.group(1)
    try:
        from langdetect import detect
        result["language"] = detect(result["body_text"][:1000])
    except Exception:
        result["language"] = "en"
    return result


def get_sitemap_urls(session, sitemap_url, url_pattern):
    """Fetch URLs from a daily sitemap."""
    try:
        resp = session.get(sitemap_url, timeout=30)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "xml")
        urls = []
        for loc in soup.find_all("loc"):
            url = loc.get_text(strip=True)
            if url_pattern.search(url):
                urls.append(url)
        return urls
    except Exception as e:
        logger.debug(f"Sitemap error: {e}")
        return []


def scrape_outlet_year(conn, session, outlet_name, outlet_config, year):
    """Scrape articles for one outlet for one year using daily sitemaps."""
    outlet_id = outlet_config["outlet_id"]
    sitemap_template = outlet_config["sitemap_url"]
    url_pattern = outlet_config["url_pattern"]

    logger.info(f"[{outlet_name}] Scraping {year} via daily sitemaps...")

    new_count = 0
    skip_count = 0
    err_count = 0
    days_processed = 0

    # Iterate through each day of the year
    start_date = datetime(year, 1, 1)
    end_date = datetime(year, 12, 31)
    if year == datetime.now().year:
        end_date = datetime.now()

    current_date = start_date
    while current_date <= end_date:
        sitemap_url = sitemap_template.format(
            year=current_date.year,
            month=current_date.month,
            day=current_date.day
        )

        urls = get_sitemap_urls(session, sitemap_url, url_pattern)
        days_processed += 1

        if urls:
            for url in urls:
                if article_exists(conn, url, outlet_id):
                    skip_count += 1
                    continue

                try:
                    time.sleep(RATE_LIMIT)
                    resp = session.get(url, timeout=30)
                    if resp.status_code != 200:
                        err_count += 1
                        continue

                    extracted = extract_article(resp.text, url)
                    if not extracted:
                        err_count += 1
                        continue

                    article_data = {
                        "canonical_url": url,
                        "outlet_id": outlet_id,
                        "title": extracted.get("title"),
                        "author": extracted.get("author"),
                        "published_date": extracted.get("published_date") or current_date.strftime("%Y-%m-%d"),
                        "published_date_precision": "day",
                        "section": extracted.get("section"),
                        "article_type": extracted.get("article_type", "news"),
                        "body_text": extracted.get("body_text"),
                        "body_html": resp.text,
                        "language": extracted.get("language", "en"),
                        "source_type": "direct_scrape",
                    }

                    aid = insert_article(conn, article_data)
                    if aid:
                        new_count += 1
                        if new_count % 25 == 0:
                            logger.info(f"[{outlet_name}] {year}: {new_count} new articles (day {days_processed}/365)")
                    else:
                        skip_count += 1

                except Exception as e:
                    err_count += 1
                    logger.debug(f"[{outlet_name}] Error: {e}")

        if days_processed % 30 == 0:
            logger.info(f"[{outlet_name}] {year}: {days_processed} days processed, {new_count} new articles")

        current_date += timedelta(days=1)

    logger.info(f"[{outlet_name}] {year} complete: {new_count} new, {skip_count} skipped, {err_count} errors ({days_processed} days)")
    return new_count


def main():
    parser = argparse.ArgumentParser(description="Scrape articles for a specific year using sitemaps")
    parser.add_argument("year", type=int, help="Year to scrape (e.g., 2020)")
    parser.add_argument("--outlets", type=str, default="indian_express",
                        help="Comma-separated outlet names (default: indian_express)")
    args = parser.parse_args()

    year = args.year
    if year < 2010 or year > 2026:
        logger.error(f"Year {year} out of range (2010-2026)")
        sys.exit(1)

    outlet_names = [o.strip() for o in args.outlets.split(",")]
    outlets = {k: v for k, v in OUTLETS.items() if k in outlet_names}
    if not outlets:
        logger.error(f"No valid outlets found. Available: {', '.join(OUTLETS.keys())}")
        sys.exit(1)

    logger.info(f"Scraping year {year} for {len(outlets)} outlets: {', '.join(outlets.keys())}")

    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0
    for outlet_name, outlet_config in outlets.items():
        try:
            new = scrape_outlet_year(conn, session, outlet_name, outlet_config, year)
            total_new += new
        except Exception as e:
            logger.error(f"[{outlet_name}] Failed: {e}")

    logger.info(f"\n=== Year {year} Complete ===")
    logger.info(f"Total new articles: {total_new}")

    # Print DB stats for this year
    row = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE SUBSTR(published_date, 1, 4) = ?",
        (str(year),),
    ).fetchone()
    logger.info(f"Total articles for {year} in DB: {row[0]}")

    conn.close()


if __name__ == "__main__":
    main()
