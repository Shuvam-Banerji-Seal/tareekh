"""Scrape 2021-2025 articles from all major Indian news outlets via section pages."""

import sqlite3
import time
import logging
import re
import sys
from datetime import datetime
from urllib.parse import urljoin

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
MIN_YEAR = 2021
MAX_YEAR = 2025
MIN_BODY = 500
MAX_CONSECUTIVE_EMPTY = 3

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Outlet configs: (slug, base_url, sections, pagination_type, max_pages)
OUTLETS = [
    ("toi", "https://timesofindia.indiatimes.com", [
        "/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city", "/environment"
    ], "query", 500),
    ("the_hindu", "https://www.thehindu.com", [
        "/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport", "/sci-tech"
    ], "query", 300),
    ("indian_express", "https://indianexpress.com", [
        "/section/india", "/section/world", "/section/opinion", "/section/politics", "/section/explained"
    ], "path", 500),
    ("hindustan_times", "https://www.hindustantimes.com", [
        "/india-news", "/world-news", "/opinion", "/business", "/sports", "/education", "/cities"
    ], "query", 500),
    ("economic_times", "https://economictimes.indiatimes.com", [
        "/news/economy", "/industry", "/markets", "/news", "/opinion", "/tech"
    ], "query", 500),
    ("moneycontrol", "https://www.moneycontrol.com", [
        "/news/business", "/news/economy", "/news/markets", "/news/ipo", "/news/commodities"
    ], "path", 500),
    ("livemint", "https://www.livemint.com", [
        "/industry", "/politics", "/opinion", "/markets", "/companies"
    ], "path", 300),
    ("firstpost", "https://www.firstpost.com", [
        "/category/india", "/category/world", "/category/politics", "/category/business", "/category/tech"
    ], "path", 500),
    ("the_wire", "https://thewire.in", [
        "/politics", "/india", "/world", "/economy", "/science", "/culture", "/sports"
    ], "path", 500),
    ("scroll", "https://scroll.in", [
        "/category/politics", "/category/india", "/category/world", "/category/culture"
    ], "path", 500),
    ("the_print", "https://theprint.in", [
        "/national", "/politics", "/opinion", "/explained", "/world", "/economy"
    ], "path", 300),
    ("ndtv", "https://www.ndtv.com", [
        "/india-news", "/world-news", "/business", "/science", "/sports", "/opinion"
    ], "query", 300),
    ("alt_news", "https://www.altnews.in", [
        "/fact-check", "/category/news"
    ], "path", 300),
    ("india_today", "https://www.indiatoday.in", [
        "/india", "/world", "/business", "/science", "/opinion"
    ], "query", 200),
]


def get_outlet_ids(conn):
    ids = {}
    for row in conn.execute("SELECT outlet_id, slug FROM outlets"):
        ids[row[1]] = row[0]
    return ids


def article_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def parse_date(text):
    if not text:
        return None, None
    patterns = [
        (r"(\d{4})-(\d{2})-(\d{2})", "exact"),
        (r"(\d{4})-(\d{2})", "month"),
        (r"(\d{4})", "year"),
    ]
    for pat, precision in patterns:
        m = re.search(pat, text)
        if m:
            return m.group(0), precision
    return None, None


def in_range(date_str):
    if not date_str:
        return True  # Can't filter, include
    m = re.match(r"(\d{4})", date_str)
    if m:
        y = int(m.group(1))
        return MIN_YEAR <= y <= MAX_YEAR
    return True


def extract_article(session, url):
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < MIN_BODY:
            return None
        meta = extract_metadata(resp.text, default_url=url)
        author = meta.author if meta else None
        title = meta.title if meta else None
        date_str = meta.date if meta else None
        date, precision = parse_date(date_str)
        if not in_range(date):
            return None
        wc = len(body.split())
        return {
            "canonical_url": url,
            "title": title,
            "author": author,
            "published_date": date,
            "published_date_precision": precision,
            "body_text": body,
            "word_count": wc,
            "language": "en",
            "article_type": "news",
            "source_type": "direct_scrape",
            "is_complete": 1,
        }
    except Exception as e:
        logger.debug(f"Error fetching {url}: {e}")
        return None


def find_links(soup, base_url):
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href or href == "#" or href.startswith("javascript"):
            continue
        full = urljoin(base_url, href) if not href.startswith("http") else href
        if base_url.split("//")[1].split("/")[0] in full:
            if full not in links:
                links.append(full)
    return links


def scrape_section(session, conn, outlet_id, base_url, section, pagination_type, max_pages):
    from bs4 import BeautifulSoup
    count = 0
    empty_pages = 0

    for page in range(1, max_pages + 1):
        if pagination_type == "query":
            url = f"{base_url}{section}?page={page}"
        else:
            url = f"{base_url}{section}/page/{page}/"

        try:
            time.sleep(RATE_LIMIT)
            resp = session.get(url, timeout=20, allow_redirects=True)
            if resp.status_code != 200:
                break
            soup = BeautifulSoup(resp.text, "lxml")
            links = find_links(soup, base_url)

            if not links:
                empty_pages += 1
                if empty_pages >= MAX_CONSECUTIVE_EMPTY:
                    break
                continue

            new_this_page = 0
            for link in links:
                if article_exists(conn, link):
                    continue
                article = extract_article(session, link)
                if not article:
                    continue
                article["outlet_id"] = outlet_id
                try:
                    fields = ["canonical_url", "outlet_id", "title", "author", "published_date",
                              "published_date_precision", "body_text", "word_count", "language",
                              "article_type", "source_type", "is_complete"]
                    vals = [article.get(f) for f in fields]
                    ph = ",".join(["?"] * len(fields))
                    conn.execute(f"INSERT OR IGNORE INTO articles ({','.join(fields)}) VALUES ({ph})", vals)
                    conn.commit()
                    count += 1
                    new_this_page += 1
                    if count % 20 == 0:
                        logger.info(f"  [{section}] {count} total new so far")
                except Exception as e:
                    logger.debug(f"Insert error: {e}")

            if new_this_page > 0:
                empty_pages = 0
            else:
                empty_pages += 1
                if empty_pages >= MAX_CONSECUTIVE_EMPTY:
                    break

        except Exception as e:
            logger.debug(f"Page error {url}: {e}")
            break

    return count


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_ids = get_outlet_ids(conn)
    session = requests.Session()
    session.headers.update(HEADERS)

    total = 0
    for slug, base_url, sections, pagination_type, max_pages in OUTLETS:
        outlet_id = outlet_ids.get(slug)
        if not outlet_id:
            logger.warning(f"Outlet {slug} not found in DB")
            continue

        logger.info(f"\n=== {slug} ===")
        for section in sections:
            logger.info(f"  {section}")
            count = scrape_section(session, conn, outlet_id, base_url, section, pagination_type, max_pages)
            total += count
            logger.info(f"  {section}: +{count}")

        logger.info(f"{slug} done: {total} total new")

    logger.info(f"\nTOTAL: {total} new articles for 2021-2025")
    conn.close()


if __name__ == "__main__":
    main()
