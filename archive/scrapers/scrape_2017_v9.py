"""Scrape 2017 articles from major Indian news outlets via section page pagination."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
YEAR = 2017

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

OUTLETS = {
    "toi": {
        "slug": "times_of_india",
        "sections": [
            ("https://timesofindia.indiatimes.com/india", "?page={N}"),
            ("https://timesofindia.indiatimes.com/world", "?page={N}"),
            ("https://timesofindia.indiatimes.com/business", "?page={N}"),
            ("https://timesofindia.indiatimes.com/sports", "?page={N}"),
            ("https://timesofindia.indiatimes.com/opinion", "?page={N}"),
            ("https://timesofindia.indiatimes.com/elections", "?page={N}"),
            ("https://timesofindia.indiatimes.com/city", "?page={N}"),
        ],
        "max_pages": 300,
    },
    "the_hindu": {
        "slug": "the_hindu",
        "sections": [
            ("https://www.thehindu.com/news/national/", "page/{N}/"),
            ("https://www.thehindu.com/news/international/", "page/{N}/"),
            ("https://www.thehindu.com/opinion/", "page/{N}/"),
            ("https://www.thehindu.com/editorial/", "page/{N}/"),
            ("https://www.thehindu.com/business/", "page/{N}/"),
            ("https://www.thehindu.com/sport/", "page/{N}/"),
        ],
        "max_pages": 200,
    },
    "indian_express": {
        "slug": "indian_express",
        "sections": [
            ("https://indianexpress.com/section/india/", "page/{N}/"),
            ("https://indianexpress.com/section/world/", "page/{N}/"),
            ("https://indianexpress.com/section/opinion/", "page/{N}/"),
            ("https://indianexpress.com/section/politics/", "page/{N}/"),
        ],
        "max_pages": 200,
    },
    "hindustan_times": {
        "slug": "hindustan_times",
        "sections": [
            ("https://www.hindustantimes.com/india-news", "?page={N}"),
            ("https://www.hindustantimes.com/world-news", "?page={N}"),
            ("https://www.hindustantimes.com/opinion", "?page={N}"),
            ("https://www.hindustantimes.com/business", "?page={N}"),
            ("https://www.hindustantimes.com/sports", "?page={N}"),
        ],
        "max_pages": 200,
    },
    "economic_times": {
        "slug": "economic_times",
        "sections": [
            ("https://economictimes.indiatimes.com/news/economy", "?page={N}"),
            ("https://economictimes.indiatimes.com/industry", "?page={N}"),
            ("https://economictimes.indiatimes.com/markets", "?page={N}"),
            ("https://economictimes.indiatimes.com/news", "?page={N}"),
            ("https://economictimes.indiatimes.com/opinion", "?page={N}"),
        ],
        "max_pages": 200,
    },
    "moneycontrol": {
        "slug": "moneycontrol",
        "sections": [
            ("https://www.moneycontrol.com/news/business", "/page/{N}"),
            ("https://www.moneycontrol.com/news/economy", "/page/{N}"),
            ("https://www.moneycontrol.com/news/markets", "/page/{N}"),
        ],
        "max_pages": 200,
    },
    "firstpost": {
        "slug": "firstpost",
        "sections": [
            ("https://www.firstpost.com/category/india", "/page/{N}"),
            ("https://www.firstpost.com/category/world", "/page/{N}"),
            ("https://www.firstpost.com/category/politics", "/page/{N}"),
            ("https://www.firstpost.com/category/business", "/page/{N}"),
        ],
        "max_pages": 200,
    },
    "the_wire": {
        "slug": "the_wire",
        "sections": [
            ("https://thewire.in/politics", "/page/{N}"),
            ("https://thewire.in/india", "/page/{N}"),
            ("https://thewire.in/world", "/page/{N}"),
            ("https://thewire.in/economy", "/page/{N}"),
            ("https://thewire.in/science", "/page/{N}"),
            ("https://thewire.in/culture", "/page/{N}"),
        ],
        "max_pages": 200,
    },
    "scroll": {
        "slug": "scroll",
        "sections": [
            ("https://scroll.in/category/politics", "/page/{N}"),
            ("https://scroll.in/category/india", "/page/{N}"),
            ("https://scroll.in/category/world", "/page/{N}"),
            ("https://scroll.in/category/culture", "/page/{N}"),
        ],
        "max_pages": 200,
    },
    "ndtv": {
        "slug": "ndtv",
        "sections": [
            ("https://www.ndtv.com/india-news", "?page={N}"),
            ("https://www.ndtv.com/world-news", "?page={N}"),
            ("https://www.ndtv.com/business", "?page={N}"),
            ("https://www.ndtv.com/science", "?page={N}"),
            ("https://www.ndtv.com/sports", "?page={N}"),
        ],
        "max_pages": 200,
    },
    "india_today": {
        "slug": "india_today",
        "sections": [
            ("https://www.indiatoday.in/india", "?page={N}"),
            ("https://www.indiatoday.in/world", "?page={N}"),
            ("https://www.indiatoday.in/business", "?page={N}"),
            ("https://www.indiatoday.in/science", "?page={N}"),
            ("https://www.indiatoday.in/opinion", "?page={N}"),
        ],
        "max_pages": 200,
    },
}


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-8000")
    return conn


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    return row[0] if row else None


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?",
        (url, outlet_id)
    ).fetchone()
    return row is not None


def extract_links(soup, base_url):
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("/"):
            href = base_url.rstrip("/") + href
        if href.startswith("http") and base_url.split("//")[1].split("/")[0] in href:
            # Filter out non-article URLs
            if any(skip in href for skip in ["/video/", "/photo/", "/topic/", "/author/", "/page/", ".cms?page=", "javascript:", "#"]):
                continue
            if href not in links:
                links.append(href)
    return links


def is_2017_article(date_str):
    if not date_str:
        return False
    try:
        return date_str.startswith("2017")
    except:
        return False


def scrape_article(session, url):
    try:
        resp = session.get(url, timeout=15)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True, url=url)
        if not body or len(body) < 500:
            return None
        meta = extract_metadata(resp.text, default_url=url)
        return {
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
            "body_text": body,
            "word_count": len(body.split()),
        }
    except Exception as e:
        logger.debug(f"Error scraping {url}: {e}")
        return None


def insert_article(conn, url, outlet_id, data):
    if url_exists(conn, url, outlet_id):
        return False
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, published_date, title, author,
               body_text, word_count, is_complete, source_type, language, article_type)
               VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'direct_scrape', 'en', 'news')""",
            (url, outlet_id, data.get("date"), data.get("title"), data.get("author"),
             data.get("body_text"), data.get("word_count"))
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0
    total_skipped = 0

    for outlet_key, config in OUTLETS.items():
        outlet_id = get_outlet_id(conn, config["slug"])
        if not outlet_id:
            logger.warning(f"Outlet {config['slug']} not found, skipping")
            continue

        outlet_new = 0
        outlet_old_count = 0

        for section_url, page_pattern in config["sections"]:
            consecutive_old = 0
            section_new = 0

            for page in range(1, config["max_pages"] + 1):
                if page_pattern.startswith("?"):
                    url = f"{section_url}{page_pattern.format(N=page)}"
                else:
                    url = f"{section_url.rstrip('/')}/{page_pattern.format(N=page)}"

                time.sleep(RATE_LIMIT)
                try:
                    resp = session.get(url, timeout=15)
                    if resp.status_code != 200:
                        break
                except Exception as e:
                    logger.debug(f"Error fetching {url}: {e}")
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = extract_links(soup, section_url)

                if not links:
                    break

                page_new = 0
                page_old = 0

                for link in links:
                    if url_exists(conn, link, outlet_id):
                        page_old += 1
                        continue

                    time.sleep(RATE_LIMIT)
                    data = scrape_article(session, link)
                    if not data:
                        continue

                    if not is_2017_article(data.get("date")):
                        page_old += 1
                        continue

                    if insert_article(conn, link, outlet_id, data):
                        page_new += 1
                        outlet_new += 1
                        total_new += 1
                        if total_new % 20 == 0:
                            logger.info(f"  Total: {total_new} new articles")

                consecutive_old += 1 if page_old > 0 and page_new == 0 else 0
                if consecutive_old >= 3:
                    logger.info(f"  [{config['slug']}] {section_url}: 3 consecutive pages with no 2017 articles, stopping")
                    break

                if page_new == 0 and page_old > 10:
                    break

                section_new += page_new

            logger.info(f"  [{config['slug']}] {section_url}: {section_new} new articles")

        logger.info(f"[{config['slug']}] Total: {outlet_new} new 2017 articles")

    logger.info(f"\nDone: {total_new} new 2017 articles inserted")
    conn.close()


if __name__ == "__main__":
    main()
