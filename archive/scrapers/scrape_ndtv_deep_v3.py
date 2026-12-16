"""Deep NDTV scraper using RSS feeds + section page pagination."""

import sqlite3
import time
import logging
import re
import sys

import requests
import feedparser
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
logger = logging.getLogger(__name__)
logging.getLogger().setLevel(logging.INFO)

DB = "data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

RSS_FEEDS = [
    "https://feeds.feedburner.com/ndtvnews-top-stories",
    "https://feeds.feedburner.com/ndtvnews-latest",
    "https://feeds.feedburner.com/ndtvnews-india-news",
    "https://feeds.feedburner.com/ndtvnews-world-news",
    "https://feeds.feedburner.com/ndtvnews-business",
    "https://feeds.feedburner.com/ndtvnews-sports",
    "https://feeds.feedburner.com/ndtvnews-science",
    "https://feeds.feedburner.com/ndtvnews-offbeat",
    "https://feeds.feedburner.com/ndtvnews-opinion",
    "https://feeds.feedburner.com/ndtvnews-movies",
]

SECTIONS = [
    "india-news", "world-news", "business", "science", "sports",
    "opinion", "cities", "offbeat", "movies", "education", "health",
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'ndtv'").fetchone()
    if row:
        return row[0]
    conn.execute(
        "INSERT INTO outlets (name, slug, type, language, city, owner_group, base_url) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("NDTV", "ndtv", "tv", "en", "Delhi", "NDTV Group", "https://www.ndtv.com"),
    )
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'ndtv'").fetchone()[0]


def article_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id),
    ).fetchone()
    return row is not None


def compute_hash(text):
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def hash_exists(conn, h):
    row = conn.execute("SELECT 1 FROM articles WHERE content_hash = ?", (h,)).fetchone()
    return row is not None


def insert_article(conn, data, outlet_id):
    url = data.get("canonical_url")
    if not url or article_exists(conn, url, outlet_id):
        return False
    body = data.get("body_text", "")
    if not body or len(body) < MIN_BODY:
        return False
    h = compute_hash(body)
    if hash_exists(conn, h):
        return False
    wc = len(body.split())
    try:
        conn.execute(
            """INSERT INTO articles
            (canonical_url, content_hash, outlet_id, published_date, title, subtitle,
             author, section, article_type, body_text, source_type, language,
             word_count, is_complete, quality_score)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)""",
            (
                url, h, outlet_id,
                data.get("published_date"), data.get("title"), data.get("subtitle"),
                data.get("author"), data.get("section"),
                data.get("article_type", "news"), body,
                "direct_scrape", data.get("language", "en"), wc,
                round(
                    (0.3 if wc >= 500 else 0.2 if wc >= 200 else 0.1) +
                    (0.2 if data.get("author") else 0) +
                    (0.15 if data.get("published_date") else 0) +
                    0.15 + 0.1, 2
                ),
            ),
        )
        conn.commit()
        return True
    except Exception:
        return False


def extract_article(html, url):
    """Extract article data from HTML."""
    result = {}
    # Try trafilatura
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=url)
    if not body or len(body) < MIN_BODY:
        return None
    result["body_text"] = body

    meta = extract_metadata(html, default_url=url)
    result["title"] = meta.title if meta else None
    result["author"] = meta.author if meta else None
    result["published_date"] = meta.date if meta else None

    # Fallback title from og:title
    if not result["title"]:
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            result["title"] = og["content"].strip()
        else:
            h1 = soup.find("h1")
            if h1:
                result["title"] = h1.get_text(strip=True)

    # Fallback author
    if not result["author"]:
        soup = BeautifulSoup(html, "lxml")
        for sel in ["meta[name='author']", "meta[property='article:author']",
                     ".author-name", ".story-byline a", ".byline"]:
            el = soup.select_one(sel)
            if el:
                result["author"] = el.get("content") or el.get_text(strip=True)
                break

    # Detect section from URL
    parts = url.replace("https://www.ndtv.com/", "").split("/")
    if parts and parts[0]:
        result["section"] = parts[0]

    result["language"] = "en"
    return result


def scrape_rss(conn, session, outlet_id):
    """Scrape all RSS feeds."""
    new = 0
    for feed_url in RSS_FEEDS:
        feed_name = feed_url.split("/")[-1]
        try:
            feed = feedparser.parse(feed_url)
            entries = feed.entries
            logger.info(f"RSS {feed_name}: {len(entries)} entries")
            for entry in entries:
                url = entry.get("link")
                if not url:
                    continue
                if article_exists(conn, url, outlet_id):
                    continue
                time.sleep(RATE_LIMIT)
                try:
                    resp = session.get(url, timeout=15, allow_redirects=True)
                    if resp.status_code != 200:
                        continue
                    data = extract_article(resp.text, url)
                    if data:
                        data["canonical_url"] = url
                        if insert_article(conn, data, outlet_id):
                            new += 1
                            if new % 10 == 0:
                                logger.info(f"RSS: +{new} so far")
                except Exception as e:
                    logger.debug(f"RSS fetch error {url}: {e}")
        except Exception as e:
            logger.debug(f"RSS parse error {feed_url}: {e}")
    logger.info(f"RSS done: +{new} new")
    return new


def scrape_sections(conn, session, outlet_id):
    """Scrape section pages with pagination."""
    new = 0
    for section in SECTIONS:
        for page_num in range(1, 301):
            url = f"https://www.ndtv.com/{section}/page-{page_num}"
            try:
                resp = session.get(url, timeout=15, allow_redirects=True)
                if resp.status_code != 200:
                    break
                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("https://www.ndtv.com/") and re.search(r"/\d{5,}", href):
                        if href not in links:
                            links.append(href)
                if not links:
                    break
                for link in links:
                    if article_exists(conn, link, outlet_id):
                        continue
                    time.sleep(RATE_LIMIT)
                    try:
                        r = session.get(link, timeout=15, allow_redirects=True)
                        if r.status_code != 200:
                            continue
                        data = extract_article(r.text, link)
                        if data:
                            data["canonical_url"] = link
                            if insert_article(conn, data, outlet_id):
                                new += 1
                                if new % 10 == 0:
                                    logger.info(f"[{section}] p{page_num}: +{new} so far")
                    except Exception as e:
                        logger.debug(f"Section fetch error {link}: {e}")
            except Exception as e:
                logger.debug(f"Section page error {url}: {e}")
                break
    logger.info(f"Sections done: +{new} new")
    return new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    before = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"NDTV before: {before} articles")

    session = requests.Session()
    session.headers.update(HEADERS)

    # Phase 1: RSS
    logger.info("=== Phase 1: RSS ===")
    rss_new = scrape_rss(conn, session, outlet_id)

    # Phase 2: Section pages
    logger.info("=== Phase 2: Section pages ===")
    sec_new = scrape_sections(conn, session, outlet_id)

    after = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"=== DONE: +{rss_new + sec_new} new. NDTV total: {after}. DB total: {total} ===")
    conn.close()


if __name__ == "__main__":
    main()
