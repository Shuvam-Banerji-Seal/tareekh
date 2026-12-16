"""Deep NDTV scraper: RSS feeds + section pages + Google News RSS for 2005-2025."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
from bs4 import BeautifulSoup
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
OUTLET_SLUG = "ndtv"
RATE_LIMIT = 2
MIN_BODY = 500

RSS_FEEDS = [
    "https://feeds.feedburner.com/ndtvnews-top-stories",
    "https://feeds.feedburner.com/ndtvnews-latest",
    "https://feeds.feedburner.com/ndtvnews-india-news",
    "https://feeds.feedburner.com/ndtvnews-world-news",
    "https://feeds.feedburner.com/ndtvnews-business",
    "https://feeds.feedburner.com/ndtvnews-south",
    "https://feeds.feedburner.com/ndtvnews-north",
    "https://feeds.feedburner.com/ndtvnews-east",
    "https://feeds.feedburner.com/ndtvnews-west",
]

SECTIONS = [
    "india-news", "world-news", "business", "science", "sports",
    "opinion", "education", "health", "movies", "offbeat",
    "cities", "features",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch(session, url, retries=2):
    for attempt in range(retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=20)
            if resp.status_code == 200:
                return resp
        except Exception as e:
            logger.debug(f"Attempt {attempt+1} failed for {url}: {e}")
            time.sleep(1)
    return None


def extract_article(session, url):
    resp = fetch(session, url)
    if not resp:
        return None
    html = resp.text
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < MIN_BODY:
        return None
    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta else None
    author = meta.author if meta else None
    date = meta.date if meta else None
    if not title:
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        else:
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(strip=True)
    return {
        "canonical_url": url,
        "title": title,
        "author": author,
        "published_date": date,
        "body_text": body,
        "word_count": len(body.split()),
    }


def insert_article(conn, outlet_id, article):
    if not article or not article.get("body_text"):
        return False
    url = article["canonical_url"]
    existing = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    if existing:
        return False
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author,
               published_date, body_text, word_count, source_type, is_complete,
               published_date_precision, article_type, language)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, 'exact', 'news', 'en')""",
            (url, outlet_id, article.get("title"), article.get("author"),
             article.get("published_date"), article.get("body_text"),
             article.get("word_count"))
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def is_ndtv_article(url):
    if not url:
        return False
    if "ndtv.com" not in url:
        return False
    # Skip non-article URLs
    skip = ["/videos/", "/photos/", "/topic/", "/trending/", "/latest-news/",
            "/elections/", "/profit/", "/food/", "/auto/", "/health/",
            "/education/", "/tech/", "/movies/", "/offbeat/"]
    for s in skip:
        if s in url.lower():
            return False
    # NDTV article URLs have numeric IDs like /india-news-1234567
    if re.search(r"/[a-z]+-news-\d{5,}", url):
        return True
    if re.search(r"/\d{5,}$", url):
        return True
    return True


def scrape_rss_feeds(session, conn, outlet_id):
    """Scrape NDTV RSS feeds for articles."""
    total_new = 0
    for feed_url in RSS_FEEDS:
        logger.info(f"RSS: {feed_url}")
        try:
            time.sleep(RATE_LIMIT)
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                url = entry.get("link")
                if not url or not is_ndtv_article(url):
                    continue
                article = extract_article(session, url)
                if insert_article(conn, outlet_id, article):
                    total_new += 1
                    if total_new % 10 == 0:
                        logger.info(f"  RSS: {total_new} new articles")
        except Exception as e:
            logger.debug(f"RSS error for {feed_url}: {e}")
    return total_new


def scrape_section_pages(session, conn, outlet_id):
    """Scrape NDTV section pages with pagination."""
    total_new = 0
    for section in SECTIONS:
        for page in range(1, 501):
            url = f"https://www.ndtv.com/{section}/page-{page}"
            resp = fetch(session, url)
            if not resp:
                break
            soup = BeautifulSoup(resp.text, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "ndtv.com" in href and is_ndtv_article(href):
                    if href not in links:
                        links.append(href)
            if not links:
                break
            for link in links:
                article = extract_article(session, link)
                if insert_article(conn, outlet_id, article):
                    total_new += 1
                    if total_new % 10 == 0:
                        logger.info(f"  Sections: {total_new} new articles")
    return total_new


def scrape_google_news(session, conn, outlet_id):
    """Scrape NDTV articles via Google News RSS."""
    total_new = 0
    for year in range(2005, 2026):
        query = f"site:ndtv.com {year}"
        feed_url = f"https://news.google.com/rss/search?q={requests.utils.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
        logger.info(f"Google News: {year}")
        try:
            time.sleep(RATE_LIMIT)
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                url = entry.get("link")
                if not url or "ndtv.com" not in url:
                    continue
                article = extract_article(session, url)
                if insert_article(conn, outlet_id, article):
                    total_new += 1
                    if total_new % 10 == 0:
                        logger.info(f"  Google News: {total_new} new articles")
        except Exception as e:
            logger.debug(f"Google News error for {year}: {e}")
    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (OUTLET_SLUG,)).fetchone()
    if not row:
        conn.execute("INSERT INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, 'tv', 'en', 'https://www.ndtv.com')",
                     ("NDTV", OUTLET_SLUG))
        conn.commit()
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (OUTLET_SLUG,)).fetchone()
    outlet_id = row[0]

    existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"Existing NDTV articles: {existing}")

    session = get_session()

    logger.info("=== Method 1: RSS Feeds ===")
    rss_new = scrape_rss_feeds(session, conn, outlet_id)
    logger.info(f"RSS: {rss_new} new articles")

    logger.info("=== Method 2: Section Pages ===")
    sec_new = scrape_section_pages(session, conn, outlet_id)
    logger.info(f"Sections: {sec_new} new articles")

    logger.info("=== Method 3: Google News ===")
    gn_new = scrape_google_news(session, conn, outlet_id)
    logger.info(f"Google News: {gn_new} new articles")

    total_new = rss_new + sec_new + gn_new
    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_new} new NDTV articles. Total NDTV: {total}")
    conn.close()


if __name__ == "__main__":
    main()
