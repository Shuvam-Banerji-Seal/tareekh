"""Deep NDTV scraper using RSS feeds + section page pagination."""

import sqlite3
import time
import logging
import re
import requests
import feedparser
from datetime import datetime
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
BASE = "https://www.ndtv.com"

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
    "opinion", "cities", "offbeat",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
}


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug='ndtv'").fetchone()
    if row:
        return row[0]
    conn.execute(
        "INSERT OR IGNORE INTO outlets (name, slug, type, language, city, owner_group, base_url) VALUES (?,?,?,?,?,?,?)",
        ("NDTV", "ndtv", "tv", "en", "Delhi", "NDTV Group", BASE),
    )
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug='ndtv'").fetchone()[0]


def article_exists(conn, url, outlet_id):
    return conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?", (url, outlet_id)
    ).fetchone() is not None


def insert_article(conn, data, outlet_id):
    url = data.get("canonical_url")
    if not url or article_exists(conn, url, outlet_id):
        return False
    body = data.get("body_text", "")
    if not body or len(body) < 500:
        return False
    wc = len(body.split())
    conn.execute(
        """INSERT OR IGNORE INTO articles
        (canonical_url, outlet_id, title, author, published_date, published_date_precision,
         body_text, article_type, source_type, language, word_count, is_complete, collection_date)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (url, outlet_id, data.get("title"), data.get("author"),
         data.get("published_date"), "day" if data.get("published_date") else None,
         body, "news", "direct_scrape", "en", wc, 1, datetime.utcnow().isoformat()),
    )
    conn.commit()
    return True


def extract_author(soup):
    for tag in soup.find_all("meta"):
        if tag.get("name") == "author" or tag.get("property") == "article:author":
            val = tag.get("content", "").strip()
            if val:
                return val
    byline = soup.find("span", class_=re.compile(r"author|byline", re.I))
    if byline:
        return byline.get_text(strip=True)
    return None


def extract_date(soup):
    for tag in soup.find_all("meta"):
        if tag.get("property") == "article:published_time":
            val = tag.get("content", "")[:10]
            if val:
                return val
        if tag.get("name") == "publish-date":
            val = tag.get("content", "")[:10]
            if val:
                return val
    time_tag = soup.find("time")
    if time_tag and time_tag.get("datetime"):
        return time_tag["datetime"][:10]
    return None


def fetch_article(session, url, conn, outlet_id):
    try:
        resp = session.get(url, headers=HEADERS, timeout=20)
        if resp.status_code != 200:
            return False
        html = resp.text

        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                   include_links=False, url=url)
        if not body or len(body) < 500:
            return False

        soup = BeautifulSoup(html, "html.parser")
        title = None
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        elif soup.find("h1"):
            title = soup.find("h1").get_text(strip=True)

        author = extract_author(soup)
        pub_date = extract_date(soup)

        return insert_article(conn, {
            "canonical_url": url, "title": title, "author": author,
            "published_date": pub_date, "body_text": body,
        }, outlet_id)
    except Exception as e:
        logger.debug(f"Error fetching {url}: {e}")
        return False


def scrape_rss(session, conn, outlet_id):
    total_new = 0
    for feed_url in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            entries = feed.entries
            section = feed_url.split("ndtvnews-")[-1] if "ndtvnews-" in feed_url else "top"
            logger.info(f"RSS {section}: {len(entries)} entries")
            new = 0
            for entry in entries:
                url = entry.get("link")
                if not url:
                    continue
                if article_exists(conn, url, outlet_id):
                    continue

                # Try using RSS content directly
                body = None
                if hasattr(entry, "content") and entry.content:
                    body = entry.content[0].get("value", "")
                if body and len(body) >= 500:
                    title = entry.get("title", "")
                    author = entry.get("author", "")
                    pub_date = None
                    if hasattr(entry, "published_parsed") and entry.published_parsed:
                        try:
                            pub_date = time.strftime("%Y-%m-%d", entry.published_parsed)
                        except:
                            pass
                    if insert_article(conn, {
                        "canonical_url": url, "title": title, "author": author,
                        "published_date": pub_date, "body_text": body,
                    }, outlet_id):
                        new += 1
                        total_new += 1
                else:
                    time.sleep(RATE_LIMIT)
                    if fetch_article(session, url, conn, outlet_id):
                        new += 1
                        total_new += 1
            logger.info(f"RSS {section}: +{new} new")
        except Exception as e:
            logger.warning(f"RSS error {feed_url}: {e}")
    return total_new


def scrape_sections(session, conn, outlet_id):
    total_new = 0
    for section in SECTIONS:
        section_new = 0
        for page in range(1, 301):
            url = f"{BASE}/{section}/page-{page}"
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, headers=HEADERS, timeout=20)
                if resp.status_code != 200:
                    break
                soup = BeautifulSoup(resp.text, "html.parser")
                links = set()
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("/"):
                        href = BASE + href
                    if BASE in href and len(href) > 40 and "page-" not in href:
                        if not any(x in href for x in ["/topic/", "/section/", "/page-", "/rss", "/topic"]):
                            links.add(href)
                if not links:
                    break
                page_new = 0
                for link in links:
                    if article_exists(conn, link, outlet_id):
                        continue
                    time.sleep(RATE_LIMIT)
                    if fetch_article(session, link, conn, outlet_id):
                        page_new += 1
                        section_new += 1
                        total_new += 1
                if total_new % 10 == 0 and total_new > 0:
                    logger.info(f"[{section}] Page {page}: +{section_new} total")
                if page_new == 0 and page > 5:
                    break
            except Exception as e:
                logger.debug(f"Section error {url}: {e}")
                break
        logger.info(f"[{section}] Done: +{section_new}")
    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    outlet_id = get_outlet_id(conn)

    session = requests.Session()
    session.headers.update(HEADERS)

    logger.info("=== NDTV Deep Scraper v4 ===")

    logger.info("--- Phase 1: RSS Feeds ---")
    rss_new = scrape_rss(session, conn, outlet_id)
    logger.info(f"RSS total: +{rss_new}")

    logger.info("--- Phase 2: Section Pages ---")
    sec_new = scrape_sections(session, conn, outlet_id)
    logger.info(f"Sections total: +{sec_new}")

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"NDTV articles in DB: {total}")
    logger.info("DONE")
    conn.close()


if __name__ == "__main__":
    main()
