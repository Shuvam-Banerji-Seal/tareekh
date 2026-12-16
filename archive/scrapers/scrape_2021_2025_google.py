"""Scrape 2021-2025 articles via Google News RSS."""

import sqlite3
import time
import logging
import re

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 3
YEAR_MIN, YEAR_MAX = 2021, 2025

QUERIES = []
# Major events per year
EVENTS = {
    2021: ["India COVID second wave", "India farmers protest", "India elections 2021",
           "India Pegasus spyware", "India economy 2021", "India Supreme Court 2021",
           "India parliament 2021", "India vaccination", "India Taliban Afghanistan",
           "India China border", "BJP Congress 2021"],
    2022: ["India elections 2022", "India economy 2022", "India Supreme Court 2022",
           "India Ukraine Russia", "India G20", "BJP Congress 2022", "India Hijab controversy",
           "India Agnipath scheme", "India bulldozer politics", "India opposition 2022"],
    2023: ["India elections 2023", "India economy 2023", "India G20 presidency",
           "India Supreme Court 2023", "India parliament 2023", "India Manipur violence",
           "India Chandrayaan", "India opposition alliance", "India Women Reservation",
           "BJP Congress 2023"],
    2024: ["India elections 2024", "India Lok Sabha 2024", "India economy 2024",
           "India Supreme Court 2024", "BJP Congress 2024", "India budget 2024",
           "India Ram Mandir", "India electoral bonds", "India paper leak",
           "India opposition INDIA bloc"],
    2025: ["India elections 2025", "India economy 2025", "India Supreme Court 2025",
           "India parliament 2025", "India budget 2025", "BJP Congress 2025",
           "India delimitation", "India caste census", "India One Nation One Election"],
}

OUTLETS = [
    "thewire.in", "scroll.in", "theprint.in", "ndtv.com", "thehindu.com",
    "indianexpress.com", "hindustantimes.com", "timesofindia.indiatimes.com",
    "firstpost.com", "indiatoday.in", "economictimes.indiatimes.com",
    "moneycontrol.com", "livemint.com", "altnews.in",
]


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def extract_article(url, session):
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < 500:
            return None
        meta = extract_metadata(resp.text, default_url=url)
        date_str = meta.date if meta else None
        if date_str:
            try:
                year = int(date_str[:4])
                if year < YEAR_MIN or year > YEAR_MAX:
                    return None
            except (ValueError, TypeError):
                return None
        return {
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "published_date": date_str,
            "body_text": body,
            "word_count": len(body.split()),
        }
    except Exception:
        return None


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
        "Accept": "application/rss+xml,application/xml,text/xml,*/*",
    })

    total_new = 0
    all_queries = []

    # Build query list
    for year, events in EVENTS.items():
        for event in events:
            all_queries.append(f"{event} {year}")
        for outlet in OUTLETS:
            all_queries.append(f"site:{outlet} {year}")

    logger.info(f"Total queries: {len(all_queries)}")

    for i, query in enumerate(all_queries):
        url = f"https://news.google.com/rss/search?q={requests.utils.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"

        try:
            time.sleep(RATE_LIMIT)
            feed = feedparser.parse(url)

            if not feed.entries:
                continue

            query_new = 0
            for entry in feed.entries:
                link = entry.get("link", "")
                if not link:
                    continue

                # Check if already in DB
                if conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (link,)).fetchone():
                    continue

                # Get outlet_id from URL
                outlet_id = None
                for outlet in OUTLETS:
                    if outlet in link:
                        row = conn.execute("SELECT outlet_id FROM outlets WHERE base_url LIKE ?", (f"%{outlet}%",)).fetchone()
                        if row:
                            outlet_id = row[0]
                        break

                if not outlet_id:
                    continue

                data = extract_article(link, session)
                if not data:
                    continue

                try:
                    conn.execute("""
                        INSERT OR IGNORE INTO articles
                        (canonical_url, outlet_id, published_date, title, author, body_text, word_count,
                         is_complete, source_type, collection_date)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'rss', datetime('now'))
                    """, (link, outlet_id, data["published_date"], data["title"], data["author"],
                          data["body_text"], data["word_count"]))
                    conn.commit()
                    query_new += 1
                    total_new += 1
                except Exception:
                    pass

            if query_new > 0:
                logger.info(f"[{i+1}/{len(all_queries)}] '{query}': +{query_new} (total: {total_new})")

        except Exception as e:
            logger.debug(f"[{i+1}] '{query}': {e}")

    logger.info(f"\nTOTAL: +{total_new} new articles")
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"DB total: {total}")
    conn.close()


if __name__ == "__main__":
    main()
