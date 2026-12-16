"""Deep Quint scraper - RSS + section pages + API."""

import sqlite3
import time
import logging
import feedparser
import requests
from trafilatura import extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
BASE = "https://www.thequint.com"

RSS_FEEDS = [
    "/feed", "/news/feed", "/politics/feed", "/opinion/feed",
    "/business/feed", "/technology/feed", "/health/feed",
    "/entertainment/feed", "/sports/feed",
]

SECTIONS = [
    "/news", "/politics", "/opinion", "/business",
    "/technology", "/health", "/entertainment", "/sports",
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug='the_quint'").fetchone()
    if row:
        return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language) VALUES ('The Quint','the_quint','digital','en')")
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug='the_quint'").fetchone()[0]


def article_exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url=?", (url,)).fetchone() is not None


def insert_article(conn, outlet_id, url, title, author, date, body):
    if not body or len(body) < 500:
        return False
    if article_exists(conn, url):
        return False
    wc = len(body.split())
    try:
        conn.execute(
            "INSERT INTO articles (canonical_url, outlet_id, title, author, published_date, body_text, word_count, is_complete, source_type) VALUES (?,?,?,?,?,?,?,?,?)",
            (url, outlet_id, title, author, date, body, wc, 1, "direct_scrape")
        )
        conn.commit()
        return True
    except Exception:
        return False


def fetch_article(session, url):
    try:
        resp = session.get(url, timeout=15, headers=HEADERS)
        if resp.status_code != 200:
            return None
        body = extract(resp.text, include_comments=False, include_tables=True, url=url)
        meta = extract_metadata(resp.text, default_url=url)
        return {
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
            "body": body,
        }
    except Exception:
        return None


def scrape_rss(session, conn, outlet_id):
    total = 0
    for feed_url in RSS_FEEDS:
        full = BASE + feed_url
        try:
            feed = feedparser.parse(full)
            for entry in feed.entries:
                url = entry.get("link")
                if not url or article_exists(conn, url):
                    continue
                art = fetch_article(session, url)
                if art and insert_article(conn, outlet_id, url, art["title"], art["author"], art["date"], art["body"]):
                    total += 1
                    if total % 10 == 0:
                        logger.info(f"RSS total: +{total}")
                time.sleep(2)
        except Exception as e:
            logger.debug(f"RSS {feed_url}: {e}")
    logger.info(f"RSS done: +{total}")
    return total


def scrape_sections(session, conn, outlet_id):
    total = 0
    for section in SECTIONS:
        for page in range(1, 100):
            url = f"{BASE}{section}/page/{page}/"
            try:
                resp = session.get(url, timeout=15, headers=HEADERS)
                if resp.status_code != 200:
                    break
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("/"):
                        href = BASE + href
                    if BASE in href and href not in links and "/page/" not in href and href != BASE + section + "/":
                        links.append(href)
                if not links:
                    break
                for link in links[:50]:
                    if article_exists(conn, link):
                        continue
                    art = fetch_article(session, link)
                    if art and insert_article(conn, outlet_id, link, art["title"], art["author"], art["date"], art["body"]):
                        total += 1
                        if total % 10 == 0:
                            logger.info(f"[{section}] p{page}: +{total}")
                    time.sleep(2)
            except Exception as e:
                logger.debug(f"[{section}] p{page}: {e}")
                break
    logger.info(f"Sections done: +{total}")
    return total


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    outlet_id = get_outlet_id(conn)
    session = requests.Session()

    before = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"Starting: {before} Quint articles")

    r1 = scrape_rss(session, conn, outlet_id)
    r2 = scrape_sections(session, conn, outlet_id)

    after = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"DONE: +{after - before} new. Total Quint articles: {after}")
    conn.close()


if __name__ == "__main__":
    main()
