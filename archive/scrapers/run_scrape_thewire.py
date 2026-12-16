#!/usr/bin/env python3
"""Scrape The Wire articles into the database."""

import sqlite3
import time
import logging
import hashlib
import json
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
OUTLET_SLUG = "the_wire"
BASE_URL = "https://thewire.in"
SECTIONS = ["/politics", "/external-affairs", "/science", "/health", "/communalism", "/ caste", "/gender"]
RATE_LIMIT = 3
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (OUTLET_SLUG,)).fetchone()
    if not row:
        raise ValueError(f"Outlet '{OUTLET_SLUG}' not found")
    return row[0]


def article_exists(conn, url, outlet_id):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, outlet_id)).fetchone() is not None


def compute_hash(text):
    return hashlib.sha256(" ".join(text.split()).lower().encode()).hexdigest()


def hash_exists(conn, h):
    return conn.execute("SELECT 1 FROM articles WHERE content_hash = ?", (h,)).fetchone() is not None


def extract_metadata(html, url):
    result = {}
    metadata = trafilatura.extract(html, output_format="json", url=url, include_comments=False, include_tables=True, include_links=False)
    if metadata:
        try:
            meta = json.loads(metadata)
            result["title"] = meta.get("title")
            result["author"] = meta.get("author")
            result["published_date"] = meta.get("date")
            result["body_text"] = meta.get("text")
        except (json.JSONDecodeError, TypeError):
            pass

    if not result.get("body_text") or len(result["body_text"]) < 100:
        plain = trafilatura.extract(html, include_comments=False, include_tables=True, include_links=False, url=url)
        if plain and len(plain) >= 100:
            result["body_text"] = plain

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
        for mn in ["author", "article:author"]:
            m = soup.find("meta", attrs={"name": mn}) or soup.find("meta", property=mn)
            if m and m.get("content"):
                result["author"] = m["content"].strip()
                break

    if not result.get("published_date"):
        soup = BeautifulSoup(html, "lxml")
        for mn in ["article:published_time", "datePublished"]:
            m = soup.find("meta", property=mn) or soup.find("meta", attrs={"name": mn})
            if m and m.get("content"):
                result["published_date"] = m["content"][:10]
                break

    result["article_type"] = "opinion" if "/opinion" in url else "news"
    try:
        from langdetect import detect
        result["language"] = detect(result["body_text"][:1000])
    except Exception:
        result["language"] = "en"

    return result


def get_links_from_page(session, page_url):
    links = set()
    try:
        resp = session.get(page_url, headers=HEADERS, timeout=30)
        if resp.status_code != 200:
            return links
        soup = BeautifulSoup(resp.text, "lxml")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            full = urljoin(BASE_URL, href)
            if "/article/" in full or "/feature/" in full:
                if "thewire.in" in full:
                    clean = full.split("?")[0].split("#")[0]
                    links.add(clean)
    except Exception as e:
        logger.warning(f"Error fetching {page_url}: {e}")
    return links


def scrape_section(session, conn, outlet_id, section, stats):
    for page in range(1, 51):
        page_url = f"{BASE_URL}{section}/page/{page}" if page > 1 else f"{BASE_URL}{section}"
        time.sleep(RATE_LIMIT)
        links = get_links_from_page(session, page_url)
        if not links:
            break

        for link in links:
            if article_exists(conn, link, outlet_id):
                stats["dup"] += 1
                continue

            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(link, headers=HEADERS, timeout=30)
                if resp.status_code != 200:
                    stats["err"] += 1
                    continue

                extracted = extract_metadata(resp.text, link)
                if not extracted:
                    stats["err"] += 1
                    continue

                body = extracted["body_text"]
                ch = compute_hash(body)
                if hash_exists(conn, ch):
                    stats["dup"] += 1
                    continue

                cursor = conn.execute(
                    """INSERT INTO articles (canonical_url, content_hash, outlet_id, published_date,
                    published_date_precision, title, author, section, article_type, body_text,
                    body_html, source_type, collection_date, language, word_count, is_complete)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (link, ch, outlet_id, extracted.get("published_date"), "day",
                     extracted.get("title"), extracted.get("author"), section.lstrip("/"),
                     extracted.get("article_type", "news"), body, resp.text,
                     "direct_scrape", datetime.now().isoformat(), extracted.get("language", "en"),
                     len(body.split()), 1)
                )
                conn.commit()
                stats["new"] += 1
                if stats["new"] % 10 == 0:
                    logger.info(f"[{section}] #{stats['new']}: {extracted.get('title', '')[:60]}")
            except Exception as e:
                stats["err"] += 1
                logger.warning(f"Error: {link[:60]}: {e}")


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    outlet_id = get_outlet_id(conn)
    logger.info(f"Outlet ID: {outlet_id}")

    session = requests.Session()
    stats = {"new": 0, "dup": 0, "err": 0}

    for section in SECTIONS:
        logger.info(f"Scraping: {section}")
        scrape_section(session, conn, outlet_id, section, stats)

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"\n=== RESULTS ===")
    logger.info(f"New: {stats['new']} | Dup: {stats['dup']} | Err: {stats['err']} | Total in DB: {total}")
    conn.close()


if __name__ == "__main__":
    main()
