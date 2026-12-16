"""Optimized Times of India scraper - RSS feeds + section page pagination."""

import sqlite3
import time
import logging
import re
import gc

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("toi_opt")

DB = "data/news.db"
RATE_LIMIT = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

RSS_FEEDS = [
    ("https://timesofindia.indiatimes.com/rssfeedstopstories.cms", "top"),
    ("https://timesofindia.indiatimes.com/rssfeeds/1898055.cms", "india"),
    ("https://timesofindia.indiatimes.com/rssfeeds/1898056.cms", "world"),
    ("https://timesofindia.indiatimes.com/rssfeeds/1898057.cms", "business"),
    ("https://timesofindia.indiatimes.com/rssfeeds/1898058.cms", "sports"),
    ("https://timesofindia.indiatimes.com/rssfeeds/1898059.cms", "opinion"),
    ("https://timesofindia.indiatimes.com/rssfeeds/1898060.cms", "entertainment"),
    ("https://timesofindia.indiatimes.com/rssfeeds/1898061.cms", "technology"),
    ("https://timesofindia.indiatimes.com/rssfeeds/1898062.cms", "lifestyle"),
]

SECTIONS = [
    "/india", "/world", "/business", "/sports", "/opinion",
    "/entertainment", "/technology", "/lifestyle", "/elections",
    "/city", "/environment",
]


def extract_article(session, url):
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < 500:
            return None
        meta = extract_metadata(html, default_url=url)
        return {
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
            "body_text": body,
        }
    except Exception as e:
        logger.debug(f"Error: {e}")
        return None


def insert_article(conn, url, outlet_id, data):
    if not data or not data.get("body_text") or len(data["body_text"]) < 500:
        return False
    try:
        existing = conn.execute(
            "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
            (url, outlet_id)
        ).fetchone()
        if existing:
            return False
        wc = len(data["body_text"].split())
        conn.execute(
            "INSERT INTO articles (canonical_url, outlet_id, title, author, published_date, body_text, word_count, source_type, is_complete) VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1)",
            (url, outlet_id, data.get("title"), data.get("author"),
             data.get("date"), data["body_text"], wc)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_rss(conn, session, outlet_id):
    total = 0
    for feed_url, name in RSS_FEEDS:
        logger.info(f"RSS {name}: {feed_url}")
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                url = entry.get("link")
                if not url or "timesofindia.indiatimes.com" not in url:
                    continue
                # Check RSS content first
                body = None
                if hasattr(entry, 'content') and entry.content:
                    body = entry.content[0].value
                if body and len(body) >= 500:
                    data = {
                        "title": entry.get("title"),
                        "author": entry.get("author"),
                        "date": entry.get("published"),
                        "body_text": body,
                    }
                    if insert_article(conn, url, outlet_id, data):
                        total += 1
                        logger.info(f"  RSS +1 {data.get('title', '')[:60]}")
                else:
                    data = extract_article(session, url)
                    if insert_article(conn, url, outlet_id, data):
                        total += 1
                        logger.info(f"  +1 {data.get('title', '')[:60]}")
        except Exception as e:
            logger.warning(f"RSS error: {e}")
    logger.info(f"RSS total: +{total}")
    return total


def scrape_sections(conn, session, outlet_id):
    total = 0
    for section in SECTIONS:
        logger.info(f"Section: {section}")
        for page in range(1, 501):
            url = f"https://timesofindia.indiatimes.com{section}?page={page}"
            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(url, timeout=20, allow_redirects=True)
                if resp.status_code != 200:
                    break
                # Extract article links
                links = re.findall(r'href="(https://timesofindia\.indiatimes\.com/[^"]+articleshow/\d+\.cms)"', resp.text)
                if not links:
                    break
                for link in links[:50]:
                    data = extract_article(session, link)
                    if insert_article(conn, link, outlet_id, data):
                        total += 1
                        logger.info(f"  +1 {data.get('title', '')[:60]}")
                logger.info(f"  [{section}] p{page}: +{total} total")
            except Exception as e:
                logger.warning(f"Error: {e}")
                break
            gc.collect()
    return total


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'toi'").fetchone()
    if not outlet_id:
        logger.error("TOI outlet not found")
        return
    outlet_id = outlet_id[0]

    session = requests.Session()
    session.headers.update(HEADERS)

    # Phase 1: RSS feeds
    logger.info("=== Phase 1: RSS Feeds ===")
    rss_total = scrape_rss(conn, session, outlet_id)

    # Phase 2: Section page pagination
    logger.info("=== Phase 2: Section Pages ===")
    sec_total = scrape_sections(conn, session, outlet_id)

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"\nDONE: +{rss_total} RSS + {sec_total} section = +{rss_total + sec_total} new. Total TOI: {total}")
    conn.close()


if __name__ == "__main__":
    main()
