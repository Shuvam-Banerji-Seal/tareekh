"""Scrape 2021-2025 articles from all major Indian news outlets via section pages."""

import sqlite3
import re
import time
import logging
import gc
import signal
from urllib.parse import urljoin
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 2.0
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
MAX_PAGES = 300


def timeout_handler(signum, frame):
    raise TimeoutError("trafilatura timeout")


OUTLETS = {
    "toi": {"base": "https://timesofindia.indiatimes.com", "sections": ["/india", "/world", "/business", "/sports", "/opinion"], "pat": r"-\d+\.cms"},
    "the_hindu": {"base": "https://www.thehindu.com", "sections": ["/news/national/", "/news/international/", "/opinion/", "/editorial/", "/business/", "/sport/"], "pat": r"/article\d+\.ece"},
    "indian_express": {"base": "https://indianexpress.com", "sections": ["/section/india/", "/section/world/", "/section/opinion/", "/section/politics/", "/section/explained/"], "pat": r"/article/"},
    "hindustan_times": {"base": "https://www.hindustantimes.com", "sections": ["/india-news", "/world-news", "/opinion", "/business", "/sports", "/cities"], "pat": r"/story-"},
    "economic_times": {"base": "https://economictimes.indiatimes.com", "sections": ["/news/economy", "/industry", "/markets", "/news", "/opinion", "/tech"], "pat": r"-\d+\.cms"},
    "moneycontrol": {"base": "https://www.moneycontrol.com", "sections": ["/news/business", "/news/economy", "/news/markets"], "pat": r"/news/"},
    "firstpost": {"base": "https://www.firstpost.com", "sections": ["/category/india", "/category/world", "/category/politics", "/category/business", "/category/tech"], "pat": r"/category/"},
    "the_wire": {"base": "https://thewire.in", "sections": ["/politics", "/india", "/world", "/economy", "/science", "/culture", "/sports"], "pat": r"/(politics|india|world|economy|science|culture|sports)/"},
    "scroll": {"base": "https://scroll.in", "sections": ["/category/politics", "/category/india", "/category/world", "/category/culture"], "pat": r"/article/"},
    "the_print": {"base": "https://theprint.in", "sections": ["/national", "/politics", "/opinion", "/explained", "/world", "/economy"], "pat": r"/"},
    "ndtv": {"base": "https://www.ndtv.com", "sections": ["/india-news", "/world-news", "/business", "/science", "/sports", "/opinion"], "pat": r"/\d{5,}"},
    "alt_news": {"base": "https://www.altnews.in", "sections": ["/fact-check", "/category/news"], "pat": r"/"},
    "india_today": {"base": "https://www.indiatoday.in", "sections": ["/india", "/world", "/business", "/science", "/opinion"], "pat": r"/"},
    "livemint": {"base": "https://www.livemint.com", "sections": ["/industry", "/politics", "/opinion", "/markets", "/companies"], "pat": r"/"},
}


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language) VALUES (?, ?, 'digital', 'en')", (slug, slug))
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()[0]


def url_exists(conn, url, outlet_id):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, outlet_id)).fetchone() is not None


def parse_date(text):
    if not text:
        return None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    return m.group(0) if m else None


def extract_links(soup, base, pattern):
    links = set()
    domain = base.replace("https://", "").replace("www.", "").split("/")[0]
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href or href.startswith("#") or href == "/":
            continue
        full = urljoin(base, href)
        if domain not in full:
            continue
        if re.search(pattern, full):
            links.add(full)
    return list(links)


def fetch_article(session, url):
    """Fetch article with trafilatura timeout."""
    try:
        resp = session.get(url, timeout=10, allow_redirects=True)
        if resp.status_code != 200 or len(resp.text) < 500:
            return None
        # Set 5s timeout for trafilatura
        signal.signal(signal.SIGALRM, timeout_handler)
        signal.alarm(5)
        try:
            body = trafilatura_extract(resp.text, include_comments=False, include_tables=True, url=url)
        finally:
            signal.alarm(0)
        if not body or len(body) < 500:
            return None
        meta = extract_metadata(resp.text, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "published_date": parse_date(meta.date) if meta and meta.date else None,
            "word_count": len(body.split()),
        }
    except (TimeoutError, Exception):
        return None


def scrape_outlet(conn, session, slug, config):
    base = config["base"]
    pattern = config["pat"]
    outlet_id = get_outlet_id(conn, slug)
    inserted = 0

    for section in config["sections"]:
        for page_num in range(1, MAX_PAGES + 1):
            url = f"{base}{section}" if page_num == 1 else f"{base}{section}?page={page_num}"
            time.sleep(RATE)
            try:
                resp = session.get(url, timeout=10, allow_redirects=True)
                if resp.status_code != 200:
                    break
            except Exception:
                break

            soup = BeautifulSoup(resp.text, "lxml")
            links = extract_links(soup, base, pattern)
            if not links:
                break

            old_count = 0
            for link in links[:30]:
                if url_exists(conn, link, outlet_id):
                    continue
                article = fetch_article(session, link)
                if not article:
                    continue
                pub = article.get("published_date")
                if pub:
                    y = int(pub[:4])
                    if y < 2021:
                        old_count += 1
                        continue
                    if y > 2025:
                        continue
                try:
                    conn.execute(
                        "INSERT OR IGNORE INTO articles (canonical_url, outlet_id, published_date, title, author, body_text, source_type, language, word_count, is_complete) VALUES (?,?,?,?,?,?,'direct_scrape','en',?,1)",
                        (link, outlet_id, pub, article["title"], article["author"], article["body_text"], article["word_count"])
                    )
                    conn.commit()
                    inserted += 1
                    if inserted % 20 == 0:
                        logger.info(f"  [{slug}] {inserted} articles")
                except Exception:
                    conn.commit()

            if old_count > 10:
                break
        gc.collect()
    return inserted


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    session = requests.Session()
    session.headers.update(HEADERS)

    total = 0
    for slug, config in OUTLETS.items():
        logger.info(f"=== {slug} ===")
        n = scrape_outlet(conn, session, slug, config)
        total += n
        logger.info(f"  {slug}: +{n} articles")

    final = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_year = conn.execute("SELECT SUBSTR(published_date,1,4), COUNT(*) FROM articles WHERE published_date BETWEEN '2021' AND '2025' GROUP BY 1 ORDER BY 1").fetchall()
    logger.info(f"\nTotal: {final}, 2021-2025: {by_year}")
    conn.close()


if __name__ == "__main__":
    main()
