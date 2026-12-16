"""Scrape 2017 articles from major Indian news outlets.

Methods:
1. Section archive pages with /2017/ in URL
2. Sitemap files with 2017 entries
3. Direct section page pagination
4. RSS feeds with date filtering
"""

import sqlite3
import re
import time
import logging
import gc

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
}

OUTLETS = [
    {"slug": "toi", "domain": "timesofindia.indiatimes.com", "sections": ["/india", "/world", "/business", "/sports", "/opinion"]},
    {"slug": "the_hindu", "domain": "www.thehindu.com", "sections": ["/news", "/opinion", "/editorial", "/international", "/business"]},
    {"slug": "indian_express", "domain": "indianexpress.com", "sections": ["/article/india", "/article/world", "/article/opinion", "/article/business"]},
    {"slug": "hindustan_times", "domain": "www.hindustantimes.com", "sections": ["/india-news", "/world-news", "/business", "/opinion"]},
    {"slug": "economic_times", "domain": "economictimes.indiatimes.com", "sections": ["/news/economy", "/news/industry", "/markets", "/opinion"]},
    {"slug": "ndtv", "domain": "www.ndtv.com", "sections": ["/india-news", "/world-news", "/business", "/science"]},
    {"slug": "the_wire", "domain": "thewire.in", "sections": ["/politics", "/india", "/world", "/economy"]},
    {"slug": "scroll", "domain": "scroll.in", "sections": ["/politics", "/latest"]},
    {"slug": "the_print", "domain": "theprint.in", "sections": ["/national", "/politics", "/opinion"]},
    {"slug": "firstpost", "domain": "www.firstpost.com", "sections": ["/india", "/world", "/business"]},
    {"slug": "india_today", "domain": "www.indiatoday.in", "sections": ["/india", "/world", "/business"]},
    {"slug": "the_quint", "domain": "www.thequint.com", "sections": ["/news", "/politics", "/opinion"]},
    {"slug": "alt_news", "domain": "www.altnews.in", "sections": ["/latest-news"]},
]


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def fetch(session, url, timeout=20):
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code == 200:
            return resp
    except:
        pass
    return None


def extract_article(session, url):
    resp = fetch(session, url)
    if not resp:
        return None
    html = resp.text
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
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


def insert_if_valid(conn, url, outlet_id, article):
    if not article or not article["body_text"] or len(article["body_text"]) < 500:
        return False
    # Check date is 2017
    date = article.get("date") or ""
    if date and not date.startswith("2017"):
        return False
    # Check URL not duplicate
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id)
    ).fetchone()
    if row:
        return False
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, published_date, published_date_precision,
               title, author, body_text, source_type, word_count, is_complete)
               VALUES (?, ?, ?, 'day', ?, ?, ?, 'direct_scrape', ?, 1)""",
            (url, outlet_id, date or "2017-01-01", article["title"], article["author"],
             article["body_text"], article["word_count"])
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def scrape_archive_pages(session, conn, outlet, outlet_id):
    """Scrape /2017/ archive pages."""
    inserted = 0
    base = f"https://{outlet['domain']}"
    for section in outlet.get("sections", []):
        for month in range(1, 13):
            archive_url = f"{base}{section}/2017/{month:02d}/"
            resp = fetch(session, archive_url)
            if not resp:
                continue
            links = re.findall(r'href="([^"]*)"', resp.text)
            article_urls = []
            for link in links:
                if link.startswith("/"):
                    link = f"{base}{link}"
                if outlet["domain"] in link and "/2017/" in link and link not in article_urls:
                    article_urls.append(link)
            for url in article_urls[:30]:
                article = extract_article(session, url)
                if insert_if_valid(conn, url, outlet_id, article):
                    inserted += 1
                    logger.info(f"  +{outlet['slug']}: {article['title'][:50]}")
            gc.collect()
    return inserted


def scrape_sitemaps(session, conn, outlet, outlet_id):
    """Scrape sitemap files for 2017 URLs."""
    inserted = 0
    base = f"https://{outlet['domain']}"
    sitemap_urls = [
        f"{base}/sitemap-2017.xml",
        f"{base}/sitemap-2017-01.xml",
        f"{base}/news-sitemap-2017.xml",
        f"{base}/post-sitemap-2017.xml",
        f"{base}/sitemap.xml",
        f"{base}/sitemap_index.xml",
    ]
    for sitemap_url in sitemap_urls:
        resp = fetch(session, sitemap_url)
        if not resp:
            continue
        urls = re.findall(r"<loc>([^<]*2017[^<]*)</loc>", resp.text)
        for url in urls[:100]:
            article = extract_article(session, url)
            if insert_if_valid(conn, url, outlet_id, article):
                inserted += 1
                logger.info(f"  +{outlet['slug']}: {article['title'][:50]}")
        gc.collect()
    return inserted


def scrape_section_pagination(session, conn, outlet, outlet_id):
    """Scrape section pages with page=N pagination."""
    inserted = 0
    base = f"https://{outlet['domain']}"
    for section in outlet.get("sections", []):
        for page in range(1, 20):
            url = f"{base}{section}/page/{page}/" if "page" not in section else f"{base}{section}?page={page}"
            resp = fetch(session, url)
            if not resp:
                continue
            links = re.findall(r'href="([^"]*)"', resp.text)
            article_urls = []
            for link in links:
                if link.startswith("/"):
                    link = f"{base}{link}"
                if outlet["domain"] in link and "/2017/" in link and link not in article_urls:
                    article_urls.append(link)
            for art_url in article_urls[:20]:
                article = extract_article(session, art_url)
                if insert_if_valid(conn, art_url, outlet_id, article):
                    inserted += 1
                    logger.info(f"  +{outlet['slug']}: {article['title'][:50]}")
            gc.collect()
    return inserted


def scrape_rss_feeds(session, conn, outlet, outlet_id):
    """Scrape RSS feeds for 2017 entries."""
    inserted = 0
    base = f"https://{outlet['domain']}"
    feed_urls = [
        f"{base}/feed", f"{base}/rss", f"{base}/feed.xml",
        f"{base}/rss.xml", f"{base}/feeds/all.xml",
    ]
    for feed_url in feed_urls:
        resp = fetch(session, feed_url)
        if not resp:
            continue
        parsed = feedparser.parse(resp.text)
        for entry in parsed.entries:
            entry_date = str(getattr(entry, "published", ""))
            if "2017" not in entry_date:
                continue
            article_url = getattr(entry, "link", None)
            if not article_url:
                continue
            article = extract_article(session, article_url)
            if insert_if_valid(conn, article_url, outlet_id, article):
                inserted += 1
                logger.info(f"  +{outlet['slug']}: {article['title'][:50]}")
        gc.collect()
    return inserted


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_inserted = 0

    for outlet in OUTLETS:
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (outlet["slug"],)).fetchone()
        if not row:
            continue
        outlet_id = row[0]
        logger.info(f"\n=== {outlet['slug']} (id={outlet_id}) ===")

        n = scrape_archive_pages(session, conn, outlet, outlet_id)
        logger.info(f"  Archives: +{n}")
        total_inserted += n

        n = scrape_sitemaps(session, conn, outlet, outlet_id)
        logger.info(f"  Sitemaps: +{n}")
        total_inserted += n

        n = scrape_section_pagination(session, conn, outlet, outlet_id)
        logger.info(f"  Pagination: +{n}")
        total_inserted += n

        n = scrape_rss_feeds(session, conn, outlet, outlet_id)
        logger.info(f"  RSS: +{n}")
        total_inserted += n

    total_2017 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\nDONE: {total_inserted} new articles. 2017 total: {total_2017}. DB total: {total}")
    conn.close()


if __name__ == "__main__":
    main()
