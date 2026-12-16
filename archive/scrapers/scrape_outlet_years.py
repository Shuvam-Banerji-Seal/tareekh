"""Generic outlet scraper with year range support.

Usage: python3 scrape_outlet_years.py <outlet_slug> <start_year> <end_year>
"""

import sqlite3
import sys
import time
import logging
import hashlib
import re

import requests
from bs4 import BeautifulSoup
import trafilatura
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2

# Outlet configurations
OUTLETS = {
    "the_hindu": {
        "outlet_id": 2,
        "base_url": "https://www.thehindu.com",
        "sections": ["/news/national/", "/news/international/", "/opinion/editorial/",
                     "/opinion/lead/", "/sport/", "/business/", "/sci-tech/"],
        "link_pattern": r"/article",
    },
    "ndtv": {
        "outlet_id": 31,
        "base_url": "https://www.ndtv.com",
        "sections": ["/india-news", "/world-news", "/business", "/science",
                     "/sports", "/opinion", "/cities"],
        "link_pattern": r"/\d{5,}",
        "page_suffix": "/page-{}",
    },
    "indian_express": {
        "outlet_id": 3,
        "base_url": "https://indianexpress.com",
        "sections": ["/article/india", "/article/politics", "/article/explained",
                     "/article/opinion", "/article/business", "/article/sports"],
        "link_pattern": r"/article",
    },
    "the_print": {
        "outlet_id": 15,
        "base_url": "https://theprint.in",
        "sections": ["/india", "/politics", "/opinion", "/world", "/economy"],
        "link_pattern": r"/\d+/",
    },
    "scroll": {
        "outlet_id": 14,
        "base_url": "https://scroll.in",
        "sections": ["/article/", "/latest/"],
        "link_pattern": r"/article/\d+",
    },
    "the_wire": {
        "outlet_id": 13,
        "base_url": "https://thewire.in",
        "sections": ["/politics", "/external-affairs", "/science", "/environment",
                     "/health", "/education", "/economy", "/sports", "/culture"],
        "link_pattern": r"/\d+/",
    },
    "alt_news": {
        "outlet_id": 16,
        "base_url": "https://www.altnews.in",
        "sections": ["/latest-news/", "/category/fake-news/"],
        "link_pattern": r"/\d+/",
    },
    "firstpost": {
        "outlet_id": 20,
        "base_url": "https://www.firstpost.com",
        "sections": ["/india", "/world", "/business", "/sports", "/science"],
        "link_pattern": r"/\d+\.html",
    },
    "toi": {
        "outlet_id": 1,
        "base_url": "https://timesofindia.indiatimes.com",
        "sections": ["/india", "/world", "/business", "/sports", "/opinion"],
        "link_pattern": r"/\d+\.cms",
    },
    "ht": {
        "outlet_id": 4,
        "base_url": "https://www.hindustantimes.com",
        "sections": ["/india-news", "/world-news", "/opinion", "/business", "/sports"],
        "link_pattern": r"/\w+-news/",
    },
    "economic_times": {
        "outlet_id": 5,
        "base_url": "https://economictimes.indiatimes.com",
        "sections": ["/economy", "/industry", "/markets", "/news", "/opinion"],
        "link_pattern": r"/\d+\.cms",
    },
    "moneycontrol": {
        "outlet_id": 19,
        "base_url": "https://www.moneycontrol.com",
        "sections": ["/news/business", "/news/economy", "/news/markets"],
        "link_pattern": r"/news/",
    },
    "livemint": {
        "outlet_id": 22,
        "base_url": "https://www.livemint.com",
        "sections": ["/news", "/opinion", "/politics", "/companies", "/markets"],
        "link_pattern": r"/\w+",
    },
    "the_quint": {
        "outlet_id": 21,
        "base_url": "https://www.thequint.com",
        "sections": ["/news", "/politics", "/opinion", "/business"],
        "link_pattern": r"/news/",
    },
}


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-16000")
    return conn


def article_exists(conn, url, outlet_id):
    for attempt in range(3):
        try:
            row = conn.execute(
                "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
                (url, outlet_id)
            ).fetchone()
            return row is not None
        except sqlite3.OperationalError:
            if attempt < 2:
                time.sleep(0.5)
    return False


def compute_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def insert_article(conn, outlet_id, url, title, author, published_date, body_text, section=None):
    if not body_text or len(body_text) < 100:
        return False
    if article_exists(conn, url, outlet_id):
        return False

    content_hash = compute_hash(body_text)
    word_count = len(body_text.split())

    for attempt in range(5):
        try:
            conn.execute(
                """INSERT INTO articles
                (canonical_url, content_hash, outlet_id, published_date, published_date_precision,
                 title, author, section, article_type, body_text, source_type, language, word_count, is_complete)
                VALUES (?, ?, ?, ?, 'day', ?, ?, ?, 'news', ?, 'direct_scrape', 'en', ?, 1)""",
                (url, content_hash, outlet_id, published_date, title, author, section,
                 body_text, word_count)
            )
            conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False
        except sqlite3.OperationalError as e:
            if "locked" in str(e) and attempt < 4:
                time.sleep(1)
                continue
            return False
    return False


def get_links(session, url, base_url, link_pattern):
    """Get article links from a page."""
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            return []

        soup = BeautifulSoup(resp.text, "lxml")
        links = []
        pattern = re.compile(link_pattern)

        for a in soup.find_all("a", href=True):
            href = a["href"]
            if pattern.search(href):
                full = href if href.startswith("http") else base_url + href
                if full not in links:
                    links.append(full)

        return links
    except Exception as e:
        logger.debug(f"Link fetch error: {e}")
        return []


def extract_article(session, url):
    """Fetch and extract a single article."""
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            return None

        html = resp.text
        body = trafilatura.extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )

        if not body or len(body) < 100:
            return None

        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta and meta.title else None
        author = meta.author if meta and meta.author else None
        published = meta.date if meta and meta.date else None

        if not title:
            soup = BeautifulSoup(html, "lxml")
            og = soup.find("meta", property="og:title")
            if og and og.get("content"):
                title = og["content"].strip()
            else:
                h1 = soup.find("h1")
                if h1:
                    title = h1.get_text(strip=True)

        if not author:
            soup = BeautifulSoup(html, "lxml")
            for name in ["author", "article:author"]:
                m = soup.find("meta", attrs={"name": name}) or soup.find("meta", property=name)
                if m and m.get("content"):
                    author = m["content"].strip()
                    break

        return {"title": title, "author": author, "published_date": published, "body_text": body}
    except Exception as e:
        logger.debug(f"Article extract error: {e}")
        return None


def filter_by_year(links, start_year, end_year):
    """Filter links by year in URL."""
    filtered = []
    for link in links:
        year_match = re.search(rf"/({start_year}|{end_year})/", link)
        if year_match:
            filtered.append(link)
        elif re.search(r"/(\d{4})/", link):
            year = int(re.search(r"/(\d{4})/", link).group(1))
            if start_year <= year <= end_year:
                filtered.append(link)
    return filtered


def main():
    if len(sys.argv) < 4:
        print("Usage: python3 scrape_outlet_years.py <outlet_slug> <start_year> <end_year>")
        sys.exit(1)

    outlet_slug = sys.argv[1]
    start_year = int(sys.argv[2])
    end_year = int(sys.argv[3])

    if outlet_slug not in OUTLETS:
        print(f"Unknown outlet: {outlet_slug}")
        print(f"Available: {', '.join(OUTLETS.keys())}")
        sys.exit(1)

    config = OUTLETS[outlet_slug]
    outlet_id = config["outlet_id"]

    conn = get_db()
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    })

    existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"Starting {outlet_slug} {start_year}-{end_year} (existing: {existing})")

    stats = {"links": 0, "inserted": 0, "failed": 0, "skipped": 0}

    for section in config["sections"]:
        logger.info(f"Section: {section}")

        # Try section main page
        url = config["base_url"] + section
        links = get_links(session, url, config["base_url"], config["link_pattern"])

        # Filter by year range
        year_links = filter_by_year(links, start_year, end_year)
        stats["links"] += len(year_links)
        logger.info(f"  {len(links)} total links, {len(year_links)} in year range")

        for link in year_links:
            if article_exists(conn, link, outlet_id):
                stats["skipped"] += 1
                continue

            article = extract_article(session, link)
            if not article:
                stats["failed"] += 1
                continue

            if insert_article(conn, outlet_id, link, article["title"], article["author"],
                              article["published_date"], article["body_text"],
                              section=section.strip("/")):
                stats["inserted"] += 1
                if stats["inserted"] % 50 == 0:
                    logger.info(f"  Progress: {stats['inserted']} inserted")
            else:
                stats["skipped"] += 1

        # Try paginated pages
        for page in range(2, 50):
            page_url = url.rstrip("/") + f"/page/{page}"
            links = get_links(session, page_url, config["base_url"], config["link_pattern"])
            if not links:
                break

            year_links = filter_by_year(links, start_year, end_year)
            stats["links"] += len(year_links)

            for link in year_links:
                if article_exists(conn, link, outlet_id):
                    stats["skipped"] += 1
                    continue

                article = extract_article(session, link)
                if not article:
                    stats["failed"] += 1
                    continue

                if insert_article(conn, outlet_id, link, article["title"], article["author"],
                                  article["published_date"], article["body_text"],
                                  section=section.strip("/")):
                    stats["inserted"] += 1
                    if stats["inserted"] % 50 == 0:
                        logger.info(f"  Progress: {stats['inserted']} inserted")

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    conn.close()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE - {outlet_slug} {start_year}-{end_year}")
    logger.info(f"  Links: {stats['links']}, Inserted: {stats['inserted']}")
    logger.info(f"  Failed: {stats['failed']}, Skipped: {stats['skipped']}")
    logger.info(f"  Total in DB: {total}")


if __name__ == "__main__":
    main()
