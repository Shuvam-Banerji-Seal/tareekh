"""Scrape 2022-2024 articles from Indian news outlets via Google News RSS + section pages."""

import sqlite3
import time
import logging
import re
import gc

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 3
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,*/*",
}

OUTLETS = [
    "thewire.in", "scroll.in", "theprint.in", "ndtv.com", "thehindu.com",
    "indianexpress.com", "hindustantimes.com", "timesofindia.indiatimes.com",
    "firstpost.com", "indiatoday.in", "altnews.in", "newslaundry.com",
    "thequint.com", "newsclick.in", "livemint.com",
]

SECTION_PAGES = {
    "thewire.in": ["/politics", "/india", "/world", "/economy", "/science"],
    "scroll.in": ["/category/politics", "/category/india", "/category/world"],
    "theprint.in": ["/national", "/politics", "/opinion", "/world"],
    "ndtv.com": ["/india-news", "/world-news", "/business", "/opinion"],
    "thehindu.com": ["/news/national", "/opinion", "/international"],
    "indianexpress.com": ["/article/india", "/article/world", "/article/opinion"],
    "hindustantimes.com": ["/india-news", "/world-news", "/opinion"],
    "timesofindia.indiatimes.com": ["/india", "/world", "/business", "/opinion"],
    "firstpost.com": ["/category/india", "/category/world"],
    "indiatoday.in": ["/india", "/world", "/business"],
}


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def url_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    return row is not None


def get_outlet_id(conn, domain):
    slug_map = {
        "thewire.in": "the_wire", "scroll.in": "scroll", "theprint.in": "the_print",
        "ndtv.com": "ndtv", "thehindu.com": "the_hindu", "indianexpress.com": "indian_express",
        "hindustantimes.com": "hindustan_times", "timesofindia.indiatimes.com": "toi",
        "firstpost.com": "firstpost", "indiatoday.in": "indiatoday", "altnews.in": "alt_news",
        "newslaundry.com": "newslaundry", "thequint.com": "the_quint",
        "newsclick.in": "newsclick", "livemint.com": "livemint",
    }
    slug = slug_map.get(domain)
    if slug:
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
        if row:
            return row[0]
    # Try domain match
    row = conn.execute(
        "SELECT outlet_id FROM outlets WHERE base_url LIKE ?", (f"%{domain}%",)
    ).fetchone()
    return row[0] if row else None


def extract_article(session, url):
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True, url=url)
        if not body or len(body) < 500:
            return None
        meta = extract_metadata(resp.text, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
        }
    except Exception as e:
        logger.debug(f"Extract error: {e}")
        return None


def insert_article(conn, url, data, outlet_id, source_type="rss"):
    if url_exists(conn, url):
        return False
    body = data.get("body_text", "")
    if len(body) < 500:
        return False
    date = data.get("date", "")
    if date and not re.match(r"202[2-4]", str(date)[:4]):
        return False
    try:
        conn.execute(
            "INSERT INTO articles (canonical_url, outlet_id, published_date, title, author, body_text, source_type, word_count, is_complete, collection_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, datetime('now'))",
            (url, outlet_id, date, data.get("title"), data.get("author"), body, source_type, len(body.split()))
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_google_news_rss(session, conn, query, outlet_id=None):
    """Scrape articles from a Google News RSS query."""
    inserted = 0
    url = f"https://news.google.com/rss/search?q={requests.utils.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
    try:
        feed = feedparser.parse(url)
        for entry in feed.entries:
            link = entry.get("link", "")
            if not link or not link.startswith("http"):
                continue
            # Resolve Google redirect
            try:
                resp = session.head(link, allow_redirects=True, timeout=10)
                real_url = resp.url
            except:
                real_url = link

            # Determine outlet
            domain = None
            for d in OUTLETS:
                if d in real_url:
                    domain = d
                    break
            if not domain:
                continue

            oid = outlet_id or get_outlet_id(conn, domain)
            if not oid:
                continue

            data = extract_article(session, real_url)
            if data and insert_article(conn, real_url, data, oid, "rss"):
                inserted += 1
    except Exception as e:
        logger.debug(f"RSS error for {query}: {e}")
    return inserted


def scrape_section_pages(session, conn):
    """Scrape outlet section/archive pages for 2022-2024 articles."""
    inserted = 0
    for domain, paths in SECTION_PAGES.items():
        oid = get_outlet_id(conn, domain)
        if not oid:
            continue
        for path in paths:
            for page in range(1, 30):
                page_url = f"https://{domain}{path}/page/{page}"
                time.sleep(RATE_LIMIT)
                try:
                    resp = session.get(page_url, timeout=15)
                    if resp.status_code != 200:
                        break
                    from bs4 import BeautifulSoup
                    soup = BeautifulSoup(resp.text, "lxml")
                    links = []
                    for a in soup.find_all("a", href=True):
                        href = a["href"]
                        if domain in href and href not in links:
                            links.append(href)
                        elif href.startswith("/") and domain in page_url:
                            full = f"https://{domain}{href}"
                            if full not in links:
                                links.append(full)
                    if not links:
                        break
                    for link in links[:20]:
                        if url_exists(conn, link):
                            continue
                        data = extract_article(session, link)
                        if data and insert_article(conn, link, data, oid, "direct_scrape"):
                            inserted += 1
                except Exception as e:
                    logger.debug(f"Section error: {e}")
                    break
    return inserted


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    session = get_session()

    total = 0

    # Method 1: Google News RSS
    queries = []
    for year in [2022, 2023, 2024]:
        for outlet in OUTLETS:
            queries.append(f"site:{outlet} {year}")
        queries.append(f"Indian politics {year}")
        queries.append(f"India elections {year}")
        queries.append(f"India Supreme Court {year}")
        queries.append(f"India economy {year}")
        queries.append(f"BJP Congress {year}")
        queries.append(f"India parliament {year}")

    logger.info(f"Google News RSS: {len(queries)} queries")
    for i, query in enumerate(queries):
        n = scrape_google_news_rss(session, conn, query)
        total += n
        if (i + 1) % 10 == 0:
            logger.info(f"RSS progress: {i+1}/{len(queries)} queries, {total} inserted")
        gc.collect()

    # Method 2: Section pages
    logger.info("Scraping section pages...")
    n = scrape_section_pages(session, conn)
    total += n
    logger.info(f"Section pages: {n} inserted")

    # Final count
    db_total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_year = conn.execute(
        "SELECT SUBSTR(published_date,1,4) as y, COUNT(*) FROM articles WHERE y IN ('2022','2023','2024') GROUP BY y"
    ).fetchall()

    logger.info(f"\nDONE: {total} new articles inserted")
    logger.info(f"DB total: {db_total}")
    for y, c in by_year:
        logger.info(f"  {y}: {c}")
    conn.close()


if __name__ == "__main__":
    main()
