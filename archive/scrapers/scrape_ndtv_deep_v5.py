"""Deep NDTV scraper: RSS feeds + section page pagination."""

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
RATE_LIMIT = 2
MIN_BODY = 500
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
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
    "india-news", "world-news", "business", "science",
    "sports", "opinion", "cities", "offbeat",
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug='ndtv'").fetchone()
    if row:
        return row[0]
    conn.execute(
        "INSERT INTO outlets (name, slug, type, language, city, owner_group, base_url) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("NDTV", "ndtv", "tv", "en", "Delhi", "NDTV Group", "https://www.ndtv.com"),
    )
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug='ndtv'").fetchone()[0]


def exists(conn, url):
    return conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url=?", (url,)
    ).fetchone() is not None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True, url=url)
    if not body or len(body) < MIN_BODY:
        return None
    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta else None
    if not title:
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        title = og["content"].strip() if og and og.get("content") else None
    author = meta.author if meta else None
    if not author:
        soup = BeautifulSoup(html, "lxml")
        for sel in ["meta[name='author']", "meta[property='article:author']", ".author_name", ".byline"]:
            tag = soup.select_one(sel)
            if tag:
                author = tag.get("content") or tag.get_text(strip=True)
                if author:
                    break
    pub_date = meta.date if meta else None
    return {
        "title": title,
        "author": author,
        "body_text": body,
        "published_date": pub_date,
        "word_count": len(body.split()),
    }


def insert(conn, outlet_id, url, data):
    if exists(conn, url):
        return False
    conn.execute(
        """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
           published_date, word_count, source_type, language, article_type, is_complete)
           VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 'en', 'news', 1)""",
        (url, outlet_id, data.get("title"), data.get("author"),
         data["body_text"], data.get("published_date"), data.get("word_count")),
    )
    conn.commit()
    return True


def scrape_rss(conn, outlet_id, session):
    total = 0
    for feed_url in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            entries = feed.entries
            rss_new = 0
            for entry in entries:
                link = entry.get("link")
                if not link or exists(conn, link):
                    continue
                # Try RSS content first
                content = ""
                if hasattr(entry, "content") and entry.content:
                    content = entry.content[0].get("value", "")
                if content and len(content) >= MIN_BODY:
                    title = entry.get("title")
                    author = entry.get("author")
                    pub = entry.get("published")
                    word_count = len(content.split())
                    if insert(conn, outlet_id, link, {
                        "title": title, "author": author,
                        "body_text": content, "published_date": pub,
                        "word_count": word_count,
                    }):
                        total += 1
                        rss_new += 1
                    continue
                # Fetch full article
                time.sleep(RATE_LIMIT)
                try:
                    resp = session.get(link, timeout=15)
                    if resp.status_code != 200:
                        continue
                    data = extract_article(resp.text, link)
                    if data and insert(conn, outlet_id, link, data):
                        total += 1
                        rss_new += 1
                except Exception:
                    pass
            logger.info(f"RSS {feed_url.split('/')[-1]}: {rss_new} new")
        except Exception as e:
            logger.debug(f"RSS error {feed_url}: {e}")
    return total


def scrape_sections(conn, outlet_id, session):
    total = 0
    base = "https://www.ndtv.com"
    for section in SECTIONS:
        sec_new = 0
        for page in range(1, 301):
            url = f"{base}/{section}/page-{page}"
            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    break
                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if "ndtv.com" in href and re.search(r"/\d{5,}", href):
                        full = href if href.startswith("http") else f"{base}{href}"
                        if full not in links:
                            links.append(full)
                if not links:
                    break
                old = 0
                for link in links:
                    if exists(conn, link):
                        old += 1
                        continue
                    time.sleep(RATE_LIMIT)
                    try:
                        resp2 = session.get(link, timeout=15)
                        if resp2.status_code != 200:
                            continue
                        data = extract_article(resp2.text, link)
                        if data and insert(conn, outlet_id, link, data):
                            total += 1
                            sec_new += 1
                    except Exception:
                        pass
                if old > len(links) * 0.8:
                    break
            except Exception:
                break
        logger.info(f"[{section}] done: +{sec_new}")
    return total


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    outlet_id = get_outlet_id(conn)
    session = requests.Session()
    session.headers.update(HEADERS)

    logger.info(f"NDTV outlet_id={outlet_id}")
    t0 = time.time()

    logger.info("=== RSS Feeds ===")
    rss_total = scrape_rss(conn, outlet_id, session)
    logger.info(f"RSS total: {rss_total}")

    logger.info("=== Section Pages ===")
    sec_total = scrape_sections(conn, outlet_id, session)
    logger.info(f"Sections total: {sec_total}")

    final = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"\nDONE in {time.time()-t0:.0f}s")
    logger.info(f"Total NDTV articles: {final}")
    logger.info(f"This run: +{rss_total + sec_total}")
    conn.close()


if __name__ == "__main__":
    main()
