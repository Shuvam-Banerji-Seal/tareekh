"""Scrape Indian news articles from 2003-2008 via Google News RSS."""

import sqlite3
import time
import logging
import re
import gc

import requests
import feedparser
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 3

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}

EVENT_QUERIES = {
    2003: [
        "India 2003 elections",
        "India 2003 economy",
        "India 2003 BJP Congress",
        "India 2003 Gujarat",
        "India 2003 parliament",
        "India 2003 Supreme Court",
    ],
    2004: [
        "India 2004 elections",
        "India 2004 Lok Sabha",
        "India 2004 Congress BJP",
        "India 2004 Tsunami",
        "India 2004 economy",
        "India 2004 Vajpayee Manmohan",
    ],
    2005: [
        "India 2005 economy",
        "India 2005 elections",
        "India 2005 Supreme Court",
        "India 2005 Bihar",
        "India 2005 NREGA",
        "India 2005 parliament",
    ],
    2006: [
        "India 2006 economy",
        "India 2006 elections",
        "India 2006 parliament",
        "India 2006 nuclear deal",
        "India 2006 Mumbai train blasts",
        "India 2006 Supreme Court",
    ],
    2007: [
        "India 2007 economy",
        "India 2007 elections",
        "India 2007 BJP Congress",
        "India 2007 UP elections",
        "India 2007 Gujarat",
        "India 2007 nuclear deal",
    ],
    2008: [
        "India 2008 Mumbai attacks",
        "India 2008 economy",
        "India 2008 elections",
        "India 2008 nuclear deal",
        "India 2008 Karnataka",
        "India 2008 BJP Congress",
        "India 2008 parliament trust vote",
    ],
}

OUTLET_SITES = [
    "timesofindia.indiatimes.com",
    "thehindu.com",
    "indianexpress.com",
    "hindustantimes.com",
    "ndtv.com",
    "rediff.com",
    "outlookindia.com",
    "frontline.in",
    "indiatoday.in",
    "sify.com",
    "dnaindia.com",
    "deccanherald.com",
    "telegraphindia.com",
    "tribuneindia.com",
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


def get_outlet_id(conn, url):
    """Try to match URL to an outlet."""
    url_lower = url.lower()
    slug_map = {
        "timesofindia": "toi",
        "thehindu": "the_hindu",
        "indianexpress": "indian_express",
        "hindustantimes": "hindustan_times",
        "ndtv": "ndtv",
        "indiatoday": "india_today",
        "outlookindia": "outlook",
        "frontline": "frontline",
        "telegraphindia": "the_telegraph",
        "deccanherald": "deccan_herald",
        "tribuneindia": "the_tribune",
        "dnaindia": "dna",
        "sify": "sify",
        "rediff": "rediff",
    }
    for domain, slug in slug_map.items():
        if domain in url_lower:
            row = conn.execute(
                "SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)
            ).fetchone()
            if row:
                return row[0]
    return None


def extract_article(session, url):
    """Fetch URL and extract article content."""
    try:
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None

        body = trafilatura_extract(
            resp.text, include_comments=False, include_tables=True,
            include_links=False, url=url
        )
        if not body or len(body) < 500:
            return None

        # Extract metadata
        from trafilatura.metadata import extract_metadata
        meta = extract_metadata(resp.text, default_url=url)

        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "published_date": meta.date if meta else None,
            "word_count": len(body.split()),
        }
    except Exception as e:
        logger.debug(f"Fetch error for {url}: {e}")
        return None


def insert_article(conn, url, article_data, outlet_id=None):
    """Insert article into database."""
    if url_exists(conn, url):
        return False

    if not outlet_id:
        outlet_id = get_outlet_id(conn, url)
    if not outlet_id:
        # Try to find or create a generic outlet
        outlet_id = conn.execute(
            "SELECT outlet_id FROM outlets WHERE slug = 'unknown'"
        ).fetchone()
        if not outlet_id:
            try:
                cur = conn.execute(
                    "INSERT INTO outlets (name, slug, type, language) VALUES ('Unknown', 'unknown', 'other', 'en')"
                )
                conn.commit()
                outlet_id = cur.lastrowid
            except:
                outlet_id = None
        else:
            outlet_id = outlet_id[0]

    try:
        conn.execute(
            """INSERT INTO articles
            (canonical_url, outlet_id, published_date, title, author, body_text, word_count, source_type, is_complete)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'rss', 1)""",
            (url, outlet_id, article_data.get("published_date"),
             article_data.get("title"), article_data.get("author"),
             article_data.get("body_text"), article_data.get("word_count"))
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def search_google_news(session, query, year):
    """Search Google News RSS and return article URLs."""
    search_query = f"{query} {year}"
    rss_url = f"https://news.google.com/rss/search?q={requests.utils.quote(search_query)}&hl=en-IN&gl=IN&ceid=IN:en"

    try:
        feed = feedparser.parse(rss_url)
        urls = []
        for entry in feed.entries[:20]:  # Top 20 per query
            if hasattr(entry, "link"):
                urls.append(entry.link)
        return urls
    except Exception as e:
        logger.debug(f"RSS error for {query}: {e}")
        return []


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0
    total_errors = 0

    # Track which outlet_ids we need
    needed_outlets = {}
    for domain in OUTLET_SITES:
        slug_map = {
            "timesofindia": "toi",
            "thehindu": "the_hindu",
            "indianexpress": "indian_express",
            "hindustantimes": "hindustan_times",
            "ndtv": "ndtv",
            "indiatoday": "india_today",
            "outlookindia": "outlook",
            "frontline": "frontline",
            "telegraphindia": "the_telegraph",
            "deccanherald": "deccan_herald",
            "tribuneindia": "the_tribune",
            "dnaindia": "dna",
            "sify": "sify",
            "rediff": "rediff",
        }
        for d, s in slug_map.items():
            if d in domain:
                needed_outlets[s] = domain

    # Create missing outlets
    for slug, domain in needed_outlets.items():
        try:
            conn.execute(
                "INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, 'print', 'en', ?)",
                (slug.replace("_", " ").title(), slug, f"https://{domain}")
            )
            conn.commit()
        except:
            pass

    for year in range(2003, 2009):
        logger.info(f"\n{'='*50}")
        logger.info(f"YEAR {year}")
        logger.info(f"{'='*50}")

        year_new = 0

        # Search event queries
        queries = EVENT_QUERIES.get(year, [])
        for query in queries:
            logger.info(f"  Searching: {query}")
            urls = search_google_news(session, query, year)

            for url in urls:
                time.sleep(RATE_LIMIT)

                if url_exists(conn, url):
                    continue

                article_data = extract_article(session, url)
                if not article_data:
                    total_errors += 1
                    continue

                # Check date is in the right year
                pub_date = article_data.get("published_date", "")
                if pub_date and not pub_date.startswith(str(year)):
                    continue

                if insert_article(conn, url, article_data):
                    year_new += 1
                    total_new += 1
                    if total_new % 10 == 0:
                        logger.info(f"  Progress: {total_new} total new, {year_new} this year")

        # Search outlet-specific queries
        for domain in OUTLET_SITES:
            query = f"site:{domain}"
            logger.info(f"  Searching: {query} {year}")
            urls = search_google_news(session, query, year)

            for url in urls:
                time.sleep(RATE_LIMIT)

                if url_exists(conn, url):
                    continue

                article_data = extract_article(session, url)
                if not article_data:
                    total_errors += 1
                    continue

                pub_date = article_data.get("published_date", "")
                if pub_date and not pub_date.startswith(str(year)):
                    continue

                if insert_article(conn, url, article_data):
                    year_new += 1
                    total_new += 1
                    if total_new % 10 == 0:
                        logger.info(f"  Progress: {total_new} total new, {year_new} this year")

        logger.info(f"  Year {year}: {year_new} new articles")
        gc.collect()

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_year = conn.execute(
        "SELECT SUBSTR(published_date, 1, 4) as year, COUNT(*) FROM articles WHERE year BETWEEN '2003' AND '2008' GROUP BY year ORDER BY year"
    ).fetchall()

    logger.info(f"\n{'='*50}")
    logger.info(f"DONE")
    logger.info(f"  New articles: {total_new}")
    logger.info(f"  Errors: {total_errors}")
    logger.info(f"  Total articles in DB: {total}")
    logger.info(f"  By year (2003-2008):")
    for year, cnt in by_year:
        logger.info(f"    {year}: {cnt}")

    conn.close()


if __name__ == "__main__":
    main()
