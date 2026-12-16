#!/usr/bin/env python3
"""Scrape full articles from Indian news outlets via direct site access and RSS feeds.

Usage: python scrape_direct.py [--outlets outlet1,outlet2,...] [--max-articles N]

Scrapes section pages and RSS feeds from major Indian news outlets,
extracts full article content, and stores in the SQLite database.
"""

import sys
import time
import logging
import sqlite3
import hashlib
import json
import argparse
import re
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup
import trafilatura
import feedparser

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
    "Accept-Language": "en-US,en;q=0.5",
}


# Outlet configurations with section URLs and RSS feeds
OUTLETS = {
    "the_hindu": {
        "outlet_id": 2,
        "base_url": "https://www.thehindu.com",
        "sections": [
            "/news/national/", "/news/international/", "/news/states/",
            "/opinion/editorial/", "/opinion/columns/", "/opinion/letters/",
            "/business/", "/sport/", "/sci-tech/", "/society/",
        ],
        "rss_feeds": ["https://www.thehindu.com/feeder/default.rss"],
        "link_pattern": r"article\d+\.ece",
    },
    "indian_express": {
        "outlet_id": 3,
        "base_url": "https://indianexpress.com",
        "sections": [
            "/section/india/", "/section/political-pulse/",
            "/section/explained/", "/opinion/",
            "/section/business/", "/section/sports/",
        ],
        "rss_feeds": ["https://indianexpress.com/feed/"],
        "link_pattern": r"/article/[^/]+/\d+/",
    },
    "hindustan_times": {
        "outlet_id": 4,
        "base_url": "https://www.hindustantimes.com",
        "sections": [
            "/india-news/", "/world-news/", "/opinion/",
            "/business/", "/sports/", "/education/",
        ],
        "rss_feeds": ["https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml"],
        "link_pattern": r"/[a-z-]+/story-[^.]+\.html",
    },
    "times_of_india": {
        "outlet_id": 1,
        "base_url": "https://timesofindia.indiatimes.com",
        "sections": [
            "/india", "/world", "/business", "/sports",
            "/opinion", "/city",
        ],
        "rss_feeds": [
            "https://timesofindia.indiatimes.com/rssfeedstopstories.cms",
            "https://timesofindia.indiatimes.com/rssfeeds/296589292.cms",
        ],
        "link_pattern": r"/\d+\.cms",
    },
    "ndtv": {
        "outlet_id": 7,
        "base_url": "https://www.ndtv.com",
        "sections": [
            "/india-news", "/world-news", "/business",
            "/opinion", "/sports",
        ],
        "rss_feeds": [
            "https://feeds.feedburner.com/ndtvnews-top-stories",
            "https://feeds.feedburner.com/ndtvnews-india-news",
        ],
        "link_pattern": r"/[^/]+-\d+",
    },
    "the_quint": {
        "outlet_id": 19,
        "base_url": "https://www.thequint.com",
        "sections": [
            "/news/politics", "/news/india", "/news/world",
            "/opinion", "/news/business",
        ],
        "rss_feeds": ["https://www.thequint.com/feed"],
        "link_pattern": r"/news/[^/]+/[^/]+",
    },
    "firstpost": {
        "outlet_id": 20,
        "base_url": "https://www.firstpost.com",
        "sections": [
            "/category/india", "/category/world",
            "/category/politics", "/category/business",
        ],
        "rss_feeds": ["https://www.firstpost.com/feed"],
        "link_pattern": r"/[^/]+/[^/]+-\d+\.html",
    },
    "alt_news": {
        "outlet_id": 16,
        "base_url": "https://www.altnews.in",
        "sections": ["/archive/"],
        "rss_feeds": ["https://www.altnews.in/feed/"],
        "link_pattern": r"/[^/]+/[^/]+",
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
    elif "/analysis" in url or "/explained" in url:
        result["article_type"] = "analysis"
    elif "/interview" in url:
        result["article_type"] = "interview"
    else:
        result["article_type"] = "news"
    try:
        from langdetect import detect
        result["language"] = detect(result["body_text"][:1000])
    except Exception:
        result["language"] = "en"
    return result


def get_links_from_page(session, url, base_url, link_pattern):
    """Extract article links from a section page."""
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "lxml")
        links = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if not href.startswith("http"):
                href = base_url + href
            if base_url in href and re.search(link_pattern, href):
                href = href.split("?")[0].split("#")[0]
                links.add(href)
        return list(links)
    except Exception as e:
        logger.debug(f"Error fetching {url}: {e}")
        return []


def get_links_from_rss(session, feed_url):
    """Extract article links from an RSS feed."""
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(feed_url, timeout=15)
        if resp.status_code != 200:
            return []
        feed = feedparser.parse(resp.text)
        links = []
        for entry in feed.entries:
            link = entry.get("link", "").split("#")[0]
            if link:
                links.append(link)
        return links
    except Exception as e:
        logger.debug(f"Error fetching RSS {feed_url}: {e}")
        return []


def scrape_outlet(conn, session, outlet_name, outlet_config, max_articles=500):
    """Scrape articles from one outlet."""
    outlet_id = outlet_config["outlet_id"]
    base_url = outlet_config["base_url"]
    sections = outlet_config.get("sections", [])
    rss_feeds = outlet_config.get("rss_feeds", [])
    link_pattern = outlet_config["link_pattern"]

    new_count = 0
    skip_count = 0
    err_count = 0
    all_links = set()

    # Phase 1: Collect links from RSS feeds
    for feed_url in rss_feeds:
        logger.info(f"[{outlet_name}] RSS: {feed_url}")
        links = get_links_from_rss(session, feed_url)
        all_links.update(links)
        logger.info(f"[{outlet_name}] RSS found {len(links)} links")

    # Phase 2: Collect links from section pages
    for section in sections:
        url = f"{base_url}{section}" if not section.startswith("http") else section
        logger.info(f"[{outlet_name}] Section: {section}")
        links = get_links_from_page(session, url, base_url, link_pattern)
        all_links.update(links)
        logger.info(f"[{outlet_name}] Section found {len(links)} links")

    logger.info(f"[{outlet_name}] Total unique links: {len(all_links)}")

    # Phase 3: Fetch and extract articles
    for i, link in enumerate(all_links):
        if new_count >= max_articles:
            logger.info(f"[{outlet_name}] Reached max articles ({max_articles})")
            break

        if article_exists(conn, link, outlet_id):
            skip_count += 1
            continue

        try:
            time.sleep(RATE_LIMIT)
            resp = session.get(link, timeout=30)
            if resp.status_code != 200:
                err_count += 1
                continue

            extracted = extract_article(resp.text, link)
            if not extracted:
                err_count += 1
                continue

            article_data = {
                "canonical_url": link,
                "outlet_id": outlet_id,
                "title": extracted.get("title"),
                "author": extracted.get("author"),
                "published_date": extracted.get("published_date"),
                "article_type": extracted.get("article_type", "news"),
                "body_text": extracted.get("body_text"),
                "body_html": resp.text,
                "language": extracted.get("language", "en"),
                "source_type": "direct_scrape",
            }

            aid = insert_article(conn, article_data)
            if aid:
                new_count += 1
                if new_count % 10 == 0:
                    logger.info(f"[{outlet_name}] {new_count} new articles ({i+1}/{len(all_links)} links)")
            else:
                skip_count += 1

        except Exception as e:
            err_count += 1
            logger.debug(f"[{outlet_name}] Error: {e}")

    logger.info(f"[{outlet_name}] Complete: {new_count} new, {skip_count} skipped, {err_count} errors")
    return new_count


def main():
    parser = argparse.ArgumentParser(description="Scrape articles from Indian news outlets")
    parser.add_argument("--outlets", type=str, default=None,
                        help="Comma-separated outlet names (default: all)")
    parser.add_argument("--max-articles", type=int, default=500,
                        help="Max articles per outlet")
    args = parser.parse_args()

    if args.outlets:
        outlet_names = [o.strip() for o in args.outlets.split(",")]
        outlets = {k: v for k, v in OUTLETS.items() if k in outlet_names}
        if not outlets:
            logger.error(f"No valid outlets found. Available: {', '.join(OUTLETS.keys())}")
            sys.exit(1)
    else:
        outlets = OUTLETS

    logger.info(f"Scraping {len(outlets)} outlets: {', '.join(outlets.keys())}")

    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0
    for outlet_name, outlet_config in outlets.items():
        try:
            new = scrape_outlet(conn, session, outlet_name, outlet_config, args.max_articles)
            total_new += new
        except Exception as e:
            logger.error(f"[{outlet_name}] Failed: {e}")

    logger.info(f"\n=== Scraping Complete ===")
    logger.info(f"Total new articles: {total_new}")

    # Print DB stats
    row = conn.execute("SELECT COUNT(*) FROM articles").fetchone()
    logger.info(f"Total articles in DB: {row[0]}")

    row = conn.execute("SELECT COUNT(*) FROM articles WHERE word_count > 100").fetchone()
    logger.info(f"Articles with >100 words: {row[0]}")

    conn.close()


if __name__ == "__main__":
    main()
