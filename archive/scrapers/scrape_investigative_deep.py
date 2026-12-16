#!/usr/bin/env python3
"""Scrape investigative journalism and fact-checking sites for high-quality articles."""

import sqlite3
import time
import logging
import re
import gc
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
MAX_PAGES = 200
MIN_BODY_LEN = 500

SOURCES = [
    # (base_url, section_path, outlet_slug, outlet_name, paginate_style)
    ("https://www.altnews.in", "/fact-check/", "alt_news", "Alt News", "wp"),
    ("https://www.altnews.in", "/category/news/", "alt_news", "Alt News", "wp"),
    ("https://www.boomlive.in", "/fact-check/", "boom_live", "Boom Live", "wp"),
    ("https://www.boomlive.in", "/news/", "boom_live", "Boom Live", "wp"),
    ("https://thewire.in", "/politics", "the_wire", "The Wire", "wire"),
    ("https://thewire.in", "/india", "the_wire", "The Wire", "wire"),
    ("https://thewire.in", "/world", "the_wire", "The Wire", "wire"),
    ("https://thewire.in", "/economy", "the_wire", "The Wire", "wire"),
    ("https://scroll.in", "/category/politics", "scroll", "Scroll", "scroll"),
    ("https://scroll.in", "/category/india", "scroll", "Scroll", "scroll"),
    ("https://scroll.in", "/category/culture", "scroll", "Scroll", "scroll"),
    ("https://caravanmagazine.in", "/politics", "caravan", "Caravan", "wp"),
    ("https://caravanmagazine.in", "/society", "caravan", "Caravan", "wp"),
    ("https://frontline.in", "/politics", "frontline", "Frontline", "wp"),
    ("https://frontline.in", "/society", "frontline", "Frontline", "wp"),
    ("https://frontline.in", "/economy", "frontline", "Frontline", "wp"),
    ("https://reporters-collective.in", "/", "reporters_collective", "The Reporters Collective", "wp"),
    ("https://article-14.com", "/", "article_14", "Article 14", "wp"),
    ("https://the-ken.com", "/", "the_ken", "The Ken", "wp"),
    ("https://www.newslaundry.com", "/category/media", "newslaundry", "Newslaundry", "wp"),
    ("https://www.newslaundry.com", "/category/politics", "newslaundry", "Newslaundry", "wp"),
    ("https://www.thenewsminute.com", "/politics", "news_minute", "The News Minute", "wp"),
    ("https://www.thenewsminute.com", "/south-india", "news_minute", "The News Minute", "wp"),
    ("https://www.youthkiawaaz.com", "/category/politics", "youth_ki_awaaz", "Youth Ki Awaaz", "wp"),
    ("https://twocircles.net", "/category/news", "two_circles", "Two Circles", "wp"),
    ("https://groundreport.in", "/category/india", "ground_report", "Ground Report", "wp"),
    ("https://theprobe.in", "/", "the_probe", "The Probe", "wp"),
    ("https://www.livelaw.in", "/category/news", "livelaw", "LiveLaw", "wp"),
    ("https://www.barandbench.com", "/news", "bar_bench", "Bar and Bench", "wp"),
    ("https://www.epw.in", "/engage", "epw", "EPW", "wp"),
    ("https://countercurrents.org", "/category/articles", "countercurrents", "Countercurrents", "wp"),
    ("https://sabrangindia.in", "/", "sabrang_india", "Sabrang India", "wp"),
    ("https://www.thecitizen.in", "/", "the_citizen", "The Citizen", "wp"),
    ("https://mainstreamweekly.net", "/", "mainstream_weekly", "Mainstream Weekly", "wp"),
]


def ensure_outlet(conn, slug, name, base_url):
    """Ensure outlet exists in DB, return outlet_id."""
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    try:
        cur = conn.execute(
            "INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, 'digital', 'en', ?)",
            (name, slug, base_url)
        )
        conn.commit()
        return cur.lastrowid or conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()[0]
    except Exception:
        return conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()[0]


def url_exists(conn, url, outlet_id):
    """Check if article URL already exists."""
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, outlet_id)
    ).fetchone()
    return row is not None


def extract_links_from_page(soup, base_url):
    """Extract article links from a listing page."""
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href:
            continue
        # Build absolute URL
        if href.startswith("/"):
            href = base_url + href
        elif not href.startswith("http"):
            continue
        # Filter: must be on same domain and look like article
        if base_url.split("//")[1].split("/")[0] not in href:
            continue
        # Skip common non-article paths
        skip_patterns = [
            "/tag/", "/category/", "/author/", "/page/", "/wp-admin",
            "/wp-login", "/feed", "/rss", "#", "javascript:",
            ".jpg", ".png", ".gif", ".pdf", ".css", ".js",
            "/about", "/contact", "/privacy", "/terms", "/advertise",
            "/subscribe", "/newsletter", "/login", "/register",
        ]
        if any(p in href.lower() for p in skip_patterns):
            continue
        # Must have some path depth (not just domain)
        path = href.split("//")[-1].split("/", 1)[-1] if "//" in href else href
        if not path or path == "/" or len(path) < 5:
            continue
        if href not in links:
            links.append(href)
    return links


def build_page_url(base_url, section, page_num, style):
    """Build paginated URL based on style."""
    section = section.rstrip("/")
    if style == "wp":
        # WordPress pagination
        if page_num == 1:
            return f"{base_url}{section}/"
        return f"{base_url}{section}/page/{page_num}/"
    elif style == "wire":
        if page_num == 1:
            return f"{base_url}{section}/"
        return f"{base_url}{section}/page/{page_num}/"
    elif style == "scroll":
        if page_num == 1:
            return f"{base_url}{section}/"
        return f"{base_url}{section}/page/{page_num}/"
    else:
        if page_num == 1:
            return f"{base_url}{section}/"
        return f"{base_url}{section}/?page={page_num}"


def fetch_article(session, url):
    """Fetch and extract article content."""
    try:
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < MIN_BODY_LEN:
            return None
        meta = extract_metadata(html, default_url=url)
        author = None
        if meta and meta.author:
            author = meta.author
        # Try to extract author from byline patterns
        if not author:
            soup = BeautifulSoup(html, "lxml")
            for cls in ["author", "byline", "writer", "posted-by"]:
                el = soup.find(class_=re.compile(cls, re.I))
                if el:
                    author = el.get_text(strip=True)[:200]
                    break
            if not author:
                meta_tag = soup.find("meta", attrs={"name": "author"})
                if meta_tag and meta_tag.get("content"):
                    author = meta_tag["content"].strip()[:200]
        title = None
        if meta and meta.title:
            title = meta.title
        if not title:
            soup = BeautifulSoup(html, "lxml")
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(strip=True)[:500]
        date = None
        if meta and meta.date:
            date = meta.date
        return {
            "body_text": body,
            "title": title,
            "author": author,
            "published_date": date,
            "word_count": len(body.split()),
        }
    except Exception as e:
        return None


def insert_article(conn, url, outlet_id, article_data):
    """Insert article into database."""
    try:
        conn.execute(
            """INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, title, author, body_text, published_date,
             word_count, source_type, is_complete, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, 'en')""",
            (
                url, outlet_id,
                article_data.get("title"),
                article_data.get("author"),
                article_data["body_text"],
                article_data.get("published_date"),
                article_data.get("word_count"),
            )
        )
        conn.commit()
        return True
    except Exception as e:
        return False


def scrape_source(session, conn, base_url, section, outlet_slug, outlet_name, style):
    """Scrape a single source section."""
    outlet_id = ensure_outlet(conn, outlet_slug, outlet_name, base_url)
    inserted = 0
    consecutive_empty = 0

    for page_num in range(1, MAX_PAGES + 1):
        page_url = build_page_url(base_url, section, page_num, style)
        time.sleep(RATE_LIMIT)

        try:
            resp = session.get(page_url, timeout=20)
            if resp.status_code != 200:
                break
        except Exception:
            break

        soup = BeautifulSoup(resp.text, "lxml")
        links = extract_links_from_page(soup, base_url)

        if not links:
            consecutive_empty += 1
            if consecutive_empty >= 3:
                break
            continue

        consecutive_empty = 0
        page_inserted = 0

        for link in links:
            if url_exists(conn, link, outlet_id):
                continue

            time.sleep(RATE_LIMIT)
            article_data = fetch_article(session, link)
            if not article_data:
                continue

            if insert_article(conn, link, outlet_id, article_data):
                page_inserted += 1
                inserted += 1

        if inserted % 20 == 0 and inserted > 0:
            logger.info(f"  [{outlet_slug}] {section} page {page_num}: {inserted} articles so far")

        # If no new articles on this page for 5 consecutive pages, stop
        if page_inserted == 0:
            consecutive_empty += 1
            if consecutive_empty >= 5:
                break

    return inserted


def main():
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })

    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    total_inserted = 0

    for base_url, section, outlet_slug, outlet_name, style in SOURCES:
        logger.info(f"\n=== {outlet_name} - {section} ===")
        try:
            inserted = scrape_source(session, conn, base_url, section, outlet_slug, outlet_name, style)
            total_inserted += inserted
            logger.info(f"  {outlet_name} {section}: {inserted} new articles")
        except Exception as e:
            logger.error(f"  Error: {e}")
        gc.collect()

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    body500 = conn.execute("SELECT COUNT(*) FROM articles WHERE LENGTH(body_text) >= 500").fetchone()[0]
    with_author = conn.execute("SELECT COUNT(*) FROM articles WHERE author IS NOT NULL AND author != ''").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_inserted} new articles inserted")
    logger.info(f"Total articles: {total}")
    logger.info(f"Body >= 500: {body500}")
    logger.info(f"With author: {with_author}")

    conn.close()


if __name__ == "__main__":
    main()
