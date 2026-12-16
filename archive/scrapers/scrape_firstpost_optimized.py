"""Optimized Firstpost scraper - section page pagination with correct link extraction."""

import sqlite3
import time
import logging
import re

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
BASE = "https://www.firstpost.com"
RATE = 2

SECTIONS = [
    "india", "world", "politics", "business", "tech", "sports",
    "entertainment", "health", "science", "education", "explainers",
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug='firstpost'").fetchone()
    if row:
        return row[0]
    conn.execute("INSERT INTO outlets (name, slug, type, language) VALUES ('Firstpost','firstpost','digital','en')")
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug='firstpost'").fetchone()[0]


def url_exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url=?", (url,)).fetchone() is not None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True, url=url)
    if not body or len(body) < 500:
        return None
    meta = extract_metadata(html, default_url=url)
    return {
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "body_text": body,
        "published_date": meta.date if meta else None,
        "word_count": len(body.split()),
    }


def insert_article(conn, outlet_id, url, data):
    if url_exists(conn, url):
        return False
    try:
        conn.execute(
            "INSERT INTO articles (canonical_url, outlet_id, title, author, body_text, published_date, word_count, source_type, is_complete, collection_date) VALUES (?,?,?,?,?,?,?,?,1,datetime('now'))",
            (url, outlet_id, data.get("title"), data.get("author"), data["body_text"], data.get("published_date"), data.get("word_count"), "direct_scrape")
        )
        conn.commit()
        return True
    except Exception:
        return False


def scrape_sections(conn, session, outlet_id):
    total = 0
    for section in SECTIONS:
        logger.info(f"=== {section} ===")
        for page in range(1, 501):
            if page == 1:
                url = f"{BASE}/{section}"
            else:
                url = f"{BASE}/{section}/page/{page}"
            time.sleep(RATE)
            try:
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    break
                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("/"):
                        href = BASE + href
                    if not href.startswith(BASE):
                        continue
                    # Article links have section slug and end with .html or contain article ID
                    path = href.replace(BASE, "")
                    if path.startswith(f"/{section}/") and (".html" in href or re.search(r'-\d{7,}', href)):
                        if href not in links:
                            links.append(href)
                if not links:
                    break
                logger.info(f"  [{section}] p{page}: {len(links)} links")
                for link in links:
                    if url_exists(conn, link):
                        continue
                    time.sleep(RATE)
                    try:
                        resp2 = session.get(link, timeout=15)
                        if resp2.status_code != 200:
                            continue
                        data = extract_article(resp2.text, link)
                        if data and insert_article(conn, outlet_id, link, data):
                            total += 1
                            if total % 10 == 0:
                                logger.info(f"  [{section}] p{page}: +{total} total new")
                    except Exception:
                        pass
            except Exception as e:
                logger.debug(f"Error {section} p{page}: {e}")
                break
    logger.info(f"Sections done: {total} new")
    return total


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    outlet_id = get_outlet_id(conn)
    before = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"})

    logger.info(f"Starting Firstpost scraper. Existing: {before}")
    section_new = scrape_sections(conn, session, outlet_id)

    after = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"Done. Before: {before}, After: {after}, New: {after - before}")
    conn.close()


if __name__ == "__main__":
    main()
