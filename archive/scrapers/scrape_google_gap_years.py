"""Scrape articles from Google News RSS for gap years (1996-2002, 2017, 2021-2024)."""

import sqlite3
import requests
import time
import logging
import re
import gc
import feedparser

from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 3
GOOGLE_NEWS_RSS = "https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"

GAP_YEARS = [1996, 1997, 1998, 1999, 2000, 2001, 2002, 2017, 2021, 2022, 2023, 2024]

OUTLETS = [
    "timesofindia.indiatimes.com",
    "thehindu.com",
    "indianexpress.com",
    "hindustantimes.com",
    "ndtv.com",
    "thewire.in",
    "scroll.in",
    "theprint.in",
    "firstpost.com",
    "indiatoday.in",
    "thequint.com",
    "economictimes.indiatimes.com",
    "moneycontrol.com",
    "livemint.com",
]

QUERIES = [
    "Indian politics {year}",
    "India parliament {year}",
    "Indian elections {year}",
    "India Supreme Court {year}",
    "India economy {year}",
    "BJP Congress {year}",
    "India budget {year}",
    "India foreign policy {year}",
]


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def get_outlet_id_for_url(conn, url):
    """Find outlet_id based on URL domain."""
    for slug, domain in [
        ("toi", "timesofindia.indiatimes.com"),
        ("the_hindu", "thehindu.com"),
        ("indian_express", "indianexpress.com"),
        ("hindustan_times", "hindustantimes.com"),
        ("ndtv", "ndtv.com"),
        ("the_wire", "thewire.in"),
        ("scroll", "scroll.in"),
        ("the_print", "theprint.in"),
        ("firstpost", "firstpost.com"),
        ("india_today", "indiatoday.in"),
        ("the_quint", "thequint.com"),
        ("economic_times", "economictimes.indiatimes.com"),
        ("moneycontrol", "moneycontrol.com"),
        ("livemint", "livemint.com"),
    ]:
        if domain in url:
            row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
            if row:
                return row[0]
    return None


def url_exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone() is not None


def fetch(session, url, retries=2):
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=20, allow_redirects=True)
            if resp.status_code == 200:
                return resp
            elif resp.status_code in (429, 503):
                time.sleep(2 ** (attempt + 2))
            else:
                return None
        except:
            time.sleep(2 ** attempt)
    return None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < 500:
        return None
    return {"title": None, "author": None, "published_date": None, "body_text": body}


def insert_article(conn, outlet_id, url, data):
    if url_exists(conn, url):
        return False
    word_count = len(data["body_text"].split())
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author, published_date,
               published_date_precision, article_type, body_text, source_type, word_count,
               is_complete, language)
               VALUES (?, ?, ?, ?, ?, 'day', 'news', ?, 'rss', ?, 1, 'en')""",
            (url, outlet_id, data["title"], data["author"], data["published_date"],
             data["body_text"], word_count)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
    })

    total_inserted = 0

    for year in GAP_YEARS:
        logger.info(f"\n=== Year {year} ===")

        # Search for each outlet
        for domain in OUTLETS:
            query = f"site:{domain} {year}"
            rss_url = GOOGLE_NEWS_RSS.format(query=query.replace(" ", "+"))

            time.sleep(RATE_LIMIT)
            feed = feedparser.parse(rss_url)

            if not feed.entries:
                continue

            inserted = 0
            for entry in feed.entries[:30]:  # Limit per query
                link = entry.get("link", "")
                if not link or "news.google.com" in link:
                    continue

                # Resolve Google redirect
                if "news.google.com" in link:
                    resp = fetch(session, link)
                    if resp and resp.url:
                        link = resp.url
                    else:
                        continue

                if url_exists(conn, link):
                    continue

                outlet_id = get_outlet_id_for_url(conn, link)
                if not outlet_id:
                    continue

                time.sleep(RATE_LIMIT)
                resp = fetch(session, link)
                if not resp:
                    continue

                data = extract_article(resp.text, link)
                if not data:
                    continue

                if insert_article(conn, outlet_id, link, data):
                    inserted += 1
                    total_inserted += 1

                del resp
                gc.collect()

            if inserted > 0:
                logger.info(f"  {domain}: {inserted} inserted")

        # Also search general queries
        for query_template in QUERIES:
            query = query_template.format(year=year)
            rss_url = GOOGLE_NEWS_RSS.format(query=query.replace(" ", "+"))

            time.sleep(RATE_LIMIT)
            feed = feedparser.parse(rss_url)

            if not feed.entries:
                continue

            for entry in feed.entries[:20]:
                link = entry.get("link", "")
                if not link or "news.google.com" in link:
                    continue

                if url_exists(conn, link):
                    continue

                outlet_id = get_outlet_id_for_url(conn, link)
                if not outlet_id:
                    continue

                time.sleep(RATE_LIMIT)
                resp = fetch(session, link)
                if not resp:
                    continue

                data = extract_article(resp.text, link)
                if not data:
                    continue

                if insert_article(conn, outlet_id, link, data):
                    total_inserted += 1

                del resp
                gc.collect()

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\nDONE: {total_inserted} new articles. Total in DB: {total}")
    conn.close()


if __name__ == "__main__":
    main()
