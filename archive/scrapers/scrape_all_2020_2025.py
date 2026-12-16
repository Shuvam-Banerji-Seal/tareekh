"""Scrape all major Indian news outlets for 2020-2025 articles."""

import sqlite3
import re
import time
import logging
import gc
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
import feedparser

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500
TARGET_YEARS = set(range(2020, 2026))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def insert_article(conn, outlet_id, url, title, author, body_text, published_date, section=None):
    if not body_text or len(body_text) < MIN_BODY:
        return False
    if url_exists(conn, url):
        return False

    word_count = len(body_text.split())
    date_precision = "day" if published_date and len(published_date) >= 10 else "month" if published_date and len(published_date) >= 7 else "year"

    try:
        conn.execute("""
            INSERT OR IGNORE INTO articles (canonical_url, outlet_id, title, author, body_text,
                published_date, published_date_precision, section, article_type, word_count,
                is_complete, source_type, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'news', ?, 1, 'direct_scrape', 'en')
        """, (url, outlet_id, title, author, body_text, published_date, date_precision, section, word_count))
        conn.commit()
        return True
    except:
        return False


def fetch_page(session, url):
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code == 200:
            return resp.text
    except:
        pass
    return None


def extract_article(session, url):
    html = fetch_page(session, url)
    if not html:
        return None

    body = trafilatura_extract(html, include_comments=False, include_tables=True, url=url)
    if not body or len(body) < MIN_BODY:
        return None

    meta = extract_metadata(html, default_url=url)
    return {
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "date": meta.date if meta else None,
        "body": body,
    }


def extract_links(soup, base_url, link_filter):
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href.startswith("http"):
            href = base_url.rstrip("/") + "/" + href.lstrip("/")
        if link_filter(href):
            if href not in links:
                links.append(href)
    return links


def is_article_url(url):
    skip = ["/category/", "/tag/", "/page/", "/author/", "/search/", "/login/", "/subscribe/",
            "/about/", "/contact/", "/privacy/", "/terms/", "/feed/", "/rss/", "/wp-json/",
            "/wp-admin/", "/wp-login/", "#", "javascript:", "mailto:"]
    url_lower = url.lower()
    for s in skip:
        if s in url_lower:
            return False
    # Must have a path beyond domain
    parts = url.split("/")
    if len(parts) < 4:
        return False
    return True


def scrape_section_pages(session, conn, outlet_id, base_url, sections, slug):
    inserted = 0
    for section_path in sections:
        for page in range(1, 100):
            url = f"{base_url.rstrip('/')}{section_path}?page={page}" if "?" not in section_path else f"{base_url.rstrip('/')}{section_path}&page={page}"
            if page == 1:
                url = f"{base_url.rstrip('/')}{section_path}"

            html = fetch_page(session, url)
            if not html:
                break

            soup = BeautifulSoup(html, "lxml")
            links = extract_links(soup, base_url, is_article_url)

            if not links:
                break

            for link in links[:50]:  # Limit per page
                if url_exists(conn, link):
                    continue

                article = extract_article(session, link)
                if not article:
                    continue

                # Check date range
                if article.get("date"):
                    try:
                        year = int(article["date"][:4])
                        if year not in TARGET_YEARS:
                            continue
                    except:
                        continue

                if insert_article(conn, outlet_id, link, article["title"], article["author"],
                                  article["body"], article.get("date"), section_path):
                    inserted += 1
                    if inserted % 20 == 0:
                        logger.info(f"[{slug}] {inserted} articles inserted")

            gc.collect()

    return inserted


def scrape_rss_feeds(session, conn, outlet_id, feeds, slug):
    inserted = 0
    for feed_url in feeds:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries[:200]:
                link = entry.get("link")
                if not link or url_exists(conn, link):
                    continue

                # Check date
                published = entry.get("published_parsed") or entry.get("updated_parsed")
                if published:
                    year = published.tm_year
                    if year not in TARGET_YEARS:
                        continue

                article = extract_article(session, link)
                if not article:
                    continue

                date_str = None
                if published:
                    date_str = f"{published.tm_year}-{published.tm_mon:02d}-{published.tm_mday:02d}"

                if insert_article(conn, outlet_id, link, article["title"], article["author"],
                                  article["body"], date_str):
                    inserted += 1
                    if inserted % 20 == 0:
                        logger.info(f"[{slug}] {inserted} articles inserted")
        except Exception as e:
            logger.debug(f"RSS error {feed_url}: {e}")

    return inserted


OUTLETS = [
    {
        "slug": "the_wire",
        "sections": ["/category/politics/", "/category/india/", "/category/world/",
                      "/category/economy/", "/category/science/", "/category/culture/"],
        "feeds": ["https://thewire.in/feed"],
    },
    {
        "slug": "scroll",
        "sections": ["/category/politics/", "/category/india/", "/category/world/",
                      "/category/culture/", "/category/film-and-tv/"],
        "feeds": ["https://scroll.in/feed"],
    },
    {
        "slug": "the_print",
        "sections": ["/national/", "/politics/", "/opinion/", "/explained/", "/world/"],
        "feeds": ["https://theprint.in/feed"],
    },
    {
        "slug": "ndtv",
        "sections": ["/india-news", "/world-news", "/business", "/science", "/sports", "/opinion"],
        "feeds": ["https://feeds.feedburner.com/ndtvnews-top-stories",
                  "https://feeds.feedburner.com/ndtvnews-latest"],
    },
    {
        "slug": "the_hindu",
        "sections": ["/news/national/", "/news/international/", "/opinion/", "/editorial/",
                      "/business/", "/sport/", "/sci-tech/"],
        "feeds": ["https://www.thehindu.com/feeder/default.rss"],
    },
    {
        "slug": "indian_express",
        "sections": ["/section/india/", "/section/world/", "/section/opinion/",
                      "/section/politics/", "/section/explained/"],
        "feeds": ["https://indianexpress.com/feed/"],
    },
    {
        "slug": "hindustan_times",
        "sections": ["/india-news/", "/world-news/", "/opinion/", "/business/", "/sports/"],
        "feeds": ["https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml"],
    },
    {
        "slug": "toi",
        "sections": ["/india/", "/world/", "/business/", "/sports/", "/opinion/"],
        "feeds": ["https://timesofindia.indiatimes.com/rssfeedstopstories.cms"],
    },
    {
        "slug": "firstpost",
        "sections": ["/category/india/", "/category/world/", "/category/business/",
                      "/category/politics/"],
        "feeds": ["https://www.firstpost.com/feed"],
    },
    {
        "slug": "india_today",
        "sections": ["/india/", "/world/", "/business/"],
        "feeds": ["https://www.indiatoday.in/rss/home"],
    },
    {
        "slug": "economic_times",
        "sections": ["/news/economy/", "/industry/", "/markets/"],
        "feeds": [],
    },
    {
        "slug": "moneycontrol",
        "sections": ["/news/business/", "/news/economy/", "/news/markets/"],
        "feeds": [],
    },
    {
        "slug": "livemint",
        "sections": ["/industry/", "/politics/", "/opinion/"],
        "feeds": [],
    },
]


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_inserted = 0

    for outlet in OUTLETS:
        slug = outlet["slug"]
        outlet_id = get_outlet_id(conn, slug)
        if not outlet_id:
            logger.warning(f"Outlet {slug} not found in DB, skipping")
            continue

        existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
        logger.info(f"\n=== {slug} (existing: {existing}) ===")

        base_url = conn.execute("SELECT base_url FROM outlets WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]

        # Scrape RSS feeds
        if outlet["feeds"]:
            logger.info(f"  RSS feeds: {len(outlet['feeds'])}")
            inserted = scrape_rss_feeds(session, conn, outlet_id, outlet["feeds"], slug)
            total_inserted += inserted
            logger.info(f"  RSS: +{inserted}")

        # Scrape section pages
        if outlet["sections"]:
            logger.info(f"  Sections: {len(outlet['sections'])}")
            inserted = scrape_section_pages(session, conn, outlet_id, base_url, outlet["sections"], slug)
            total_inserted += inserted
            logger.info(f"  Sections: +{inserted}")

        final = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
        logger.info(f"  {slug} total: {final}")

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_year = conn.execute("""
        SELECT SUBSTR(published_date, 1, 4) as year, COUNT(*)
        FROM articles WHERE year BETWEEN '2020' AND '2025'
        GROUP BY year ORDER BY year
    """).fetchall()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: +{total_inserted} articles inserted")
    logger.info(f"Total articles: {total}")
    logger.info("By year (2020-2025):")
    for year, cnt in by_year:
        logger.info(f"  {year}: {cnt}")

    conn.close()


if __name__ == "__main__":
    main()
