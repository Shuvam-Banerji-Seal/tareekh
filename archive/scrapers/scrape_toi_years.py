#!/usr/bin/env python3
"""Deep crawler for Times of India articles across years (2000-2025).

Strategy: Start from section/topic pages, fetch articles, extract dates,
follow links within articles to discover more content. BFS crawl.
"""

import sqlite3
import time
import logging
import hashlib
import re
import json
import sys
from collections import deque
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
OUTLET_ID = 1  # toi
BASE = "https://timesofindia.indiatimes.com"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
RATE_LIMIT = 2.0
MAX_RETRIES = 2


def compute_hash(text):
    return hashlib.sha256(re.sub(r"\s+", " ", text.strip().lower()).encode()).hexdigest()


def article_exists(conn, url):
    return conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, OUTLET_ID),
    ).fetchone() is not None


def hash_exists(conn, h):
    return conn.execute("SELECT 1 FROM articles WHERE content_hash = ?", (h,)).fetchone() is not None


def insert_article(conn, art):
    url = art["canonical_url"]
    if article_exists(conn, url):
        return None
    body = art.get("body_text", "")
    if not body or len(body) < 100:
        return None
    ch = compute_hash(body)
    if hash_exists(conn, ch):
        return None
    wc = len(body.split())
    now = datetime.now(timezone.utc).isoformat()
    try:
        cur = conn.execute(
            """INSERT INTO articles
               (canonical_url, content_hash, outlet_id, published_date,
                published_date_precision, title, author, section,
                article_type, body_text, source_type, collection_date,
                language, word_count, is_complete)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (url, ch, OUTLET_ID, art.get("published_date"), "day",
             art.get("title"), art.get("author"), art.get("section"),
             art.get("article_type", "news"), body, "direct_scrape", now,
             art.get("language", "en"), wc, 1),
        )
        conn.commit()
        return cur.lastrowid
    except sqlite3.IntegrityError:
        return None


def fetch(session, url):
    for attempt in range(MAX_RETRIES):
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (403, 404, 410):
                return None
        except Exception:
            time.sleep(2 ** attempt)
    return None


def extract_article(html, url):
    result = {}
    metadata = trafilatura.extract(
        html, output_format="json", url=url,
        include_comments=False, include_tables=True, include_links=False,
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
            include_links=False, url=url,
        )

    if not result.get("body_text") or len(result["body_text"]) < 100:
        return None

    soup = BeautifulSoup(html, "lxml")

    if not result.get("title"):
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            result["title"] = og["content"].strip()
        else:
            h1 = soup.find("h1")
            if h1:
                result["title"] = h1.get_text(strip=True)

    if not result.get("author"):
        for name in ["author", "article:author"]:
            m = soup.find("meta", attrs={"name": name}) or soup.find("meta", property=name)
            if m and m.get("content"):
                result["author"] = m["content"].strip()
                break

    if not result.get("published_date"):
        for name in ["article:published_time", "datePublished"]:
            m = soup.find("meta", property=name) or soup.find("meta", attrs={"name": name})
            if m and m.get("content"):
                result["published_date"] = m["content"][:10]
                break

    if "/opinion" in url or "/editorial" in url:
        result["article_type"] = "opinion"
    else:
        result["article_type"] = "news"

    for sec in ["/india", "/world", "/business", "/sports", "/opinion", "/city"]:
        if sec in url:
            result["section"] = sec.lstrip("/")
            break

    return result


def extract_links(html, base_url):
    """Extract all TOI article links from a page."""
    soup = BeautifulSoup(html, "lxml")
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href.startswith("http"):
            href = urljoin(base_url, href)
        if BASE in href and "/articleshow/" in href:
            href = href.split("?")[0].split("#")[0]
            links.add(href)
    return links


def get_year(date_str):
    if not date_str:
        return None
    try:
        return int(date_str[:4])
    except (ValueError, IndexError):
        return None


def main():
    start_year = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    end_year = int(sys.argv[2]) if len(sys.argv) > 2 else 2025
    max_articles = int(sys.argv[3]) if len(sys.argv) > 3 else 50000

    logger.info(f"TOI deep crawler: years {start_year}-{end_year}, max {max_articles}")

    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    current = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)
    ).fetchone()[0]
    logger.info(f"Current TOI articles: {current}")

    # Seed URLs from section pages, topic pages, and RSS feeds
    seed_urls = set()
    sections = ["/india", "/world", "/business", "/sports", "/opinion", "/city",
                "/environment", "/education", "/science", "/tech"]
    topics = ["india", "politics", "election", "budget", "coronavirus", "economy",
              "cricket", "modi", "supreme-court", "parliament", "bollywood",
              "delhi", "mumbai", "bangalore", "chennai", "kolkata", "hyderabad"]

    # Collect seed links
    for section in sections:
        url = f"{BASE}{section}"
        time.sleep(RATE_LIMIT)
        resp = fetch(session, url)
        if resp:
            links = extract_links(resp.text, url)
            seed_urls.update(links)
            logger.info(f"  Seed {section}: {len(links)} links")

    for topic in topics:
        url = f"{BASE}/topic/{topic}"
        time.sleep(RATE_LIMIT)
        resp = fetch(session, url)
        if resp:
            links = extract_links(resp.text, url)
            seed_urls.update(links)
            logger.info(f"  Seed topic/{topic}: {len(links)} links")

    # RSS feeds
    import feedparser
    rss_feeds = [
        f"{BASE}/rssfeedstopstories.cms",
        f"{BASE}/rssfeeds/296589292.cms",   # India
        f"{BASE}/rssfeeds/4719161.cms",     # World
        f"{BASE}/rssfeeds/1898055.cms",     # Business
        f"{BASE}/rssfeeds/54829575.cms",    # Sports
        f"{BASE}/rssfeeds/-2128936835.cms", # Opinion
    ]
    for feed_url in rss_feeds:
        time.sleep(RATE_LIMIT)
        try:
            resp = fetch(session, feed_url)
            if resp:
                d = feedparser.parse(resp.text)
                for entry in d.entries:
                    link = entry.get("link", "")
                    if "/articleshow/" in link:
                        seed_urls.add(link.split("?")[0])
        except Exception:
            pass

    logger.info(f"Total seed URLs: {len(seed_urls)}")

    # BFS crawl
    queue = deque(seed_urls)
    visited = set(seed_urls)
    new_count = 0
    dup_count = 0
    err_count = 0
    out_of_range = 0

    while queue and new_count < max_articles:
        url = queue.popleft()

        if article_exists(conn, url):
            dup_count += 1
            continue

        time.sleep(RATE_LIMIT)
        resp = fetch(session, url)
        if not resp:
            err_count += 1
            continue

        # Extract links from this page for BFS
        page_links = extract_links(resp.text, url)
        for link in page_links:
            if link not in visited:
                visited.add(link)
                queue.append(link)

        # Extract article
        extracted = extract_article(resp.text, url)
        if not extracted:
            err_count += 1
            continue

        # Check year range
        year = get_year(extracted.get("published_date"))
        if year and (year < start_year or year > end_year):
            out_of_range += 1
            continue

        extracted["canonical_url"] = url
        aid = insert_article(conn, extracted)
        if aid:
            new_count += 1
            logger.info(f"[{new_count}] {year or '?'} | {extracted.get('title', '')[:70]}")
        else:
            dup_count += 1

        if (new_count + dup_count + err_count) % 100 == 0:
            logger.info(f"Progress: new={new_count} dup={dup_count} err={err_count} oor={out_of_range} queue={len(queue)}")

    final = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)
    ).fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {start_year}-{end_year}")
    logger.info(f"  New: {new_count}")
    logger.info(f"  Duplicates: {dup_count}")
    logger.info(f"  Errors: {err_count}")
    logger.info(f"  Out of range: {out_of_range}")
    logger.info(f"  URLs visited: {len(visited)}")
    logger.info(f"  Total TOI in DB: {final}")

    conn.close()


if __name__ == "__main__":
    main()
