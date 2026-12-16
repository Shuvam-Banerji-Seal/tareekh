"""Optimized NDTV scraper - RSS feeds + section page pagination."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
import feedparser
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("ndtv")

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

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
    "tech", "food", "weird", "trends",
]

BASE = "https://www.ndtv.com"


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug='ndtv'").fetchone()
    if row:
        return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language, city, base_url) VALUES (?, ?, ?, ?, ?, ?)",
                 ("NDTV", "ndtv", "tv", "en", "Delhi", BASE))
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug='ndtv'").fetchone()[0]


def url_exists(conn, url, outlet_id):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?", (url, outlet_id)).fetchone()
    return row is not None


def try_parse_date(val):
    if not val:
        return None
    try:
        if hasattr(val, "tm_year"):
            return f"{val.tm_year}-{val.tm_mon:02d}-{val.tm_mday:02d}"
    except:
        pass
    try:
        dt = datetime(*val[:6])
        return dt.strftime("%Y-%m-%d")
    except:
        pass
    s = str(val)
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return m.group(0)
    return None


def extract_from_rss_entry(entry):
    body = ""
    if hasattr(entry, "content") and entry.content:
        body = entry.content[0].get("value", "")
    elif hasattr(entry, "summary"):
        body = entry.summary or ""
    elif hasattr(entry, "description"):
        body = entry.description or ""
    if body:
        soup = BeautifulSoup(body, "lxml")
        body = soup.get_text(separator="\n", strip=True)
    title = entry.get("title", "")
    link = entry.get("link", "")
    author = entry.get("author", "")
    date = try_parse_date(entry.get("published_parsed") or entry.get("updated_parsed"))
    return {"title": title, "link": link, "body": body, "author": author, "date": date}


def fetch_and_extract(session, url):
    try:
        time.sleep(RATE)
        resp = session.get(url, timeout=30, headers=HEADERS)
        if resp.status_code != 200:
            return None
        html = resp.text
        try:
            from trafilatura import extract as trafilatura_extract
            from trafilatura.metadata import extract_metadata
            body = trafilatura_extract(html, include_comments=False, include_tables=True, url=url)
            meta = extract_metadata(html, default_url=url)
            return {
                "body": body or "",
                "title": meta.title if meta else "",
                "author": meta.author if meta else "",
                "date": meta.date if meta else "",
            }
        except ImportError:
            pass
        soup = BeautifulSoup(html, "lxml")
        title = ""
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"]
        elif soup.find("h1"):
            title = soup.find("h1").get_text(strip=True)
        author = ""
        for m in soup.find_all("meta"):
            if m.get("name") == "author" or m.get("property") == "article:author":
                if m.get("content"):
                    author = m["content"]
                    break
        date = ""
        for m in soup.find_all("meta"):
            if m.get("property") == "article:published_time":
                if m.get("content"):
                    date = m["content"][:10]
                    break
        article = soup.find("article") or soup.find("div", class_=re.compile("content|story|article"))
        body = article.get_text(separator="\n", strip=True) if article else ""
        if not body:
            body = soup.get_text(separator="\n", strip=True)[:5000]
        return {"body": body, "title": title, "author": author, "date": date}
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
        return None


def insert_article(conn, outlet_id, url, title, body, author, date):
    if url_exists(conn, url, outlet_id):
        return False
    if not body or len(body) < 500:
        return False
    wc = len(body.split())
    try:
        conn.execute(
            "INSERT INTO articles (canonical_url, outlet_id, title, body_text, author, published_date, word_count, source_type, is_complete) VALUES (?,?,?,?,?,?,?,?,1)",
            (url, outlet_id, title or None, body, author or None, date, wc, "direct_scrape")
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_rss(conn, session, outlet_id):
    total_new = 0
    for feed_url in RSS_FEEDS:
        try:
            time.sleep(RATE)
            feed = feedparser.parse(feed_url)
            new = 0
            for entry in feed.entries:
                data = extract_from_rss_entry(entry)
                if not data["link"]:
                    continue
                if insert_article(conn, outlet_id, data["link"], data["title"], data["body"], data["author"], data["date"]):
                    new += 1
                    total_new += 1
            logger.info(f"RSS {feed_url.split('/')[-1]}: +{new}")
        except Exception as e:
            logger.debug(f"RSS error {feed_url}: {e}")
    return total_new


def scrape_section(conn, session, outlet_id, section, max_page=300):
    new = 0
    for page in range(1, max_page + 1):
        url = f"{BASE}/{section}/page-{page}"
        try:
            time.sleep(RATE)
            resp = session.get(url, timeout=20, headers=HEADERS)
            if resp.status_code != 200:
                break
            soup = BeautifulSoup(resp.text, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "ndtv.com" in href and re.search(r"/\d{5,}", href):
                    if href not in links:
                        links.append(href)
            if not links:
                break
            for link in links:
                if url_exists(conn, link, outlet_id):
                    continue
                data = fetch_and_extract(session, link)
                if data and insert_article(conn, outlet_id, link, data["title"], data["body"], data["author"], data["date"]):
                    new += 1
                    if new % 10 == 0:
                        logger.info(f"[{section}] Page {page}: +{new} so far")
        except Exception as e:
            logger.debug(f"Section error {section} p{page}: {e}")
            break
    logger.info(f"[{section}] Done: +{new}")
    return new


def main():
    conn = get_db()
    outlet_id = get_outlet_id(conn)
    session = requests.Session()
    logger.info(f"Starting NDTV scraper (outlet_id={outlet_id})")
    rss_new = scrape_rss(conn, session, outlet_id)
    logger.info(f"RSS total: +{rss_new}")
    total_new = rss_new
    for section in SECTIONS:
        section_new = scrape_section(conn, session, outlet_id, section)
        total_new += section_new
    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"DONE: +{total_new} new. Total NDTV articles: {total}")
    conn.close()


if __name__ == "__main__":
    main()
