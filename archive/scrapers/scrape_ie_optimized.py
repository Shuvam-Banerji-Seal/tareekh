"""Optimized Indian Express scraper with RSS + section page pagination."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
OUTLET_SLUG = "indian_express"
BASE = "https://indianexpress.com"
RATE = 2

RSS_FEEDS = [
    "/feed/",
    "/section/india/feed/",
    "/section/world/feed/",
    "/section/opinion/feed/",
    "/section/politics/feed/",
    "/section/explained/feed/",
    "/section/business/feed/",
    "/section/sports/feed/",
    "/section/technology/feed/",
    "/section/entertainment/feed/",
    "/section/lifestyle/feed/",
    "/section/education/feed/",
]

SECTIONS = [
    "section/india", "section/world", "section/opinion", "section/politics",
    "section/explained", "section/business", "section/sports",
    "section/technology", "section/entertainment", "section/lifestyle",
    "section/education",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (OUTLET_SLUG,)).fetchone()
    if row:
        return row[0]
    conn.execute("INSERT INTO outlets (name, slug, type, language) VALUES (?, ?, 'print', 'en')",
                 ("Indian Express", OUTLET_SLUG))
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (OUTLET_SLUG,)).fetchone()[0]


def url_exists(conn, url, outlet_id):
    return conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, outlet_id)
    ).fetchone() is not None


def extract_article(html, url):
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
        else:
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(strip=True)

    if not author:
        soup = BeautifulSoup(html, "lxml")
        for sel in [".author-name", ".written-by", "[itemprop='author']", ".byline"]:
            el = soup.select_one(sel)
            if el:
                author = el.get_text(strip=True).replace("By ", "").strip()
                break
        if not author:
            for meta_name in ["author", "article:author"]:
                m = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
                if m and m.get("content"):
                    author = m["content"].strip()
                    break

    if not date:
        soup = BeautifulSoup(html, "lxml")
        for prop in ["article:published_time", "datePublished"]:
            m = soup.find("meta", property=prop) or soup.find("meta", attrs={"name": prop})
            if m and m.get("content"):
                date = m["content"][:10]
                break

    return {
        "title": title,
        "author": author,
        "published_date": date,
        "body_text": body,
        "word_count": len(body.split()),
    }


def insert_article(conn, outlet_id, url, data):
    if url_exists(conn, url, outlet_id):
        return False
    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, published_date, title, author,
                body_text, article_type, source_type, word_count, is_complete, language)
            VALUES (?, ?, ?, ?, ?, ?, 'news', 'direct_scrape', ?, 1, 'en')
        """, (url, outlet_id, data.get("published_date"), data.get("title"),
              data.get("author"), data.get("body_text"), data.get("word_count")))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def scrape_rss(conn, session, outlet_id):
    count = 0
    for feed_path in RSS_FEEDS:
        feed_url = BASE + feed_path
        logger.info(f"RSS: {feed_url}")
        try:
            time.sleep(RATE)
            resp = session.get(feed_url, timeout=30)
            if resp.status_code != 200:
                continue
            feed = feedparser.parse(resp.text)
            for entry in feed.entries:
                link = entry.get("link")
                if not link or not link.startswith(BASE):
                    continue

                body = None
                if hasattr(entry, "content") and entry.content:
                    raw = entry.content[0].get("value", "")
                    if len(raw) > 500:
                        soup = BeautifulSoup(raw, "lxml")
                        body = soup.get_text(separator="\n", strip=True)

                if body and len(body) >= 500:
                    title = entry.get("title")
                    author = entry.get("author")
                    date = None
                    if hasattr(entry, "published_parsed") and entry.published_parsed:
                        try:
                            date = datetime(*entry.published_parsed[:3]).strftime("%Y-%m-%d")
                        except:
                            pass
                    data = {"title": title, "author": author, "published_date": date,
                            "body_text": body, "word_count": len(body.split())}
                    if insert_article(conn, outlet_id, link, data):
                        count += 1
                else:
                    time.sleep(RATE)
                    try:
                        resp2 = session.get(link, timeout=30)
                        if resp2.status_code == 200:
                            data = extract_article(resp2.text, link)
                            if data and insert_article(conn, outlet_id, link, data):
                                count += 1
                    except:
                        pass

                if count % 10 == 0 and count > 0:
                    logger.info(f"  RSS progress: {count} articles")

        except Exception as e:
            logger.debug(f"RSS error {feed_url}: {e}")

    logger.info(f"RSS total: {count}")
    return count


def scrape_sections(conn, session, outlet_id):
    count = 0
    for section in SECTIONS:
        for page in range(1, 501):
            url = f"{BASE}/{section}/page/{page}/"
            try:
                time.sleep(RATE)
                resp = session.get(url, timeout=30)
                if resp.status_code != 200:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith(BASE) and "/article/" in href:
                        if href not in links:
                            links.append(href)
                    elif href.startswith("/article/"):
                        full = BASE + href
                        if full not in links:
                            links.append(full)

                if not links:
                    break

                new = 0
                for link in links:
                    if url_exists(conn, link, outlet_id):
                        continue
                    time.sleep(RATE)
                    try:
                        resp2 = session.get(link, timeout=30)
                        if resp2.status_code == 200:
                            data = extract_article(resp2.text, link)
                            if data and insert_article(conn, outlet_id, link, data):
                                count += 1
                                new += 1
                    except:
                        pass

                logger.info(f"  [{section}] Page {page}: {new} new ({count} total)")

            except Exception as e:
                logger.debug(f"Section error {url}: {e}")
                break

    logger.info(f"Sections total: {count}")
    return count


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"Existing Indian Express articles: {existing}")

    session = requests.Session()
    session.headers.update(HEADERS)

    rss_count = scrape_rss(conn, session, outlet_id)
    section_count = scrape_sections(conn, session, outlet_id)

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"\nDONE: RSS +{rss_count}, Sections +{section_count}, Total IE: {total}")
    conn.close()


if __name__ == "__main__":
    main()
