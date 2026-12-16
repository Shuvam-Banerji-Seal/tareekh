"""Scrape historical Indian news articles from Wayback Machine (1996-2010)."""

import sqlite3
import time
import logging
import requests
from trafilatura import extract as trafilatura_extract
from datetime import datetime

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 3

OUTLETS = {
    "timesofindia.indiatimes.com": {
        "name": "Times of India", "slug": "toi", "type": "print",
        "sections": ["/news", "/india", "/world", "/business", "/sports", "/opinion", "/city/mumbai", "/city/delhi"],
    },
    "thehindu.com": {
        "name": "The Hindu", "slug": "the_hindu", "type": "print",
        "sections": ["/news", "/opinion", "/editorial", "/international", "/business", "/sport"],
    },
    "indianexpress.com": {
        "name": "Indian Express", "slug": "indian_express", "type": "print",
        "sections": ["/article/india", "/article/world", "/article/opinion", "/article/business", "/article/sports"],
    },
    "hindustantimes.com": {
        "name": "Hindustan Times", "slug": "hindustan_times", "type": "print",
        "sections": ["/india-news", "/world-news", "/business", "/opinion", "/sports"],
    },
    "ndtv.com": {
        "name": "NDTV", "slug": "ndtv", "type": "tv",
        "sections": ["/india-news", "/world-news", "/business", "/sports", "/opinion", "/science"],
    },
    "rediff.com": {
        "name": "Rediff", "slug": "rediff", "type": "digital",
        "sections": ["/news", "/news/report", "/news/column", "/news/slide-show"],
    },
    "sify.com": {
        "name": "Sify", "slug": "sify", "type": "digital",
        "sections": ["/news", "/news/india", "/news/world"],
    },
    "deccanherald.com": {
        "name": "Deccan Herald", "slug": "deccan_herald", "type": "print",
        "sections": ["/news", "/opinion", "/business", "/sports"],
    },
    "telegraphindia.com": {
        "name": "The Telegraph", "slug": "the_telegraph", "type": "print",
        "sections": ["/news", "/opinion", "/business", "/sports"],
    },
    "tribuneindia.com": {
        "name": "The Tribune", "slug": "the_tribune", "type": "print",
        "sections": ["/news", "/opinion", "/business", "/sports"],
    },
    "outlookindia.com": {
        "name": "Outlook", "slug": "outlook", "type": "magazine",
        "sections": ["/national", "/business", "/sports", "/opinion"],
    },
    "frontline.in": {
        "name": "Frontline", "slug": "frontline", "type": "magazine",
        "sections": ["/politics", "/society", "/economy", "/international"],
    },
}


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def ensure_outlet(conn, domain, info):
    conn.execute(
        "INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, ?, 'en', ?)",
        (info["name"], info["slug"], info["type"], f"https://{domain}")
    )
    conn.commit()
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (info["slug"],)).fetchone()
    return row[0] if row else None


def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def fetch_with_backoff(url, session, max_retries=3):
    for attempt in range(max_retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (503, 429):
                wait = 5 * (2 ** attempt)
                logger.warning(f"Rate limited ({resp.status_code}), waiting {wait}s")
                time.sleep(wait)
                continue
            return None
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            if attempt < max_retries - 1:
                time.sleep(5 * (2 ** attempt))
    return None


def get_wayback_snapshot(url, year, session):
    api_url = f"https://archive.org/wayback/available?url={url}&timestamp={year}0615"
    resp = fetch_with_backoff(api_url, session)
    if not resp:
        return None, None
    try:
        data = resp.json()
        snapshot = data.get("archived_snapshots", {}).get("closest", {})
        if snapshot.get("available"):
            return snapshot.get("url"), snapshot.get("timestamp")
    except:
        pass
    return None, None


def insert_article(conn, outlet_id, url, title, author, date, body_text, source_type="wayback"):
    if url_exists(conn, url):
        return False
    word_count = len(body_text.split()) if body_text else 0
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author, published_date,
               published_date_precision, body_text, word_count, is_complete, source_type,
               collection_date, article_type)
               VALUES (?, ?, ?, ?, ?, 'day', ?, ?, 1, ?, datetime('now'), 'news')""",
            (url, outlet_id, title, author, date, body_text, word_count, source_type)
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Research on Indian Politics)"
    })

    total_new = 0
    total_errors = 0

    for year in range(1996, 2011):
        logger.info(f"\n{'='*40}")
        logger.info(f"Year {year}")
        logger.info(f"{'='*40}")

        year_new = 0

        for domain, info in OUTLETS.items():
            outlet_id = ensure_outlet(conn, domain, info)
            if not outlet_id:
                continue

            for section in info["sections"]:
                url = f"https://{domain}{section}/"
                logger.info(f"  {domain}{section}/ ({year})")

                snapshot_url, timestamp = get_wayback_snapshot(url, year, session)
                if not snapshot_url:
                    logger.info(f"    No snapshot found")
                    continue

                logger.info(f"    Snapshot: {timestamp}")

                resp = fetch_with_backoff(snapshot_url, session)
                if not resp:
                    total_errors += 1
                    continue

                html = resp.text
                body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                           include_links=False, url=url)

                if not body or len(body) < 500:
                    logger.info(f"    Body too short ({len(body) if body else 0} chars)")
                    continue

                # Try to extract title
                title = None
                try:
                    from trafilatura.metadata import extract_metadata
                    meta = extract_metadata(html, default_url=url)
                    if meta:
                        title = meta.title
                        author = meta.author
                        date = meta.date
                except:
                    author = None
                    date = None

                if not date:
                    date = f"{year}-01-01"

                success = insert_article(conn, outlet_id, url, title, author, date, body)
                if success:
                    year_new += 1
                    total_new += 1
                    if total_new % 5 == 0:
                        logger.info(f"    [PROGRESS] {total_new} total new articles")

        logger.info(f"Year {year}: {year_new} new articles")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_new} new articles, {total_errors} errors")
    logger.info(f"Total in DB: {total}")
    conn.close()


if __name__ == "__main__":
    main()
