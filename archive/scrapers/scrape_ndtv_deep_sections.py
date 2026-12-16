"""Deep NDTV scraper: RSS feeds + section page pagination."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
import feedparser
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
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
    "https://feeds.feedburner.com/ndtvnews-education",
    "https://feeds.feedburner.com/ndtvnews-health",
]

SECTIONS = [
    "india-news", "world-news", "business", "science", "sports",
    "opinion", "cities", "offbeat", "movies", "education", "health",
    "food", "tech", "weather", "trending",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", ("ndtv",)).fetchone()
    if row:
        return row[0]
    conn.execute(
        "INSERT OR IGNORE INTO outlets (name, slug, type, language, city, owner_group, base_url) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("NDTV", "ndtv", "tv", "en", "Delhi", "NDTV Group", "https://www.ndtv.com"),
    )
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", ("ndtv",)).fetchone()[0]


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, outlet_id)
    ).fetchone()
    return row is not None


def extract_article(html, url):
    """Extract article data from HTML."""
    body = trafilatura_extract(html, include_comments=False, include_tables=True, include_links=False, url=url)
    if not body or len(body) < 500:
        return None

    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta and meta.title else None
    author = meta.author if meta and meta.author else None
    date = meta.date if meta and meta.date else None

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
        for sel in [".auth_nm", ".author-name", ".byline", "[itemprop='author']"]:
            el = soup.select_one(sel)
            if el:
                author = el.get_text(strip=True)
                break
        if not author:
            for meta_name in ["author", "article:author"]:
                m = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
                if m and m.get("content"):
                    author = m["content"].strip()
                    break

    return {
        "title": title,
        "author": author,
        "body_text": body,
        "published_date": date[:10] if date else None,
        "word_count": len(body.split()),
    }


def insert_article(conn, outlet_id, url, data):
    """Insert article if not duplicate."""
    if url_exists(conn, url, outlet_id):
        return False
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text, published_date,
               word_count, source_type, is_complete, language, collection_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, 'en', ?)""",
            (url, outlet_id, data.get("title"), data.get("author"), data["body_text"],
             data.get("published_date"), data.get("word_count"), datetime.utcnow().isoformat()),
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_rss(conn, session, outlet_id):
    """Scrape NDTV RSS feeds."""
    new = 0
    for feed_url in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                url = entry.get("link")
                if not url or url_exists(conn, url, outlet_id):
                    continue

                # Check RSS content first
                body = None
                if hasattr(entry, "content") and entry.content:
                    body = entry.content[0].value

                if body and len(body) >= 500:
                    from trafilatura import extract as te
                    clean = te(body) if len(body) > 2000 else body
                    if clean and len(clean) >= 500:
                        data = {
                            "title": entry.get("title"),
                            "author": None,
                            "body_text": clean,
                            "published_date": None,
                            "word_count": len(clean.split()),
                        }
                        if hasattr(entry, "published_parsed") and entry.published_parsed:
                            try:
                                data["published_date"] = datetime(*entry.published_parsed[:3]).strftime("%Y-%m-%d")
                            except:
                                pass
                        if insert_article(conn, outlet_id, url, data):
                            new += 1
                            continue

                # Fetch full article
                time.sleep(RATE_LIMIT)
                try:
                    resp = session.get(url, timeout=20)
                    if resp.status_code == 200:
                        data = extract_article(resp.text, url)
                        if data and insert_article(conn, outlet_id, url, data):
                            new += 1
                except Exception as e:
                    logger.debug(f"Fetch error: {e}")

        except Exception as e:
            logger.debug(f"RSS error for {feed_url}: {e}")

    logger.info(f"RSS: +{new} new")
    return new


def scrape_sections(conn, session, outlet_id):
    """Scrape NDTV section pages."""
    new = 0
    for section in SECTIONS:
        for page in range(1, 301):
            url = f"https://www.ndtv.com/{section}/page-{page}"
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, timeout=20)
                if resp.status_code != 200:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if "/ndtv.com/" in href or "ndtv.com" in href:
                        links.append(href)
                    elif href.startswith("/") and re.search(r"/\d{5,}", href):
                        links.append(f"https://www.ndtv.com{href}")

                if not links:
                    break

                for link in links:
                    if url_exists(conn, link, outlet_id):
                        continue
                    time.sleep(RATE_LIMIT)
                    try:
                        resp2 = session.get(link, timeout=20)
                        if resp2.status_code == 200:
                            data = extract_article(resp2.text, link)
                            if data and insert_article(conn, outlet_id, link, data):
                                new += 1
                                if new % 10 == 0:
                                    logger.info(f"  [{section}] p{page}: +{new} total")
                    except Exception as e:
                        logger.debug(f"Article error: {e}")

            except Exception as e:
                logger.debug(f"Section error: {e}")
                break

    logger.info(f"Sections: +{new} new")
    return new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0

    # Phase 1: RSS feeds
    logger.info("=== Phase 1: RSS Feeds ===")
    total_new += scrape_rss(conn, session, outlet_id)

    # Phase 2: Section pages
    logger.info("=== Phase 2: Section Pages ===")
    total_new += scrape_sections(conn, session, outlet_id)

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"DONE: +{total_new} new. Total NDTV articles: {total}")

    conn.close()


if __name__ == "__main__":
    main()
