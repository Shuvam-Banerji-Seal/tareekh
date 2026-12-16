"""Scrape Indian politics articles from major outlet political section pages."""

import sqlite3
import time
import logging
import re
import gc
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
MAX_PAGES = 300
MIN_BODY = 500

SECTIONS = [
    # (base_url, path_template, paginate_style, outlet_slug)
    # paginate_style: "path" = /page/{N}/, "query" = ?page={N}
    ("https://thewire.in", "/politics", "path", "the_wire"),
    ("https://thewire.in", "/india", "path", "the_wire"),
    ("https://thewire.in", "/economy", "path", "the_wire"),
    ("https://scroll.in", "/category/politics", "path", "scroll"),
    ("https://scroll.in", "/category/india", "path", "scroll"),
    ("https://theprint.in", "/politics", "path", "the_print"),
    ("https://theprint.in", "/national", "path", "the_print"),
    ("https://theprint.in", "/opinion", "path", "the_print"),
    ("https://www.ndtv.com", "/india-news", "query", "ndtv"),
    ("https://www.ndtv.com", "/opinion", "query", "ndtv"),
    ("https://indianexpress.com", "/section/politics", "path", "indian_express"),
    ("https://indianexpress.com", "/section/india", "path", "indian_express"),
    ("https://indianexpress.com", "/section/opinion", "path", "indian_express"),
    ("https://www.hindustantimes.com", "/politics", "query", "hindustan_times"),
    ("https://www.hindustantimes.com", "/india-news", "query", "hindustan_times"),
    ("https://timesofindia.indiatimes.com", "/politics", "query", "toi"),
    ("https://timesofindia.indiatimes.com", "/india", "query", "toi"),
    ("https://www.indiatoday.in", "/politics", "query", "india_today"),
    ("https://www.indiatoday.in", "/india", "query", "india_today"),
    ("https://www.firstpost.com", "/category/politics", "path", "firstpost"),
    ("https://www.firstpost.com", "/category/india", "path", "firstpost"),
    ("https://www.thequint.com", "/politics", "path", "the_quint"),
    ("https://www.altnews.in", "/fact-check", "path", "alt_news"),
    ("https://www.altnews.in", "/category/news", "path", "alt_news"),
    ("https://boomlive.in", "/fact-check", "path", "boom_live"),
    ("https://www.livelaw.in", "/category/news", "path", "livelaw"),
    ("https://www.barandbench.com", "/news", "path", "bar_and_bench"),
    ("https://article-14.com", "", "path", "article_14"),
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language) VALUES (?, ?, 'digital', 'en')", (slug, slug))
    conn.commit()
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def extract_links(soup, base_url):
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        full = urljoin(base_url, href)
        if base_url.split("//")[1].split("/")[0] in full:
            # Filter out non-article URLs
            skip = ["/tag/", "/category/", "/author/", "/page/", "/login", "/subscribe",
                    "/about", "/contact", "/privacy", "/terms", "#", "javascript:",
                    ".jpg", ".png", ".gif", ".pdf", ".css", ".js"]
            if not any(s in full.lower() for s in skip):
                links.add(full)
    return links


def fetch_article(session, url):
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                   include_links=False, url=url)
        if not body or len(body) < MIN_BODY:
            return None
        meta = extract_metadata(resp.text, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
            "word_count": len(body.split()),
        }
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
        return None


def insert_article(conn, outlet_id, url, data):
    try:
        conn.execute("""
            INSERT OR IGNORE INTO articles (canonical_url, outlet_id, title, author, published_date,
                body_text, word_count, source_type, is_complete, collection_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, datetime('now'))
        """, (url, outlet_id, data.get("title"), data.get("author"), data.get("date"),
              data["body_text"], data.get("word_count")))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_section(session, conn, base_url, path, paginate_style, outlet_slug):
    outlet_id = get_outlet_id(conn, outlet_slug)
    if not outlet_id:
        return 0

    inserted = 0
    consecutive_old = 0

    for page_num in range(1, MAX_PAGES + 1):
        if paginate_style == "path":
            if page_num == 1:
                page_url = f"{base_url}{path}/"
            else:
                page_url = f"{base_url}{path}/page/{page_num}/"
        else:
            page_url = f"{base_url}{path}?page={page_num}"

        try:
            time.sleep(1)
            resp = session.get(page_url, timeout=15, allow_redirects=True)
            if resp.status_code != 200:
                break

            soup = BeautifulSoup(resp.text, "lxml")
            links = extract_links(soup, base_url)

            if not links:
                break

            new_on_page = 0
            for link in links:
                if url_exists(conn, link):
                    continue

                data = fetch_article(session, link)
                if not data:
                    continue

                if insert_article(conn, outlet_id, link, data):
                    inserted += 1
                    new_on_page += 1
                    if inserted % 20 == 0:
                        logger.info(f"  [{outlet_slug}] {path} page {page_num}: {inserted} total inserted")

            if new_on_page == 0:
                consecutive_old += 1
                if consecutive_old >= 3:
                    break
            else:
                consecutive_old = 0

            gc.collect()

        except Exception as e:
            logger.debug(f"Page error {page_url}: {e}")
            break

    return inserted


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total = 0
    for base_url, path, paginate_style, outlet_slug in SECTIONS:
        logger.info(f"\n=== {outlet_slug} {path} ===")
        try:
            n = scrape_section(session, conn, base_url, path, paginate_style, outlet_slug)
            total += n
            logger.info(f"  {outlet_slug}{path}: {n} new articles")
        except Exception as e:
            logger.error(f"  {outlet_slug}{path} failed: {e}")

    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total} new articles inserted. Total in DB: {total_articles}")
    conn.close()


if __name__ == "__main__":
    main()
