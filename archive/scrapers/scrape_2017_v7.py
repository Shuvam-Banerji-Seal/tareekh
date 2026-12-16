"""Scrape 2017 articles from all major Indian news outlets via section pages."""

import sqlite3
import re
import time
import logging
import requests
from datetime import datetime
from urllib.parse import urljoin
from bs4 import BeautifulSoup

try:
    from trafilatura import extract as trafilatura_extract
    from trafilatura.metadata import extract_metadata
except ImportError:
    import subprocess
    subprocess.check_call(["pip", "install", "trafilatura"])
    from trafilatura import extract as trafilatura_extract
    from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

OUTLETS = {
    "timesofindia.indiatimes.com": {
        "slug": "toi",
        "sections": ["/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city"],
        "paginate": "?page={N}",
        "max_pages": 300,
        "link_patterns": [r"/articleshow/", r"/\d{4}-\d{2}-\d{2}/"],
    },
    "www.thehindu.com": {
        "slug": "the_hindu",
        "sections": ["/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport"],
        "paginate": "?page={N}",
        "max_pages": 200,
        "link_patterns": ["/article"],
    },
    "indianexpress.com": {
        "slug": "indian_express",
        "sections": ["/section/india", "/section/world", "/section/opinion", "/section/politics"],
        "paginate": "/page/{N}",
        "max_pages": 300,
        "link_patterns": ["/article/"],
    },
    "www.hindustantimes.com": {
        "slug": "hindustan_times",
        "sections": ["/india-news", "/world-news", "/opinion", "/business", "/sports"],
        "paginate": "?page={N}",
        "max_pages": 300,
        "link_patterns": ["/story-"],
    },
    "economictimes.indiatimes.com": {
        "slug": "economic_times",
        "sections": ["/news/economy", "/industry", "/markets", "/news", "/opinion"],
        "paginate": "?page={N}",
        "max_pages": 300,
        "link_patterns": ["/articleshow/"],
    },
    "www.moneycontrol.com": {
        "slug": "moneycontrol",
        "sections": ["/news/business", "/news/economy", "/news/markets"],
        "paginate": "/page/{N}",
        "max_pages": 300,
        "link_patterns": ["/news/"],
    },
    "www.firstpost.com": {
        "slug": "firstpost",
        "sections": ["/category/india", "/category/world", "/category/politics", "/category/business"],
        "paginate": "/page/{N}",
        "max_pages": 300,
        "link_patterns": [".html"],
    },
    "thewire.in": {
        "slug": "the_wire",
        "sections": ["/politics", "/india", "/world", "/economy", "/science", "/culture"],
        "paginate": "/page/{N}",
        "max_pages": 300,
        "link_patterns": ["/politics/", "/india/", "/world/", "/economy/", "/science/", "/culture/"],
    },
    "scroll.in": {
        "slug": "scroll",
        "sections": ["/category/politics", "/category/india", "/category/world", "/category/culture"],
        "paginate": "/page/{N}",
        "max_pages": 300,
        "link_patterns": ["/article/"],
    },
    "www.ndtv.com": {
        "slug": "ndtv",
        "sections": ["/india-news", "/world-news", "/business", "/science", "/sports"],
        "paginate": "?page={N}",
        "max_pages": 200,
        "link_patterns": [r"/\d{5,}"],
    },
    "www.indiatoday.in": {
        "slug": "india_today",
        "sections": ["/india", "/world", "/business", "/science", "/opinion"],
        "paginate": "?page={N}",
        "max_pages": 200,
        "link_patterns": ["/story/"],
    },
}


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    conn.execute("INSERT INTO outlets (name, slug, type) VALUES (?, ?, 'digital')", (slug, slug))
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()[0]


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, outlet_id)
    ).fetchone()
    return row is not None


def extract_date(text):
    """Try to parse a date string, return datetime or None."""
    if not text:
        return None
    for fmt in ["%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ",
                "%d %B %Y", "%B %d, %Y", "%d/%m/%Y", "%b %d, %Y"]:
        try:
            return datetime.strptime(text[:25].strip(), fmt)
        except (ValueError, IndexError):
            continue
    return None


def fetch_article(session, url, outlet_id, conn):
    """Fetch an article URL, extract content, insert if 2017 and good quality."""
    if url_exists(conn, url, outlet_id):
        return False

    try:
        time.sleep(RATE)
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return False

        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                   include_links=False, url=url)
        if not body or len(body) < 500:
            return False

        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta else None
        author = meta.author if meta else None
        date_str = meta.date if meta else None

        # Try to extract date from URL if not in meta
        if not date_str:
            m = re.search(r"(\d{4})[/-](\d{2})[/-](\d{2})", url)
            if m:
                date_str = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

        if not title:
            soup = BeautifulSoup(html, "lxml")
            og = soup.find("meta", property="og:title")
            if og and og.get("content"):
                title = og["content"].strip()

        pub_date = extract_date(date_str)
        if not pub_date or pub_date.year != 2017:
            return False

        word_count = len(body.split())

        conn.execute("""
            INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, published_date, title, author, body_text,
             word_count, is_complete, source_type, language, collection_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'direct_scrape', 'en', ?)
        """, (url, outlet_id, "2017-01-01", title, author, body, word_count,
              datetime.utcnow().isoformat()))
        conn.commit()
        return True

    except Exception:
        return False


def scrape_outlet(session, domain, config, conn):
    """Scrape all sections of an outlet for 2017 articles."""
    outlet_id = get_outlet_id(conn, config["slug"])
    base_url = f"https://{domain}"
    total_new = 0
    stale_sections = 0

    for section in config["sections"]:
        section_new = 0
        old_count = 0

        for page_num in range(1, config["max_pages"] + 1):
            if config["paginate"].startswith("?"):
                page_url = f"{base_url}{section}{config['paginate'].format(N=page_num)}"
            else:
                page_url = f"{base_url}{section}{config['paginate'].format(N=page_num)}"

            try:
                time.sleep(RATE)
                resp = session.get(page_url, timeout=20, allow_redirects=True)
                if resp.status_code != 200:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = set()
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    full = urljoin(base_url, href)
                    # Filter for article links
                    if domain in full and any(p in full for p in config["link_patterns"]):
                        links.add(full)

                if not links:
                    break

                page_new = 0
                for link in links:
                    if fetch_article(session, link, outlet_id, conn):
                        page_new += 1
                        section_new += 1

                if page_new == 0:
                    old_count += 1
                    if old_count >= 5:
                        break
                else:
                    old_count = 0

                if section_new > 0 and section_new % 20 == 0:
                    logger.info(f"  [{config['slug']}] {section} p{page_num}: +{section_new} total")

            except Exception as e:
                logger.debug(f"  Error on {page_url}: {e}")
                break

        if section_new > 0:
            logger.info(f"  [{config['slug']}] {section} done: +{section_new}")
        total_new += section_new

    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    # Check current 2017 count
    current = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'"
    ).fetchone()[0]
    logger.info(f"Starting 2017 articles: {current}")

    grand_total = 0
    for domain, config in OUTLETS.items():
        logger.info(f"\n=== {domain} ({config['slug']}) ===")
        new = scrape_outlet(session, domain, config, conn)
        grand_total += new
        logger.info(f"  {config['slug']}: +{new} new articles")

    final = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'"
    ).fetchone()[0]
    logger.info(f"\nDONE: 2017 articles {current} -> {final} (+{final - current})")

    conn.close()


if __name__ == "__main__":
    main()
