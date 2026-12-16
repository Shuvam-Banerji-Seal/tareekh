"""Scrape 2018 articles from Indian news outlets to fill gaps."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 3

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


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


def get_outlet_id(conn, slug):
    row = conn.execute(
        "SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)
    ).fetchone()
    return row[0] if row else None


def insert_article(conn, url, outlet_id, title=None, author=None, body_text=None, published_date=None, source_type="rss"):
    if not body_text or len(body_text) < 500:
        return False
    if url_exists(conn, url):
        return False

    word_count = len(body_text.split())
    try:
        conn.execute(
            "INSERT INTO articles (canonical_url, outlet_id, title, author, body_text, published_date, word_count, source_type, is_complete) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (url, outlet_id, title, author, body_text, published_date, word_count, source_type, 1)
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def fetch_article(session, url):
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True, include_links=False, url=url)
        meta = extract_metadata(html, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
        }
    except Exception as e:
        return None


def search_google_news(session, query, conn, outlet_id, outlet_slug):
    """Search Google News RSS for articles."""
    found = 0
    inserted = 0

    url = f"https://news.google.com/rss/search?q={requests.utils.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"

    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=15)
        feed = feedparser.parse(resp.text)

        for entry in feed.entries:
            link = entry.get("link", "")
            if not link:
                continue

            # Follow Google redirect
            try:
                time.sleep(1)
                r = session.get(link, timeout=10, allow_redirects=True)
                final_url = r.url
            except:
                final_url = link

            if url_exists(conn, final_url):
                continue

            article = fetch_article(session, final_url)
            if not article or not article.get("body_text"):
                continue

            # Check date is 2018
            pub_date = article.get("date", "")
            if pub_date and not pub_date.startswith("2018"):
                continue

            if insert_article(conn, final_url, outlet_id,
                            title=article.get("title"),
                            author=article.get("author"),
                            body_text=article.get("body_text"),
                            published_date=pub_date or "2018-01-01",
                            source_type="rss"):
                inserted += 1

            found += 1

    except Exception as e:
        logger.debug(f"Google News error for {query}: {e}")

    return found, inserted


def scrape_section_page(session, url, conn, outlet_id, outlet_slug):
    """Scrape a section page for article links."""
    from bs4 import BeautifulSoup
    from urllib.parse import urljoin

    found = 0
    inserted = 0

    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=15)
        if resp.status_code != 200:
            return 0, 0

        soup = BeautifulSoup(resp.text, "lxml")
        base = f"https://{url.split('/')[2]}"

        links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            full = urljoin(base, href)
            if base in full and full not in links:
                # Filter for article-like URLs
                if re.search(r'/\d{4}/', full) or re.search(r'/article/', full) or re.search(r'/\d{5,}', full):
                    links.append(full)

        for link in links[:50]:
            if url_exists(conn, link):
                continue

            article = fetch_article(session, link)
            if not article or not article.get("body_text"):
                continue

            pub_date = article.get("date", "")
            if pub_date and not pub_date.startswith("2018"):
                continue

            if insert_article(conn, link, outlet_id,
                            title=article.get("title"),
                            author=article.get("author"),
                            body_text=article.get("body_text"),
                            published_date=pub_date or "2018-01-01",
                            source_type="direct_scrape"):
                inserted += 1

            found += 1

    except Exception as e:
        logger.debug(f"Section page error for {url}: {e}")

    return found, inserted


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    # Check current 2018 status
    current = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2018%'").fetchone()[0]
    logger.info(f"Current 2018 articles: {current}")

    by_outlet = conn.execute("""
        SELECT o.slug, COUNT(*) FROM articles a
        LEFT JOIN outlets o ON a.outlet_id = o.outlet_id
        WHERE a.published_date LIKE '2018%'
        GROUP BY o.slug ORDER BY COUNT(*) DESC
    """).fetchall()
    for slug, cnt in by_outlet:
        logger.info(f"  {slug}: {cnt}")

    total_inserted = 0

    # Google News searches for 2018 events
    queries = [
        "India 2018 elections",
        "India 2018 economy",
        "India 2018 Supreme Court",
        "India 2018 parliament",
        "BJP Congress 2018",
        "India 2018 Karnataka elections",
        "India 2018 Rajasthan elections",
        "India 2018 Madhya Pradesh elections",
        "India 2018 Telangana elections",
        "India 2018 Chhattisgarh elections",
        "India 2018 Sabarimala",
        "India 2018 Rafale deal",
        "India 2018 Section 377",
        "India 2018 Aadhaar Supreme Court",
        "India 2018 mob lynching",
        "India 2018 MeToo",
        "India 2018 NRC Assam",
        "India 2018 CBI controversy",
        "India 2018 RBI Urjit Patel",
        "India 2018 ILFS crisis",
    ]

    for query in queries:
        logger.info(f"Searching: {query}")
        found, inserted = search_google_news(session, query, conn, None, None)
        total_inserted += inserted
        if inserted > 0:
            logger.info(f"  Found {found}, inserted {inserted}")

    # Per-outlet Google News searches
    outlet_queries = {
        "thewire.in": ["site:thewire.in 2018"],
        "scroll.in": ["site:scroll.in 2018"],
        "theprint.in": ["site:theprint.in 2018"],
        "ndtv.com": ["site:ndtv.com 2018"],
        "thehindu.com": ["site:thehindu.com 2018"],
        "indianexpress.com": ["site:indianexpress.com 2018"],
        "hindustantimes.com": ["site:hindustantimes.com 2018"],
        "timesofindia.indiatimes.com": ["site:timesofindia.indiatimes.com 2018"],
        "firstpost.com": ["site:firstpost.com 2018"],
        "indiatoday.in": ["site:indiatoday.in 2018"],
        "altnews.in": ["site:altnews.in 2018"],
    }

    for domain, queries in outlet_queries.items():
        slug = domain.replace(".com", "").replace(".in", "").replace(".indiatimes", "")
        outlet_id = get_outlet_id(conn, slug)
        if not outlet_id:
            continue

        for query in queries:
            logger.info(f"Searching: {query}")
            found, inserted = search_google_news(session, query, conn, outlet_id, slug)
            total_inserted += inserted
            if inserted > 0:
                logger.info(f"  {slug}: found {found}, inserted {inserted}")

    # Section page scraping for outlets with few 2018 articles
    section_urls = {
        "the_wire": [
            "https://thewire.in/politics", "https://thewire.in/government",
            "https://thewire.in/india", "https://thewire.in/economy",
        ],
        "scroll": [
            "https://scroll.in/politics", "https://scroll.in/india",
            "https://scroll.in/world", "https://scroll.in/business",
        ],
        "the_print": [
            "https://theprint.in/national/", "https://theprint.in/politics/",
            "https://theprint.in/opinion/", "https://theprint.in/economy/",
        ],
        "the_hindu": [
            "https://www.thehindu.com/news/national/", "https://www.thehindu.com/opinion/",
            "https://www.thehindu.com/business/",
        ],
        "indian_express": [
            "https://indianexpress.com/section/india/", "https://indianexpress.com/section/world/",
            "https://indianexpress.com/section/opinion/",
        ],
        "ndtv": [
            "https://www.ndtv.com/india-news", "https://www.ndtv.com/world-news",
            "https://www.ndtv.com/business",
        ],
    }

    for slug, urls in section_urls.items():
        outlet_id = get_outlet_id(conn, slug)
        if not outlet_id:
            continue

        for url in urls:
            for page in range(1, 20):
                page_url = f"{url}/page/{page}" if page > 1 else url
                logger.info(f"Scraping: {page_url}")
                found, inserted = scrape_section_page(session, page_url, conn, outlet_id, slug)
                total_inserted += inserted
                if found == 0:
                    break

    # Final stats
    final = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2018%'").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"2018 articles: {current} -> {final} (+{final - current})")
    logger.info(f"Total inserted this run: {total_inserted}")

    conn.close()


if __name__ == "__main__":
    main()
