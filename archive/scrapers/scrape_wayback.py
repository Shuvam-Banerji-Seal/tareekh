"""Scrape Indian news from Wayback Machine CDX API."""

import sqlite3
import re
import time
import logging
from datetime import datetime
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 3.0
MIN_BODY_LEN = 500

HEADERS = {"User-Agent": "IndianNewsResearch/1.0 (Academic Research on Indian Media)"}

DOMAINS = [
    ("indiatimes.com", "toi"),
    ("thehindu.com", "the_hindu"),
    ("ndtv.com", "ndtv"),
    ("hindustantimes.com", "hindustan_times"),
    ("expressindia.com", "indian_express"),
    ("rediff.com", "rediff"),
    ("sify.com", "sify"),
    ("deccanherald.com", "deccan_herald"),
    ("tribuneindia.com", "tribune"),
    ("dnaindia.com", "dna_india"),
    ("firstpost.com", "firstpost"),
    ("newindpress.com", "new_indian_express"),
    ("news18.com", "news18"),
    ("zeenews.india.com", "zee_news"),
    ("ibnlive.in.com", "cnn_ibn"),
    ("oneindia.com", "oneindia"),
    ("mid-day.com", "mid_day"),
    ("thestatesman.com", "the_statesman"),
    ("telegraphindia.com", "the_telegraph"),
]


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def cdx_query(session, domain, from_year=1996, to_year=2010, limit=500):
    """Query CDX API for archived URLs from a domain."""
    url = f"https://web.archive.org/cdx/search/cdx"
    params = {
        "url": f"{domain}/*",
        "output": "json",
        "limit": limit,
        "fl": "original,timestamp,statuscode",
        "filter": "statuscode:200",
        "from": f"{from_year}0101",
        "to": f"{to_year}1231",
        "collapse": "urlkey:10",
    }
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, params=params, timeout=60)
        if resp.status_code == 200:
            data = resp.json()
            if data and len(data) > 1:
                return data[1:]  # Skip header row
    except Exception as e:
        logger.debug(f"CDX query failed for {domain}: {e}")
    return []


def is_article_url(url):
    """Check if URL looks like an article (not homepage, category, etc.)."""
    path = urlparse(url).path.lower()
    if path.count("/") < 2:
        return False
    article_patterns = ["/news/", "/article/", "/story/", "/opinion/", "/editorial/",
                        "/column/", "/feature/", "/analysis/", "/india/", "/world/",
                        "/politics/", "/business/", "/sports/", "/science/", "/technology/"]
    if not any(p in path for p in article_patterns):
        return False
    skip = ["/tag/", "/category/", "/author/", "/page/", "/search", "/login", "/register",
            "/subscribe", "/about", "/contact", "/privacy", "/terms", "/rss", "/feed",
            "/wp-admin", "/wp-content", "/wp-includes", "/static/", "/css/", "/js/",
            "/images/", "/img/", "/photo/", "/gallery/"]
    if any(s in path for s in skip):
        return False
    return True


def fetch_wayback(session, original_url, timestamp):
    """Fetch archived page from Wayback Machine."""
    wb_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(wb_url, timeout=30, allow_redirects=True)
        if resp.status_code == 200:
            return resp.text
    except Exception as e:
        logger.debug(f"Wayback fetch failed: {e}")
    return None


def extract_article(html, original_url):
    """Extract article content from HTML."""
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=original_url)
    if not body or len(body) < MIN_BODY_LEN:
        return None
    meta = extract_metadata(html, default_url=original_url)
    soup = BeautifulSoup(html, "lxml")
    title = (meta.title if meta and meta.title else None) or \
            (soup.title.get_text(strip=True) if soup.title else None)
    author = meta.author if meta and meta.author else None
    date = meta.date[:10] if meta and meta.date else None
    return {"title": title, "author": author, "body_text": body, "published_date": date,
            "word_count": len(body.split())}


def ensure_outlet(conn, slug, domain):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    if row:
        return row[0]
    name = domain.replace(".com", "").replace(".in", "").replace(".", " ").title()
    try:
        cur = conn.execute("INSERT INTO outlets (name,slug,type,language,base_url) VALUES (?,?,?,?,?)",
                           (name, slug, "digital", "en", f"https://{domain}"))
        conn.commit()
        return cur.lastrowid
    except:
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
        return row[0] if row else None


def insert_article(conn, article, outlet_id, url, timestamp):
    if conn.execute("SELECT 1 FROM articles WHERE canonical_url=?", (url,)).fetchone():
        return False
    try:
        wb_ts = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}" if len(timestamp) >= 8 else timestamp
        conn.execute("""INSERT INTO articles (canonical_url,outlet_id,title,author,body_text,
            published_date,word_count,source_type,wayback_timestamp,is_complete,quality_score)
            VALUES (?,?,?,?,?,?,?,'wayback',?,1,0.5)""",
            (url, outlet_id, article.get("title"), article.get("author"),
             article["body_text"], article.get("published_date"), article.get("word_count"),
             wb_ts))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    session = get_session()
    total_new = 0

    for domain, slug in DOMAINS:
        logger.info(f"\n{'='*60}\nScraping: {domain}")
        outlet_id = ensure_outlet(conn, slug, domain)
        if not outlet_id:
            continue

        entries = cdx_query(session, domain)
        logger.info(f"  CDX returned {len(entries)} URLs")

        article_count = 0
        for entry in entries:
            if len(entry) < 2:
                continue
            original_url, timestamp = entry[0], entry[1]
            if not is_article_url(original_url):
                continue

            html = fetch_wayback(session, original_url, timestamp)
            if not html:
                continue

            article = extract_article(html, original_url)
            if not article:
                continue

            if insert_article(conn, article, outlet_id, original_url, timestamp):
                article_count += 1
                total_new += 1
                if article_count % 10 == 0:
                    logger.info(f"  [{slug}] {article_count} new articles")

        logger.info(f"  [{slug}] Done: {article_count} new articles")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}\nDONE: {total_new} new articles from Wayback. Total in DB: {total}")
    conn.close()


if __name__ == "__main__":
    main()
