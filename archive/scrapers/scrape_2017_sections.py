"""Scrape 2017 articles from major Indian news outlets via section page pagination."""

import sqlite3
import time
import logging
import re
import sys
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
logger = logging.getLogger(__name__)
logging.getLogger().handlers[0].flush = lambda: sys.stdout.flush()

DB = "data/news.db"
RATE = 2.0
YEAR = "2017"
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Outlet configs: (slug, outlet_id, base_url, sections, paginate_fn)
# paginate_fn(url, page) -> full URL
OUTLETS = [
    ("toi", 1, "https://timesofindia.indiatimes.com", [
        "/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city",
    ], lambda b, s, p: f"{b}{s}?page={p}"),
    ("the_hindu", 2, "https://www.thehindu.com", [
        "/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport", "/sci-tech", "/society",
    ], lambda b, s, p: f"{b}{s}?page={p}"),
    ("indian_express", 3, "https://indianexpress.com", [
        "/section/india", "/section/world", "/section/opinion", "/section/politics", "/section/explained", "/section/business", "/section/sports",
    ], lambda b, s, p: f"{b}{s}/page/{p}/"),
    ("hindustan_times", 4, "https://www.hindustantimes.com", [
        "/india-news", "/world-news", "/opinion", "/business", "/sports", "/education", "/cities",
    ], lambda b, s, p: f"{b}{s}?page={p}"),
    ("economic_times", 5, "https://economictimes.indiatimes.com", [
        "/news/economy", "/industry", "/markets", "/news", "/opinion", "/tech",
    ], lambda b, s, p: f"{b}{s}?page={p}"),
    ("moneycontrol", 19, "https://www.moneycontrol.com", [
        "/news/business", "/news/economy", "/news/markets", "/news/ipo", "/news/commodities",
    ], lambda b, s, p: f"{b}{s}/page/{p}"),
    ("firstpost", 20, "https://www.firstpost.com", [
        "/category/india", "/category/world", "/category/politics", "/category/business", "/category/tech", "/category/sports",
    ], lambda b, s, p: f"{b}{s}/page/{p}/"),
    ("the_wire", 13, "https://thewire.in", [
        "/politics", "/india", "/world", "/economy", "/science", "/culture", "/sports",
    ], lambda b, s, p: f"{b}{s}/page/{p}/"),
    ("scroll", 14, "https://scroll.in", [
        "/category/politics", "/category/india", "/category/world", "/category/culture", "/category/business-and-economy",
    ], lambda b, s, p: f"{b}{s}/page/{p}"),
    ("ndtv", 7, "https://www.ndtv.com", [
        "/india-news", "/world-news", "/business", "/science", "/sports", "/opinion",
    ], lambda b, s, p: f"{b}{s}/page-{p}"),
    ("india_today", 8, "https://www.indiatoday.in", [
        "/india", "/world", "/business", "/science", "/opinion",
    ], lambda b, s, p: f"{b}{s}?page={p}"),
]


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-8000")
    return conn


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id)
    ).fetchone()
    return row is not None


def extract_links(html, base_url, outlet_slug):
    """Extract article links from a section page."""
    soup = BeautifulSoup(html, "lxml")
    links = set()

    for a in soup.find_all("a", href=True):
        href = a["href"]
        full = urljoin(base_url, href)

        # Filter: must be on same domain
        if base_url.replace("https://www.", "https://").replace("http://www.", "http://") not in full.replace("https://www.", "https://").replace("http://www.", "http://"):
            continue

        # Filter out non-article URLs
        skip_patterns = [
            "/tag/", "/tags/", "/category/", "/author/", "/page/", "/search",
            "/login", "/subscribe", "/about", "/contact", "/privacy", "/terms",
            ".css", ".js", ".png", ".jpg", ".gif", ".pdf", "#", "javascript:",
            "/video/", "/photo/", "/gallery/", "/live-tv",
        ]
        if any(p in full.lower() for p in skip_patterns):
            continue

        # Must look like an article URL
        if outlet_slug == "toi" and "/articleshow/" not in full:
            continue
        elif outlet_slug == "the_hindu" and "/article" not in full:
            continue
        elif outlet_slug == "indian_express" and "/article/" not in full:
            continue
        elif outlet_slug == "hindustan_times" and "/story-" not in full and "/story/" not in full:
            continue
        elif outlet_slug == "economic_times" and "/articleshow/" not in full:
            continue
        elif outlet_slug == "moneycontrol" and "/news/" not in full:
            continue
        elif outlet_slug == "firstpost" and not re.search(r'/\d{4}/\d{2}/', full):
            continue
        elif outlet_slug == "the_wire" and "/article/" not in full:
            continue
        elif outlet_slug == "scroll" and "/article/" not in full:
            continue
        elif outlet_slug == "ndtv" and not re.search(r'/\d{5,}', full):
            continue
        elif outlet_slug == "india_today" and not re.search(r'/story/', full):
            continue

        links.add(full.split("?")[0].split("#")[0])

    return list(links)


def extract_article(html, url):
    """Extract article content with trafilatura."""
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < MIN_BODY:
        return None

    meta = extract_metadata(html, default_url=url)

    # Try to get date from meta
    date_str = None
    if meta and meta.date:
        date_str = meta.date[:10]
    if not date_str:
        soup = BeautifulSoup(html, "lxml")
        for tag_name in ["article:published_time", "datePublished", "og:article:published_time", "date"]:
            tag = soup.find("meta", property=tag_name) or soup.find("meta", attrs={"name": tag_name})
            if tag and tag.get("content"):
                date_str = tag["content"][:10]
                break

    # Check year
    if date_str and not date_str.startswith(YEAR):
        return None
    if not date_str:
        return None

    author = None
    if meta and meta.author:
        author = meta.author

    return {
        "title": meta.title if meta else None,
        "author": author,
        "body_text": body,
        "published_date": date_str,
        "word_count": len(body.split()),
    }


def scrape_outlet(conn, session, slug, outlet_id, base_url, sections, paginate_fn):
    """Scrape all sections of an outlet for 2017 articles."""
    stats = {"pages": 0, "links": 0, "new": 0, "errors": 0, "wrong_year": 0}

    for section in sections:
        for page in range(1, 301):  # Up to 300 pages per section
            url = paginate_fn(base_url, section, page)
            time.sleep(RATE)

            try:
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    break
            except Exception as e:
                stats["errors"] += 1
                break

            links = extract_links(resp.text, base_url, slug)
            if not links:
                break

            stats["pages"] += 1
            stats["links"] += len(links)

            found_old = False
            for link in links:
                if url_exists(conn, link, outlet_id):
                    continue

                time.sleep(RATE)
                try:
                    art_resp = session.get(link, timeout=15)
                    if art_resp.status_code != 200:
                        stats["errors"] += 1
                        continue

                    article = extract_article(art_resp.text, link)
                    if not article:
                        stats["wrong_year"] += 1
                        # If many wrong years, this page is old
                        if stats["wrong_year"] > stats["new"] + 20:
                            found_old = True
                        continue

                    conn.execute(
                        "INSERT OR IGNORE INTO articles (canonical_url, outlet_id, title, author, body_text, published_date, word_count, is_complete, source_type, collection_date) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (link, outlet_id, article["title"], article["author"],
                         article["body_text"], article["published_date"], article["word_count"],
                         1, "direct_scrape", datetime.utcnow().isoformat())
                    )
                    conn.commit()
                    stats["new"] += 1

                    if stats["new"] % 20 == 0:
                        logger.info(f"  [{slug}] {stats['new']} new articles")

                except Exception as e:
                    stats["errors"] += 1

            # Stop if we're hitting too many wrong-year articles
            if found_old:
                logger.info(f"  [{slug}] {section} p{page}: too many old articles, stopping section")
                break

            if page % 50 == 0:
                logger.info(f"  [{slug}] {section} p{page}: {stats['new']} new so far")

    return stats


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0

    for slug, outlet_id, base_url, sections, paginate_fn in OUTLETS:
        logger.info(f"\n=== {slug} ({outlet_id}) ===")
        stats = scrape_outlet(conn, session, slug, outlet_id, base_url, sections, paginate_fn)
        total_new += stats["new"]
        logger.info(f"  {slug} DONE: {stats}")

    # Final count
    count_2017 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n=== DONE ===")
    logger.info(f"  2017 articles: {count_2017}")
    logger.info(f"  Total articles: {total}")
    logger.info(f"  New this run: {total_new}")

    conn.close()


if __name__ == "__main__":
    main()
