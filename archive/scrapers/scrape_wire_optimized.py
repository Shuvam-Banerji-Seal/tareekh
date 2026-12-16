"""Optimized The Wire scraper using API, RSS feeds, and section pages."""

import sqlite3
import re
import time
import logging
import feedparser
import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
BASE_URL = "https://thewire.in"
RATE_LIMIT = 2
OUTLET_SLUG = "the_wire"

SECTIONS = ["politics", "india", "world", "economy", "science", "culture", "sports", "health", "environment"]

RSS_FEEDS = [
    "https://thewire.in/feed",
    "https://thewire.in/politics/feed",
    "https://thewire.in/india/feed",
    "https://thewire.in/world/feed",
    "https://thewire.in/economy/feed",
    "https://thewire.in/science/feed",
    "https://thewire.in/culture/feed",
    "https://thewire.in/sports/feed",
    "https://thewire.in/health/feed",
    "https://thewire.in/environment/feed",
    "https://thewire.in/rights/feed",
    "https://thewire.in/government/feed",
    "https://thewire.in/education/feed",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (OUTLET_SLUG,)).fetchone()
    return row[0] if row else None


def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def extract_article(html, url):
    """Extract article content using trafilatura."""
    body = trafilatura_extract(html, include_comments=False, include_tables=True, include_links=False, url=url)
    if not body or len(body) < 500:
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

    if not author:
        soup = BeautifulSoup(html, "lxml")
        for sel in [".author-name", ".byline", "[rel='author']", ".writer-name"]:
            el = soup.select_one(sel)
            if el:
                author = el.get_text(strip=True)
                break
        if not author:
            meta_author = soup.find("meta", attrs={"name": "author"})
            if meta_author and meta_author.get("content"):
                author = meta_author["content"].strip()

    return {
        "title": title,
        "author": author,
        "published_date": date,
        "body_text": body,
        "word_count": len(body.split()),
    }


def insert_article(conn, outlet_id, url, article_data):
    """Insert article into database."""
    if url_exists(conn, url):
        return False

    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, title, author, published_date,
                published_date_precision, article_type, body_text, source_type, language, word_count, is_complete)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            url, outlet_id,
            article_data.get("title"),
            article_data.get("author"),
            article_data.get("published_date"),
            "exact" if article_data.get("published_date") else None,
            "news",
            article_data.get("body_text"),
            "direct_scrape",
            "en",
            article_data.get("word_count"),
            1,
        ))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def scrape_rss_feeds(session, conn, outlet_id):
    """Scrape RSS feeds for articles."""
    total_new = 0
    for feed_url in RSS_FEEDS:
        try:
            logger.info(f"RSS: {feed_url}")
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                url = entry.get("link")
                if not url or url_exists(conn, url):
                    continue

                time.sleep(RATE_LIMIT)
                try:
                    resp = session.get(url, timeout=15)
                    if resp.status_code != 200:
                        continue
                    article = extract_article(resp.text, url)
                    if article:
                        if insert_article(conn, outlet_id, url, article):
                            total_new += 1
                            if total_new % 10 == 0:
                                logger.info(f"  RSS: +{total_new} new articles")
                except Exception as e:
                    logger.debug(f"  Error: {e}")
        except Exception as e:
            logger.debug(f"  RSS error: {e}")

    logger.info(f"RSS total: +{total_new} new articles")
    return total_new


def scrape_api_pages(session, conn, outlet_id):
    """Scrape The Wire's mobile API which returns JSON with HTML containing article links."""
    import json
    total_new = 0
    consecutive_empty = 0

    for page_num in range(1, 2001):
        url = f"https://m.thewire.in/recentnewsdata/page/{page_num}"
        try:
            time.sleep(RATE_LIMIT)
            resp = session.get(url, timeout=15)
            if resp.status_code != 200:
                consecutive_empty += 1
                if consecutive_empty > 10:
                    break
                continue

            # API returns JSON with "html" key
            try:
                data = resp.json()
                html_content = data.get("html", "")
            except:
                html_content = resp.text

            # Parse HTML to find article links
            soup = BeautifulSoup(html_content, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if href.startswith("https://m.thewire.in/article/"):
                    # Convert mobile URL to desktop URL
                    full_url = href.replace("https://m.thewire.in/", "https://thewire.in/")
                    if full_url not in links and not url_exists(conn, full_url):
                        links.append(full_url)
                elif href.startswith("https://thewire.in/") and "/article/" in href:
                    if href not in links and not url_exists(conn, href):
                        links.append(href)
                elif href.startswith("/") and "/article/" in href:
                    full_url = BASE_URL + href
                    if full_url not in links and not url_exists(conn, full_url):
                        links.append(full_url)

            if not links:
                consecutive_empty += 1
                if consecutive_empty > 10:
                    break
                continue

            consecutive_empty = 0

            for article_url in links[:20]:  # Limit per page
                time.sleep(RATE_LIMIT)
                try:
                    resp2 = session.get(article_url, timeout=15)
                    if resp2.status_code != 200:
                        continue
                    article = extract_article(resp2.text, article_url)
                    if article:
                        if insert_article(conn, outlet_id, article_url, article):
                            total_new += 1
                            if total_new % 10 == 0:
                                logger.info(f"  API: +{total_new} new articles (page {page_num})")
                except Exception as e:
                    logger.debug(f"  Error: {e}")

        except Exception as e:
            logger.debug(f"  API page error: {e}")

    logger.info(f"API total: +{total_new} new articles")
    return total_new


def scrape_section_pages(session, conn, outlet_id):
    """Scrape section pages for articles."""
    total_new = 0

    for section in SECTIONS:
        for page_num in range(1, 301):
            if page_num == 1:
                url = f"{BASE_URL}/{section}/"
            else:
                url = f"{BASE_URL}/{section}/page/{page_num}/"

            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("http"):
                        full_url = href
                    elif href.startswith("/"):
                        full_url = BASE_URL + href
                    else:
                        continue
                    if f"/{section}/" in full_url and full_url.count("/") >= 4:
                        if full_url not in links and not url_exists(conn, full_url):
                            links.append(full_url)

                if not links:
                    break

                for article_url in links[:15]:
                    time.sleep(RATE_LIMIT)
                    try:
                        resp2 = session.get(article_url, timeout=15)
                        if resp2.status_code != 200:
                            continue
                        article = extract_article(resp2.text, article_url)
                        if article:
                            if insert_article(conn, outlet_id, article_url, article):
                                total_new += 1
                                if total_new % 10 == 0:
                                    logger.info(f"  Section: +{total_new} new articles ({section} page {page_num})")
                    except Exception as e:
                        logger.debug(f"  Error: {e}")

            except Exception as e:
                logger.debug(f"  Section error: {e}")

    logger.info(f"Sections total: +{total_new} new articles")
    return total_new


def main():
    conn = get_db()
    outlet_id = get_outlet_id(conn)
    if not outlet_id:
        logger.error("Outlet 'the_wire' not found in database")
        return

    existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"Existing The Wire articles: {existing}")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0

    # 1. RSS feeds
    logger.info("=== Phase 1: RSS Feeds ===")
    total_new += scrape_rss_feeds(session, conn, outlet_id)

    # 2. API pages
    logger.info("=== Phase 2: API Pages ===")
    total_new += scrape_api_pages(session, conn, outlet_id)

    # 3. Section pages
    logger.info("=== Phase 3: Section Pages ===")
    total_new += scrape_section_pages(session, conn, outlet_id)

    final = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: +{total_new} new articles. Total The Wire: {final}")

    conn.close()


if __name__ == "__main__":
    main()
