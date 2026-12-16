"""RSS-based scrapers for outlets with JS-rendered sites.
Uses RSS feeds to get article URLs, then fetches full articles.
"""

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
import trafilatura
import feedparser

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "data" / "news.db"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def compute_hash(text):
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
    try:
        cursor = conn.execute(
            f"INSERT INTO articles ({field_names}) VALUES ({placeholders})", values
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
    return result


def fetch(url, session, rate_limit=2.0):
    time.sleep(rate_limit)
    try:
        resp = session.get(url, headers=HEADERS, timeout=30, allow_redirects=True)
        resp.raise_for_status()
        return resp.text
    except Exception as e:
        logger.debug(f"Failed: {url}: {e}")
        return None


def parse_date(date_str):
    """Parse various date formats."""
    if not date_str:
        return None
    # Try feedparser's date parsing
    try:
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(date_str).strftime("%Y-%m-%d")
    except Exception:
        pass
    # Try common formats
    for fmt in ["%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%B %d, %Y", "%d %B %Y"]:
        try:
            return datetime.strptime(date_str[:len(fmt)+5], fmt).strftime("%Y-%m-%d")
        except (ValueError, IndexError):
            continue
    return date_str[:10] if len(date_str) >= 10 else None


# ============================================================
# NDTV RSS SCRAPER
# ============================================================

def scrape_ndtv_rss(conn):
    """Scrape NDTV via RSS feed."""
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'ndtv'").fetchone()[0]
    session = requests.Session()

    rss_feeds = [
        "https://feeds.feedburner.com/ndtvnews-top-stories",
        "https://feeds.feedburner.com/ndtvnews-latest",
        "https://feeds.feedburner.com/NewsSports",
    ]

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    for rss_url in rss_feeds:
        logger.info(f"[NDTV RSS] Fetching {rss_url}")
        feed = feedparser.parse(rss_url)

        for entry in feed.entries:
            stats["found"] += 1
            url = entry.get("link", "").split("#")[0]  # Remove fragment
            if not url:
                continue

            if article_exists(conn, url, outlet_id):
                stats["dup"] += 1
                continue

            # Parse date from RSS
            pub_date = None
            if hasattr(entry, "published"):
                pub_date = parse_date(entry.published)
            elif hasattr(entry, "updated"):
                pub_date = parse_date(entry.updated)

            # Fetch full article
            article_html = fetch(url, session, rate_limit=2.0)
            if not article_html:
                stats["err"] += 1
                continue

            extracted = extract_article(article_html, url)
            if not extracted:
                stats["err"] += 1
                continue

            article_data = {
                "canonical_url": url, "outlet_id": outlet_id,
                "title": extracted.get("title") or entry.get("title"),
                "author": extracted.get("author"),
                "published_date": extracted.get("published_date") or pub_date,
                "article_type": extracted.get("article_type", "news"),
                "body_text": extracted.get("body_text"), "body_html": article_html,
                "language": extracted.get("language", "en"), "source_type": "rss",
            }

            aid = insert_article(conn, article_data)
            if aid:
                stats["new"] += 1
                if stats["new"] % 50 == 0:
                    logger.info(f"[NDTV RSS] Progress: {stats['new']} new articles")
            else:
                stats["dup"] += 1

    logger.info(f"[NDTV RSS] Complete: {stats}")
    return stats


# ============================================================
# HINDUSTAN TIMES RSS SCRAPER
# ============================================================

def scrape_ht_rss(conn):
    """Scrape Hindustan Times via RSS feed."""
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'hindustan_times'").fetchone()[0]
    session = requests.Session()

    rss_feeds = [
        "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml",
        "https://www.hindustantimes.com/feeds/rss/world-news/rssfeed.xml",
        "https://www.hindustantimes.com/feeds/rss/business/rssfeed.xml",
        "https://www.hindustantimes.com/feeds/rss/tech/rssfeed.xml",
    ]

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    for rss_url in rss_feeds:
        logger.info(f"[HT RSS] Fetching {rss_url}")
        feed = feedparser.parse(rss_url)

        for entry in feed.entries:
            stats["found"] += 1
            url = entry.get("link", "").split("#")[0]
            if not url:
                continue

            if article_exists(conn, url, outlet_id):
                stats["dup"] += 1
                continue

            pub_date = None
            if hasattr(entry, "published"):
                pub_date = parse_date(entry.published)

            article_html = fetch(url, session, rate_limit=2.5)
            if not article_html:
                stats["err"] += 1
                continue

            extracted = extract_article(article_html, url)
            if not extracted:
                stats["err"] += 1
                continue

            article_data = {
                "canonical_url": url, "outlet_id": outlet_id,
                "title": extracted.get("title") or entry.get("title"),
                "author": extracted.get("author"),
                "published_date": extracted.get("published_date") or pub_date,
                "article_type": extracted.get("article_type", "news"),
                "body_text": extracted.get("body_text"), "body_html": article_html,
                "language": extracted.get("language", "en"), "source_type": "rss",
            }

            aid = insert_article(conn, article_data)
            if aid:
                stats["new"] += 1
                if stats["new"] % 50 == 0:
                    logger.info(f"[HT RSS] Progress: {stats['new']} new articles")
            else:
                stats["dup"] += 1

    logger.info(f"[HT RSS] Complete: {stats}")
    return stats


# ============================================================
# REPUBLIC WORLD RSS SCRAPER
# ============================================================

def scrape_republic_rss(conn):
    """Scrape Republic World via RSS feed."""
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'republic'").fetchone()[0]
    session = requests.Session()

    # Republic doesn't have a standard RSS, try Google News
    rss_feeds = [
        "https://news.google.com/rss/search?q=site:republicworld.com&hl=en-IN&gl=IN&ceid=IN:en",
    ]

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    for rss_url in rss_feeds:
        logger.info(f"[Republic RSS] Fetching {rss_url}")
        feed = feedparser.parse(rss_url)

        for entry in feed.entries:
            stats["found"] += 1
            url = entry.get("link", "").split("#")[0]
            if not url or "republicworld.com" not in url:
                continue

            if article_exists(conn, url, outlet_id):
                stats["dup"] += 1
                continue

            pub_date = None
            if hasattr(entry, "published"):
                pub_date = parse_date(entry.published)

            article_html = fetch(url, session, rate_limit=2.5)
            if not article_html:
                stats["err"] += 1
                continue

            extracted = extract_article(article_html, url)
            if not extracted:
                stats["err"] += 1
                continue

            article_data = {
                "canonical_url": url, "outlet_id": outlet_id,
                "title": extracted.get("title") or entry.get("title"),
                "author": extracted.get("author"),
                "published_date": extracted.get("published_date") or pub_date,
                "article_type": extracted.get("article_type", "news"),
                "body_text": extracted.get("body_text"), "body_html": article_html,
                "language": extracted.get("language", "en"), "source_type": "rss",
            }

            aid = insert_article(conn, article_data)
            if aid:
                stats["new"] += 1
            else:
                stats["dup"] += 1

    logger.info(f"[Republic RSS] Complete: {stats}")
    return stats


# ============================================================
# TIMES NOW RSS SCRAPER
# ============================================================

def scrape_timesnow_rss(conn):
    """Scrape Times Now via Google News RSS."""
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'times_now'").fetchone()[0]
    session = requests.Session()

    rss_feeds = [
        "https://news.google.com/rss/search?q=site:timesnownews.com&hl=en-IN&gl=IN&ceid=IN:en",
    ]

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    for rss_url in rss_feeds:
        logger.info(f"[TimesNow RSS] Fetching {rss_url}")
        feed = feedparser.parse(rss_url)

        for entry in feed.entries:
            stats["found"] += 1
            url = entry.get("link", "").split("#")[0]
            if not url or "timesnownews.com" not in url:
                continue

            if article_exists(conn, url, outlet_id):
                stats["dup"] += 1
                continue

            pub_date = None
            if hasattr(entry, "published"):
                pub_date = parse_date(entry.published)

            article_html = fetch(url, session, rate_limit=2.5)
            if not article_html:
                stats["err"] += 1
                continue

            extracted = extract_article(article_html, url)
            if not extracted:
                stats["err"] += 1
                continue

            article_data = {
                "canonical_url": url, "outlet_id": outlet_id,
                "title": extracted.get("title") or entry.get("title"),
                "author": extracted.get("author"),
                "published_date": extracted.get("published_date") or pub_date,
                "article_type": extracted.get("article_type", "news"),
                "body_text": extracted.get("body_text"), "body_html": article_html,
                "language": extracted.get("language", "en"), "source_type": "rss",
            }

            aid = insert_article(conn, article_data)
            if aid:
                stats["new"] += 1
            else:
                stats["dup"] += 1

    logger.info(f"[TimesNow RSS] Complete: {stats}")
    return stats


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":
    conn = get_db()
    target = sys.argv[1] if len(sys.argv) > 1 else "all"

    if target == "ndtv" or target == "all":
        scrape_ndtv_rss(conn)

    if target == "ht" or target == "all":
        scrape_ht_rss(conn)

    if target == "republic" or target == "all":
        scrape_republic_rss(conn)

    if target == "timesnow" or target == "all":
        scrape_timesnow_rss(conn)

    # Print stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_outlet = conn.execute(
        """SELECT o.slug, COUNT(a.article_id) as cnt
           FROM outlets o LEFT JOIN articles a ON o.outlet_id = a.outlet_id
           GROUP BY o.outlet_id ORDER BY cnt DESC"""
    ).fetchall()
    logger.info(f"Total articles in DB: {total}")
    for row in by_outlet:
        if row[1] > 0:
            logger.info(f"  {row[0]}: {row[1]}")
    conn.close()
