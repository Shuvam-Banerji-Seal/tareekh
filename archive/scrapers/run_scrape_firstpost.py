"""Standalone scraper for Firstpost (firstpost.com) articles."""

import sys
import time
import logging
import sqlite3
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "data" / "news.db"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

OUTLET_ID = 20
BASE_URL = "https://www.firstpost.com"
SECTIONS = ["/india", "/world", "/business", "/sports", "/opinion", "/entertainment", "/health", "/tech", "/explainers"]


def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def compute_hash(text: str) -> str:
    normalized = " ".join(text.lower().split())
    return hashlib.sha256(normalized.encode()).hexdigest()


def article_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, OUTLET_ID)
    ).fetchone()
    return row is not None


def hash_exists(conn, content_hash):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE content_hash = ?",
        (content_hash,)
    ).fetchone()
    return row is not None


def insert_article(conn, article):
    if article_exists(conn, article["canonical_url"]):
        return None

    body = article.get("body_text", "")
    if body:
        article["content_hash"] = compute_hash(body)
        if hash_exists(conn, article["content_hash"]):
            return None
        article["word_count"] = len(body.split())

    article.setdefault("collection_date", datetime.utcnow().isoformat())
    article.setdefault("is_complete", 1)
    article.setdefault("published_date_precision", "exact")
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
            f"INSERT INTO articles ({field_names}) VALUES ({placeholders})",
            values
        )
        conn.commit()
        return cursor.lastrowid
    except sqlite3.IntegrityError:
        return None


def extract_article(html, url):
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

    if not result.get("title"):
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            result["title"] = og["content"].strip()
        else:
            h1 = soup.find("h1")
            if h1:
                result["title"] = h1.get_text(strip=True)

    if not result.get("author"):
        soup = BeautifulSoup(html, "lxml")
        for meta_name in ["author", "article:author"]:
            meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if meta and meta.get("content"):
                result["author"] = meta["content"].strip()
                break

    if not result.get("published_date"):
        soup = BeautifulSoup(html, "lxml")
        for meta_name in ["article:published_time", "datePublished"]:
            meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
            if meta and meta.get("content"):
                result["published_date"] = meta["content"][:10]
                break

    if "/opinion" in url:
        result["article_type"] = "opinion"
    else:
        result["article_type"] = "news"

    return result


def get_article_links(session, section_path, page=1):
    """Get article links from a section page."""
    if page == 1:
        url = f"{BASE_URL}{section_path}"
    else:
        url = f"{BASE_URL}{section_path}/page-{page}/"
    try:
        resp = session.get(url, timeout=30, headers=HEADERS)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "lxml")
        links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            full_url = urljoin(BASE_URL, href)
            # Firstpost article URLs have numeric IDs before .html
            if re.search(r'-\d{5,}\.html', full_url) and '/page-' not in full_url:
                if full_url not in links:
                    links.append(full_url)
        return links
    except Exception as e:
        logger.debug(f"Error fetching {url}: {e}")
        return []


def scrape_section(conn, session, section_path):
    """Scrape all articles from a section."""
    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}
    page = 1
    max_pages = 500  # safety limit

    while page <= max_pages:
        logger.info(f"Fetching {section_path} page {page}")
        links = get_article_links(session, section_path, page)
        if not links:
            break

        for url in links:
            stats["found"] += 1

            if article_exists(conn, url):
                stats["dup"] += 1
                continue

            try:
                time.sleep(3)
                resp = session.get(url, timeout=30, headers=HEADERS)
                if resp.status_code != 200:
                    stats["err"] += 1
                    continue

                extracted = extract_article(resp.text, url)
                if not extracted:
                    stats["err"] += 1
                    continue

                article_data = {
                    "canonical_url": url,
                    "outlet_id": OUTLET_ID,
                    "title": extracted.get("title"),
                    "author": extracted.get("author"),
                    "published_date": extracted.get("published_date"),
                    "published_date_precision": "exact" if extracted.get("published_date") else "day",
                    "article_type": extracted.get("article_type", "news"),
                    "section": section_path.lstrip("/"),
                    "body_text": extracted.get("body_text"),
                    "body_html": resp.text,
                    "language": "en",
                    "source_type": "direct_scrape",
                }

                aid = insert_article(conn, article_data)
                if aid:
                    stats["new"] += 1
                    if stats["new"] % 20 == 0:
                        logger.info(f"[Firstpost/{section_path}] Progress: {stats['new']} new articles")
                else:
                    stats["dup"] += 1

            except Exception as e:
                stats["err"] += 1
                logger.debug(f"Error fetching {url}: {e}")

        page += 1

    return stats


def main():
    conn = get_db()
    session = requests.Session()

    total_stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    for section in SECTIONS:
        logger.info(f"Starting section: {section}")
        stats = scrape_section(conn, session, section)
        for k in total_stats:
            total_stats[k] += stats[k]
        logger.info(f"[Firstpost/{section}] Done: {stats}")

    logger.info(f"[Firstpost] TOTAL: {total_stats}")

    # Print overall DB stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_outlet = conn.execute(
        """SELECT o.slug, COUNT(a.article_id) as cnt
           FROM outlets o LEFT JOIN articles a ON o.outlet_id = a.outlet_id
           WHERE a.article_id IS NOT NULL
           GROUP BY o.outlet_id ORDER BY cnt DESC"""
    ).fetchall()
    logger.info(f"Total articles in DB: {total}")
    for row in by_outlet:
        if row[1] > 0:
            logger.info(f"  {row[0]}: {row[1]}")

    conn.close()


if __name__ == "__main__":
    main()
