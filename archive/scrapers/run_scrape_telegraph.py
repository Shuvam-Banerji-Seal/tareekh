#!/usr/bin/env python3
"""Scrape The Telegraph (telegraphindia.com) articles via Wayback Machine.

Direct access returns 403, so we use the Wayback Machine CDX API to find
archived snapshots and extract articles from those.
"""

import sqlite3
import time
import logging
import hashlib
import json
import re
from datetime import datetime

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
OUTLET_ID = 6
BASE_URL = "https://www.telegraphindia.com"
SECTIONS = ["/india", "/world", "/business", "/sports", "/opinion"]
HEADERS = {"User-Agent": "IndianNewsResearchBot/1.0 (academic research)"}
RATE_LIMIT = 3


def compute_hash(text):
    normalized = " ".join(text.lower().split())
    return hashlib.sha256(normalized.encode()).hexdigest()


def hash_exists(conn, content_hash):
    return conn.execute(
        "SELECT 1 FROM articles WHERE content_hash = ?", (content_hash,)
    ).fetchone() is not None


def url_exists(conn, url):
    return conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, OUTLET_ID),
    ).fetchone() is not None


def extract_article(html, url):
    """Extract article from HTML using trafilatura + BeautifulSoup."""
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
            meta = soup.find("meta", attrs={"name": meta_name}) or soup.find(
                "meta", property=meta_name
            )
            if meta and meta.get("content"):
                result["author"] = meta["content"].strip()
                break
    if not result.get("published_date"):
        soup = BeautifulSoup(html, "lxml")
        for meta_name in ["article:published_time", "datePublished"]:
            meta = soup.find("meta", property=meta_name) or soup.find(
                "meta", attrs={"name": meta_name}
            )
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


def get_wayback_urls(session, url, from_year=2005, to_year=2026):
    """Use CDX API to find all archived snapshots of a URL."""
    cdx_url = (
        f"https://web.archive.org/cdx/search/cdx?"
        f"url={url}/*&output=json&fl=timestamp,original,statuscode,mimetype"
        f"&from={from_year}0101&to={to_year}1231"
        f"&filter=statuscode:200&filter=mimetype:text/html"
        f"&collapse=urlkey&limit=5000"
    )
    try:
        resp = session.get(cdx_url, timeout=60)
        if resp.status_code != 200:
            return []
        data = resp.json()
        if len(data) <= 1:
            return []
        results = []
        for row in data[1:]:  # skip header
            timestamp, original, status, mimetype = row
            # Only article-like URLs, not section pages
            if any(skip in original for skip in ["/page/", "/rss", ".xml", ".json", ".js", ".css", ".png", ".jpg"]):
                continue
            if original.count("/") >= 4:  # deeper URLs are likely articles
                results.append((timestamp, original))
        return results
    except Exception as e:
        logger.debug(f"CDX error for {url}: {e}")
        return []


def get_wayback_article_links(session, section_url, year, month):
    """Get article links from a Wayback snapshot of a section page."""
    timestamp = f"{year}{month:02d}15"
    api_url = f"https://archive.org/wayback/available?url={section_url}&timestamp={timestamp}"
    try:
        resp = session.get(api_url, timeout=30)
        data = resp.json()
        snapshot = data.get("archived_snapshots", {}).get("closest", {})
        if not snapshot.get("available"):
            return []
        snapshot_url = snapshot["url"]
        time.sleep(2)
        resp = session.get(snapshot_url, timeout=30)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "lxml")
        links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            # Wayback rewrites URLs to /web/TIMESTAMP/ORIGINAL
            match = re.search(r"/web/\d+/(https?://[^\"']+)", href)
            if match:
                original = match.group(1)
            elif href.startswith("/web/"):
                match = re.search(r"/web/\d+/(.*)", href)
                if match:
                    original = "https://" + match.group(1)
                else:
                    continue
            elif href.startswith("http"):
                original = href
            else:
                continue
            if "telegraphindia.com" not in original:
                continue
            if any(skip in original for skip in ["/rss", ".xml", ".json", ".js", ".css", ".png", ".jpg"]):
                continue
            original = original.split("?")[0].split("#")[0]
            if original not in links:
                links.append(original)
        return links
    except Exception as e:
        logger.debug(f"Wayback section error: {e}")
        return []


def insert_article(conn, url, extracted, wayback_ts=None):
    body = extracted.get("body_text", "")
    if not body:
        return None
    content_hash = compute_hash(body)
    if hash_exists(conn, content_hash):
        return None
    word_count = len(body.split())
    published_date = extracted.get("published_date")
    precision = "day" if published_date else None
    article_type = extracted.get("article_type", "news")
    quality_score = (
        (0.3 if word_count >= 500 else 0.2 if word_count >= 200 else 0.1 if word_count >= 100 else 0.0)
        + (0.2 if extracted.get("author") else 0.0)
        + (0.15 if precision == "exact" else 0.15 if precision == "day" else 0.05 if precision == "month" else 0.0)
        + 0.15
        + (0.15 if article_type in ("opinion", "editorial", "analysis") else 0.1 if article_type == "news" else 0.05)
    )
    try:
        conn.execute(
            """INSERT INTO articles
               (canonical_url, content_hash, outlet_id, published_date, published_date_precision,
                title, author, section, article_type, body_text, source_type,
                collection_date, wayback_timestamp, language, word_count, is_complete, quality_score)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                url, content_hash, OUTLET_ID, published_date, precision,
                extracted.get("title"), extracted.get("author"),
                extracted.get("section"), article_type, body,
                "wayback", datetime.utcnow().isoformat(), wayback_ts,
                extracted.get("language", "en"), word_count, 1, round(quality_score, 2),
            ),
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return None


def main():
    conn = sqlite3.connect(DB_PATH)
    existing_count = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)
    ).fetchone()[0]
    logger.info(f"Already have {existing_count} Telegraph articles")

    session = requests.Session()
    session.headers.update(HEADERS)

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}
    all_article_urls = set()

    # Phase 1: Discover article URLs via CDX API for each section
    for section in SECTIONS:
        logger.info(f"CDX scan: {section}")
        url = f"{BASE_URL}{section}"
        entries = get_wayback_urls(session, url)
        for ts, original in entries:
            all_article_urls.add(original)
        logger.info(f"  {section}: {len(entries)} archived URLs, {len(all_article_urls)} total")
        time.sleep(2)

    # Also scan main page and date-based archive pages
    for year in range(2005, 2027):
        for month in [1, 4, 7, 10]:  # quarterly samples
            for section in SECTIONS:
                section_url = f"{BASE_URL}{section}"
                links = get_wayback_article_links(session, section_url, year, month)
                for link in links:
                    all_article_urls.add(link)
                if links:
                    logger.info(f"  Wayback {year}-{month:02d}{section}: {len(links)} links, {len(all_article_urls)} total")
                time.sleep(1)

    logger.info(f"Total unique article URLs discovered: {len(all_article_urls)}")

    # Phase 2: Fetch and extract each article via Wayback
    url_list = sorted(all_article_urls)
    for i, original_url in enumerate(url_list):
        if url_exists(conn, original_url):
            stats["dup"] += 1
            continue
        # Get latest Wayback snapshot
        api_url = f"https://archive.org/wayback/available?url={original_url}"
        try:
            time.sleep(1)
            resp = session.get(api_url, timeout=20)
            data = resp.json()
            snapshot = data.get("archived_snapshots", {}).get("closest", {})
            if not snapshot.get("available"):
                stats["err"] += 1
                continue
            snapshot_url = snapshot["url"]
            wayback_ts = snapshot.get("timestamp")

            time.sleep(RATE_LIMIT)
            resp = session.get(snapshot_url, timeout=30)
            if resp.status_code != 200:
                stats["err"] += 1
                continue

            extracted = extract_article(resp.text, original_url)
            if not extracted:
                stats["err"] += 1
                continue

            result = insert_article(conn, original_url, extracted, wayback_ts)
            if result:
                stats["new"] += 1
            else:
                stats["dup"] += 1
        except Exception as e:
            stats["err"] += 1
            logger.debug(f"Error on {original_url}: {e}")

        if (i + 1) % 25 == 0:
            logger.info(f"Progress: {i+1}/{len(url_list)} | new={stats['new']} dup={stats['dup']} err={stats['err']}")

    logger.info(f"COMPLETE: {stats}")
    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    logger.info(f"Total Telegraph articles in DB: {total}")
    conn.close()


if __name__ == "__main__":
    main()
