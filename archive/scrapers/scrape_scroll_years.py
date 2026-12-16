"""Scrape Scroll.in articles from 2014-2025."""

import sqlite3
import time
import re
import logging

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
BASE = "https://scroll.in"
OUTLET_ID = 14
RATE_LIMIT = 2
MAX_PAGES = 500

CATEGORIES = [
    ("politics", "76"),
    ("culture", "107"),
    ("india", "105"),
    ("world", "3554"),
    ("film-and-tv", "3"),
    ("music", "4"),
    ("books-and-ideas", "80"),
    ("business-and-economy", "77"),
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
}


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch(session, url):
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, timeout=30)
        if resp.status_code == 200:
            return resp
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
    return None


def extract_article_links(soup):
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if re.search(r"scroll\.in/(article|latest|magazine|reel)/\d+/", href):
            if not href.startswith("http"):
                href = BASE + href
            if href not in links:
                links.append(href)
    return links


def process_article(session, url, conn):
    resp = fetch(session, url)
    if not resp:
        return False

    html = resp.text
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=url)
    if not body or len(body) < 100:
        return False

    soup = BeautifulSoup(html, "lxml")

    title = None
    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        title = og["content"].strip()
    if not title:
        h1 = soup.find("h1")
        if h1:
            title = h1.get_text(strip=True)

    author = None
    for meta_name in ["author", "article:author"]:
        meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
        if meta and meta.get("content"):
            author = meta["content"].strip()
            break

    pub_date = None
    precision = None
    for meta_name in ["article:published_time", "datePublished", "date"]:
        meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
        if meta and meta.get("content"):
            val = meta["content"][:10]
            if re.match(r"\d{4}-\d{2}-\d{2}", val):
                pub_date = val
                precision = "day"
                break

    if not title:
        return False

    if pub_date:
        year = int(pub_date[:4])
        if year < 2014 or year > 2025:
            return False

    word_count = len(body.split())

    try:
        conn.execute("""
            INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, published_date, published_date_precision,
             title, author, body_text, source_type, language, word_count, is_complete)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 'en', ?, 1)
        """, (url, OUTLET_ID, pub_date, precision, title, author, body, word_count))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = get_session()
    total_new = 0

    for cat_name, cat_id in CATEGORIES:
        logger.info(f"=== Category: {cat_name} (id={cat_id}) ===")
        page = 1
        section_new = 0
        empty_pages = 0

        while page <= MAX_PAGES:
            if page == 1:
                url = f"{BASE}/category/{cat_id}/{cat_name}"
            else:
                url = f"{BASE}/category/{cat_id}/{cat_name}?page={page}"

            resp = fetch(session, url)
            if not resp:
                empty_pages += 1
                if empty_pages >= 3:
                    break
                page += 1
                continue

            soup = BeautifulSoup(resp.text, "lxml")
            links = extract_article_links(soup)

            if not links:
                empty_pages += 1
                if empty_pages >= 3:
                    break
                page += 1
                continue

            empty_pages = 0
            new_on_page = 0

            for link in links:
                exists = conn.execute(
                    "SELECT 1 FROM articles WHERE canonical_url = ?", (link,)
                ).fetchone()
                if exists:
                    continue

                if process_article(session, link, conn):
                    new_on_page += 1
                    section_new += 1
                    total_new += 1

            if page % 10 == 0:
                logger.info(f"  page {page}: {section_new} new so far")

            page += 1

        logger.info(f"  {cat_name}: {section_new} new articles")

    # Also scrape latest section
    logger.info("=== Section: latest ===")
    page = 1
    latest_new = 0
    empty_pages = 0

    while page <= MAX_PAGES:
        if page == 1:
            url = f"{BASE}/latest/"
        else:
            url = f"{BASE}/latest/?page={page}"

        resp = fetch(session, url)
        if not resp:
            empty_pages += 1
            if empty_pages >= 3:
                break
            page += 1
            continue

        soup = BeautifulSoup(resp.text, "lxml")
        links = extract_article_links(soup)

        if not links:
            empty_pages += 1
            if empty_pages >= 3:
                break
            page += 1
            continue

        empty_pages = 0

        for link in links:
            exists = conn.execute(
                "SELECT 1 FROM articles WHERE canonical_url = ?", (link,)
            ).fetchone()
            if exists:
                continue

            if process_article(session, link, conn):
                latest_new += 1
                total_new += 1

        page += 1

    logger.info(f"  latest: {latest_new} new articles")

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    logger.info(f"\nDONE: {total_new} new, {total} total for scroll")
    conn.close()


if __name__ == "__main__":
    main()
