"""Scrape articles from sitemap.xml files for gap years (2017, 2021-2024)."""

import sqlite3
import requests
import time
import logging
import re
import gc
import xml.etree.ElementTree as ET

from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2

SITEMAPS = [
    ("https://timesofindia.indiatimes.com/sitemap.xml", "toi"),
    ("https://www.thehindu.com/sitemap.xml", "the_hindu"),
    ("https://indianexpress.com/sitemap.xml", "indian_express"),
    ("https://www.hindustantimes.com/sitemap.xml", "hindustan_times"),
    ("https://www.ndtv.com/sitemap.xml", "ndtv"),
    ("https://thewire.in/sitemap.xml", "the_wire"),
    ("https://scroll.in/sitemap.xml", "scroll"),
    ("https://theprint.in/sitemap.xml", "the_print"),
    ("https://www.firstpost.com/sitemap.xml", "firstpost"),
    ("https://www.indiatoday.in/sitemap.xml", "india_today"),
    ("https://www.thequint.com/sitemap.xml", "the_quint"),
    ("https://economictimes.indiatimes.com/sitemap.xml", "economic_times"),
    ("https://www.moneycontrol.com/sitemap.xml", "moneycontrol"),
    ("https://www.livemint.com/sitemap.xml", "livemint"),
    ("https://www.altnews.in/sitemap.xml", "alt_news"),
]

YEAR_PATTERNS = re.compile(r'(?:^|/)(2017|2021|2022|2023|2024)(?:/|$|[-_])')
GAP_YEARS = {"2017", "2021", "2022", "2023", "2024"}


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def url_exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone() is not None


def fetch(session, url, retries=3):
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code == 200:
                return resp
            elif resp.status_code in (429, 503):
                time.sleep(2 ** (attempt + 1))
            else:
                return None
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            time.sleep(2 ** attempt)
    return None


def parse_sitemap_urls(session, sitemap_url, depth=0):
    """Parse sitemap XML and return URLs."""
    if depth > 3:
        return []

    resp = fetch(session, sitemap_url)
    if not resp:
        return []

    urls = []
    try:
        # Remove namespace for easier parsing
        xml_text = resp.text
        xml_text = re.sub(r'\sxmlns="[^"]+"', '', xml_text)

        root = ET.fromstring(xml_text)

        # Check if it's a sitemap index
        for sitemap in root.findall('.//sitemap'):
            loc = sitemap.find('loc')
            if loc is not None and loc.text:
                urls.extend(parse_sitemap_urls(session, loc.text.strip(), depth + 1))

        # Check for URL entries
        for url_elem in root.findall('.//url'):
            loc = url_elem.find('loc')
            if loc is not None and loc.text:
                url = loc.text.strip()
                # Check if URL matches gap years
                if YEAR_PATTERNS.search(url):
                    urls.append(url)

    except Exception as e:
        logger.debug(f"Sitemap parse error: {e}")

    return urls


def insert_article(conn, outlet_id, url, data):
    if url_exists(conn, url):
        return False
    word_count = len(data["body_text"].split())
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author, published_date,
               published_date_precision, article_type, body_text, source_type, word_count,
               is_complete, language)
               VALUES (?, ?, ?, ?, ?, 'day', 'news', ?, 'sitemap', ?, 1, 'en')""",
            (url, outlet_id, data["title"], data["author"], data["published_date"],
             data["body_text"], word_count)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < 500:
        return None
    return {"title": None, "author": None, "published_date": None, "body_text": body}


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Research)"
    })

    total_inserted = 0

    for sitemap_url, slug in SITEMAPS:
        outlet_id = get_outlet_id(conn, slug)
        if not outlet_id:
            logger.info(f"Skipping {slug} - no outlet in DB")
            continue

        logger.info(f"\n=== {slug} ===")
        urls = parse_sitemap_urls(session, sitemap_url)
        logger.info(f"  Found {len(urls)} URLs for gap years")

        inserted = 0
        for url in urls:
            time.sleep(RATE_LIMIT)

            if url_exists(conn, url):
                continue

            resp = fetch(session, url)
            if not resp:
                continue

            data = extract_article(resp.text, url)
            if not data:
                continue

            if insert_article(conn, outlet_id, url, data):
                inserted += 1
                total_inserted += 1

            del resp
            gc.collect()

            if inserted % 20 == 0 and inserted > 0:
                logger.info(f"  {inserted} inserted so far...")

        logger.info(f"  Total: {inserted} inserted")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\nDONE: {total_inserted} new articles. Total in DB: {total}")
    conn.close()


if __name__ == "__main__":
    main()
