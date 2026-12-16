"""Scrape Republic World archive for articles 2017-2025."""

import sqlite3
import time
import logging

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2.0
SECTIONS = ["india-news", "world-news", "politics", "business", "sports"]
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"}


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'republic'").fetchone()
    if row:
        return row[0]
    cur = conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type) VALUES ('Republic TV', 'republic_tv', 'tv')")
    conn.commit()
    return cur.lastrowid


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    outlet_id = get_outlet_id(conn)
    session = requests.Session()
    session.headers.update(HEADERS)

    total_inserted = 0

    for section in SECTIONS:
        for page in range(1, 300):
            url = f"https://www.republicworld.com/{section}/page/{page}"
            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(url, timeout=30)
                if resp.status_code != 200:
                    break
                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if "/news/" in href or "/politics/" in href:
                        full = href if href.startswith("http") else f"https://www.republicworld.com{href}"
                        if full not in links:
                            links.append(full)
                if not links:
                    break
                for link in links:
                    if conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (link,)).fetchone():
                        continue
                    time.sleep(RATE_LIMIT)
                    try:
                        r = session.get(link, timeout=30)
                        if r.status_code != 200:
                            continue
                        body = trafilatura_extract(r.text, include_comments=False, include_tables=True, url=link)
                        if not body or len(body) < 500:
                            continue
                        meta = extract_metadata(r.text, default_url=link)
                        conn.execute(
                            """INSERT INTO articles (canonical_url, outlet_id, published_date, published_date_precision,
                            title, author, body_text, source_type, language, word_count, is_complete, quality_score)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (link, outlet_id, meta.date if meta else None, "day",
                             meta.title if meta else None, meta.author if meta else None,
                             body, "direct_scrape", "en", len(body.split()), 1, 0.65)
                        )
                        conn.commit()
                        total_inserted += 1
                        if total_inserted % 20 == 0:
                            logger.info(f"  {total_inserted} inserted so far")
                    except Exception as e:
                        logger.debug(f"Article error: {e}")
            except Exception as e:
                logger.debug(f"Page error: {e}")
                break

    logger.info(f"DONE: {total_inserted} articles inserted")
    conn.close()


if __name__ == "__main__":
    main()
