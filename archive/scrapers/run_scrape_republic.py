#!/usr/bin/env python3
"""Scrape Republic World (republicworld.com) articles into the database."""

import sqlite3
import time
import logging
import hashlib
import re
from datetime import datetime

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
BASE_URL = "https://www.republicworld.com"
OUTLET_ID = 9  # republic
SECTIONS = ["/india-news", "/world-news", "/politics", "/business", "/sports"]
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"}
RATE_LIMIT = 3


def compute_hash(text):
    normalized = re.sub(r"\s+", " ", text.strip().lower())
    return hashlib.sha256(normalized.encode()).hexdigest()


def url_exists(conn, url):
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


def insert_article(conn, data):
    if url_exists(conn, data["canonical_url"]):
        return None
    body = data.get("body_text", "")
    if body:
        ch = compute_hash(body)
        if hash_exists(conn, ch):
            return None
        data["content_hash"] = ch
        data["word_count"] = len(body.split())
    data.setdefault("collection_date", datetime.utcnow().strftime("%Y-%m-%d"))
    data.setdefault("is_complete", 1)
    data.setdefault("source_type", "direct_scrape")
    data.setdefault("language", "en")
    data.setdefault("article_type", "news")
    data.setdefault("published_date_precision", "day")

    fields = [
        "canonical_url", "content_hash", "outlet_id", "published_date",
        "published_date_precision", "title", "subtitle", "author",
        "section", "article_type", "body_text", "body_html",
        "source_type", "collection_date", "wayback_timestamp",
        "language", "word_count", "is_complete", "quality_score",
    ]
    values = [data.get(f) for f in fields]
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
    """Extract article data from HTML using trafilatura + BeautifulSoup."""
    result = {}
    metadata = trafilatura.extract(
        html, output_format="json", url=url, include_comments=False,
        include_tables=True, include_links=False,
    )
    if metadata:
        import json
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
            include_links=False, url=url,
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

    # Fallback: extract date from Republic URL pattern (YYYY-MM-DD)
    if not result.get("published_date"):
        m = re.search(r"(\d{4}-\d{2}-\d{2})", url)
        if m:
            result["published_date"] = m.group(1)

    return result


def get_article_links(session, section_path, page=1):
    """Get article links from a section listing page."""
    url = f"{BASE_URL}{section_path}"
    if page > 1:
        url = f"{url}/page/{page}"

    try:
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "lxml")
        links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if href.startswith("/"):
                href = BASE_URL + href
            if BASE_URL in href and href not in links:
                # Republic article URLs typically have a slug pattern
                if re.search(r"/\w[\w-]+/\w[\w-]+-\d{5,}", href):
                    links.append(href)
        return links
    except Exception as e:
        logger.debug(f"Error fetching {url}: {e}")
        return []


def scrape_section(session, conn, section_path, stats):
    """Scrape all articles from a section."""
    page = 1
    empty_pages = 0
    max_pages = 100

    while page <= max_pages:
        logger.info(f"  {section_path} page {page}")
        links = get_article_links(session, section_path, page)

        if not links:
            empty_pages += 1
            if empty_pages >= 3:
                break
            page += 1
            continue

        empty_pages = 0

        for link in links:
            if url_exists(conn, link):
                stats["dup"] += 1
                continue

            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(link, timeout=30)
                if resp.status_code != 200:
                    stats["err"] += 1
                    continue

                extracted = extract_article(resp.text, link)
                if not extracted:
                    stats["err"] += 1
                    continue

                article_data = {
                    "canonical_url": link,
                    "outlet_id": OUTLET_ID,
                    "title": extracted.get("title"),
                    "author": extracted.get("author"),
                    "published_date": extracted.get("published_date"),
                    "section": section_path.lstrip("/"),
                    "article_type": "news",
                    "body_text": extracted.get("body_text"),
                    "body_html": resp.text,
                    "language": "en",
                }

                aid = insert_article(conn, article_data)
                if aid:
                    stats["new"] += 1
                    if stats["new"] % 10 == 0:
                        logger.info(f"  Progress: {stats['new']} new articles")
                else:
                    stats["dup"] += 1

            except Exception as e:
                stats["err"] += 1
                logger.debug(f"Error scraping {link}: {e}")

        page += 1

    return stats


def main():
    conn = sqlite3.connect(DB_PATH)
    session = requests.Session()
    session.headers.update(HEADERS)

    stats = {"new": 0, "dup": 0, "err": 0}

    for section in SECTIONS:
        logger.info(f"Scraping section: {section}")
        scrape_section(session, conn, section, stats)

    logger.info(f"Complete: {stats}")
    conn.close()


if __name__ == "__main__":
    main()
