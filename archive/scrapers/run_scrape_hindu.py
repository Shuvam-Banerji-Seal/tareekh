#!/usr/bin/env python3
"""Scrape The Hindu articles via RSS feed and Wayback Machine CDX API."""

import sqlite3
import time
import logging
import sys
import hashlib
import json
from datetime import datetime

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
OUTLET_SLUG = "the_hindu"
OUTLET_ID = 2
BASE_URL = "https://www.thehindu.com"
RATE_LIMIT = 3

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def article_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, OUTLET_ID),
    ).fetchone()
    return row is not None


def compute_hash(text):
    normalized = " ".join(text.split())
    return hashlib.sha256(normalized.encode()).hexdigest()


def hash_exists(conn, content_hash):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE content_hash = ?",
        (content_hash,),
    ).fetchone()
    return row is not None


def insert_article(conn, article):
    if article_exists(conn, article["canonical_url"]):
        return None
    body = article.get("body_text", "")
    if body:
        article["content_hash"] = compute_hash(body)
        if hash_exists(conn, article["content_hash"]):
            return None
        article["word_count"] = len(body.split())
    article.setdefault("collection_date", datetime.utcnow().isoformat())
    article.setdefault("is_complete", 1)
    article.setdefault("published_date_precision", "day")
    article.setdefault("source_type", "direct_scrape")
    fields = [
        "canonical_url", "content_hash", "outlet_id", "published_date",
        "published_date_precision", "title", "subtitle", "author",
        "section", "article_type", "body_text", "body_html",
        "source_type", "collection_date", "wayback_timestamp",
        "language", "word_count", "is_complete", "quality_score"
    ]
    values = [article.get(f) for f in fields]
    placeholders = ", ".join(["?"] * len(fields))
    field_names = ", ".join(fields)
    try:
        cursor = conn.execute(
            f"INSERT INTO articles ({field_names}) VALUES ({placeholders})", values
        )
        conn.commit()
        return cursor.lastrowid
    except sqlite3.IntegrityError:
        return None


def extract_article(html, url):
    """Extract article content using trafilatura."""
    result = {}
    metadata = trafilatura.extract(
        html, output_format="json", url=url, include_comments=False,
        include_tables=True, include_links=False
    )
    if metadata:
        try:
            meta = json.loads(metadata)
            result["title"] = meta.get("title")
            result["author"] = meta.get("author")
            result["published_date"] = meta.get("date")
            result["body_text"] = meta.get("text")
        except (json.JSONDecodeError, TypeError):
            pass
    if not result.get("body_text"):
        result["body_text"] = trafilatura.extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )
    if not result.get("body_text") or len(result["body_text"]) < 100:
        return None
    if not result.get("title"):
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            result["title"] = og["content"].strip()
        else:
            h1 = soup.find("h1")
            if h1:
                result["title"] = h1.get_text(strip=True)
    if not result.get("author"):
        soup = BeautifulSoup(html, "lxml")
        for meta_name in ["author", "article:author"]:
            meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if meta and meta.get("content"):
                result["author"] = meta["content"].strip()
                break
    if not result.get("published_date"):
        soup = BeautifulSoup(html, "lxml")
        for meta_name in ["article:published_time", "datePublished"]:
            meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
            if meta and meta.get("content"):
                result["published_date"] = meta["content"][:10]
                break
    if "/opinion" in url or "/editorial" in url:
        result["article_type"] = "opinion"
    else:
        result["article_type"] = "news"
    try:
        from langdetect import detect
        result["language"] = detect(result["body_text"][:1000])
    except Exception:
        result["language"] = "en"
    return result


def scrape_rss_feed(conn, session):
    """Scrape articles from The Hindu's RSS feed."""
    logger.info("Scraping RSS feed...")
    rss_url = f"{BASE_URL}/feeder/default.rss"
    try:
        resp = session.get(rss_url, timeout=30)
        if resp.status_code != 200:
            logger.error(f"RSS feed returned {resp.status_code}")
            return 0
        soup = BeautifulSoup(resp.text, "xml")
        items = soup.find_all("item")
        logger.info(f"Found {len(items)} items in RSS feed")
        new_count = 0
        for item in items:
            link_tag = item.find("link")
            if not link_tag:
                continue
            url = link_tag.get_text(strip=True)
            if article_exists(conn, url):
                continue
            title_tag = item.find("title")
            pub_date_tag = item.find("pubDate")
            desc_tag = item.find("description")
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, timeout=30)
                if resp.status_code != 200:
                    continue
                extracted = extract_article(resp.text, url)
                if not extracted:
                    continue
                article_data = {
                    "canonical_url": url,
                    "outlet_id": OUTLET_ID,
                    "title": extracted.get("title") or (title_tag.get_text(strip=True) if title_tag else None),
                    "author": extracted.get("author"),
                    "published_date": extracted.get("published_date"),
                    "published_date_precision": "day",
                    "article_type": extracted.get("article_type", "news"),
                    "body_text": extracted.get("body_text"),
                    "body_html": resp.text,
                    "language": extracted.get("language", "en"),
                    "source_type": "direct_scrape",
                }
                aid = insert_article(conn, article_data)
                if aid:
                    new_count += 1
            except Exception as e:
                logger.debug(f"Error scraping RSS article {url}: {e}")
        logger.info(f"RSS feed: {new_count} new articles added")
        return new_count
    except Exception as e:
        logger.error(f"Error fetching RSS feed: {e}")
        return 0


def scrape_wayback(conn, session, start_year=2006, end_year=2024):
    """Scrape articles from Wayback Machine using CDX API."""
    logger.info(f"Scraping Wayback Machine ({start_year}-{end_year})...")
    cdx_url = "https://web.archive.org/cdx/search/cdx"
    params = {
        "url": "www.thehindu.com/*/article*.ece",
        "matchType": "wildcard",
        "fl": "timestamp,original",
        "filter": "mimetype:text/html",
        "collapse": "urlkey",
        "limit": 50000,
        "output": "json",
    }
    try:
        resp = session.get(cdx_url, params=params, timeout=120)
        if resp.status_code != 200:
            logger.error(f"CDX API returned {resp.status_code}")
            return 0
        data = resp.json()
        if len(data) < 2:
            logger.info("No results from CDX API")
            return 0
        headers = data[0]
        rows = data[1:]
        logger.info(f"CDX API returned {len(rows)} URLs")
        new_count = 0
        for i, row in enumerate(rows):
            timestamp = row[0]
            original_url = row[1]
            year = int(timestamp[:4])
            if year < start_year or year > end_year:
                continue
            if article_exists(conn, original_url):
                continue
            wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(wayback_url, timeout=30)
                if resp.status_code != 200:
                    continue
                # Remove Wayback Machine toolbar
                html = resp.text
                if '<!-- BEGIN WAYBACK TOOLBAR INSERT -->' in html:
                    html = html.split('<!-- BEGIN WAYBACK TOOLBAR INSERT -->')[0]
                extracted = extract_article(html, original_url)
                if not extracted:
                    continue
                article_data = {
                    "canonical_url": original_url,
                    "outlet_id": OUTLET_ID,
                    "title": extracted.get("title"),
                    "author": extracted.get("author"),
                    "published_date": extracted.get("published_date") or f"{year}-01-01",
                    "published_date_precision": "day",
                    "article_type": extracted.get("article_type", "news"),
                    "body_text": extracted.get("body_text"),
                    "body_html": html,
                    "language": extracted.get("language", "en"),
                    "source_type": "wayback",
                    "wayback_timestamp": timestamp,
                }
                aid = insert_article(conn, article_data)
                if aid:
                    new_count += 1
                    if new_count % 50 == 0:
                        logger.info(f"Wayback progress: {new_count} new articles ({i+1}/{len(rows)} URLs processed)")
            except Exception as e:
                logger.debug(f"Error scraping Wayback {wayback_url}: {e}")
        logger.info(f"Wayback Machine: {new_count} new articles added")
        return new_count
    except Exception as e:
        logger.error(f"Error fetching CDX API: {e}")
        return 0


def scrape_section_pages(conn, session):
    """Scrape articles from The Hindu's section pages."""
    sections = [
        "news/national", "news/international", "news/states",
        "opinion", "editorial", "sport", "business",
        "sci-tech", "society", "education", "books",
        "entertainment", "food", "life-and-style",
    ]
    logger.info(f"Scraping {len(sections)} section pages...")
    new_count = 0
    for section in sections:
        url = f"{BASE_URL}/{section}/"
        try:
            time.sleep(RATE_LIMIT)
            resp = session.get(url, timeout=30)
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "lxml")
            links = set()
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "article" in href and ".ece" in href:
                    full_url = href if href.startswith("http") else f"{BASE_URL}{href}"
                    links.add(full_url)
            for link in links:
                if article_exists(conn, link):
                    continue
                try:
                    time.sleep(RATE_LIMIT)
                    resp = session.get(link, timeout=30)
                    if resp.status_code != 200:
                        continue
                    extracted = extract_article(resp.text, link)
                    if not extracted:
                        continue
                    article_data = {
                        "canonical_url": link,
                        "outlet_id": OUTLET_ID,
                        "title": extracted.get("title"),
                        "author": extracted.get("author"),
                        "published_date": extracted.get("published_date"),
                        "published_date_precision": "day",
                        "section": section.split("/")[0],
                        "article_type": extracted.get("article_type", "news"),
                        "body_text": extracted.get("body_text"),
                        "body_html": resp.text,
                        "language": extracted.get("language", "en"),
                        "source_type": "direct_scrape",
                    }
                    aid = insert_article(conn, article_data)
                    if aid:
                        new_count += 1
                except Exception as e:
                    logger.debug(f"Error scraping {link}: {e}")
        except Exception as e:
            logger.debug(f"Error fetching section {url}: {e}")
    logger.info(f"Section pages: {new_count} new articles added")
    return new_count


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0

    # Phase 1: RSS feed (recent articles)
    new = scrape_rss_feed(conn, session)
    total_new += new

    # Phase 2: Section pages (current articles)
    new = scrape_section_pages(conn, session)
    total_new += new

    # Phase 3: Wayback Machine (historical articles)
    new = scrape_wayback(conn, session, start_year=2006, end_year=2024)
    total_new += new

    logger.info(f"Scraping complete. {total_new} total new articles added.")

    # Print stats
    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    by_year = conn.execute(
        """SELECT SUBSTR(published_date, 1, 4) as year, COUNT(*) as cnt
           FROM articles WHERE outlet_id = ? AND year IS NOT NULL
           GROUP BY year ORDER BY year""",
        (OUTLET_ID,),
    ).fetchall()
    logger.info(f"Total The Hindu articles in DB: {total}")
    for row in by_year:
        logger.info(f"  {row[0]}: {row[1]}")
    conn.close()


if __name__ == "__main__":
    main()
