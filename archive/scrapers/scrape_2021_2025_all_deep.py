#!/usr/bin/env python3
"""Scrape 2021-2025 articles from all major Indian news outlets."""

import sqlite3
import time
import re
import logging
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
TARGET_YEARS = {"2021", "2022", "2023", "2024", "2025"}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

OUTLETS = {
    "toi": {
        "base": "https://timesofindia.indiatimes.com",
        "sections": [
            "/india", "/world", "/business", "/sports", "/opinion",
            "/elections", "/city", "/environment"
        ],
        "paginate": "?page={N}",
        "max_pages": 200,
    },
    "the_hindu": {
        "base": "https://www.thehindu.com",
        "sections": [
            "/news/national", "/news/international", "/opinion",
            "/editorial", "/business", "/sport", "/sci-tech", "/society"
        ],
        "paginate": "/page/{N}/",
        "max_pages": 200,
    },
    "indian_express": {
        "base": "https://indianexpress.com",
        "sections": [
            "/section/india", "/section/world", "/section/opinion",
            "/section/politics", "/section/explained", "/section/business",
            "/section/sports", "/section/technology"
        ],
        "paginate": "/page/{N}/",
        "max_pages": 200,
    },
    "hindustan_times": {
        "base": "https://www.hindustantimes.com",
        "sections": [
            "/india-news", "/world-news", "/opinion", "/business",
            "/sports", "/education", "/cities"
        ],
        "paginate": "?page={N}",
        "max_pages": 200,
    },
    "economic_times": {
        "base": "https://economictimes.indiatimes.com",
        "sections": [
            "/news/economy", "/industry", "/markets", "/news",
            "/opinion", "/tech", "/wealth"
        ],
        "paginate": "?page={N}",
        "max_pages": 100,
    },
    "moneycontrol": {
        "base": "https://www.moneycontrol.com",
        "sections": [
            "/news/business", "/news/economy", "/news/markets",
            "/news/ipo", "/news/commodities", "/news/politics"
        ],
        "paginate": "/page/{N}",
        "max_pages": 100,
    },
    "livemint": {
        "base": "https://www.livemint.com",
        "sections": [
            "/industry", "/politics", "/opinion", "/markets", "/companies"
        ],
        "paginate": "/page/{N}",
        "max_pages": 100,
    },
    "firstpost": {
        "base": "https://www.firstpost.com",
        "sections": [
            "/category/india", "/category/world", "/category/politics",
            "/category/business", "/category/tech", "/category/sports"
        ],
        "paginate": "/page/{N}/",
        "max_pages": 200,
    },
    "the_wire": {
        "base": "https://thewire.in",
        "sections": [
            "/politics", "/india", "/world", "/economy",
            "/science", "/culture", "/sports"
        ],
        "paginate": "/page/{N}/",
        "max_pages": 200,
    },
    "scroll": {
        "base": "https://scroll.in",
        "sections": [
            "/category/politics", "/category/india",
            "/category/world", "/category/culture"
        ],
        "paginate": "/page/{N}",
        "max_pages": 200,
    },
    "the_print": {
        "base": "https://theprint.in",
        "sections": [
            "/national", "/politics", "/opinion", "/explained",
            "/world", "/economy"
        ],
        "paginate": "/page/{N}/",
        "max_pages": 200,
    },
    "ndtv": {
        "base": "https://www.ndtv.com",
        "sections": [
            "/india-news", "/world-news", "/business",
            "/science", "/sports", "/opinion"
        ],
        "paginate": "?page={N}",
        "max_pages": 200,
    },
    "alt_news": {
        "base": "https://www.altnews.in",
        "sections": ["/fact-check", "/category/news"],
        "paginate": "/page/{N}/",
        "max_pages": 200,
    },
    "india_today": {
        "base": "https://www.indiatoday.in",
        "sections": [
            "/india", "/world", "/business", "/science", "/opinion"
        ],
        "paginate": "?page={N}",
        "max_pages": 200,
    },
}


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-8000")
    return conn


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    return row[0] if row else None


def url_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url=? LIMIT 1", (url,)
    ).fetchone()
    return row is not None


def insert_article(conn, outlet_id, url, title, author, date_str, body_text, word_count):
    try:
        conn.execute(
            """INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, published_date, title, author, body_text,
             word_count, source_type, is_complete, collection_date)
            VALUES (?,?,?,?,?,?,?,?,1,datetime('now'))""",
            (url, outlet_id, date_str, title, author, body_text, word_count, "direct_scrape")
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def extract_date_from_text(text):
    """Try to parse a date string into YYYY-MM-DD format."""
    if not text:
        return None
    for fmt in ["%Y-%m-%d", "%B %d, %Y", "%d %B %Y", "%b %d, %Y", "%d %b %Y",
                "%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y"]:
        try:
            dt = datetime.strptime(text.strip(), fmt)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    # Try regex for year
    m = re.search(r'(\d{4})-(\d{2})-(\d{2})', text)
    if m:
        return m.group(0)
    return None


def year_in_range(date_str):
    if not date_str:
        return False
    year = date_str[:4]
    return year in TARGET_YEARS


def fetch_article(session, url, timeout=15):
    """Fetch and extract an article."""
    try:
        resp = session.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < 500:
            return None
        meta = extract_metadata(resp.text, default_url=url)
        title = meta.title if meta else None
        author = meta.author if meta else None
        date_str = None
        if meta and meta.date:
            date_str = extract_date_from_text(meta.date)
        if not date_str:
            # Try to find date in HTML
            soup = BeautifulSoup(resp.text, "html.parser")
            for tag in soup.find_all("time"):
                dt = tag.get("datetime", "")
                date_str = extract_date_from_text(dt)
                if date_str:
                    break
            if not date_str:
                for meta_tag in soup.find_all("meta", attrs={"property": "article:published_time"}):
                    date_str = extract_date_from_text(meta_tag.get("content", ""))
                    if date_str:
                        break
        word_count = len(body.split())
        return {"title": title, "author": author, "date": date_str, "body": body, "word_count": word_count}
    except Exception as e:
        logger.debug(f"Fetch error for {url}: {e}")
        return None


def extract_links(soup, base_url):
    """Extract article links from a page."""
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("/"):
            href = urljoin(base_url, href)
        if not href.startswith("http"):
            continue
        # Filter out non-article links
        if any(skip in href for skip in [
            "/video/", "/photos/", "/gallery/", "/live-tv/", "/podcast/",
            "javascript:", "mailto:", "#", ".pdf", ".jpg", ".png", ".gif",
            "/tag/", "/author/", "/page/", "/category/",
        ]):
            continue
        # Must look like an article URL
        if re.search(r'/\d{4}/\d{2}/', href) or re.search(r'/article/', href) or \
           re.search(r'/news/', href) or re.search(r'/\w+-\w+', href.split("/")[-1]):
            links.add(href)
    return links


def scrape_outlet(conn, session, slug, config):
    """Scrape a single outlet's sections."""
    outlet_id = get_outlet_id(conn, slug)
    if not outlet_id:
        logger.warning(f"Outlet {slug} not found in DB")
        return 0

    base_url = config["base"]
    total_new = 0
    old_article_streak = 0

    for section in config["sections"]:
        section_new = 0
        for page_num in range(1, config["max_pages"] + 1):
            if old_article_streak > 50:
                break

            paginate = config["paginate"].format(N=page_num)
            url = f"{base_url}{section}{paginate}"

            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, timeout=15, allow_redirects=True)
                if resp.status_code != 200:
                    logger.debug(f"  [{slug}] {section} page {page_num}: HTTP {resp.status_code}")
                    break

                soup = BeautifulSoup(resp.text, "html.parser")
                links = extract_links(soup, base_url)

                if not links:
                    logger.debug(f"  [{slug}] {section} page {page_num}: no links")
                    break

                page_new = 0
                for link in links:
                    if url_exists(conn, link):
                        continue

                    time.sleep(RATE_LIMIT)
                    article = fetch_article(session, link)
                    if not article:
                        continue

                    if not year_in_range(article["date"]):
                        old_article_streak += 1
                        continue

                    old_article_streak = 0
                    if insert_article(conn, outlet_id, link, article["title"],
                                      article["author"], article["date"], article["body"],
                                      article["word_count"]):
                        page_new += 1
                        section_new += 1
                        total_new += 1

                if page_new > 0:
                    logger.info(f"  [{slug}] {section} p{page_num}: +{page_new} new")
                if total_new % 20 == 0 and total_new > 0:
                    logger.info(f"  [{slug}] Total new so far: {total_new}")

            except Exception as e:
                logger.debug(f"  [{slug}] {section} page {page_num} error: {e}")
                break

        if section_new > 0:
            logger.info(f"  [{slug}] {section}: {section_new} new articles")

    return total_new


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    # Get existing 2021-2025 counts
    existing = conn.execute(
        "SELECT SUBSTR(published_date,1,4) as y, COUNT(*) FROM articles "
        "WHERE y IN ('2021','2022','2023','2024','2025') GROUP BY y"
    ).fetchall()
    logger.info(f"Existing 2021-2025 articles: {dict(existing)}")

    total_all = 0
    for slug, config in OUTLETS.items():
        logger.info(f"\n=== Scraping {slug} ===")
        new = scrape_outlet(conn, session, slug, config)
        total_all += new
        logger.info(f"  {slug}: +{new} new articles")

    # Final stats
    final = conn.execute(
        "SELECT SUBSTR(published_date,1,4) as y, COUNT(*) FROM articles "
        "WHERE y IN ('2021','2022','2023','2024','2025') GROUP BY y"
    ).fetchall()
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: +{total_all} new articles total")
    logger.info(f"2021-2025 final counts: {dict(final)}")

    conn.close()


if __name__ == "__main__":
    main()
