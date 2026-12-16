"""Scrape old Indian newspaper archives.

Directly scrapes archive pages of major Indian newspapers
for historical articles from 1998-2010.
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
RATE_LIMIT = 2.5
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"}

# Newspaper archive URL patterns
ARCHIVES = [
    {
        "name": "The Hindu Archive",
        "slug": "the_hindu",
        "base": "https://www.thehindu.com/archive/web/{year}/{month:02d}/{day:02d}/",
        "years": range(1998, 2011),
        "link_pattern": "/article",
    },
    {
        "name": "Indian Express Archive",
        "slug": "indian_express",
        "base": "https://indianexpress.com/archive/{year}/{month:02d}/{day:02d}/",
        "years": range(2001, 2011),
        "link_pattern": "/article",
    },
    {
        "name": "HT Archive",
        "slug": "hindustan_times",
        "base": "https://www.hindustantimes.com/archive-news/{year}/{month:02d}/{day:02d}/",
        "years": range(2004, 2011),
        "link_pattern": "/story",
    },
]


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    session = requests.Session()
    session.headers.update(HEADERS)

    total_inserted = 0

    for archive in ARCHIVES:
        outlet_id = get_outlet_id(conn, archive["slug"])
        if not outlet_id:
            logger.warning(f"No outlet for {archive['slug']}")
            continue

        logger.info(f"\n=== {archive['name']} ===")

        for year in archive["years"]:
            for month in range(1, 13):
                for day in [1, 8, 15, 22]:  # Sample 4 days per month
                    url = archive["base"].format(year=year, month=month, day=day)
                    time.sleep(RATE_LIMIT)
                    try:
                        resp = session.get(url, timeout=30)
                        if resp.status_code != 200:
                            continue
                        soup = BeautifulSoup(resp.text, "lxml")
                        links = []
                        for a in soup.find_all("a", href=True):
                            href = a["href"]
                            if archive["link_pattern"] in href:
                                full = href if href.startswith("http") else f"https://{archive['base'].split('/')[2]}{href}"
                                if full not in links:
                                    links.append(full)
                        for link in links[:20]:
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
                                date_str = f"{year}-{month:02d}-{day:02d}"
                                conn.execute(
                                    """INSERT INTO articles (canonical_url, outlet_id, published_date, published_date_precision,
                                    title, body_text, source_type, language, word_count, is_complete, quality_score)
                                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                                    (link, outlet_id, date_str, "day",
                                     None, body, "newspaper_archive", "en", len(body.split()), 1, 0.6)
                                )
                                conn.commit()
                                total_inserted += 1
                                if total_inserted % 20 == 0:
                                    logger.info(f"  {archive['name']} {year}: {total_inserted} total")
                            except Exception as e:
                                logger.debug(f"Article error: {e}")
                    except Exception as e:
                        logger.debug(f"Archive error: {e}")

    logger.info(f"\nDONE: {total_inserted} articles from newspaper archives")
    conn.close()


if __name__ == "__main__":
    main()
