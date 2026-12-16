"""Scrape The Hindu articles from 2006-2025 via daily archive pages."""
import sqlite3, time, logging
from datetime import datetime, timedelta
import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
OUTLET_ID = 2
BASE_URL = "https://www.thehindu.com"
RATE_LIMIT = 1.5
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"}

def url_exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, OUTLET_ID)).fetchone() is not None

def scrape_date(session, conn, date_str):
    url = f"{BASE_URL}/archive/web/{date_str.replace('-', '/')}/"
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, timeout=20)
        if resp.status_code != 200:
            return 0
    except:
        return 0
    soup = BeautifulSoup(resp.text, "lxml")
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("/"):
            href = BASE_URL + href
        if "/article" in href and BASE_URL in href and href not in links:
            links.append(href)
    new = 0
    for link in links:
        if url_exists(conn, link):
            continue
        time.sleep(RATE_LIMIT)
        try:
            art_resp = session.get(link, timeout=20)
            if art_resp.status_code != 200:
                continue
            body = trafilatura_extract(art_resp.text, include_comments=False, include_tables=True, url=link)
            if not body or len(body) < 100:
                continue
            meta = extract_metadata(art_resp.text, default_url=link)
            title = meta.title if meta else None
            author = meta.author if meta else None
            pub_date = meta.date if meta else date_str
            word_count = len(body.split())
            conn.execute("INSERT OR IGNORE INTO articles (canonical_url, outlet_id, title, author, published_date, body_text, article_type, source_type, language, word_count, is_complete) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (link, OUTLET_ID, title, author, pub_date, body, "news", "direct_scrape", "en", word_count, 1))
            conn.commit()
            new += 1
        except:
            continue
    return new

def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    session = requests.Session()
    session.headers.update(HEADERS)
    start = datetime(2006, 1, 1)
    end = datetime(2025, 12, 31)
    current = start
    year_stats = {}
    total_new = 0
    while current <= end:
        date_str = current.strftime("%Y-%m-%d")
        new = scrape_date(session, conn, date_str)
        total_new += new
        year_stats[current.year] = year_stats.get(current.year, 0) + new
        if new > 0:
            logger.info(f"{date_str}: +{new}")
        current += timedelta(days=1)
    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    conn.close()
    logger.info(f"Done: {total_new} new, {total} total")
    for y, c in sorted(year_stats.items()):
        logger.info(f"  {y}: {c}")

if __name__ == "__main__":
    main()
