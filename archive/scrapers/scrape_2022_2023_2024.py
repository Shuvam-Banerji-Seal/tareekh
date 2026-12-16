"""Scrape 2022-2024 articles from Google News RSS."""

import sqlite3
import time
import logging
import re
import gc
from datetime import datetime
from urllib.parse import quote_plus

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 3

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,*/*",
}

EVENT_QUERIES = {
    "2022": [
        "India 2022 elections", "India 2022 economy", "India 2022 Supreme Court",
        "India 2022 Ukraine", "India 2022 G20", "BJP Congress 2022",
        "India 2022 budget", "India 2022 Agnipath", "India 2022 hijab",
        "India 2022 Nupur Sharma", "India 2022 bulldozer",
        "India 2022 Article 370", "India 2022 CBI ED",
        "India 2022 inflation", "India 2022 RBI",
    ],
    "2023": [
        "India 2023 elections", "India 2023 economy", "India 2023 G20 presidency",
        "India 2023 Supreme Court", "India 2023 parliament", "India 2023 Manipur",
        "India 2023 wrestlers protest", "India 2023 Rahul Gandhi",
        "India 2023 Chandrayaan", "India 2023 UCC",
        "India 2023 Adani", "India 2023 BBC raids",
        "India 2023 same sex marriage", "India 2023 Women Reservation",
        "India 2023 farmer protest", "India 2023 inflation",
    ],
    "2024": [
        "India 2024 elections", "India 2024 Lok Sabha", "India 2024 economy",
        "India 2024 Supreme Court", "India 2024 BJP Congress",
        "India 2024 Chandrayaan", "India 2024 Ram Mandir",
        "India 2024 electoral bonds", "India 2024 NEET",
        "India 2024 Manipur", "India 2024 paper leak",
        "India 2024 budget", "India 2024 CAA",
        "India 2024 farmer protest", "India 2024 Rahul Gandhi",
    ],
}

OUTLET_SITES = [
    "thewire.in", "scroll.in", "theprint.in", "ndtv.com",
    "thehindu.com", "indianexpress.com", "hindustantimes.com",
    "timesofindia.indiatimes.com", "firstpost.com", "indiatoday.in",
    "altnews.in", "newslaundry.com", "thequint.com", "livelaw.in",
    "barandbench.com", "newsclick.in", "theweek.in", "outlookindia.com",
    "frontline.in", "caravanmagazine.in",
]


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def url_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    return row is not None


def insert_article(conn, url, title, author, body_text, published_date, outlet_slug=None):
    if url_exists(conn, url):
        return False
    if not body_text or len(body_text) < 500:
        return False

    word_count = len(body_text.split())

    # Determine outlet_id
    outlet_id = None
    if outlet_slug:
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (outlet_slug,)).fetchone()
        if row:
            outlet_id = row[0]
    if not outlet_id:
        # Try to match from URL
        for slug, domain in [
            ("the_wire", "thewire.in"), ("scroll", "scroll.in"),
            ("the_print", "theprint.in"), ("ndtv", "ndtv.com"),
            ("the_hindu", "thehindu.com"), ("indian_express", "indianexpress.com"),
            ("hindustan_times", "hindustantimes.com"), ("toi", "timesofindia"),
            ("firstpost", "firstpost.com"), ("india_today", "indiatoday.in"),
            ("alt_news", "altnews.in"), ("the_quint", "thequint.com"),
            ("economic_times", "economictimes.indiatimes.com"),
            ("moneycontrol", "moneycontrol.com"),
            ("livewire", "livelaw.in"), ("kafila", "kafila.org"),
            ("countercurrents", "countercurrents.org"),
            ("newslaundry", "newslaundry.com"),
        ]:
            if domain in url:
                row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
                if row:
                    outlet_id = row[0]
                    break

    if not outlet_id:
        # Create a generic outlet
        from urllib.parse import urlparse
        domain = urlparse(url).netloc.replace("www.", "")
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (domain,)).fetchone()
        if row:
            outlet_id = row[0]
        else:
            try:
                cur = conn.execute(
                    "INSERT INTO outlets (name, slug, type, language) VALUES (?, ?, 'digital', 'en')",
                    (domain, domain)
                )
                conn.commit()
                outlet_id = cur.lastrowid
            except:
                return False

    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
                published_date, published_date_precision, article_type, source_type,
                word_count, is_complete, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (url, outlet_id, title, author, body_text,
              published_date, "day", "news", "rss",
              word_count, 1, "en"))
        conn.commit()
        return True
    except Exception as e:
        return False


def resolve_google_url(url):
    """Follow Google News redirect to get actual article URL."""
    try:
        resp = requests.get(url, timeout=10, allow_redirects=True)
        return resp.url
    except:
        return None


def fetch_article(session, url):
    """Fetch URL and extract full article."""
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        meta = extract_metadata(resp.text, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
        }
    except Exception as e:
        return None


def search_google_news_rss(session, query, year, conn):
    """Search Google News RSS and insert articles."""
    inserted = 0
    encoded_query = quote_plus(query)
    rss_url = f"https://news.google.com/rss/search?q={encoded_query}&hl=en-IN&gl=IN&ceid=IN:en"

    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(rss_url, timeout=15)
        if resp.status_code != 200:
            return 0
        feed = feedparser.parse(resp.text)
    except Exception as e:
        return 0

    for entry in feed.entries:
        link = entry.get("link", "")
        if not link or not link.startswith("http"):
            continue

        # Follow Google redirect URLs to get actual article URL
        if "news.google.com" in link:
            real_url = resolve_google_url(link)
            if real_url and "news.google.com" not in real_url:
                link = real_url
            else:
                continue

        pub_date = entry.get("published", "")
        if pub_date:
            try:
                dt = datetime(*entry.published_parsed[:6])
                if str(dt.year) != str(year):
                    continue
                date_str = dt.strftime("%Y-%m-%d")
            except:
                date_str = None
        else:
            date_str = None

        if url_exists(conn, link):
            continue

        result = fetch_article(session, link)
        if result and result.get("body_text") and len(result["body_text"]) >= 500:
            if insert_article(conn, link, result.get("title") or entry.get("title"),
                            result.get("author"), result["body_text"],
                            date_str or result.get("date")):
                inserted += 1

    return inserted


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_inserted = 0

    for year in ["2022", "2023", "2024"]:
        year_inserted = 0
        logger.info(f"\n=== Year {year} ===")

        # 1. Event queries
        queries = EVENT_QUERIES.get(year, [])
        for query in queries:
            n = search_google_news_rss(session, query, year, conn)
            year_inserted += n
            if n > 0:
                logger.info(f"  '{query}': +{n}")

        # 2. Outlet-specific queries
        for site in OUTLET_SITES:
            query = f"site:{site} {year}"
            n = search_google_news_rss(session, query, year, conn)
            year_inserted += n
            if n > 0:
                logger.info(f"  site:{site}: +{n}")

        total_inserted += year_inserted
        logger.info(f"Year {year} total: +{year_inserted}")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_year = conn.execute("""
        SELECT SUBSTR(published_date, 1, 4) as year, COUNT(*)
        FROM articles WHERE year IN ('2022', '2023', '2024')
        GROUP BY year ORDER BY year
    """).fetchall()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: +{total_inserted} new articles")
    logger.info(f"Total articles: {total}")
    for y, c in by_year:
        logger.info(f"  {y}: {c}")

    conn.close()


if __name__ == "__main__":
    main()
