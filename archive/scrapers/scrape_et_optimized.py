"""Optimized Economic Times scraper - RSS feeds + section pages."""
import sqlite3, time, logging, re
import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
OUTLET_SLUG = "economic_times"
RATE_LIMIT = 2
MIN_BODY = 500

RSS_FEEDS = [
    "https://economictimes.indiatimes.com/rssfeedstopstories.cms",
    "https://economictimes.indiatimes.com/rssfeeds/1898055.cms",
    "https://economictimes.indiatimes.com/rssfeeds/1898056.cms",
    "https://economictimes.indiatimes.com/rssfeeds/1898057.cms",
    "https://economictimes.indiatimes.com/rssfeeds/1898058.cms",
    "https://economictimes.indiatimes.com/rssfeeds/1898059.cms",
    "https://economictimes.indiatimes.com/rssfeeds/1898060.cms",
]

SECTIONS = [
    "news/economy", "industry", "markets", "news", "opinion",
    "tech", "wealth", "mf", "insurance", "tax",
    "news/politics", "news/international",
]

BASE = "https://economictimes.indiatimes.com"

def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (OUTLET_SLUG,)).fetchone()
    return row[0] if row else None

def url_exists(conn, url, oid):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?", (url, oid)).fetchone()
    return row is not None

def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True, url=url)
    if not body or len(body) < MIN_BODY:
        return None
    meta = extract_metadata(html, default_url=url)
    return {
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "published_date": meta.date if meta else None,
        "body_text": body,
        "word_count": len(body.split()),
    }

def insert_article(conn, oid, url, data):
    if url_exists(conn, url, oid):
        return False
    try:
        conn.execute(
            "INSERT INTO articles (canonical_url, outlet_id, published_date, title, author, body_text, word_count, source_type, is_complete, language) "
            "VALUES (?,?,?,?,?,?,?,?,1,'en')",
            (url, oid, data.get("published_date"), data.get("title"), data.get("author"), data["body_text"], data.get("word_count"), "direct_scrape")
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False

def scrape_rss(session, conn, oid):
    total = 0
    for feed_url in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries[:200]:
                url = entry.get("link")
                if not url or url_exists(conn, url, oid):
                    continue
                time.sleep(RATE_LIMIT)
                try:
                    resp = session.get(url, timeout=15)
                    if resp.status_code != 200:
                        continue
                    data = extract_article(resp.text, url)
                    if data:
                        if insert_article(conn, oid, url, data):
                            total += 1
                            if total % 10 == 0:
                                logger.info(f"RSS total: +{total}")
                except Exception as e:
                    logger.debug(f"RSS error {url}: {e}")
        except Exception as e:
            logger.debug(f"Feed error {feed_url}: {e}")
    logger.info(f"RSS total: +{total}")
    return total

def scrape_sections(session, conn, oid):
    total = 0
    for section in SECTIONS:
        for page in range(1, 301):
            url = f"{BASE}/{section}?page={page}"
            logger.info(f"[{section}] Page {page}")
            try:
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    break
                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if "articleshow" in href:
                        full = href if href.startswith("http") else f"{BASE}{href}"
                        if full not in links:
                            links.append(full)
                if not links:
                    break
                for link in links:
                    if url_exists(conn, link, oid):
                        continue
                    time.sleep(RATE_LIMIT)
                    try:
                        resp2 = session.get(link, timeout=15)
                        if resp2.status_code != 200:
                            continue
                        data = extract_article(resp2.text, link)
                        if data:
                            if insert_article(conn, oid, link, data):
                                total += 1
                                if total % 10 == 0:
                                    logger.info(f"[{section}] p{page}: +{total}")
                    except Exception as e:
                        logger.debug(f"Error {link}: {e}")
            except Exception as e:
                logger.debug(f"Page error {url}: {e}")
                break
    logger.info(f"Sections total: +{total}")
    return total

def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    oid = get_outlet_id(conn)
    if not oid:
        logger.error("Outlet not found")
        return
    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"})
    total = 0
    total += scrape_rss(session, conn, oid)
    total += scrape_sections(session, conn, oid)
    logger.info(f"DONE: +{total} new articles")
    conn.close()

if __name__ == "__main__":
    main()
