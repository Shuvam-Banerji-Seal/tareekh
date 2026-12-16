"""Deep scraper for NDTV and India Today - filling coverage gaps."""

import sqlite3
import time
import logging
import re
import gc

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

NDTV_FEEDS = [
    "https://feeds.feedburner.com/ndtvnews-top-stories",
    "https://feeds.feedburner.com/ndtvnews-latest",
    "https://feeds.feedburner.com/ndtvnews-india-news",
    "https://feeds.feedburner.com/ndtvnews-world-news",
    "https://feeds.feedburner.com/ndtvnews-sports",
    "https://feeds.feedburner.com/ndtvnews-science",
]

NDTV_SECTIONS = [
    "https://www.ndtv.com/india-news/page-{}",
    "https://www.ndtv.com/world-news/page-{}",
    "https://www.ndtv.com/business/page-{}",
    "https://www.ndtv.com/science/page-{}",
    "https://www.ndtv.com/sports/page-{}",
    "https://www.ndtv.com/opinion/page-{}",
    "https://www.ndtv.com/education/page-{}",
    "https://www.ndtv.com/entertainment/page-{}",
]

INDIATODAY_FEEDS = [
    "https://www.indiatoday.in/rss/home",
    "https://www.indiatoday.in/rss/india",
    "https://www.indiatoday.in/rss/world",
    "https://www.indiatoday.in/rss/business",
    "https://www.indiatoday.in/rss/sports",
    "https://www.indiatoday.in/rss/science",
    "https://www.indiatoday.in/rss/education",
]

INDIATODAY_SECTIONS = [
    "https://www.indiatoday.in/india?page={}",
    "https://www.indiatoday.in/world?page={}",
    "https://www.indiatoday.in/business?page={}",
    "https://www.indiatoday.in/sports?page={}",
    "https://www.indiatoday.in/science?page={}",
    "https://www.indiatoday.in/education?page={}",
]

GOOGLE_NEWS_QUERIES = [
    "site:ndtv.com",
    "site:indiatoday.in",
]


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def url_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    return row is not None


def get_outlet_id(conn, slug):
    row = conn.execute(
        "SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)
    ).fetchone()
    if row:
        return row[0]
    return None


def ensure_outlet(conn, name, slug, type_, base_url):
    conn.execute(
        "INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, ?, 'en', ?)",
        (name, slug, type_, base_url),
    )
    conn.commit()
    return get_outlet_id(conn, slug)


def fetch_article(session, url):
    try:
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        meta = extract_metadata(html, default_url=url)
        if not body or len(body) < MIN_BODY:
            return None
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
            "word_count": len(body.split()),
        }
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
        return None


def insert_article(conn, outlet_id, url, data):
    if url_exists(conn, url):
        return False
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, published_date, title, author,
               body_text, source_type, word_count, is_complete, language)
               VALUES (?, ?, ?, ?, ?, ?, 'direct_scrape', ?, 1, 'en')""",
            (url, outlet_id, data.get("date"), data.get("title"),
             data.get("author"), data.get("body_text"), data.get("word_count")),
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_rss(session, conn, outlet_id, feeds, source_name):
    """Scrape RSS feeds for articles."""
    total_new = 0
    for feed_url in feeds:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                url = entry.get("link")
                if not url or url_exists(conn, url):
                    continue
                time.sleep(RATE_LIMIT)
                data = fetch_article(session, url)
                if data:
                    if insert_article(conn, outlet_id, url, data):
                        total_new += 1
                        if total_new % 10 == 0:
                            logger.info(f"  {source_name} RSS: {total_new} new articles")
        except Exception as e:
            logger.debug(f"RSS error {feed_url}: {e}")
    return total_new


def scrape_sections(session, conn, outlet_id, section_patterns, max_pages, source_name, link_pattern):
    """Scrape section pages for articles."""
    total_new = 0
    for pattern in section_patterns:
        for page in range(1, max_pages + 1):
            url = pattern.format(page)
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, timeout=20)
                if resp.status_code != 200:
                    break
                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if re.search(link_pattern, href):
                        if not href.startswith("http"):
                            href = f"https://www.{source_name}.com{href}"
                        if href not in links:
                            links.append(href)
                if not links:
                    break
                for link in links:
                    if url_exists(conn, link):
                        continue
                    time.sleep(RATE_LIMIT)
                    data = fetch_article(session, link)
                    if data:
                        if insert_article(conn, outlet_id, link, data):
                            total_new += 1
                            if total_new % 10 == 0:
                                logger.info(f"  {source_name} sections: {total_new} new articles")
            except Exception as e:
                logger.debug(f"Section error {url}: {e}")
                break
    return total_new


def scrape_google_news(session, conn, outlet_id, query, source_name):
    """Scrape Google News RSS for articles."""
    total_new = 0
    rss_url = f"https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"
    try:
        feed = feedparser.parse(rss_url)
        for entry in feed.entries[:200]:
            url = entry.get("link")
            if not url or url_exists(conn, url):
                continue
            time.sleep(RATE_LIMIT)
            data = fetch_article(session, url)
            if data:
                if insert_article(conn, outlet_id, url, data):
                    total_new += 1
                    if total_new % 10 == 0:
                        logger.info(f"  {source_name} Google News: {total_new} new articles")
    except Exception as e:
        logger.debug(f"Google News error: {e}")
    return total_new


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    # Ensure outlets exist
    ndtv_id = ensure_outlet(conn, "NDTV", "ndtv", "tv", "https://www.ndtv.com")
    indiatoday_id = ensure_outlet(conn, "India Today", "india_today", "tv", "https://www.indiatoday.in")

    logger.info(f"NDTV outlet_id={ndtv_id}, India Today outlet_id={indiatoday_id}")
    ndtv_count = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (ndtv_id,)).fetchone()[0]
    it_count = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (indiatoday_id,)).fetchone()[0]
    logger.info(f"Starting: NDTV={ndtv_count}, India Today={it_count}")

    # NDTV: RSS feeds
    logger.info("=== NDTV RSS ===")
    n1 = scrape_rss(session, conn, ndtv_id, NDTV_FEEDS, "NDTV")
    logger.info(f"NDTV RSS: {n1} new")

    # NDTV: Section pages (10 pages per section)
    logger.info("=== NDTV Sections ===")
    n2 = scrape_sections(session, conn, ndtv_id, NDTV_SECTIONS, 10, "ndtv", r"/\d{5,}")
    logger.info(f"NDTV Sections: {n2} new")

    # NDTV: Google News
    logger.info("=== NDTV Google News ===")
    n3 = scrape_google_news(session, conn, ndtv_id, "site:ndtv.com", "NDTV")
    logger.info(f"NDTV Google News: {n3} new")

    # India Today: RSS feeds
    logger.info("=== India Today RSS ===")
    n4 = scrape_rss(session, conn, indiatoday_id, INDIATODAY_FEEDS, "India Today")
    logger.info(f"India Today RSS: {n4} new")

    # India Today: Section pages
    logger.info("=== India Today Sections ===")
    n5 = scrape_sections(session, conn, indiatoday_id, INDIATODAY_SECTIONS, 10, "indiatoday", r"/\d{4}-\d{2}-\d{2}")
    logger.info(f"India Today Sections: {n5} new")

    # India Today: Google News
    logger.info("=== India Today Google News ===")
    n6 = scrape_google_news(session, conn, indiatoday_id, "site:indiatoday.in", "India Today")
    logger.info(f"India Today Google News: {n6} new")

    # Final stats
    ndtv_final = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (ndtv_id,)).fetchone()[0]
    it_final = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (indiatoday_id,)).fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  NDTV: {ndtv_count} -> {ndtv_final} (+{ndtv_final - ndtv_count})")
    logger.info(f"  India Today: {it_count} -> {it_final} (+{it_final - it_count})")
    logger.info(f"  Total articles: {total}")

    conn.close()


if __name__ == "__main__":
    main()
