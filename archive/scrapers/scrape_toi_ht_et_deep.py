"""Deep scraper for TOI, HT, ET - section pages + RSS + Google News."""

import sqlite3
import time
import logging
import re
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
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

SECTIONS = {
    "toi": {
        "outlet_id": 1,
        "base": "https://timesofindia.indiatimes.com",
        "sections": ["/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city",
                     "/education", "/environment", "/science", "/tech"],
        "rss": ["https://timesofindia.indiatimes.com/rssfeedstopstories.cms",
                "https://timesofindia.indiatimes.com/rssfeeds/1898055.cms",
                "https://timesofindia.indiatimes.com/rssfeeds/-2128936835.cms"],
    },
    "ht": {
        "outlet_id": 4,
        "base": "https://www.hindustantimes.com",
        "sections": ["/india-news", "/world-news", "/opinion", "/business", "/sports",
                     "/education", "/science", "/entertainment", "/cities"],
        "rss": ["https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml",
                "https://www.hindustantimes.com/feeds/rss/world-news/rssfeed.xml",
                "https://www.hindustantimes.com/feeds/rss/opinion/rssfeed.xml"],
    },
    "et": {
        "outlet_id": 5,
        "base": "https://economictimes.indiatimes.com",
        "sections": ["/news/economy", "/industry", "/markets", "/news", "/opinion",
                     "/wealth", "/tech", "/small-biz", "/nri"],
        "rss": ["https://economictimes.indiatimes.com/rssfeedstopstories.cms",
                "https://economictimes.indiatimes.com/rssfeeds/1977021501.cms"],
    },
}


def get_conn():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < 500:
        return None
    meta = extract_metadata(html, default_url=url)
    return {
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "date": meta.date if meta else None,
        "body_text": body,
        "word_count": len(body.split()),
    }


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id)
    ).fetchone()
    return row is not None


def insert_article(conn, url, outlet_id, data):
    try:
        conn.execute(
            "INSERT INTO articles (canonical_url, outlet_id, title, author, published_date, "
            "body_text, word_count, source_type, is_complete, article_type) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, 'news')",
            (url, outlet_id, data.get("title"), data.get("author"),
             data.get("date"), data["body_text"], data["word_count"])
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def scrape_section_pages(session, conn, slug, config):
    """Scrape section pages with pagination."""
    base = config["base"]
    outlet_id = config["outlet_id"]
    inserted = 0

    for section in config["sections"]:
        for page in range(1, 501):
            url = f"{base}{section}?page={page}"
            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(url, timeout=20)
                if resp.status_code != 200:
                    if page > 3:
                        break
                    continue
                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("/"):
                        href = base + href
                    if base in href and re.search(r"/\d{5,}", href) and href not in links:
                        links.append(href)

                if not links:
                    if page > 3:
                        break
                    continue

                for link in links[:40]:
                    if url_exists(conn, link, outlet_id):
                        continue
                    time.sleep(RATE_LIMIT)
                    try:
                        r = session.get(link, timeout=20)
                        if r.status_code != 200:
                            continue
                        data = extract_article(r.text, link)
                        if data and insert_article(conn, link, outlet_id, data):
                            inserted += 1
                            if inserted % 20 == 0:
                                logger.info(f"[{slug}] {inserted} inserted, on {section} p{page}")
                    except Exception:
                        pass

            except Exception as e:
                logger.debug(f"[{slug}] {url}: {e}")
                break

    return inserted


def scrape_rss_feeds(session, conn, slug, config):
    """Scrape RSS feeds."""
    outlet_id = config["outlet_id"]
    inserted = 0

    for feed_url in config.get("rss", []):
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                link = entry.get("link")
                if not link or url_exists(conn, link, outlet_id):
                    continue
                time.sleep(RATE_LIMIT)
                try:
                    resp = session.get(link, timeout=20)
                    if resp.status_code != 200:
                        continue
                    data = extract_article(resp.text, link)
                    if data and insert_article(conn, link, outlet_id, data):
                        inserted += 1
                        if inserted % 20 == 0:
                            logger.info(f"[{slug}] RSS: {inserted} inserted")
                except Exception:
                    pass
        except Exception as e:
            logger.debug(f"[{slug}] RSS {feed_url}: {e}")

    return inserted


def scrape_google_news(session, conn, slug, config):
    """Scrape Google News RSS for historical articles."""
    outlet_id = config["outlet_id"]
    base_domain = config["base"].replace("https://", "").replace("http://", "")
    inserted = 0

    for year in range(2010, 2026):
        query = f"site:{base_domain} {year}"
        rss_url = f"https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            feed = feedparser.parse(rss_url)
            for entry in feed.entries:
                link = entry.get("link")
                if not link or url_exists(conn, link, outlet_id):
                    continue
                time.sleep(RATE_LIMIT)
                try:
                    resp = session.get(link, timeout=20, allow_redirects=True)
                    if resp.status_code != 200:
                        continue
                    # Resolve Google redirects
                    if "news.google.com" in resp.url:
                        continue
                    data = extract_article(resp.text, resp.url)
                    if data and insert_article(conn, resp.url, outlet_id, data):
                        inserted += 1
                        if inserted % 20 == 0:
                            logger.info(f"[{slug}] GNews {year}: {inserted} inserted")
                except Exception:
                    pass
        except Exception as e:
            logger.debug(f"[{slug}] GNews {year}: {e}")

    return inserted


def main():
    conn = get_conn()
    session = requests.Session()
    session.headers.update(HEADERS)

    total = 0
    for slug, config in SECTIONS.items():
        logger.info(f"\n=== {slug} ===")
        existing = conn.execute(
            "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (config["outlet_id"],)
        ).fetchone()[0]
        logger.info(f"Existing: {existing}")

        # RSS
        n = scrape_rss_feeds(session, conn, slug, config)
        logger.info(f"[{slug}] RSS: +{n}")
        total += n

        # Section pages
        n = scrape_section_pages(session, conn, slug, config)
        logger.info(f"[{slug}] Sections: +{n}")
        total += n

        # Google News
        n = scrape_google_news(session, conn, slug, config)
        logger.info(f"[{slug}] GNews: +{n}")
        total += n

        gc.collect()

    final = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\nDONE: +{total} new articles. Total: {final}")
    conn.close()


if __name__ == "__main__":
    main()
