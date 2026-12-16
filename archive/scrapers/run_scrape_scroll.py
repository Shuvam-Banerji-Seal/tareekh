"""Standalone scraper for Scroll.in articles (2014-2026)."""

import sys
import time
import logging
import sqlite3
import hashlib
import json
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


def fetch(url, session, rate_limit=3.0):
    time.sleep(rate_limit)
    try:
        resp = session.get(url, headers=HEADERS, timeout=30)
        if resp.status_code == 200:
            return resp.text
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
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
    if "/opinion" in url or "/editorial" in url:
        result["article_type"] = "opinion"
    else:
        result["article_type"] = "news"
    try:
        from langdetect import detect
        result["language"] = detect(result["body_text"][:1000])
    except Exception:
        result["language"] = "en"
    return result


def insert_article(conn, article):
    if article_exists(conn, article["canonical_url"], article["outlet_id"]):
        return None
    body = article.get("body_text", "")
    if body:
        article["content_hash"] = compute_hash(body)
        article["word_count"] = len(body.split())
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
    try:
        cursor = conn.execute(
            f"INSERT INTO articles ({field_names}) VALUES ({placeholders})", values
        )
        conn.commit()
        return cursor.lastrowid
    except sqlite3.IntegrityError:
        return None


def scrape_scroll(conn, start_page=1, max_pages=200):
    """Scrape Scroll.in articles."""
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'scroll'").fetchone()[0]
    session = requests.Session()

    sections = [
        "politics", "economy", "technology", "environment",
        "culture", "sports", "national", "world",
    ]

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    for section in sections:
        page = start_page
        stale = 0
        while page <= max_pages and stale < 3:
            url = f"https://scroll.in/topic/{section}?page={page}"
            logger.info(f"[Scroll] {section} page {page}")

            html = fetch(url, session, rate_limit=2.0)
            if not html:
                break

            soup = BeautifulSoup(html, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "scroll.in/article/" in href or "scroll.in/long-reads/" in href:
                    full = href if href.startswith("http") else urljoin("https://scroll.in", href)
                    if full not in links:
                        links.append(full)

            if not links:
                break

            found_new = False
            for link in links:
                stats["found"] += 1
                if article_exists(conn, link, outlet_id):
                    stats["dup"] += 1
                    continue

                article_html = fetch(link, session, rate_limit=2.0)
                if not article_html:
                    stats["err"] += 1
                    continue

                extracted = extract_article(article_html, link)
                if not extracted:
                    stats["err"] += 1
                    continue

                article_data = {
                    "canonical_url": link,
                    "outlet_id": outlet_id,
                    "title": extracted.get("title"),
                    "author": extracted.get("author"),
                    "published_date": extracted.get("published_date"),
                    "article_type": extracted.get("article_type", "news"),
                    "body_text": extracted.get("body_text"),
                    "body_html": article_html,
                    "language": extracted.get("language", "en"),
                    "source_type": "direct_scrape",
                }

                aid = insert_article(conn, article_data)
                if aid:
                    stats["new"] += 1
                    found_new = True
                    if stats["new"] % 50 == 0:
                        logger.info(f"[Scroll] Progress: {stats['new']} new articles")
                else:
                    stats["dup"] += 1

            if not found_new:
                stale += 1
            else:
                stale = 0
            page += 1

    logger.info(f"[Scroll] Complete: {stats}")
    return stats


if __name__ == "__main__":
    conn = get_db()
    stats = scrape_scroll(conn)
    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=(SELECT outlet_id FROM outlets WHERE slug='scroll')").fetchone()[0]
    logger.info(f"Total Scroll articles in DB: {total}")
    conn.close()
