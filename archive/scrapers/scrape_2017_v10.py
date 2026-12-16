"""Scrape 2017 articles from all major Indian news outlets via section pages."""

import sqlite3
import time
import logging
import re
import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 2
YEAR = "2017"

OUTLETS = {
    "toi": {
        "base": "https://timesofindia.indiatimes.com",
        "sections": [
            "/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city",
        ],
        "page_param": "?page={N}",
        "max_pages": 300,
        "link_pattern": re.compile(r"articleshow/\d+\.cms"),
    },
    "the_hindu": {
        "base": "https://www.thehindu.com",
        "sections": [
            "/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport",
        ],
        "page_param": "?page={N}",
        "max_pages": 200,
        "link_pattern": re.compile(r"/article\d+\.ece"),
    },
    "indian_express": {
        "base": "https://indianexpress.com",
        "sections": [
            "/section/india", "/section/world", "/section/opinion", "/section/politics",
        ],
        "page_param": "/page/{N}",
        "max_pages": 300,
        "link_pattern": re.compile(r"/article/"),
    },
    "hindustan_times": {
        "base": "https://www.hindustantimes.com",
        "sections": [
            "/india-news", "/world-news", "/opinion", "/business", "/sports",
        ],
        "page_param": "?page={N}",
        "max_pages": 300,
        "link_pattern": re.compile(r"/story-"),
    },
    "economic_times": {
        "base": "https://economictimes.indiatimes.com",
        "sections": [
            "/news/economy", "/industry", "/markets", "/news", "/opinion",
        ],
        "page_param": "?page={N}",
        "max_pages": 300,
        "link_pattern": re.compile(r"articleshow/\d+\.cms"),
    },
    "moneycontrol": {
        "base": "https://www.moneycontrol.com",
        "sections": [
            "/news/business", "/news/economy", "/news/markets",
        ],
        "page_param": "/page/{N}",
        "max_pages": 200,
        "link_pattern": re.compile(r"/news/"),
    },
    "firstpost": {
        "base": "https://www.firstpost.com",
        "sections": [
            "/category/india", "/category/world", "/category/politics", "/category/business",
        ],
        "page_param": "/page/{N}",
        "max_pages": 200,
        "link_pattern": re.compile(r"/category/"),
    },
    "the_wire": {
        "base": "https://thewire.in",
        "sections": [
            "/politics", "/india", "/world", "/economy", "/science", "/culture",
        ],
        "page_param": "/page/{N}",
        "max_pages": 200,
        "link_pattern": re.compile(r"thewire\.in/\d+"),
    },
    "scroll": {
        "base": "https://scroll.in",
        "sections": [
            "/category/politics", "/category/india", "/category/world", "/category/culture",
        ],
        "page_param": "/page/{N}",
        "max_pages": 200,
        "link_pattern": re.compile(r"/article/\d+"),
    },
    "ndtv": {
        "base": "https://www.ndtv.com",
        "sections": [
            "/india-news", "/world-news", "/business", "/science", "/sports",
        ],
        "page_param": "?page={N}",
        "max_pages": 200,
        "link_pattern": re.compile(r"ndtv\.com/.+/\d{5,}"),
    },
    "india_today": {
        "base": "https://www.indiatoday.in",
        "sections": [
            "/india", "/world", "/business", "/science", "/opinion",
        ],
        "page_param": "?page={N}",
        "max_pages": 200,
        "link_pattern": re.compile(r"indiatoday\.in/.+/.+"),
    },
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def is_2017(date_str):
    if not date_str:
        return False
    return date_str.startswith("2017")


def extract_links(soup, base, pattern):
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("/"):
            href = base + href
        if pattern.search(href):
            links.add(href)
    return links


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0
    total_skipped = 0
    total_errors = 0

    for outlet_slug, cfg in OUTLETS.items():
        outlet_row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (outlet_slug,)).fetchone()
        if not outlet_row:
            continue
        outlet_id = outlet_row[0]

        logger.info(f"=== {outlet_slug} (id={outlet_id}) ===")
        outlet_new = 0

        for section in cfg["sections"]:
            consecutive_old = 0
            for page in range(1, cfg["max_pages"] + 1):
                page_url = cfg["base"] + section + cfg["page_param"].format(N=page)
                try:
                    time.sleep(RATE)
                    resp = session.get(page_url, timeout=20)
                    if resp.status_code != 200:
                        break
                except Exception as e:
                    logger.debug(f"  Fetch error {page_url}: {e}")
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = extract_links(soup, cfg["base"], cfg["link_pattern"])

                if not links:
                    break

                page_old = 0
                for url in links:
                    # Check if already in DB
                    exists = conn.execute(
                        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
                    ).fetchone()
                    if exists:
                        page_old += 1
                        continue

                    try:
                        time.sleep(RATE)
                        art_resp = session.get(url, timeout=20)
                        if art_resp.status_code != 200:
                            total_errors += 1
                            continue

                        body = trafilatura_extract(art_resp.text, include_comments=False, url=url)
                        if not body or len(body) < 500:
                            total_skipped += 1
                            continue

                        meta = extract_metadata(art_resp.text, default_url=url)
                        date = meta.date if meta else None
                        if not is_2017(date):
                            total_skipped += 1
                            continue

                        title = meta.title if meta else None
                        author = meta.author if meta else None
                        wc = len(body.split())

                        conn.execute(
                            """INSERT OR IGNORE INTO articles
                            (canonical_url, outlet_id, published_date, published_date_precision,
                             title, author, body_text, source_type, word_count, is_complete,
                             language, article_type)
                            VALUES (?, ?, ?, 'exact', ?, ?, ?, 'direct_scrape', ?, 1, 'en', 'news')""",
                            (url, outlet_id, date, title, author, body, wc),
                        )
                        conn.commit()
                        outlet_new += 1
                        total_new += 1

                        if total_new % 20 == 0:
                            logger.info(f"  {outlet_slug}: {total_new} total new articles")

                    except Exception as e:
                        total_errors += 1
                        logger.debug(f"  Article error: {e}")

                # Check if most articles on this page are from 2016 or earlier
                if page_old > len(links) * 0.7:
                    consecutive_old += 1
                    if consecutive_old >= 2:
                        break
                else:
                    consecutive_old = 0

        logger.info(f"  {outlet_slug} done: +{outlet_new} new")

    logger.info(f"\nDone: {total_new} new, {total_skipped} skipped, {total_errors} errors")
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"Total articles in DB: {total}")
    conn.close()


if __name__ == "__main__":
    main()
