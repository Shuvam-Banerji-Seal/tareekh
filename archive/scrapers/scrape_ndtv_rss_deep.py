"""Scrape NDTV articles from RSS feeds and section pages."""

import sqlite3
import time
import logging
import re

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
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


def article_exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone() is not None


def extract_article(html, url):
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
    if not author:
        soup = BeautifulSoup(html, "lxml")
        for meta_name in ["author", "article:author"]:
            tag = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if tag and tag.get("content"):
                author = tag["content"].strip()
                break
    return {"title": title, "author": author, "body_text": body, "published_date": date, "word_count": len(body.split())}


def insert_article(conn, outlet_id, url, data):
    if article_exists(conn, url):
        return False
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
               published_date, word_count, source_type, is_complete, language)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, 'en')""",
            (url, outlet_id, data.get("title"), data.get("author"),
             data["body_text"], data.get("published_date"), data.get("word_count")),
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_rss(conn, session, outlet_id):
    total_new = 0
    for feed_url in RSS_FEEDS:
        time.sleep(RATE_LIMIT)
        try:
            feed = feedparser.parse(feed_url)
            entries = feed.entries
            logger.info(f"RSS {feed_url.split('/')[-1]}: {len(entries)} entries")
            for entry in entries:
                url = entry.get("link", "")
                if not url or article_exists(conn, url):
                    continue
                time.sleep(RATE_LIMIT)
                try:
                    resp = session.get(url, timeout=15)
                    if resp.status_code != 200:
                        continue
                    data = extract_article(resp.text, url)
                    if data and insert_article(conn, outlet_id, url, data):
                        total_new += 1
                        if total_new % 10 == 0:
                            logger.info(f"RSS: {total_new} new so far")
                except Exception as e:
                    logger.debug(f"RSS fetch error: {e}")
        except Exception as e:
            logger.debug(f"RSS parse error: {e}")
    logger.info(f"RSS total: +{total_new} new")
    return total_new


def scrape_sections(conn, session, outlet_id):
    total_new = 0
    for section in SECTIONS:
        page = 1
        section_new = 0
        while page <= 300:
            url = f"https://www.ndtv.com/{section}/page-{page}"
            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    break
                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href and "ndtv.com" in href and re.search(r"/\d{5,}", href):
                        full = href if href.startswith("http") else f"https://www.ndtv.com{href}"
                        if full not in links:
                            links.append(full)
                if not links:
                    break
                for link in links:
                    if article_exists(conn, link):
                        continue
                    time.sleep(RATE_LIMIT)
                    try:
                        resp2 = session.get(link, timeout=15)
                        if resp2.status_code != 200:
                            continue
                        data = extract_article(resp2.text, link)
                        if data and insert_article(conn, outlet_id, link, data):
                            total_new += 1
                            section_new += 1
                            if total_new % 10 == 0:
                                logger.info(f"[{section}] p{page}: +{total_new} total")
                    except Exception as e:
                        logger.debug(f"Article fetch error: {e}")
                page += 1
            except Exception as e:
                logger.debug(f"Section page error: {e}")
                break
        logger.info(f"[{section}] done: +{section_new}")
    logger.info(f"Sections total: +{total_new} new")
    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    outlet_id = get_outlet_id(conn)
    session = requests.Session()
    session.headers.update(HEADERS)

    before = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"NDTV articles before: {before}")

    rss_new = scrape_rss(conn, session, outlet_id)
    sec_new = scrape_sections(conn, session, outlet_id)

    after = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"NDTV DONE: {before} -> {after} (+{after - before})")
    conn.close()


if __name__ == "__main__":
    main()
