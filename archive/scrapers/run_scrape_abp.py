"""Scraper for ABP News (abplive.com) articles via direct RSS feeds."""

import sys
import time
import logging
import sqlite3
import hashlib
import re
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup
import trafilatura
import feedparser

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "data" / "news.db"
OUTLET_ID = 12

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

RSS_FEEDS = [
    ("https://www.abplive.com/home/feed", "home"),
    ("https://www.abplive.com/news/india/feed", "india"),
    ("https://www.abplive.com/news/world/feed", "world"),
    ("https://www.abplive.com/states/feed", "states"),
    ("https://www.abplive.com/sports/feed", "sports"),
    ("https://www.abplive.com/business/feed", "business"),
    ("https://www.abplive.com/technology/feed", "technology"),
]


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
    article.setdefault("published_date_precision", "exact")
    article.setdefault("source_type", "direct_scrape")

    fields = [
        "canonical_url", "content_hash", "outlet_id", "published_date",
        "published_date_precision", "title", "subtitle", "author",
        "section", "article_type", "body_text", "body_html",
        "source_type", "collection_date", "wayback_timestamp",
        "language", "word_count", "is_complete", "quality_score",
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


def extract_date_from_url(url):
    """Try to extract a date from URL."""
    match = re.search(r"/(\d{4})-(\d{2})-(\d{2})/", url)
    if match:
        try:
            return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
        except ValueError:
            pass
    return None


def extract_article(html, url):
    """Extract article content using trafilatura + BeautifulSoup."""
    result = {}

    metadata = trafilatura.extract(
        html, output_format="json", url=url,
        include_comments=False, include_tables=True, include_links=False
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

    if not result.get("published_date"):
        result["published_date"] = extract_date_from_url(url)

    try:
        from langdetect import detect
        result["language"] = detect(result["body_text"][:1000])
    except Exception:
        result["language"] = "en"

    return result


def get_urls_from_feed(feed_url, section):
    """Get article URLs from an ABP RSS feed."""
    try:
        feed = feedparser.parse(feed_url)
        urls = []
        for entry in feed.entries:
            url = entry.get("link", "")
            if url and "abplive.com" in url:
                pub_date = ""
                if hasattr(entry, "published_parsed") and entry.published_parsed:
                    try:
                        pub_date = datetime(*entry.published_parsed[:6]).strftime("%Y-%m-%d")
                    except Exception:
                        pass
                urls.append((url, entry.get("title", ""), pub_date, section))
        return urls
    except Exception as e:
        logger.debug(f"Feed error for {feed_url}: {e}")
        return []


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    # Collect article URLs from RSS feeds
    all_articles = {}
    for feed_url, section in RSS_FEEDS:
        logger.info(f"Fetching RSS: {feed_url}")
        articles = get_urls_from_feed(feed_url, section)
        for url, title, pub_date, sec in articles:
            if url not in all_articles:
                all_articles[url] = (title, pub_date, sec)
        logger.info(f"  Found {len(articles)} entries, {len(all_articles)} unique total")

    logger.info(f"Total unique URLs to process: {len(all_articles)}")

    for url, (rss_title, rss_date, rss_section) in all_articles.items():
        stats["found"] += 1

        if article_exists(conn, url, OUTLET_ID):
            stats["dup"] += 1
            continue

        try:
            time.sleep(3)
            resp = session.get(url, timeout=30)
            if resp.status_code != 200:
                stats["err"] += 1
                continue

            extracted = extract_article(resp.text, url)
            if not extracted:
                stats["err"] += 1
                logger.warning(f"Extraction failed for {url}")
                continue

            section = rss_section
            for s in ["national", "world", "business", "sports", "technology", "entertainment", "india", "states"]:
                if f"/{s}/" in url.lower():
                    section = s
                    break

            pub_date = extracted.get("published_date") or rss_date or None

            article_data = {
                "canonical_url": url,
                "outlet_id": OUTLET_ID,
                "title": extracted.get("title") or rss_title,
                "author": extracted.get("author"),
                "published_date": pub_date,
                "published_date_precision": "day",
                "article_type": "news",
                "body_text": extracted.get("body_text"),
                "body_html": resp.text,
                "section": section,
                "language": extracted.get("language", "hi"),
                "source_type": "direct_scrape",
                "is_complete": 1,
            }

            aid = insert_article(conn, article_data)
            if aid:
                stats["new"] += 1
                if stats["new"] % 10 == 0:
                    logger.info(f"Progress: {stats['new']} new articles")
            else:
                stats["dup"] += 1

        except Exception as e:
            stats["err"] += 1
            logger.error(f"Fetch error for {url}: {e}")

    logger.info(f"Complete. Stats: {stats}")
    conn.close()
    return stats


if __name__ == "__main__":
    main()
