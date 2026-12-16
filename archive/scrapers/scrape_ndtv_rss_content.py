"""NDTV RSS + section page scraper with content extraction."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import feedparser
import requests
from bs4 import BeautifulSoup

try:
    from trafilatura import extract as trafilatura_extract
except ImportError:
    trafilatura_extract = None

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
OUTLET_SLUG = "ndtv"
MIN_BODY = 500
RATE_LIMIT = 2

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

SECTION_PAGES = [
    "/india-news",
    "/world-news",
    "/business",
    "/science",
    "/sports",
    "/opinion",
    "/cities",
    "/offbeat",
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (OUTLET_SLUG,)).fetchone()
    return row[0] if row else None


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?", (url, outlet_id)
    ).fetchone()
    return row is not None


def strip_html(html):
    soup = BeautifulSoup(html, "html.parser")
    return soup.get_text(separator=" ", strip=True)


def insert_article(conn, outlet_id, url, title, author, body_text, published_date, word_count):
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
               published_date, published_date_precision, word_count, is_complete, source_type,
               language, article_type, collection_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 'direct_scrape', 'en', 'news', datetime('now'))""",
            (url, outlet_id, title, author, body_text, published_date,
             "day" if published_date else None, word_count),
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def extract_from_url(session, url):
    """Fetch URL and extract with trafilatura."""
    try:
        resp = session.get(url, timeout=15)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = None
        if trafilatura_extract:
            body = trafilatura_extract(html, include_comments=False, include_tables=True, url=url)
        if not body or len(body) < MIN_BODY:
            body = strip_html(html)
        if not body or len(body) < MIN_BODY:
            return None
        soup = BeautifulSoup(html, "html.parser")
        title = None
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"]
        else:
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(strip=True)
        author = None
        meta_author = soup.find("meta", attrs={"name": "author"})
        if meta_author and meta_author.get("content"):
            author = meta_author["content"]
        date = None
        meta_date = soup.find("meta", property="article:published_time")
        if meta_date and meta_date.get("content"):
            date = meta_date["content"][:10]
        word_count = len(body.split())
        return {"title": title, "author": author, "body_text": body, "published_date": date, "word_count": word_count}
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
        return None


def extract_from_rss_content(entry):
    """Extract article data from RSS entry content."""
    url = entry.get("link", "").split("#")[0]
    title = entry.get("title", "")
    author = entry.get("author", "")
    date = ""
    if hasattr(entry, "published_parsed") and entry.published_parsed:
        try:
            date = datetime(*entry.published_parsed[:6]).strftime("%Y-%m-%d")
        except:
            pass
    if not date and hasattr(entry, "updated_parsed") and entry.updated_parsed:
        try:
            date = datetime(*entry.updated_parsed[:6]).strftime("%Y-%m-%d")
        except:
            pass
    body = ""
    if hasattr(entry, "content") and entry.content:
        raw = entry.content[0].get("value", "")
        body = strip_html(raw)
    elif hasattr(entry, "summary"):
        body = strip_html(entry.summary)
    elif hasattr(entry, "description"):
        body = strip_html(entry.description)
    if not body or len(body) < MIN_BODY:
        return None
    word_count = len(body.split())
    return {"url": url, "title": title, "author": author, "body_text": body, "date": date, "word_count": word_count}


def scrape_rss(conn, outlet_id, session):
    total_new = 0
    for feed_url in RSS_FEEDS:
        feed_name = feed_url.split("/")[-1]
        logger.info(f"RSS {feed_name}: starting")
        try:
            feed = feedparser.parse(feed_url)
            entries = feed.entries
            logger.info(f"RSS {feed_name}: {len(entries)} entries")
            for entry in entries:
                data = extract_from_rss_content(entry)
                if not data:
                    # Try fetching the URL
                    url = entry.get("link", "").split("#")[0]
                    if not url:
                        continue
                    time.sleep(RATE_LIMIT)
                    extracted = extract_from_url(session, url)
                    if extracted:
                        if url_exists(conn, url, outlet_id):
                            continue
                        if insert_article(conn, outlet_id, url, extracted["title"], extracted["author"],
                                          extracted["body_text"], extracted["published_date"], extracted["word_count"]):
                            total_new += 1
                    continue
                if url_exists(conn, data["url"], outlet_id):
                    continue
                if insert_article(conn, outlet_id, data["url"], data["title"], data["author"],
                                  data["body_text"], data["date"], data["word_count"]):
                    total_new += 1
                if total_new % 10 == 0 and total_new > 0:
                    logger.info(f"  RSS progress: +{total_new}")
                time.sleep(RATE_LIMIT)
        except Exception as e:
            logger.warning(f"RSS {feed_name} error: {e}")
    logger.info(f"RSS done: +{total_new} new articles")
    return total_new


def scrape_sections(conn, outlet_id, session):
    total_new = 0
    base = "https://www.ndtv.com"
    for section in SECTION_PAGES:
        logger.info(f"Section: {section}")
        for page in range(1, 301):
            url = f"{base}{section}/page-{page}"
            try:
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    break
                soup = BeautifulSoup(resp.text, "html.parser")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("/"):
                        href = base + href
                    if "ndtv.com" in href and re.search(r"/\d{5,}", href):
                        if href not in links:
                            links.append(href)
                if not links:
                    break
                for link in links:
                    if url_exists(conn, link, outlet_id):
                        continue
                    time.sleep(RATE_LIMIT)
                    extracted = extract_from_url(session, link)
                    if extracted and insert_article(conn, outlet_id, link, extracted["title"],
                                                     extracted["author"], extracted["body_text"],
                                                     extracted["published_date"], extracted["word_count"]):
                        total_new += 1
                        if total_new % 10 == 0:
                            logger.info(f"  Section progress: +{total_new}")
                logger.info(f"  [{section}] page {page}: +{total_new} total")
            except Exception as e:
                logger.debug(f"Section error {section} p{page}: {e}")
                break
            time.sleep(RATE_LIMIT)
    logger.info(f"Sections done: +{total_new} new articles")
    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    if not outlet_id:
        logger.error(f"Outlet '{OUTLET_SLUG}' not found")
        return

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
    })

    before = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"NDTV before: {before}")

    rss_new = scrape_rss(conn, outlet_id, session)
    section_new = scrape_sections(conn, outlet_id, session)

    after = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"NDTV after: {after} (+{after - before})")
    logger.info(f"RSS: +{rss_new}, Sections: +{section_new}")

    conn.close()


if __name__ == "__main__":
    main()
