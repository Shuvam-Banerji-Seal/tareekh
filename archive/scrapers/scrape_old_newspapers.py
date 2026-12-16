"""Scrape historical Indian news from old newspaper archives and blogs.

Targets defunct or dormant Indian news sources from 2000-2015.
"""

import sqlite3
import re
import time
import logging
from datetime import datetime
from urllib.parse import urlparse

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2.0
MIN_BODY_LEN = 500

# Old/defunct Indian news sources
OLD_SOURCES = [
    # Tehelka (defunct 2018)
    ("tehelka.com", None, [
        "https://www.tehelka.com/category/politics/",
        "https://www.tehelka.com/category/national/",
        "https://www.tehelka.com/category/investigation/",
    ]),
    # DNA India (defunct 2022)
    ("dnaindia.com", None, [
        "https://www.dnaindia.com/india",
        "https://www.dnaindia.com/world",
        "https://www.dnaindia.com/business",
    ]),
    # Mumbai Mirror (defunct 2020)
    ("mumbaimirror.com", None, [
        "https://mumbaimirror.com/news",
        "https://mumbaimirror.com/opinion",
    ]),
    # Asian Age
    ("asianage.com", None, [
        "https://www.asianage.com/india",
        "https://www.asianage.com/world",
    ]),
    # Free Press Journal
    ("freepressjournal.in", None, [
        "https://www.freepressjournal.in/india",
        "https://www.freepressjournal.in/business",
    ]),
    # Outlook India
    ("outlookindia.com", None, [
        "https://www.outlookindia.com/national",
        "https://www.outlookindia.com/business",
        "https://www.outlookindia.com/world",
    ]),
    # Frontline
    ("frontline.in", None, [
        "https://frontline.in/politics/",
        "https://frontline.in/economy/",
        "https://frontline.in/society/",
    ]),
    # The Caravan
    ("caravanmagazine.in", None, [
        "https://caravanmagazine.in/politics",
        "https://caravanmagazine.in/reportage",
    ]),
    # Open Magazine
    ("openthemagazine.com", None, [
        "https://openthemagazine.com/cover-stories/",
        "https://openthemagazine.com/ground-report/",
    ]),
    # Rediff
    ("rediff.com", None, [
        "https://www.rediff.com/news",
        "https://www.rediff.com/business",
    ]),
    # Sify News
    ("sify.com", None, [
        "https://news.sify.com/",
    ]),
    # OneIndia
    ("oneindia.com", None, [
        "https://www.oneindia.com/india/",
        "https://www.oneindia.com/politics/",
    ]),
    # Deccan Herald
    ("deccanherald.com", None, [
        "https://www.deccanherald.com/national",
        "https://www.deccanherald.com/business",
    ]),
    # The Tribune
    ("tribuneindia.com", None, [
        "https://www.tribuneindia.com/news/nation",
        "https://www.tribuneindia.com/news/business",
    ]),
    # New Indian Express
    ("newindianexpress.com", None, [
        "https://www.newindianexpress.com/nation/",
        "https://www.newindianexpress.com/business/",
    ]),
    # India Today (older articles)
    ("indiatoday.in", None, [
        "https://www.indiatoday.in/india",
        "https://www.indiatoday.in/world",
    ]),
    # India TV
    ("indiatvnews.com", None, [
        "https://www.indiatvnews.com/india",
        "https://www.indiatvnews.com/world",
    ]),
    # News18
    ("news18.com", None, [
        "https://www.news18.com/news/india/",
        "https://www.news18.com/news/world/",
    ]),
]


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=120000")
    return conn


def get_wayback_urls(session, domain, path="/*", from_year=1998, to_year=2015, limit=300):
    """Get archived URLs from Wayback Machine CDX API."""
    cdx_api = "https://web.archive.org/cdx/search/cdx"
    params = {
        "url": f"{domain}{path}",
        "output": "json",
        "fl": "original,timestamp,statuscode",
        "filter": "statuscode:200",
        "from": f"{from_year}0101",
        "to": f"{to_year}1231",
        "limit": limit,
        "collapse": "urlkey",
    }
    try:
        time.sleep(2)
        resp = session.get(cdx_api, params=params, timeout=60)
        if resp.status_code != 200:
            return []
        data = resp.json()
        urls = []
        for row in data[1:]:  # Skip header
            url = row[0]
            skip = ["/tag/", "/category/", "/author/", "/page/", "/feed/",
                    "/wp-admin", "/wp-content", "/search", "/login",
                    ".css", ".js", ".jpg", ".png", ".gif", ".pdf", ".mp4",
                    "/slideshow/", "/photo-gallery/", "/videos/", "/poll/",
                    "/quiz/", "/cartoon/", "/meme/"]
            if any(s in url.lower() for s in skip):
                continue
            urls.append(url)
        return urls
    except Exception as e:
        logger.debug(f"CDX API error for {domain}: {e}")
        return []


def fetch_wayback_article(session, url):
    """Fetch article via Wayback Machine."""
    wayback_url = f"https://web.archive.org/web/{url}"
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(wayback_url, timeout=30)
        if resp.status_code != 200:
            return None

        html = resp.text
        # Remove Wayback toolbar
        html = re.sub(r'<!-- BEGIN WAYBACK TOOLBAR INSERT -->.*?<!-- END WAYBACK TOOLBAR INSERT -->',
                      '', html, flags=re.DOTALL)

        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < MIN_BODY_LEN:
            return None

        meta = extract_metadata(html, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
            "word_count": len(body.split()),
        }
    except Exception as e:
        logger.debug(f"Wayback fetch error {url}: {e}")
        return None


def url_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    return row is not None


def fetch_article(session, url):
    try:
        resp = session.get(url, timeout=30, allow_redirects=True)
        if resp.status_code != 200:
            return None

        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < MIN_BODY_LEN:
            return None

        meta = extract_metadata(html, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
            "word_count": len(body.split()),
        }
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
        return None


def insert_article(conn, url, article_data, outlet_id):
    try:
        cursor = conn.execute("""
            INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, published_date, title, author, body_text,
             word_count, source_type, is_complete, article_type, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'old_archive', 1, 'news', 'en')
        """, (
            url, outlet_id,
            article_data.get("date"),
            article_data.get("title"),
            article_data.get("author"),
            article_data.get("body_text"),
            article_data.get("word_count"),
        ))
        conn.commit()
        return cursor.rowcount > 0
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_source(session, conn, source_name, outlet_id, urls):
    """Scrape a source's pages for article links."""
    stats = {"found": 0, "new": 0, "fetched": 0, "failed": 0}

    for page_url in urls:
        logger.info(f"  Scraping: {page_url}")

        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(page_url, timeout=30)
            if resp.status_code != 200:
                continue

            soup = BeautifulSoup(resp.text, "lxml")
            links = set()

            for a in soup.find_all("a", href=True):
                href = a["href"]
                if href.startswith("/"):
                    parsed = urlparse(page_url)
                    href = f"{parsed.scheme}://{parsed.netloc}{href}"
                if href.startswith("http") and source_name in href:
                    links.add(href)

            for link in links:
                stats["found"] += 1

                if url_exists(conn, link):
                    continue

                time.sleep(RATE_LIMIT)
                article_data = fetch_article(session, link)

                if not article_data:
                    stats["failed"] += 1
                    continue

                stats["fetched"] += 1

                if insert_article(conn, link, article_data, outlet_id):
                    stats["new"] += 1
                    logger.info(f"    +1 {article_data.get('title', '')[:60]}")

        except Exception as e:
            logger.debug(f"Error on {page_url}: {e}")

    return stats


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0",
    })

    total_stats = {"found": 0, "new": 0, "fetched": 0, "failed": 0}

    for domain, outlet_id, urls in OLD_SOURCES:
        logger.info(f"\n=== {domain} ===")

        try:
            # Try live site first
            stats = scrape_source(session, conn, domain, outlet_id, urls)
            for key in total_stats:
                total_stats[key] += stats[key]
            logger.info(f"  Live: {stats}")

            # If few articles found, try Wayback Machine for old content
            if stats["new"] < 20:
                logger.info(f"  Trying Wayback Machine for {domain} (2000-2015)...")
                wayback_urls = get_wayback_urls(session, domain, "/*", 2000, 2015, 200)
                logger.info(f"  Found {len(wayback_urls)} Wayback URLs")

                wayback_new = 0
                for url in wayback_urls:
                    if url_exists(conn, url):
                        continue

                    article_data = fetch_wayback_article(session, url)
                    if not article_data:
                        continue

                    if insert_article(conn, url, article_data, outlet_id):
                        wayback_new += 1
                        if wayback_new % 10 == 0:
                            logger.info(f"    Wayback: +{wayback_new} articles")

                total_stats["new"] += wayback_new
                logger.info(f"  Wayback: +{wayback_new} articles")

        except Exception as e:
            logger.error(f"{domain} failed: {e}")

    # Final stats
    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Total articles in DB: {total_articles}")
    logger.info(f"  This run: {total_stats}")

    conn.close()


if __name__ == "__main__":
    main()
