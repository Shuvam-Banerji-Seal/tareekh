"""Direct scraping of all major Indian news outlet archives."""

import sqlite3
import re
import time
import logging
import sys
import gc

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
MAX_PAGES = 200
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

OUTLETS = {
    "thewire.in": {
        "slug": "the_wire", "sections": [
            "/politics/", "/india/", "/world/", "/economy/",
            "/science/", "/culture/", "/sports/",
        ], "base": "https://thewire.in",
    },
    "scroll.in": {
        "slug": "scroll", "sections": [
            "/category/politics/", "/category/india/", "/category/world/",
            "/category/culture/", "/category/film-and-tv/", "/category/music/",
            "/category/books-and-ideas/", "/category/business-and-economy/",
        ], "base": "https://scroll.in",
    },
    "theprint.in": {
        "slug": "the_print", "sections": [
            "/national/", "/politics/", "/opinion/", "/explained/",
            "/world/", "/economy/",
        ], "base": "https://theprint.in",
    },
    "ndtv.com": {
        "slug": "ndtv", "sections": [
            "/india-news", "/world-news", "/business",
            "/science", "/sports", "/opinion",
        ], "base": "https://www.ndtv.com",
    },
    "thehindu.com": {
        "slug": "the_hindu", "sections": [
            "/news/national/", "/news/international/", "/opinion/",
            "/editorial/", "/business/", "/sport/", "/sci-tech/",
        ], "base": "https://www.thehindu.com",
    },
    "indianexpress.com": {
        "slug": "indian_express", "sections": [
            "/article/india/", "/article/world/", "/article/opinion/",
            "/article/politics/", "/article/explained/",
        ], "base": "https://indianexpress.com",
    },
    "hindustantimes.com": {
        "slug": "hindustan_times", "sections": [
            "/india-news/", "/world-news/", "/opinion/", "/business/", "/sports/",
        ], "base": "https://www.hindustantimes.com",
    },
    "timesofindia.indiatimes.com": {
        "slug": "toi", "sections": [
            "/india/", "/world/", "/business/", "/sports/",
            "/opinion/", "/elections/", "/city/",
        ], "base": "https://timesofindia.indiatimes.com",
    },
    "firstpost.com": {
        "slug": "firstpost", "sections": [
            "/category/india/", "/category/world/",
            "/category/business/", "/category/politics/",
        ], "base": "https://www.firstpost.com",
    },
    "indiatoday.in": {
        "slug": "india_today", "sections": [
            "/india/", "/world/", "/business/", "/science/", "/opinion/",
        ], "base": "https://www.indiatoday.in",
    },
    "economictimes.indiatimes.com": {
        "slug": "economic_times", "sections": [
            "/news/economy/", "/industry/", "/markets/", "/news/", "/opinion/",
        ], "base": "https://economictimes.indiatimes.com",
    },
    "moneycontrol.com": {
        "slug": "moneycontrol", "sections": [
            "/news/business/", "/news/economy/", "/news/markets/",
        ], "base": "https://www.moneycontrol.com",
    },
    "livemint.com": {
        "slug": "livemint", "sections": [
            "/industry/", "/politics/", "/opinion/",
        ], "base": "https://www.livemint.com",
    },
}

session = requests.Session()
session.headers.update(HEADERS)


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id)
    ).fetchone()
    return row is not None


def extract_article_links(soup, base_url, domain):
    """Extract article links from a section page."""
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href or href.startswith("#") or href.startswith("javascript"):
            continue
        # Make absolute
        if href.startswith("/"):
            full = base_url + href
        elif href.startswith("http"):
            full = href
        else:
            continue

        # Filter for article URLs (must have enough path segments)
        path = href.split("?")[0].split("#")[0]
        segments = [s for s in path.split("/") if s]

        # Must have at least 2 path segments to be an article
        if len(segments) < 2:
            continue

        # Skip common non-article paths
        skip_patterns = [
            "/tag/", "/category/", "/author/", "/page/", "/search",
            "/login", "/signup", "/subscribe", "/about", "/contact",
            "/privacy", "/terms", "/rss", "/feed", "/sitemap",
            "/video/", "/gallery/", "/photo/", "/podcast/",
            ".jpg", ".png", ".gif", ".css", ".js",
        ]
        if any(p in full.lower() for p in skip_patterns):
            continue

        # Must be from same domain
        if domain not in full:
            continue

        if full not in links:
            links.append(full)

    return links


def get_page_url(base_url, section, page):
    """Construct paginated URL for different outlet patterns."""
    # NDTV uses /section/page-N
    if "ndtv.com" in base_url:
        return f"{base_url}{section}/page-{page}"
    # TOI uses ?page=N
    if "timesofindia" in base_url:
        return f"{base_url}{section}?page={page}"
    # Most others use /page/{N}
    if page == 1:
        return f"{base_url}{section}"
    return f"{base_url}{section}page/{page}/"


def fetch_article(url):
    """Fetch and extract article content."""
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text

        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < MIN_BODY:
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
    """Insert article into database."""
    try:
        conn.execute(
            """INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, title, author, body_text, published_date,
             word_count, source_type, is_complete, collection_date, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, datetime('now'), 'en')""",
            (url, outlet_id, data.get("title"), data.get("author"),
             data["body_text"], data.get("date"), data.get("word_count"))
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_outlet(conn, domain, config):
    """Scrape all sections of an outlet."""
    slug = config["slug"]
    base_url = config["base"]
    sections = config["sections"]
    outlet_id = get_outlet_id(conn, slug)
    if not outlet_id:
        logger.warning(f"Outlet {slug} not found in DB")
        return 0

    total_new = 0
    session.headers["Referer"] = base_url

    for section in sections:
        consecutive_empty = 0
        for page in range(1, MAX_PAGES + 1):
            page_url = get_page_url(base_url, section, page)
            time.sleep(RATE_LIMIT)

            try:
                resp = session.get(page_url, timeout=15)
                if resp.status_code != 200:
                    logger.debug(f"  {page_url}: HTTP {resp.status_code}")
                    break
            except Exception as e:
                logger.debug(f"  {page_url}: {e}")
                break

            soup = BeautifulSoup(resp.text, "lxml")
            links = extract_article_links(soup, base_url, domain)

            if not links:
                consecutive_empty += 1
                if consecutive_empty >= 3:
                    break
                continue

            consecutive_empty = 0
            page_new = 0

            for link in links:
                if url_exists(conn, link, outlet_id):
                    continue

                time.sleep(RATE_LIMIT)
                article = fetch_article(link)
                if not article:
                    continue

                if insert_article(conn, link, outlet_id, article):
                    page_new += 1
                    total_new += 1

            if total_new % 20 == 0 and total_new > 0:
                logger.info(f"  [{slug}] {section} p{page}: +{page_new} new (total: {total_new})")

            gc.collect()

    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    grand_total = 0

    for domain, config in OUTLETS.items():
        logger.info(f"\n=== {config['slug']} ({domain}) ===")
        try:
            new = scrape_outlet(conn, domain, config)
            grand_total += new
            logger.info(f"{config['slug']}: +{new} new articles")
        except Exception as e:
            logger.error(f"{config['slug']} failed: {e}")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\nDone. Grand total: +{grand_total} new. DB total: {total}")
    conn.close()


if __name__ == "__main__":
    main()
