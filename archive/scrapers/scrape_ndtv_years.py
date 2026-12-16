"""Scrape NDTV articles from 2005-2025 via section pages."""
import sqlite3, time, logging, re
import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
OUTLET_ID = 31
BASE_URL = "https://www.ndtv.com"
SECTIONS = ["india-news", "world-news", "business", "science", "sports", "opinion", "cities", "education", "health"]
RATE_LIMIT = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"}

def url_exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, OUTLET_ID)).fetchone() is not None

def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    session = requests.Session()
    session.headers.update(HEADERS)
    total_new = 0

    for section in SECTIONS:
        section_new = 0
        for page in range(1, 300):
            url = f"{BASE_URL}/{section}/page-{page}"
            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(url, timeout=20)
                if resp.status_code != 200:
                    break
            except:
                break
            soup = BeautifulSoup(resp.text, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if href.startswith("/"):
                    href = BASE_URL + href
                if BASE_URL in href and re.search(r"/\d{5,}", href) and href not in links:
                    links.append(href)
            if not links:
                break
            page_new = 0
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
                    pub_date = meta.date if meta else None
                    if pub_date:
                        year = int(pub_date[:4])
                        if year < 2005 or year > 2025:
                            continue
                    word_count = len(body.split())
                    conn.execute("INSERT OR IGNORE INTO articles (canonical_url, outlet_id, title, author, published_date, body_text, article_type, source_type, language, word_count, is_complete) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (link, OUTLET_ID, title, author, pub_date, body, "news", "direct_scrape", "en", word_count, 1))
                    conn.commit()
                    page_new += 1
                    section_new += 1
                except:
                    continue
            logger.info(f"[{section}] page {page}: +{page_new}")
            if page > 10 and page_new == 0:
                break
        total_new += section_new
        logger.info(f"[{section}] done: +{section_new}")
    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    conn.close()
    logger.info(f"NDTV done: {total_new} new, {total} total")

if __name__ == "__main__":
    main()
