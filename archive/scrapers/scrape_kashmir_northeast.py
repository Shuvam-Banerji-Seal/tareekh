"""Scrape Kashmir and Northeast India regional news sources."""

import sqlite3
import time
import logging
import re
import gc

import requests
from bs4 import BeautifulSoup
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2
MIN_BODY = 300

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
}

SOURCES = [
    # (name, slug, type, base_url, rss_feeds, section_paths)
    ("Greater Kashmir", "greater_kashmir", "digital", "https://greaterkashmir.com",
     ["/feed", "/rss", "https://greaterkashmir.com/feed"],
     ["/news", "/opinion", "/kashmir", "/national", "/world", "/sports", "/business"]),
    ("Kashmir Times", "kashmir_times", "digital", "https://kashmirtimes.com",
     ["/feed", "/rss"],
     ["/news", "/opinion", "/kashmir", "/national"]),
    ("Rising Kashmir", "rising_kashmir", "digital", "https://risingkashmir.com",
     ["/feed", "/rss"],
     ["/news", "/opinion", "/kashmir", "/national"]),
    ("Kashmir Reader", "kashmir_reader", "digital", "https://kashmirreader.com",
     ["/feed", "/rss"],
     ["/news", "/opinion"]),
    ("The Kashmir Walla", "kashmir_walla", "digital", "https://thekashmirwalla.com",
     ["/feed", "/rss"],
     ["/news", "/opinion", "/kashmir"]),
    ("Kashmir Dispatch", "kashmir_dispatch", "digital", "https://kashmirdispatch.com",
     ["/feed", "/rss"],
     ["/news", "/opinion"]),
    ("The Shillong Times", "shillong_times", "digital", "https://theshillongtimes.com",
     ["/feed", "/rss"],
     ["/news", "/editorial", "/meghalaya", "/northeast"]),
    ("Assam Tribune", "assam_tribune", "print", "https://assamtribune.com",
     ["/feed", "/rss"],
     ["/news", "/editorial", "/assam", "/northeast"]),
    ("The Morung Express", "morung_express", "digital", "https://morungexpress.com",
     ["/feed", "/rss"],
     ["/news", "/nagaland", "/northeast"]),
    ("Imphal Free Press", "imphal_free_press", "digital", "https://ifp.co.in",
     ["/feed", "/rss"],
     ["/news", "/manipur", "/northeast"]),
    ("The Sangai Express", "sangai_express", "digital", "https://thesangaiexpress.com",
     ["/feed", "/rss"],
     ["/news", "/manipur", "/northeast"]),
    ("Eastern Panorama", "eastern_panorama", "digital", "https://easternpanorama.in",
     ["/feed", "/rss"],
     ["/news", "/northeast"]),
    ("Arunachal Times", "arunachal_times", "digital", "https://arunachaltimes.in",
     ["/feed", "/rss"],
     ["/news", "/arunachal", "/northeast"]),
    ("Meghalaya Guardian", "meghalaya_guardian", "digital", "https://meghalayaguardian.com",
     ["/feed", "/rss"],
     ["/news", "/meghalaya"]),
    ("Nagaland Post", "nagaland_post", "digital", "https://nagalandpost.com",
     ["/feed", "/rss"],
     ["/news", "/nagaland"]),
    ("Mizoram Post", "mizoram_post", "digital", "https://mizorampost.com",
     ["/feed", "/rss"],
     ["/news", "/mizoram"]),
    ("Sikkim Express", "sikkim_express", "digital", "https://sikkimexpress.com",
     ["/feed", "/rss"],
     ["/news", "/sikkim"]),
    ("The Statesman", "the_statesman", "print", "https://thestatesman.com",
     ["/feed", "/rss", "https://thestatesman.com/feed"],
     ["/india", "/world", "/editorial", "/opinion", "/sports"]),
    ("The Pioneer", "the_pioneer", "print", "https://dailypioneer.com",
     ["/feed", "/rss", "https://dailypioneer.com/feed"],
     ["/national", "/international", "/editorial", "/opinion", "/sports"]),
]


def get_outlet_id(conn, name, slug, outlet_type, base_url):
    """Get or create outlet_id."""
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    try:
        conn.execute("INSERT INTO outlets (name, slug, type, base_url) VALUES (?, ?, ?, ?)",
                     (name, slug, outlet_type, base_url))
        conn.commit()
    except Exception:
        conn.rollback()
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def article_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, outlet_id)
    ).fetchone()
    return row is not None


def insert_article(conn, outlet_id, url, title, author, body_text, published_date, word_count):
    if article_exists(conn, url, outlet_id):
        return False
    if not body_text or len(body_text) < MIN_BODY:
        return False
    if not title:
        return False
    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
                published_date, word_count, source_type, is_complete, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, 'en')
        """, (url, outlet_id, title, author, body_text, published_date, word_count))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def fetch_page(session, url):
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, timeout=20, headers=HEADERS)
        if resp.status_code == 200:
            return resp.text
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
    return None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < MIN_BODY:
        return None
    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta else None
    author = meta.author if meta else None
    date = meta.date if meta else None
    if not title:
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        elif soup.find("h1"):
            title = soup.find("h1").get_text(strip=True)
    return {
        "title": title,
        "author": author,
        "body_text": body,
        "published_date": date,
        "word_count": len(body.split()),
    }


def scrape_rss(session, conn, outlet_id, base_url, rss_paths):
    """Scrape from RSS feeds."""
    articles = 0
    for path in rss_paths:
        url = path if path.startswith("http") else f"{base_url}{path}"
        try:
            feed = feedparser.parse(url)
            if not feed.entries:
                continue
            logger.info(f"  RSS {url}: {len(feed.entries)} entries")
            for entry in feed.entries:
                link = entry.get("link")
                if not link:
                    continue
                html = fetch_page(session, link)
                if not html:
                    continue
                result = extract_article(html, link)
                if not result:
                    continue
                if insert_article(conn, outlet_id, link, result["title"], result["author"],
                                  result["body_text"], result["published_date"], result["word_count"]):
                    articles += 1
                    if articles % 10 == 0:
                        logger.info(f"    {articles} articles inserted from RSS")
        except Exception as e:
            logger.debug(f"RSS error {url}: {e}")
    return articles


def scrape_sections(session, conn, outlet_id, base_url, section_paths):
    """Scrape from section pages."""
    articles = 0
    for path in section_paths:
        for page in range(1, 20):
            url = f"{base_url}{path}" if page == 1 else f"{base_url}{path}/page/{page}/"
            html = fetch_page(session, url)
            if not html:
                break
            soup = BeautifulSoup(html, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if base_url in href or href.startswith("/"):
                    full = href if href.startswith("http") else f"{base_url}{href}"
                    if full not in links and any(p in full for p in ["/news/", "/article/", "/story/", "/opinion/", "/editorial/"]):
                        links.append(full)
            if not links:
                break
            for link in links:
                link_html = fetch_page(session, link)
                if not link_html:
                    continue
                result = extract_article(link_html, link)
                if not result:
                    continue
                if insert_article(conn, outlet_id, link, result["title"], result["author"],
                                  result["body_text"], result["published_date"], result["word_count"]):
                    articles += 1
                    if articles % 10 == 0:
                        logger.info(f"    {articles} articles from sections")
    return articles


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total = 0
    for name, slug, otype, base_url, rss_feeds, section_paths in SOURCES:
        outlet_id = get_outlet_id(conn, name, slug, otype, base_url)
        if not outlet_id:
            logger.error(f"Could not get outlet_id for {name}")
            continue

        existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
        logger.info(f"\n=== {name} (existing: {existing}) ===")

        count = scrape_rss(session, conn, outlet_id, base_url, rss_feeds)
        count += scrape_sections(session, conn, outlet_id, base_url, section_paths)
        total += count
        logger.info(f"  {name}: +{count} articles")
        gc.collect()

    final = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: +{total} new articles. Total: {final}")
    conn.close()


if __name__ == "__main__":
    main()
