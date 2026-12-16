#!/usr/bin/env python3
"""Direct scraper for Indian news outlets.

Usage: python scrape_outlet_direct.py <outlet_name> [--pages N]

Scrapes articles directly from news websites using their section pages
and RSS feeds. Works when Wayback Machine is unavailable.
"""

import sys
import time
import logging
import sqlite3
import hashlib
import json
import argparse
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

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
RATE_LIMIT = 2

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}


# Outlet configurations
OUTLETS = {
    "the_hindu": {
        "outlet_id": 2,
        "base_url": "https://www.thehindu.com",
        "rss_feeds": [
            "https://www.thehindu.com/feeder/default.rss",
        ],
        "sections": [
            "/news/national/", "/news/international/", "/news/states/",
            "/opinion/", "/editorial/", "/business/",
            "/sci-tech/", "/society/", "/education/",
        ],
        "link_pattern": r"article\d+\.ece",
    },
    "indian_express": {
        "outlet_id": 3,
        "base_url": "https://indianexpress.com",
        "rss_feeds": [
            "https://indianexpress.com/feed/",
        ],
        "sections": [
            "/section/india/", "/section/world/", "/section/business/",
            "/section/opinion/", "/section/express-network/",
            "/section/technology/", "/section/sports/",
        ],
        "link_pattern": r"/article/",
    },
    "times_of_india": {
        "outlet_id": 1,
        "base_url": "https://timesofindia.indiatimes.com",
        "rss_feeds": [
            "https://timesofindia.indiatimes.com/rssfeedstopstories.cms",
            "https://timesofindia.indiatimes.com/rssfeeds/296589292.cms",
        ],
        "sections": [
            "/india", "/world", "/business", "/sports",
            "/opinion", "/city",
        ],
        "link_pattern": r"/\d+\.cms",
    },
    "ndtv": {
        "outlet_id": 7,
        "base_url": "https://www.ndtv.com",
        "rss_feeds": [
            "https://feeds.feedburner.com/ndtvnews-top-stories",
            "https://feeds.feedburner.com/ndtvnews-india-news",
        ],
        "sections": [
            "/india-news", "/world-news", "/business",
            "/opinion", "/south",
        ],
        "link_pattern": r"/\d+\.story",
    },
    "hindustan_times": {
        "outlet_id": 4,
        "base_url": "https://www.hindustantimes.com",
        "rss_feeds": [
            "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml",
        ],
        "sections": [
            "/india-news/", "/world-news/", "/business/",
            "/opinion/", "/sports/",
        ],
        "link_pattern": r"\.html$",
    },
    "the_wire": {
        "outlet_id": 13,
        "base_url": "https://thewire.in",
        "rss_feeds": [
            "https://thewire.in/feed",
        ],
        "sections": [
            "/politics", "/external-affairs", "/economy",
            "/science", "/health", "/education",
        ],
        "link_pattern": r"/\d+/",
    },
    "scroll": {
        "outlet_id": 14,
        "base_url": "https://scroll.in",
        "rss_feeds": [
            "https://scroll.in/feed",
        ],
        "sections": [
            "/article/", "/latest/",
        ],
        "link_pattern": r"/article/\d+",
    },
    "republic": {
        "outlet_id": 9,
        "base_url": "https://www.republicworld.com",
        "rss_feeds": [],
        "sections": [
            "/india-news/", "/world-news/", "/politics/",
        ],
        "link_pattern": r"/.*-\d+\.html",
    },
    "india_today": {
        "outlet_id": 8,
        "base_url": "https://www.indiatoday.in",
        "rss_feeds": [
            "https://www.indiatoday.in/rss/home",
        ],
        "sections": [
            "/india/", "/world/", "/business/",
        ],
        "link_pattern": r"/\d{4}/\d{2}/\d{2}/",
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
    article.setdefault("collection_date", datetime.now(timezone.utc).isoformat())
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
    url_lower = url.lower()
    if "/opinion" in url_lower or "/editorial" in url_lower:
        result["article_type"] = "opinion"
    elif "/analysis" in url_lower:
        result["article_type"] = "analysis"
    elif "/interview" in url_lower:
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
    """Extract article links from a page."""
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
                href = urljoin(base_url, href)
            if base_url in href and re.search(link_pattern, href):
                href = href.split("?")[0].split("#")[0]
                links.add(href)
        return list(links)
    except Exception as e:
        logger.debug(f"Error fetching {url}: {e}")
        return []


def scrape_rss_feeds(conn, session, outlet_name, config):
    """Scrape articles from RSS feeds."""
    outlet_id = config["outlet_id"]
    base_url = config["base_url"]
    rss_feeds = config.get("rss_feeds", [])

    if not rss_feeds:
        return 0

    new_count = 0
    for feed_url in rss_feeds:
        logger.info(f"[{outlet_name}] RSS: {feed_url}")
        try:
            time.sleep(RATE_LIMIT)
            resp = session.get(feed_url, timeout=20)
            if resp.status_code != 200:
                logger.warning(f"[{outlet_name}] RSS returned {resp.status_code}")
                continue

            feed = feedparser.parse(resp.text)
            logger.info(f"[{outlet_name}] RSS: {len(feed.entries)} entries")

            for entry in feed.entries:
                link = entry.get("link", "").split("#")[0]
                if not link:
                    continue

                if article_exists(conn, link, outlet_id):
                    continue

                # Try to fetch full article
                try:
                    time.sleep(RATE_LIMIT)
                    resp = session.get(link, timeout=30)
                    if resp.status_code != 200:
                        continue

                    extracted = extract_article(resp.text, link)
                    if not extracted:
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
                        "source_type": "rss",
                    }

                    aid = insert_article(conn, article_data)
                    if aid:
                        new_count += 1
                        if new_count % 10 == 0:
                            logger.info(f"[{outlet_name}] RSS: {new_count} new articles")

                except Exception as e:
                    logger.debug(f"[{outlet_name}] RSS article error: {e}")

        except Exception as e:
            logger.error(f"[{outlet_name}] RSS feed error: {e}")

    return new_count


def scrape_section_pages(conn, session, outlet_name, config, max_pages=20):
    """Scrape articles from section pages."""
    outlet_id = config["outlet_id"]
    base_url = config["base_url"]
    sections = config.get("sections", [])
    link_pattern = config.get("link_pattern", r"/article/")

    new_count = 0
    for section in sections:
        logger.info(f"[{outlet_name}] Section: {section}")
        section_new = 0

        for page in range(1, max_pages + 1):
            if page == 1:
                url = f"{base_url}{section}"
            else:
                url = f"{base_url}{section}{page}"

            links = get_links_from_page(session, url, base_url, link_pattern)
            if not links:
                break

            for link in links[:50]:  # Limit per page to avoid long runs
                if article_exists(conn, link, outlet_id):
                    continue

                try:
                    time.sleep(RATE_LIMIT)
                    resp = session.get(link, timeout=30)
                    if resp.status_code != 200:
                        continue

                    extracted = extract_article(resp.text, link)
                    if not extracted:
                        continue

                    article_data = {
                        "canonical_url": link,
                        "outlet_id": outlet_id,
                        "title": extracted.get("title"),
                        "author": extracted.get("author"),
                        "published_date": extracted.get("published_date"),
                        "section": section.strip("/").split("/")[0],
                        "article_type": extracted.get("article_type", "news"),
                        "body_text": extracted.get("body_text"),
                        "body_html": resp.text,
                        "language": extracted.get("language", "en"),
                        "source_type": "direct_scrape",
                    }

                    aid = insert_article(conn, article_data)
                    if aid:
                        new_count += 1
                        section_new += 1
                        if new_count % 10 == 0:
                            logger.info(f"[{outlet_name}] Sections: {new_count} new articles")

                except Exception as e:
                    logger.debug(f"[{outlet_name}] Article error: {e}")

        logger.info(f"[{outlet_name}] Section {section}: {section_new} new")

    return new_count


def main():
    parser = argparse.ArgumentParser(description="Scrape articles from a news outlet")
    parser.add_argument("outlet", type=str, help=f"Outlet name: {', '.join(OUTLETS.keys())}")
    parser.add_argument("--pages", type=int, default=20, help="Max pages per section")
    parser.add_argument("--rss-only", action="store_true", help="Only scrape RSS feeds")
    args = parser.parse_args()

    outlet_name = args.outlet.lower().replace(" ", "_").replace("-", "_")
    if outlet_name not in OUTLETS:
        logger.error(f"Unknown outlet: {args.outlet}")
        logger.error(f"Available: {', '.join(OUTLETS.keys())}")
        sys.exit(1)

    config = OUTLETS[outlet_name]
    logger.info(f"Starting scraper for {outlet_name} (outlet_id={config['outlet_id']})")

    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    # Current count
    row = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (config["outlet_id"],)
    ).fetchone()
    logger.info(f"Current {outlet_name} articles in DB: {row[0]}")

    total_new = 0

    # Phase 1: RSS feeds
    new = scrape_rss_feeds(conn, session, outlet_name, config)
    total_new += new
    logger.info(f"[{outlet_name}] RSS complete: {new} new articles")

    # Phase 2: Section pages (unless rss-only)
    if not args.rss_only:
        new = scrape_section_pages(conn, session, outlet_name, config, max_pages=args.pages)
        total_new += new
        logger.info(f"[{outlet_name}] Sections complete: {new} new articles")

    # Final stats
    row = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (config["outlet_id"],)
    ).fetchone()
    logger.info(f"\n=== {outlet_name} Complete ===")
    logger.info(f"New articles added: {total_new}")
    logger.info(f"Total in DB: {row[0]}")

    conn.close()


if __name__ == "__main__":
    main()
