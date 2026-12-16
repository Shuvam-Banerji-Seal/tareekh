"""Scrape old Indian news blogs and dormant newspaper archives.

Targets: Kafila, The Hoot, Medianama, Caravan Magazine,
Frontline, Open Magazine, Tehelka archives.
"""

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
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"}

SOURCES = [
    {"name": "Frontline", "slug": "frontline", "base_url": "https://frontline.thehindu.com",
     "sections": ["/", "/the-nation", "/world", "/politics"], "type": "magazine"},
    {"name": "Caravan Magazine", "slug": "caravan", "base_url": "https://caravanmagazine.in",
     "sections": ["/politics", "/reportage", "/culture", "/argument"], "type": "magazine"},
    {"name": "Open Magazine", "slug": "open_magazine", "base_url": "https://www.openthemagazine.com",
     "sections": ["/national", "/world", "/politics", "/business"], "type": "magazine"},
    {"name": "The Hoot", "slug": "the_hoot", "base_url": "https://thehoot.org",
     "sections": ["/media-watch", "/analysis"], "type": "media_watch"},
    {"name": "Medianama", "slug": "medianama", "base_url": "https://www.medianama.com",
     "sections": ["/category/news/", "/category/analysis/"], "type": "digital"},
]


def get_outlet_id(conn, slug, name, type_):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    cur = conn.execute("INSERT INTO outlets (name, slug, type) VALUES (?, ?, ?)", (name, slug, type_))
    conn.commit()
    return cur.lastrowid


def scrape_source(conn, session, source):
    outlet_id = get_outlet_id(conn, source["slug"], source["name"], source["type"])
    inserted = 0

    for section in source["sections"]:
        for page in range(1, 200):
            url = f"{source['base_url']}{section}page/{page}"
            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(url, timeout=30)
                if resp.status_code != 200:
                    break
                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if source["base_url"] in href or href.startswith("/"):
                        full = href if href.startswith("http") else f"{source['base_url']}{href}"
                        if full not in links and "/page/" not in full and full != source["base_url"]:
                            links.append(full)
                if not links:
                    break
                for link in links[:30]:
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
                             body, "direct_scrape", "en", len(body.split()), 1, 0.7)
                        )
                        conn.commit()
                        inserted += 1
                        if inserted % 10 == 0:
                            logger.info(f"  {source['name']}: {inserted} inserted")
                    except Exception as e:
                        logger.debug(f"Article error: {e}")
            except Exception as e:
                logger.debug(f"Page error: {e}")
                break

    return inserted


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    session = requests.Session()
    session.headers.update(HEADERS)

    total_inserted = 0

    for source in SOURCES:
        logger.info(f"\n=== {source['name']} ===")
        inserted = scrape_source(conn, session, source)
        total_inserted += inserted
        logger.info(f"{source['name']}: {inserted} articles")

    logger.info(f"\nDONE: {total_inserted} total articles inserted")
    conn.close()


if __name__ == "__main__":
    main()
