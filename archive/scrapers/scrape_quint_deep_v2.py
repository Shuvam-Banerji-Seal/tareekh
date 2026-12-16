"""Deep scraper for The Quint (thequint.com) - section pages, API, and RSS."""

import sqlite3
import time
import logging
import re
import sys
from datetime import datetime

import requests
from bs4 import BeautifulSoup
import feedparser

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

DB = "data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500
SECTIONS = ["news", "politics", "opinion", "business", "technology", "health", "entertainment", "sports", "india", "world"]
RSS_FEEDS = [
    "https://www.thequint.com/feed",
    "https://www.thequint.com/news/feed",
    "https://www.thequint.com/politics/feed",
    "https://www.thequint.com/opinion/feed",
    "https://www.thequint.com/business/feed",
    "https://www.thequint.com/technology/feed",
    "https://www.thequint.com/health/feed",
]
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'the_quint'").fetchone()
    if row:
        return row[0]
    conn.execute("INSERT INTO outlets (name, slug, type, language) VALUES ('The Quint', 'the_quint', 'digital', 'en')")
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'the_quint'").fetchone()[0]

def article_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None

def extract_article(html, url):
    from trafilatura import extract
    body = extract(html, include_comments=False, include_tables=True, url=url)
    if not body or len(body) < MIN_BODY:
        return None
    soup = BeautifulSoup(html, "lxml")
    title = None
    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        title = og["content"].strip()
    if not title:
        h1 = soup.find("h1")
        if h1:
            title = h1.get_text(strip=True)
    author = None
    for meta_name in ["author", "article:author"]:
        meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
        if meta and meta.get("content"):
            author = meta["content"].strip()
            break
    if not author:
        byline = soup.find(class_=re.compile(r"author|byline|writer", re.I))
        if byline:
            author = byline.get_text(strip=True)[:200]
    pub_date = None
    for meta_name in ["article:published_time", "datePublished", "publish-date"]:
        meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
        if meta and meta.get("content"):
            pub_date = meta["content"][:10]
            break
    section = None
    for meta_name in ["article:section", "section"]:
        meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
        if meta and meta.get("content"):
            section = meta["content"].strip()
            break
    return {"title": title, "author": author, "body_text": body, "published_date": pub_date, "section": section, "word_count": len(body.split())}

def insert_article(conn, outlet_id, url, data):
    if article_exists(conn, url):
        return False
    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, title, author, body_text, published_date,
                section, article_type, word_count, is_complete, source_type, language, collection_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'direct_scrape', 'en', ?)
        """, (url, outlet_id, data.get("title"), data.get("author"), data["body_text"],
              data.get("published_date"), data.get("section"), "news", data.get("word_count"),
              datetime.utcnow().isoformat()))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False

def scrape_rss(conn, session, outlet_id):
    total = 0
    for feed_url in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                url = entry.get("link")
                if not url or article_exists(conn, url):
                    continue
                time.sleep(RATE_LIMIT)
                try:
                    resp = session.get(url, timeout=15, headers=HEADERS)
                    if resp.status_code != 200:
                        continue
                    data = extract_article(resp.text, url)
                    if data and insert_article(conn, outlet_id, url, data):
                        total += 1
                        if total % 10 == 0:
                            logger.info(f"RSS: +{total} so far")
                except Exception as e:
                    logger.debug(f"RSS fetch error: {e}")
        except Exception as e:
            logger.debug(f"RSS parse error for {feed_url}: {e}")
    logger.info(f"RSS done: +{total}")
    return total

def scrape_sections(conn, session, outlet_id):
    total = 0
    for section in SECTIONS:
        for page in range(1, 200):
            url = f"https://www.thequint.com/{section}?page={page}"
            try:
                resp = session.get(url, timeout=15, headers=HEADERS)
                if resp.status_code != 200:
                    break
                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("/"):
                        href = f"https://www.thequint.com{href}"
                    if "thequint.com" in href and "/story/" in href and href not in links:
                        links.append(href)
                if not links:
                    break
                for link in links:
                    if article_exists(conn, link):
                        continue
                    time.sleep(RATE_LIMIT)
                    try:
                        resp2 = session.get(link, timeout=15, headers=HEADERS)
                        if resp2.status_code != 200:
                            continue
                        data = extract_article(resp2.text, link)
                        if data and insert_article(conn, outlet_id, link, data):
                            total += 1
                            if total % 10 == 0:
                                logger.info(f"[{section}] p{page}: +{total} total")
                    except Exception as e:
                        logger.debug(f"Fetch error: {e}")
            except Exception as e:
                logger.debug(f"Section error: {e}")
                break
    logger.info(f"Sections done: +{total}")
    return total

def scrape_api(conn, session, outlet_id):
    total = 0
    for offset in range(0, 10000, 20):
        api_url = f"https://www.thequint.com/api/stories?offset={offset}&limit=20"
        try:
            resp = session.get(api_url, timeout=15, headers=HEADERS)
            if resp.status_code != 200:
                break
            stories = resp.json()
            if not isinstance(stories, list) or not stories:
                break
            for story in stories:
                slug = story.get("slug", "")
                if not slug:
                    continue
                url = f"https://www.thequint.com/{slug}"
                if article_exists(conn, url):
                    continue
                time.sleep(RATE_LIMIT)
                try:
                    resp2 = session.get(url, timeout=15, headers=HEADERS)
                    if resp2.status_code != 200:
                        continue
                    art_data = extract_article(resp2.text, url)
                    if art_data and insert_article(conn, outlet_id, url, art_data):
                        total += 1
                        if total % 10 == 0:
                            logger.info(f"API: +{total} so far (offset={offset})")
                except Exception as e:
                    logger.debug(f"API fetch error: {e}")
        except Exception as e:
            logger.debug(f"API error at offset {offset}: {e}")
            break
    logger.info(f"API done: +{total}")
    return total

def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    outlet_id = get_outlet_id(conn)
    session = requests.Session()

    logger.info(f"Starting Quint scraper. Outlet ID: {outlet_id}")

    r1 = scrape_rss(conn, session, outlet_id)
    r2 = scrape_sections(conn, session, outlet_id)
    r3 = scrape_api(conn, session, outlet_id)

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"DONE: RSS +{r1}, Sections +{r2}, API +{r3}. Total Quint articles: {total}")
    conn.close()

if __name__ == "__main__":
    main()
