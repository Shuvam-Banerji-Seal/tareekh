"""Scrape 2019-2020 Indian news articles via outlet archives and sitemaps."""

import sqlite3
import time
import logging
import re
from datetime import datetime
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2.0
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"}

OUTLETS = {
    "thewire.in": {"slug": "the_wire", "sections": ["politics", "india", "world", "economy", "science", "culture"]},
    "scroll.in": {"slug": "scroll", "sections": ["politics", "india", "world", "culture", "film-and-tv", "business-and-economy"]},
    "theprint.in": {"slug": "the_print", "sections": ["national", "politics", "opinion", "world", "economy", "explained"]},
    "ndtv.com": {"slug": "ndtv", "sections": ["india-news", "world-news", "business", "science", "opinion"]},
    "thehindu.com": {"slug": "the_hindu", "sections": ["news", "opinion", "international", "business"]},
    "indianexpress.com": {"slug": "indian_express", "sections": ["article/india", "article/world", "article/opinion"]},
    "hindustantimes.com": {"slug": "hindustan_times", "sections": ["india-news", "world-news", "opinion", "business"]},
    "timesofindia.indiatimes.com": {"slug": "toi", "sections": ["india", "world", "business", "opinion"]},
    "firstpost.com": {"slug": "firstpost", "sections": ["india", "world", "business", "politics"]},
    "altnews.in": {"slug": "alt_news", "sections": ["fact-check", "analysis"]},
    "indiatoday.in": {"slug": "india_today", "sections": ["india", "world", "business"]},
}


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def fetch_and_extract(session, url):
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True, url=url)
        if not body or len(body) < 500:
            return None
        meta = extract_metadata(html, default_url=url)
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


def insert_article(conn, url, outlet_id, data):
    try:
        conn.execute("""
            INSERT OR IGNORE INTO articles (canonical_url, outlet_id, title, author, body_text,
                published_date, published_date_precision, article_type, source_type, word_count,
                is_complete, language, collection_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            url, outlet_id, data.get("title"), data.get("author"), data.get("body_text"),
            data.get("date"), "day", "news", "direct_scrape", data.get("word_count"),
            1, "en", datetime.utcnow().isoformat()
        ))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_section_pages(session, conn, domain, info):
    """Scrape article links from section pages with date-based pagination."""
    inserted = 0
    outlet_id = get_outlet_id(conn, info["slug"])
    if not outlet_id:
        return 0

    base = f"https://{domain}"

    for section in info["sections"]:
        for year in ["2019", "2020"]:
            # Try date-based archive URLs
            for month in range(1, 13):
                archive_url = f"{base}/{section}/{year}/{month:02d}/"
                try:
                    time.sleep(RATE_LIMIT)
                    resp = session.get(archive_url, timeout=15, allow_redirects=True)
                    if resp.status_code != 200:
                        # Try without trailing slash
                        archive_url2 = f"{base}/{section}/{year}/{month:02d}"
                        resp = session.get(archive_url2, timeout=15, allow_redirects=True)
                        if resp.status_code != 200:
                            continue

                    soup = BeautifulSoup(resp.text, "lxml")
                    for a in soup.find_all("a", href=True):
                        href = a["href"]
                        if not href.startswith("http"):
                            href = urljoin(base, href)

                        # Must be from same domain
                        if domain not in href:
                            continue
                        # Must look like an article URL
                        if len(href) < 40:
                            continue
                        if url_exists(conn, href):
                            continue

                        data = fetch_and_extract(session, href)
                        if data and data.get("body_text"):
                            date_str = data.get("date", "")
                            if date_str and not date_str.startswith(("2019", "2020")):
                                continue
                            if insert_article(conn, href, outlet_id, data):
                                inserted += 1
                                if inserted % 5 == 0:
                                    logger.info(f"    +{inserted} [{domain}/{section}]")
                except Exception as e:
                    logger.debug(f"Archive error {archive_url}: {e}")

            # Try paginated section pages
            for page in range(1, 20):
                page_url = f"{base}/{section}/page/{page}/"
                if "ndtv" in domain:
                    page_url = f"{base}/{section}/page-{page}"
                try:
                    time.sleep(RATE_LIMIT)
                    resp = session.get(page_url, timeout=15, allow_redirects=True)
                    if resp.status_code != 200:
                        break

                    soup = BeautifulSoup(resp.text, "lxml")
                    found_any = False
                    for a in soup.find_all("a", href=True):
                        href = a["href"]
                        if not href.startswith("http"):
                            href = urljoin(base, href)
                        if domain not in href or len(href) < 40:
                            continue
                        if url_exists(conn, href):
                            continue

                        data = fetch_and_extract(session, href)
                        if data and data.get("body_text"):
                            date_str = data.get("date", "")
                            if date_str and date_str.startswith(("2019", "2020")):
                                if insert_article(conn, href, outlet_id, data):
                                    inserted += 1
                                    found_any = True
                                    if inserted % 5 == 0:
                                        logger.info(f"    +{inserted} [{domain}/{section} p{page}]")

                    if not found_any and page > 3:
                        break
                except Exception as e:
                    logger.debug(f"Page error {page_url}: {e}")
                    break

    return inserted


def scrape_sitemaps(session, conn, domain, info):
    """Try sitemap-based discovery."""
    inserted = 0
    outlet_id = get_outlet_id(conn, info["slug"])
    if not outlet_id:
        return 0

    base = f"https://{domain}"
    sitemap_urls = [
        f"{base}/sitemap.xml",
        f"{base}/news-sitemap.xml",
        f"{base}/sitemap-news.xml",
        f"{base}/post-sitemap.xml",
    ]

    for sitemap_url in sitemap_urls:
        try:
            time.sleep(RATE_LIMIT)
            resp = session.get(sitemap_url, timeout=15)
            if resp.status_code != 200:
                continue

            # Find URLs with 2019/2020 dates
            urls_2019 = re.findall(r'<loc>([^<]*2019[^<]*)</loc>', resp.text)
            urls_2020 = re.findall(r'<loc>([^<]*2020[^<]*)</loc>', resp.text)
            candidate_urls = urls_2019[:50] + urls_2020[:50]

            for url in candidate_urls:
                if url_exists(conn, url):
                    continue
                data = fetch_and_extract(session, url)
                if data and data.get("body_text"):
                    if insert_article(conn, url, outlet_id, data):
                        inserted += 1
                        if inserted % 5 == 0:
                            logger.info(f"    Sitemap +{inserted} [{domain}]")
        except Exception as e:
            logger.debug(f"Sitemap error {sitemap_url}: {e}")

    return inserted


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total = 0

    # Check current 2019/2020 counts
    c2019 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2019%'").fetchone()[0]
    c2020 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2020%'").fetchone()[0]
    logger.info(f"Starting: 2019={c2019}, 2020={c2020}")

    # Scrape each outlet
    for domain, info in OUTLETS.items():
        logger.info(f"\n=== {domain} ===")

        # Method 1: Section pages
        count = scrape_section_pages(session, conn, domain, info)
        total += count
        logger.info(f"  Sections: +{count}")

        # Method 2: Sitemaps
        count = scrape_sitemaps(session, conn, domain, info)
        total += count
        logger.info(f"  Sitemaps: +{count}")

    # Final stats
    c2019 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2019%'").fetchone()[0]
    c2020 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2020%'").fetchone()[0]
    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: +{total} new articles")
    logger.info(f"  2019: {c2019}, 2020: {c2020}")
    logger.info(f"  Total: {total_articles}")

    conn.close()


if __name__ == "__main__":
    main()
