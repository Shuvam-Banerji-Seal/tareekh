"""NDTV scraper using RSS feeds (direct scraping is blocked by NDTV)."""

import sys
import time
import logging
import sqlite3
import hashlib
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
import feedparser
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
    for attempt in range(3):
        try:
            row = conn.execute(
                "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
                (url, outlet_id)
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
                (content_hash,)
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
    if body:
        article["content_hash"] = compute_hash(body)
        if hash_exists(conn, article["content_hash"]):
            return None
        article["word_count"] = len(body.split())
    article.setdefault("collection_date", datetime.now().isoformat())
    article.setdefault("is_complete", 1)
    article.setdefault("published_date_precision", "exact")
    article.setdefault("source_type", "rss")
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


def extract_article_from_url(url, session):
    """Try to fetch and extract a full article from a URL."""
    time.sleep(2.5)
    try:
        resp = session.get(url, headers=HEADERS, timeout=30)
        if resp.status_code != 200:
            return None
        html = resp.text

        result = {}
        metadata = trafilatura.extract(
            html, output_format="json", url=url, include_comments=False,
            include_tables=True, include_links=False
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

        if "/opinion" in url or "/editorial" in url:
            result["article_type"] = "opinion"
        else:
            result["article_type"] = "news"

        try:
            from langdetect import detect
            result["language"] = detect(result["body_text"][:1000])
        except Exception:
            result["language"] = "en"

        result["body_html"] = html
        return result
    except Exception as e:
        logger.warning(f"Extract error for {url}: {e}")
        return None


def resolve_google_news_url(gn_url, session):
    """Try to resolve a Google News redirect URL to the actual article URL."""
    try:
        time.sleep(1)
        resp = session.get(gn_url, headers=HEADERS, timeout=15, allow_redirects=True)
        # Check if we ended up at the actual article
        if "news.google.com" not in resp.url:
            return resp.url
        # Try to find the actual URL in the page
        soup = BeautifulSoup(resp.text, "lxml")
        # Look for canonical URL or redirect
        canonical = soup.find("link", rel="canonical")
        if canonical and canonical.get("href") and "news.google.com" not in canonical["href"]:
            return canonical["href"]
        # Look for data-n-au attribute (Google News article URL)
        for tag in soup.find_all(attrs={"data-n-au": True}):
            return tag["data-n-au"]
        # Look for href patterns with actual URLs
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "ndtv.com" in href and "/article" in href:
                return href
        # Look for redirect in JavaScript
        for script in soup.find_all("script"):
            if script.string:
                match = re.search(r'window\.location\s*=\s*["\']([^"\']+)["\']', script.string)
                if match:
                    return match.group(1)
    except Exception as e:
        logger.debug(f"Resolve error for {gn_url}: {e}")
    return None


def scrape_ndtv_via_rss(conn):
    """Scrape NDTV articles via RSS feeds."""
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'ndtv'").fetchone()[0]
    session = requests.Session()

    # NDTV RSS feeds via FeedBurner
    rss_feeds = [
        ("https://feeds.feedburner.com/ndtvnews-top-stories", "top-stories"),
        ("https://feeds.feedburner.com/ndtvnews-india-news", "india-news"),
        ("https://feeds.feedburner.com/ndtvnews-world-news", "world-news"),
    ]

    # Additional NDTV topic-specific feeds
    topic_feeds = [
        ("https://feeds.feedburner.com/ndtvnews-ndtv-specials", "specials"),
        ("https://feeds.feedburner.com/ndtvnews-trending-news", "trending"),
    ]

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    # Process direct NDTV RSS feeds
    for feed_url, section in rss_feeds:
        logger.info(f"[NDTV RSS] Fetching {section}")
        try:
            time.sleep(2)
            resp = session.get(feed_url, headers=HEADERS, timeout=15)
            if resp.status_code != 200:
                logger.warning(f"[NDTV RSS] {section} returned {resp.status_code}")
                continue

            feed = feedparser.parse(resp.text)
            logger.info(f"[NDTV RSS] {section}: {len(feed.entries)} entries")

            for entry in feed.entries:
                stats["found"] += 1
                link = entry.get("link", "").split("#")[0]  # Remove fragment
                if not link:
                    continue

                if article_exists(conn, link, outlet_id):
                    stats["dup"] += 1
                    continue

                # Try to fetch the full article
                extracted = extract_article_from_url(link, session)
                if not extracted:
                    # Fall back to RSS content
                    content = ""
                    if hasattr(entry, "content") and entry.content:
                        content = entry.content[0].value
                    elif hasattr(entry, "summary"):
                        content = entry.summary
                    elif hasattr(entry, "description"):
                        content = entry.description

                    if not content or len(content) < 100:
                        stats["err"] += 1
                        continue

                    extracted = {
                        "title": entry.get("title", ""),
                        "body_text": content,
                        "published_date": entry.get("published", "")[:10] if entry.get("published") else None,
                        "article_type": "news",
                        "language": "en",
                    }

                article_data = {
                    "canonical_url": link,
                    "outlet_id": outlet_id,
                    "title": extracted.get("title"),
                    "author": extracted.get("author"),
                    "published_date": extracted.get("published_date"),
                    "section": section,
                    "article_type": extracted.get("article_type", "news"),
                    "body_text": extracted.get("body_text"),
                    "body_html": extracted.get("body_html"),
                    "language": extracted.get("language", "en"),
                    "source_type": "rss",
                }

                aid = insert_article(conn, article_data)
                if aid:
                    stats["new"] += 1
                    if stats["new"] % 10 == 0:
                        logger.info(f"[NDTV RSS] Progress: {stats['new']} new articles")
                else:
                    stats["dup"] += 1

        except Exception as e:
            logger.error(f"[NDTV RSS] Error processing {section}: {e}")

    # Process additional NDTV topic feeds
    for feed_url, section in topic_feeds:
        logger.info(f"[NDTV Topic] Fetching {section}")
        try:
            time.sleep(2)
            resp = session.get(feed_url, headers=HEADERS, timeout=15)
            if resp.status_code != 200:
                logger.warning(f"[NDTV Topic] {section} returned {resp.status_code}")
                continue

            feed = feedparser.parse(resp.text)
            logger.info(f"[NDTV Topic] {section}: {len(feed.entries)} entries")

            for entry in feed.entries:
                stats["found"] += 1
                link = entry.get("link", "").split("#")[0]
                if not link:
                    continue

                if article_exists(conn, link, outlet_id):
                    stats["dup"] += 1
                    continue

                extracted = extract_article_from_url(link, session)
                if not extracted:
                    # Fall back to RSS content
                    content = ""
                    if hasattr(entry, "content") and entry.content:
                        content = entry.content[0].value
                    elif hasattr(entry, "summary"):
                        content = entry.summary
                    elif hasattr(entry, "description"):
                        content = entry.description

                    if not content or len(content) < 100:
                        stats["err"] += 1
                        continue

                    extracted = {
                        "title": entry.get("title", ""),
                        "body_text": content,
                        "published_date": entry.get("published", "")[:10] if entry.get("published") else None,
                        "article_type": "news",
                        "language": "en",
                    }

                article_data = {
                    "canonical_url": link,
                    "outlet_id": outlet_id,
                    "title": extracted.get("title"),
                    "author": extracted.get("author"),
                    "published_date": extracted.get("published_date"),
                    "section": section,
                    "article_type": extracted.get("article_type", "news"),
                    "body_text": extracted.get("body_text"),
                    "body_html": extracted.get("body_html"),
                    "language": extracted.get("language", "en"),
                    "source_type": "rss",
                }

                aid = insert_article(conn, article_data)
                if aid:
                    stats["new"] += 1
                    if stats["new"] % 10 == 0:
                        logger.info(f"[NDTV Topic] Progress: {stats['new']} new articles")
                else:
                    stats["dup"] += 1

        except Exception as e:
            logger.error(f"[NDTV Topic] Error processing {section}: {e}")

    logger.info(f"[NDTV] Complete: {stats}")
    return stats


if __name__ == "__main__":
    conn = get_db()
    try:
        stats = scrape_ndtv_via_rss(conn)
        print(f"\nNDTV RSS scraping complete: {stats}")

        # Show updated count
        count = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = (SELECT outlet_id FROM outlets WHERE slug = 'ndtv')").fetchone()[0]
        print(f"Total NDTV articles in database: {count}")
    finally:
        conn.close()
