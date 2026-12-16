"""Scrape Indian politics articles from Google News RSS and outlet section pages."""

import sqlite3
import time
import logging
import re
import gc
from urllib.parse import urlparse

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 3
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,*/*",
}

GOOGLE_NEWS_QUERIES = [
    "Indian politics", "India parliament", "India elections", "BJP Congress",
    "India Supreme Court", "India judiciary", "Indian political parties",
    "India Lok Sabha", "India Rajya Sabha", "India state elections",
    "India political news", "India government policy", "India opposition",
    "India ruling party", "India political analysis", "India election results",
    "India political corruption", "India political scandals",
    "India political leaders", "India political commentary",
    "India farm laws", "India CAA NRC", "India Article 370",
    "India demonetization", "India GST politics", "India communal politics",
    "India media freedom", "India press freedom", "India sedition law",
    "India UAPA arrests", "India electoral bonds",
]

OUTLET_POLITICAL_SECTIONS = [
    ("thewire.in", "The Wire", "/politics/", 13),
    ("scroll.in", "Scroll", "/category/politics/", 14),
    ("theprint.in", "The Print", "/category/politics/", 15),
    ("ndtv.com", "NDTV", "/politics/", 62),
    ("indianexpress.com", "Indian Express", "/section/politics/", 3),
    ("hindustantimes.com", "Hindustan Times", "/politics/", 4),
    ("timesofindia.indiatimes.com", "Times of India", "/politics/", 1),
    ("indiatoday.in", "India Today", "/politics/", 114),
    ("thequint.com", "The Quint", "/politics/", 21),
    ("firstpost.com", "Firstpost", "/category/politics/", 20),
    ("altnews.in", "Alt News", "/fact-check/", 16),
    ("newslaundry.com", "Newslaundry", "/politics/", None),
    ("newsclick.in", "NewsClick", "/politics", None),
    ("thecitizen.in", "The Citizen", "/politics", None),
    ("groundreport.in", "Ground Report", "/category/politics/", None),
    ("nationalherald.com", "National Herald", "/politics", None),
]


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def insert_outlet(conn, name, slug, outlet_type="digital", url=None):
    try:
        conn.execute(
            "INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, ?, 'en', ?)",
            (name, slug, outlet_type, url)
        )
        conn.commit()
        return get_outlet_id(conn, slug)
    except:
        return get_outlet_id(conn, slug)


def article_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def fetch_article(session, url):
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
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
    except Exception as e:
        logger.debug(f"Fetch error: {url}: {e}")
        return None


def insert_article(conn, url, outlet_id, data):
    try:
        conn.execute("""
            INSERT OR IGNORE INTO articles (canonical_url, outlet_id, title, author, published_date,
                body_text, word_count, source_type, is_complete, collection_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, datetime('now'))
        """, (url, outlet_id, data.get("title"), data.get("author"), data.get("date"),
              data.get("body_text"), data.get("word_count")))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_google_news_rss(conn, session):
    """Scrape Indian politics articles from Google News RSS."""
    inserted = 0
    for i, query in enumerate(GOOGLE_NEWS_QUERIES):
        try:
            url = f"https://news.google.com/rss/search?q={query.replace(' ', '+')}&hl=en-IN&gl=IN&ceid=IN:en"
            feed = feedparser.parse(url)
            logger.info(f"[{i+1}/{len(GOOGLE_NEWS_QUERIES)}] {query}: {len(feed.entries)} entries")

            for entry in feed.entries:
                link = entry.get("link", "")
                if not link or article_exists(conn, link):
                    continue

                # Resolve Google redirect
                if "news.google.com" in link:
                    try:
                        time.sleep(1)
                        resp = session.get(link, timeout=10, allow_redirects=True)
                        if resp.url and "news.google.com" not in resp.url:
                            link = resp.url
                    except:
                        continue

                # Determine outlet from URL
                parsed = urlparse(link)
                domain = parsed.netloc.replace("www.", "")
                outlet_id = None
                for d, _, _, oid in OUTLET_POLITICAL_SECTIONS:
                    if d in domain:
                        outlet_id = oid
                        break

                if not outlet_id:
                    # Try to find or create outlet
                    outlet_id = get_outlet_id(conn, domain.split(".")[0])
                    if not outlet_id:
                        continue

                data = fetch_article(session, link)
                if data and insert_article(conn, link, outlet_id, data):
                    inserted += 1
                    if inserted % 10 == 0:
                        logger.info(f"  Google News: {inserted} inserted so far")

        except Exception as e:
            logger.debug(f"RSS error for {query}: {e}")

    return inserted


def scrape_outlet_sections(conn, session):
    """Scrape political section pages from major outlets."""
    inserted = 0

    for domain, name, path, default_oid in OUTLET_POLITICAL_SECTIONS:
        try:
            outlet_id = default_oid or get_outlet_id(conn, domain.split(".")[0])
            if not outlet_id:
                outlet_id = insert_outlet(conn, name, domain.split(".")[0], "digital", f"https://{domain}")

            for page in range(1, 50):
                section_url = f"https://{domain}{path}"
                if page > 1:
                    section_url = f"{section_url}page/{page}/"

                time.sleep(RATE_LIMIT)
                resp = session.get(section_url, timeout=20)
                if resp.status_code != 200:
                    break

                # Extract article links from page
                links = re.findall(r'href="(https?://[^"]*?/\d{4}/\d{2}/[^"]*?)"', resp.text)
                if not links:
                    links = re.findall(r'href="(' + re.escape(path) + r'[^"]*?/\d{4,}[^"]*?)"', resp.text)

                if not links:
                    break

                for link in links:
                    if not link.startswith("http"):
                        link = f"https://{domain}{link}"
                    if article_exists(conn, link):
                        continue

                    data = fetch_article(session, link)
                    if data and insert_article(conn, link, outlet_id, data):
                        inserted += 1
                        if inserted % 10 == 0:
                            logger.info(f"  Sections: {inserted} inserted so far")

        except Exception as e:
            logger.debug(f"Section error for {domain}: {e}")

    return inserted


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_inserted = 0

    logger.info("=== Phase 1: Google News RSS ===")
    total_inserted += scrape_google_news_rss(conn, session)
    logger.info(f"Google News done: {total_inserted} inserted")

    logger.info("=== Phase 2: Outlet Section Pages ===")
    total_inserted += scrape_outlet_sections(conn, session)
    logger.info(f"Sections done: {total_inserted} total inserted")

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    politics = conn.execute("""
        SELECT COUNT(*) FROM articles WHERE
        LOWER(title) LIKE '%politic%' OR LOWER(title) LIKE '%election%' OR
        LOWER(title) LIKE '%parliament%' OR LOWER(title) LIKE '%bjp%' OR
        LOWER(title) LIKE '%congress%' OR LOWER(title) LIKE '%supreme court%'
    """).fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_inserted} new articles inserted")
    logger.info(f"Total articles: {total}")
    logger.info(f"Political articles (title match): {politics}")

    conn.close()


if __name__ == "__main__":
    main()
