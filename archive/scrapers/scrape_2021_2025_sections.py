"""Scrape 2021-2025 articles from major Indian news outlet section pages."""

import sqlite3
import time
import logging
import re
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
MAX_PAGES = 300
YEAR_MIN, YEAR_MAX = 2021, 2025

OUTLETS = {
    "timesofindia.indiatimes.com": {
        "slug": "toi", "base": "https://timesofindia.indiatimes.com",
        "sections": ["/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city", "/environment"],
        "paginate": "?page={N}",
    },
    "www.thehindu.com": {
        "slug": "the_hindu", "base": "https://www.thehindu.com",
        "sections": ["/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport", "/sci-tech", "/society"],
        "paginate": "/page/{N}/",
    },
    "indianexpress.com": {
        "slug": "indian_express", "base": "https://indianexpress.com",
        "sections": ["/section/india", "/section/world", "/section/opinion", "/section/politics", "/section/explained", "/section/business", "/section/sports", "/section/technology"],
        "paginate": "/page/{N}/",
    },
    "www.hindustantimes.com": {
        "slug": "hindustan_times", "base": "https://www.hindustantimes.com",
        "sections": ["/india-news", "/world-news", "/opinion", "/business", "/sports", "/education", "/cities"],
        "paginate": "?page={N}",
    },
    "economictimes.indiatimes.com": {
        "slug": "economic_times", "base": "https://economictimes.indiatimes.com",
        "sections": ["/news/economy", "/industry", "/markets", "/news", "/opinion", "/tech"],
        "paginate": "?page={N}",
    },
    "www.moneycontrol.com": {
        "slug": "moneycontrol", "base": "https://www.moneycontrol.com",
        "sections": ["/news/business", "/news/economy", "/news/markets", "/news/ipo", "/news/commodities", "/news/mutual-funds", "/news/technology"],
        "paginate": "/page/{N}",
    },
    "www.livemint.com": {
        "slug": "livemint", "base": "https://www.livemint.com",
        "sections": ["/industry", "/politics", "/opinion", "/markets", "/companies", "/technology", "/money"],
        "paginate": "/page/{N}",
    },
    "www.firstpost.com": {
        "slug": "firstpost", "base": "https://www.firstpost.com",
        "sections": ["/category/india", "/category/world", "/category/politics", "/category/business", "/category/tech", "/category/sports", "/category/entertainment"],
        "paginate": "/page/{N}/",
    },
    "thewire.in": {
        "slug": "the_wire", "base": "https://thewire.in",
        "sections": ["/politics", "/india", "/world", "/economy", "/science", "/culture", "/sports", "/health", "/environment"],
        "paginate": "/page/{N}/",
    },
    "scroll.in": {
        "slug": "scroll", "base": "https://scroll.in",
        "sections": ["/category/politics", "/category/india", "/category/world", "/category/culture", "/category/film-and-tv", "/category/business-and-economy"],
        "paginate": "/page/{N}",
    },
    "theprint.in": {
        "slug": "the_print", "base": "https://theprint.in",
        "sections": ["/national", "/politics", "/opinion", "/explained", "/world", "/economy", "/defence", "/science", "/health"],
        "paginate": "/page/{N}/",
    },
    "www.ndtv.com": {
        "slug": "ndtv", "base": "https://www.ndtv.com",
        "sections": ["/india-news", "/world-news", "/business", "/science", "/sports", "/opinion", "/cities", "/offbeat"],
        "paginate": "?page={N}",
    },
    "www.altnews.in": {
        "slug": "alt_news", "base": "https://www.altnews.in",
        "sections": ["/fact-check", "/category/news", "/category/latest-news"],
        "paginate": "/page/{N}/",
    },
    "www.indiatoday.in": {
        "slug": "india_today", "base": "https://www.indiatoday.in",
        "sections": ["/india", "/world", "/business", "/science", "/opinion", "/technology", "/education"],
        "paginate": "?page={N}",
    },
}


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-16000")
    return conn


def extract_links(soup, base_url, outlet_key):
    """Extract article links from a page."""
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href:
            continue
        full = urljoin(base_url, href) if not href.startswith("http") else href

        # Must be same domain
        if outlet_key not in full:
            continue

        # Skip non-article patterns
        skip = ["/video/", "/photos/", "/photo-", "/gallery/", "/topic/",
                "/tag/", "/author/", "/about", "/contact", "/privacy",
                "/terms", "/sitemap", "/rss", "/feed", "#", "javascript:",
                ".jpg", ".png", ".gif", ".pdf", ".xml", "/login", "/signup"]
        if any(s in full.lower() for s in skip):
            continue

        # Must look like an article URL (has path segments beyond section)
        path = full.split(outlet_key)[-1] if outlet_key in full else ""
        if path and len(path) > 10:
            links.add(full)

    return links


def extract_article(url, session):
    """Fetch and extract article content."""
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None

        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < 500:
            return None

        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta else None
        author = meta.author if meta else None
        date_str = meta.date if meta else None

        # Validate year
        if date_str:
            try:
                year = int(date_str[:4])
                if year < YEAR_MIN or year > YEAR_MAX:
                    return None
            except (ValueError, TypeError):
                return None

        return {
            "title": title,
            "author": author,
            "published_date": date_str,
            "body_text": body,
            "word_count": len(body.split()),
        }
    except Exception:
        return None


def article_exists(conn, url):
    """Check if article URL already exists."""
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def insert_article(conn, url, outlet_id, data):
    """Insert article into database."""
    try:
        conn.execute("""
            INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, published_date, title, author, body_text, word_count,
             is_complete, source_type, collection_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'direct_scrape', datetime('now'))
        """, (url, outlet_id, data["published_date"], data["title"], data["author"],
              data["body_text"], data["word_count"]))
        conn.commit()
        return True
    except Exception:
        return False


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })

    total_new = 0

    for domain, config in OUTLETS.items():
        # Get outlet_id
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (config["slug"],)).fetchone()
        if not row:
            logger.warning(f"Outlet {config['slug']} not found, skipping")
            continue
        outlet_id = row[0]

        outlet_new = 0
        logger.info(f"=== {config['slug']} (outlet_id={outlet_id}) ===")

        for section in config["sections"]:
            old_articles = 0  # Count articles older than 2020 in a row

            for page in range(1, MAX_PAGES + 1):
                paginate = config["paginate"].format(N=page)
                url = f"{config['base']}{section}{paginate}"

                try:
                    time.sleep(RATE_LIMIT)
                    resp = session.get(url, timeout=15, allow_redirects=True)
                    if resp.status_code != 200:
                        logger.debug(f"  {section} p{page}: HTTP {resp.status_code}")
                        break

                    soup = BeautifulSoup(resp.text, "lxml")
                    links = extract_links(soup, config["base"], domain)

                    if not links:
                        logger.debug(f"  {section} p{page}: no links")
                        break

                    page_new = 0
                    for link in links:
                        if article_exists(conn, link):
                            continue

                        time.sleep(RATE_LIMIT)
                        data = extract_article(link, session)
                        if not data:
                            continue

                        # Check year range
                        if data["published_date"]:
                            try:
                                year = int(data["published_date"][:4])
                                if year < YEAR_MIN:
                                    old_articles += 1
                                    if old_articles >= 10:
                                        break
                                    continue
                                elif year > YEAR_MAX:
                                    continue
                                else:
                                    old_articles = 0
                            except (ValueError, TypeError):
                                pass

                        if insert_article(conn, link, outlet_id, data):
                            page_new += 1
                            outlet_new += 1
                            total_new += 1

                    if page_new > 0:
                        logger.info(f"  {section} p{page}: +{page_new} (total: {outlet_new})")

                    if old_articles >= 10:
                        logger.info(f"  {section}: stopping at p{page} (too many old articles)")
                        break

                except Exception as e:
                    logger.debug(f"  {section} p{page}: {e}")
                    break

        logger.info(f"  {config['slug']}: +{outlet_new} new articles")

    logger.info(f"\nTOTAL: +{total_new} new articles from 2021-2025")
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"DB total: {total}")
    conn.close()


if __name__ == "__main__":
    main()
