"""Scrape Firstpost articles from 2013-2025 using RSS, section pages, and Google News."""

import sqlite3
import re
import time
import logging
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
import feedparser

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
OUTLET_ID = 20
BASE_URL = "https://www.firstpost.com"
RATE_LIMIT = 2.0

SECTIONS = ["india", "world", "business", "sports", "science", "opinion", "politics",
            "entertainment", "tech", "health", "education"]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch(s, url, retries=3):
    for attempt in range(retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = s.get(url, timeout=30, allow_redirects=True)
            if resp.status_code == 200:
                return resp
        except Exception as e:
            logger.debug(f"Attempt {attempt+1} failed for {url}: {e}")
            time.sleep(2 ** attempt)
    return None


def extract_article_text(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=url)
    meta = extract_metadata(html, default_url=url)
    return {
        "body_text": body,
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "date": meta.date if meta else None,
    }


def insert_article(conn, url, title, author, date, body_text, year):
    if not body_text or len(body_text) < 100:
        return False

    # Check duplicate
    row = conn.execute(
        "SELECT article_id FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, OUTLET_ID)
    ).fetchone()
    if row:
        return False

    word_count = len(body_text.split())
    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, published_date, published_date_precision,
                title, author, body_text, source_type, word_count, is_complete, article_type, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', ?, 1, 'news', 'en')
        """, (url, OUTLET_ID, date or f"{year}-01-01", "day" if date else "year",
              title, author, body_text, word_count))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_rss_feeds(conn, s):
    """Scrape RSS feeds for recent articles."""
    stats = {"found": 0, "new": 0}
    rss_sections = ["india", "world", "business", "sports", "science", "opinion",
                    "politics", "entertainment", "tech", "health"]

    for section in rss_sections:
        url = f"{BASE_URL}/commonfeeds/v1/mfp/rss/{section}.xml"
        resp = fetch(s, url)
        if not resp:
            continue

        feed = feedparser.parse(resp.text)
        logger.info(f"RSS {section}: {len(feed.entries)} entries")

        for entry in feed.entries:
            link = entry.link
            if not link or "firstpost.com" not in link:
                continue

            stats["found"] += 1

            # Check year from date
            pub_date = entry.get("published", "")
            year = None
            if pub_date:
                try:
                    dt = datetime.strptime(pub_date[:25].strip(), "%a, %d %b %Y %H:%M:%S")
                    year = dt.year
                except:
                    pass

            if year and year < 2013:
                continue

            # Fetch full article
            resp2 = fetch(s, link)
            if not resp2:
                continue

            article = extract_article_text(resp2.text, link)
            if article["body_text"] and len(article["body_text"]) >= 100:
                if insert_article(conn, link, article["title"] or entry.title,
                                  article["author"], article["date"] or pub_date,
                                  article["body_text"], year or 2025):
                    stats["new"] += 1

    return stats


def scrape_section_pages(conn, s):
    """Scrape section pages for article links."""
    stats = {"found": 0, "new": 0}

    for section in SECTIONS:
        url = f"{BASE_URL}/{section}"
        resp = fetch(s, url)
        if not resp:
            continue

        soup = BeautifulSoup(resp.text, "lxml")
        links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if f"/{section}/" in href and "firstpost.com" in href:
                full = href if href.startswith("http") else f"{BASE_URL}{href}"
                if "/page/" not in full and full not in links and len(full) > 50:
                    links.append(full)

        logger.info(f"Section {section}: {len(links)} links")

        for link in links:
            stats["found"] += 1
            resp2 = fetch(s, link)
            if not resp2:
                continue

            article = extract_article_text(resp2.text, link)
            if article["body_text"] and len(article["body_text"]) >= 100:
                # Extract year from URL or date
                year = None
                year_match = re.search(r"/(\d{4})/", link)
                if year_match:
                    year = int(year_match.group(1))
                elif article["date"]:
                    try:
                        year = int(article["date"][:4])
                    except:
                        pass

                if year and year < 2013:
                    continue

                if insert_article(conn, link, article["title"], article["author"],
                                  article["date"], article["body_text"], year or 2025):
                    stats["new"] += 1

    return stats


def scrape_google_news(conn, s):
    """Scrape Google News RSS for Firstpost articles."""
    stats = {"found": 0, "new": 0}

    queries = [
        "site:firstpost.com india",
        "site:firstpost.com world",
        "site:firstpost.com politics",
        "site:firstpost.com business",
        "site:firstpost.com opinion",
    ]

    for query in queries:
        url = f"https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"
        resp = fetch(s, url)
        if not resp:
            continue

        feed = feedparser.parse(resp.text)
        logger.info(f"Google News '{query}': {len(feed.entries)} entries")

        for entry in feed.entries:
            # Follow Google News redirect
            link = entry.link
            if "news.google.com" in link:
                try:
                    resp2 = s.get(link, timeout=15, allow_redirects=True)
                    if resp2.url and "firstpost.com" in resp2.url:
                        link = resp2.url
                    else:
                        continue
                except:
                    continue

            if "firstpost.com" not in link:
                continue

            stats["found"] += 1

            # Check for duplicate
            if conn.execute("SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
                            (link, OUTLET_ID)).fetchone():
                continue

            resp3 = fetch(s, link)
            if not resp3:
                continue

            article = extract_article_text(resp3.text, link)
            if article["body_text"] and len(article["body_text"]) >= 100:
                year = None
                if article["date"]:
                    try:
                        year = int(article["date"][:4])
                    except:
                        pass

                if year and (year < 2013 or year > 2025):
                    continue

                if insert_article(conn, link, article["title"] or entry.title,
                                  article["author"], article["date"],
                                  article["body_text"], year or 2025):
                    stats["new"] += 1

    return stats


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    s = get_session()

    logger.info("=== Scraping Firstpost RSS feeds ===")
    rss_stats = scrape_rss_feeds(conn, s)
    logger.info(f"RSS: {rss_stats['found']} found, {rss_stats['new']} new")

    logger.info("\n=== Scraping Firstpost section pages ===")
    section_stats = scrape_section_pages(conn, s)
    logger.info(f"Sections: {section_stats['found']} found, {section_stats['new']} new")

    logger.info("\n=== Scraping Google News for Firstpost ===")
    gn_stats = scrape_google_news(conn, s)
    logger.info(f"Google News: {gn_stats['found']} found, {gn_stats['new']} new")

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    by_year = conn.execute("""
        SELECT SUBSTR(published_date, 1, 4) as year, COUNT(*) FROM articles
        WHERE outlet_id = ? AND year IS NOT NULL GROUP BY year ORDER BY year
    """, (OUTLET_ID,)).fetchall()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE. Total Firstpost articles: {total}")
    logger.info(f"By year:")
    for year, cnt in by_year:
        logger.info(f"  {year}: {cnt}")

    conn.close()


if __name__ == "__main__":
    main()
