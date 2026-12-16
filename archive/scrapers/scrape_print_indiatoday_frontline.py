"""Scrape The Print, India Today, and Frontline for articles."""

import sqlite3
import time
import logging
import re
import gc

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

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

OUTLETS = {
    "the_print": {
        "outlet_id": 15,
        "sections": [
            "https://theprint.in/national/",
            "https://theprint.in/politics/",
            "https://theprint.in/opinion/",
            "https://theprint.in/explained/",
            "https://theprint.in/world/",
            "https://theprint.in/economy/",
        ],
        "rss": ["https://theprint.in/feed/"],
        "max_pages": 200,
    },
    "india_today": {
        "outlet_id": 8,
        "sections": [
            "https://www.indiatoday.in/india",
            "https://www.indiatoday.in/world",
            "https://www.indiatoday.in/business",
            "https://www.indiatoday.in/science",
            "https://www.indiatoday.in/opinion",
            "https://www.indiatoday.in/education-today",
        ],
        "rss": [
            "https://www.indiatoday.in/rss/home",
            "https://www.indiatoday.in/rss/india",
        ],
        "max_pages": 200,
    },
    "frontline": {
        "outlet_id": 133,
        "sections": [
            "https://frontline.in/politics/",
            "https://frontline.in/society/",
            "https://frontline.in/economy/",
            "https://frontline.in/international/",
            "https://frontline.in/the-nation/",
            "https://frontline.in/cinema/",
        ],
        "rss": ["https://frontline.in/feed/"],
        "max_pages": 100,
    },
}


def fetch(url, retries=2):
    for attempt in range(retries):
        try:
            time.sleep(RATE_LIMIT)
            resp = requests.get(url, headers=HEADERS, timeout=30, allow_redirects=True)
            if resp.status_code == 200:
                return resp
        except Exception as e:
            logger.debug(f"Fetch error {url}: {e}")
            time.sleep(2 ** attempt)
    return None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < MIN_BODY:
        return None

    meta = extract_metadata(html, default_url=url)
    return {
        "body_text": body,
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "date": meta.date if meta else None,
    }


def article_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    return row is not None


def insert_article(conn, outlet_id, url, data):
    body = data.get("body_text", "")
    if not body or len(body) < MIN_BODY:
        return False

    word_count = len(body.split())
    title = data.get("title")
    author = data.get("author")
    date = data.get("date")

    try:
        conn.execute("""
            INSERT INTO articles (outlet_id, canonical_url, title, author, published_date,
                body_text, source_type, word_count, is_complete, language)
            VALUES (?, ?, ?, ?, ?, ?, 'direct_scrape', ?, 1, 'en')
        """, (outlet_id, url, title, author, date, body, word_count))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def extract_links_from_page(soup, base_url):
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href:
            continue
        if href.startswith("/"):
            href = base_url.rstrip("/") + href
        if base_url in href and href not in links:
            # Filter out non-article URLs
            skip = ["/category/", "/tag/", "/author/", "/page/", "/login",
                    "/about", "/contact", "/privacy", "/terms", "#"]
            if not any(s in href for s in skip):
                links.append(href)
    return links


def scrape_rss(conn, outlet_id, feed_urls):
    """Scrape RSS feeds for articles."""
    new = 0
    for feed_url in feed_urls:
        try:
            time.sleep(RATE_LIMIT)
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                url = entry.get("link")
                if not url or article_exists(conn, url):
                    continue

                resp = fetch(url)
                if not resp:
                    continue

                data = extract_article(resp.text, url)
                if data and insert_article(conn, outlet_id, url, data):
                    new += 1
                    if new % 20 == 0:
                        logger.info(f"  RSS: {new} new articles")
        except Exception as e:
            logger.debug(f"RSS error {feed_url}: {e}")

    return new


def scrape_sections(conn, outlet_id, sections, base_url, max_pages):
    """Scrape section pages with pagination."""
    new = 0
    for section_url in sections:
        for page in range(1, max_pages + 1):
            if page == 1:
                url = section_url
            else:
                url = section_url.rstrip("/") + f"/page/{page}/"

            resp = fetch(url)
            if not resp:
                break

            soup = BeautifulSoup(resp.text, "lxml")
            links = extract_links_from_page(soup, base_url)

            if not links:
                break

            for link in links:
                if article_exists(conn, link):
                    continue

                art_resp = fetch(link)
                if not art_resp:
                    continue

                data = extract_article(art_resp.text, link)
                if data and insert_article(conn, outlet_id, link, data):
                    new += 1
                    if new % 20 == 0:
                        logger.info(f"  Section {section_url}: {new} new articles")

            gc.collect()

    return new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    total_new = 0

    for slug, config in OUTLETS.items():
        outlet_id = config["outlet_id"]
        logger.info(f"\n=== {slug} (outlet_id={outlet_id}) ===")

        # RSS first
        logger.info("  Scraping RSS feeds...")
        rss_new = scrape_rss(conn, outlet_id, config["rss"])
        logger.info(f"  RSS: {rss_new} new articles")

        # Section pages
        logger.info("  Scraping section pages...")
        base_url = config["sections"][0].split("/")[0] + "//" + config["sections"][0].split("/")[2]
        sec_new = scrape_sections(conn, outlet_id, config["sections"], base_url, config["max_pages"])
        logger.info(f"  Sections: {sec_new} new articles")

        total_new += rss_new + sec_new

        # Show current count
        count = conn.execute(
            "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)
        ).fetchone()[0]
        logger.info(f"  Total {slug} articles: {count}")

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_new} new articles added. Total: {total}")

    conn.close()


if __name__ == "__main__":
    main()
