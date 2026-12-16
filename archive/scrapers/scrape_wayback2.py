"""Wayback Machine scraper using the Availability API.
Uses archive.org/wayback/available to find snapshots.
"""

import sys
import time
import logging
import sqlite3
import hashlib
import re
import json
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "data" / "news.db"

HEADERS = {
    "User-Agent": "IndianNewsResearch/1.0 (Academic Research)",
}


def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def compute_hash(text):
    normalized = " ".join(text.lower().split())
    return hashlib.sha256(normalized.encode()).hexdigest()


def article_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id)
    ).fetchone()
    return row is not None


def hash_exists(conn, content_hash):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE content_hash = ?",
        (content_hash,)
    ).fetchone()
    return row is not None


def insert_article(conn, article):
    if article_exists(conn, article["canonical_url"], article["outlet_id"]):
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
    article.setdefault("source_type", "wayback")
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


def get_wayback_snapshot(url, year, month, session):
    """Get a Wayback Machine snapshot URL for a given URL and date."""
    timestamp = f"{year}{month:02d}15"  # Middle of month
    api_url = f"https://archive.org/wayback/available?url={url}&timestamp={timestamp}"

    try:
        resp = session.get(api_url, timeout=30)
        data = resp.json()
        snapshot = data.get("archived_snapshots", {}).get("closest", {})
        if snapshot.get("available"):
            return snapshot.get("url"), snapshot.get("timestamp")
    except Exception as e:
        logger.debug(f"Wayback API error for {url}: {e}")

    return None, None


def scrape_wayback_for_outlet(conn, outlet_slug, domain, base_paths, start_year=1999, end_year=2005):
    """Scrape articles from Wayback Machine for an outlet.

    Args:
        outlet_slug: Outlet slug in database
        domain: Domain to scrape (e.g., "timesofindia.indiatimes.com")
        base_paths: List of paths to check (e.g., ["/news", "/india", "/world"])
        start_year: Start year
        end_year: End year
    """
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (outlet_slug,)).fetchone()
    if not outlet_id:
        logger.error(f"Outlet {outlet_slug} not found")
        return
    outlet_id = outlet_id[0]

    session = requests.Session()
    session.headers.update(HEADERS)

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    for year in range(start_year, end_year + 1):
        for month in range(1, 13):
            for path in base_paths:
                url = f"https://{domain}{path}"

                # Get snapshot
                snapshot_url, timestamp = get_wayback_snapshot(url, year, month, session)
                if not snapshot_url:
                    continue

                stats["found"] += 1

                # Check if we already have this article
                if article_exists(conn, url, outlet_id):
                    stats["dup"] += 1
                    continue

                # Fetch snapshot
                try:
                    time.sleep(3)  # Rate limit
                    resp = session.get(snapshot_url, timeout=30)
                    if resp.status_code != 200:
                        stats["err"] += 1
                        continue

                    extracted = extract_article(resp.text, url)
                    if not extracted:
                        stats["err"] += 1
                        continue

                    date_str = f"{year}-{month:02d}-15"

                    article_data = {
                        "canonical_url": url, "outlet_id": outlet_id,
                        "title": extracted.get("title"), "author": extracted.get("author"),
                        "published_date": extracted.get("published_date") or date_str,
                        "published_date_precision": "day",
                        "article_type": extracted.get("article_type", "news"),
                        "body_text": extracted.get("body_text"), "body_html": resp.text,
                        "language": extracted.get("language", "en"),
                        "source_type": "wayback", "wayback_timestamp": timestamp,
                    }

                    aid = insert_article(conn, article_data)
                    if aid:
                        stats["new"] += 1
                        if stats["new"] % 20 == 0:
                            logger.info(f"[Wayback/{outlet_slug}] Progress: {stats['new']} new articles")
                    else:
                        stats["dup"] += 1

                except Exception as e:
                    stats["err"] += 1
                    logger.debug(f"Wayback fetch error: {e}")

    logger.info(f"[Wayback/{outlet_slug}] Complete: {stats}")
    return stats


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":
    conn = get_db()

    # Define paths to check for each outlet
    outlet_paths = {
        "toi": [
            "/india", "/world", "/business", "/sports", "/opinion",
            "/elections", "/city", "/environment"
        ],
        "the_hindu": [
            "/news", "/opinion", "/editorial", "/international", "/business",
            "/sport", "/society", "/sci-tech"
        ],
        "indian_express": [
            "/article/india", "/article/world", "/article/opinion",
            "/article/business", "/article/sports"
        ],
        "ndtv": [
            "/india-news", "/world-news", "/business", "/sports",
            "/opinion", "/science"
        ],
        "hindustan_times": [
            "/india-news", "/world-news", "/business", "/opinion",
            "/sports", "/education"
        ],
        "economic_times": [
            "/economy", "/industry", "/markets", "/news", "/opinion"
        ],
    }

    # Run for all outlets or specific one
    target = sys.argv[1] if len(sys.argv) > 1 else "all"
    start_year = int(sys.argv[2]) if len(sys.argv) > 2 else 1999
    end_year = int(sys.argv[3]) if len(sys.argv) > 3 else 2005

    if target == "all":
        for outlet_slug, paths in outlet_paths.items():
            domain = conn.execute("SELECT base_url FROM outlets WHERE slug = ?", (outlet_slug,)).fetchone()
            if domain:
                domain = domain[0].replace("https://", "").replace("http://", "").rstrip("/")
                scrape_wayback_for_outlet(conn, outlet_slug, domain, paths, start_year, end_year)
    else:
        if target in outlet_paths:
            domain = conn.execute("SELECT base_url FROM outlets WHERE slug = ?", (target,)).fetchone()
            if domain:
                domain = domain[0].replace("https://", "").replace("http://", "").rstrip("/")
                scrape_wayback_for_outlet(conn, target, domain, outlet_paths[target], start_year, end_year)

    # Print stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_outlet = conn.execute(
        """SELECT o.slug, COUNT(a.article_id) as cnt
           FROM outlets o LEFT JOIN articles a ON o.outlet_id = a.outlet_id
           GROUP BY o.outlet_id ORDER BY cnt DESC"""
    ).fetchall()
    by_year = conn.execute(
        """SELECT SUBSTR(published_date, 1, 4) as year, COUNT(*) as cnt
           FROM articles WHERE year IS NOT NULL
           GROUP BY year ORDER BY year"""
    ).fetchall()
    logger.info(f"Total articles in DB: {total}")
    for row in by_outlet:
        if row[1] > 0:
            logger.info(f"  {row[0]}: {row[1]}")
    logger.info("By year:")
    for row in by_year:
        logger.info(f"  {row[0]}: {row[1]}")
    conn.close()
