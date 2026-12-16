"""NDTV sitemap-based scraper for maximum coverage."""

import sqlite3
import time
import logging
import re
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}

BASE = "https://www.ndtv.com"


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", ("ndtv",)).fetchone()
    return row[0] if row else None


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, outlet_id)
    ).fetchone()
    return row is not None


def insert_article(conn, outlet_id, url, title, author, body_text, published_date, word_count):
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
               published_date, published_date_precision, word_count, is_complete, source_type,
               language, article_type, collection_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))""",
            (url, outlet_id, title, author, body_text, published_date,
             "day" if published_date else None, word_count, 1, "direct_scrape", "en", "news"),
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def extract_article(session, url):
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < MIN_BODY:
            return None
        meta = extract_metadata(resp.text, default_url=url)
        title = meta.title if meta and meta.title else None
        author = meta.author if meta and meta.author else None
        date = meta.date if meta and meta.date else None
        if not author:
            m = re.search(r'"author"\s*:\s*"([^"]+)"', resp.text)
            if m:
                author = m.group(1)
        if not date:
            m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', resp.text)
            if m:
                date = m.group(1)[:10]
        return {"title": title, "author": author, "body_text": body, "date": date, "word_count": len(body.split())}
    except:
        return None


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    if not outlet_id:
        logger.error("NDTV outlet not found")
        return

    before = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"NDTV before: {before}")

    session = requests.Session()
    session.headers.update(HEADERS)

    # Step 1: Get sitemap index
    new = 0
    try:
        resp = session.get(f"{BASE}/sitemap.xml", timeout=15)
        # Extract sitemap URLs
        sitemap_urls = re.findall(r'<loc><!\[CDATA\[(.*?)\]\]></loc>', resp.text)
        logger.info(f"Found {len(sitemap_urls)} sitemaps")

        # Step 2: Process each sitemap (limit to manageable number)
        for sitemap_url in sitemap_urls[:500]:  # Process up to 500 sitemaps
            if new >= 5000:  # Safety limit
                break

            try:
                time.sleep(RATE_LIMIT)
                resp2 = session.get(sitemap_url, timeout=15)
                if resp2.status_code != 200:
                    continue

                # Extract article URLs from sitemap
                article_urls = re.findall(r'<loc><!\[CDATA\[(.*?)\]\]></loc>', resp2.text)
                if not article_urls:
                    article_urls = re.findall(r'<loc>(.*?)</loc>', resp2.text)

                # Filter for article URLs (not section pages)
                article_urls = [u for u in article_urls if re.search(r'-\d{5,}$', u) or re.search(r'/\d{5,}', u)]

                for url in article_urls:
                    if new >= 5000:
                        break
                    if url_exists(conn, url, outlet_id):
                        continue

                    time.sleep(RATE_LIMIT)
                    data = extract_article(session, url)
                    if data:
                        if insert_article(conn, outlet_id, url, data["title"], data["author"],
                                          data["body_text"], data["date"], data["word_count"]):
                            new += 1
                            if new % 50 == 0:
                                logger.info(f"  +{new} total")

            except Exception as e:
                logger.debug(f"Sitemap error: {e}")

    except Exception as e:
        logger.error(f"Sitemap index error: {e}")

    after = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"NDTV done: +{new} new. Total: {after}")
    conn.close()


if __name__ == "__main__":
    main()
