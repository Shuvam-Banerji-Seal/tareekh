"""Scrape Indian Express articles (2005-2026) into news.db."""

import sys
import time
import logging
import sqlite3
import hashlib
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "data" / "news.db"
OUTLET_SLUG = "indian_express"
OUTLET_ID = 3

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

BASE_URL = "https://indianexpress.com"

SECTIONS = [
    "/section/india/",
    "/section/politics/",
    "/section/explained/",
    "/section/opinion/",
    "/section/business/",
    "/section/sports/",
    "/section/technology/",
    "/section/education/",
    "/section/cities/",
    "/section/world/",
]


def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def compute_hash(text: str) -> str:
    normalized = " ".join(text.lower().split())
    return hashlib.sha256(normalized.encode()).hexdigest()


def article_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, OUTLET_ID),
    ).fetchone()
    return row is not None


def hash_exists(conn, content_hash):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE content_hash = ?", (content_hash,)
    ).fetchone()
    return row is not None


def insert_article(conn, article):
    if article_exists(conn, article["canonical_url"]):
        return None
    body = article.get("body_text", "")
    if body:
        content_hash = compute_hash(body)
        if hash_exists(conn, content_hash):
            return None
        word_count = len(body.split())
    else:
        content_hash = None
        word_count = 0

    now = datetime.utcnow().isoformat()
    try:
        cursor = conn.execute(
            """INSERT INTO articles
               (canonical_url, content_hash, outlet_id, published_date,
                published_date_precision, title, author, section,
                article_type, body_text, body_html, source_type,
                collection_date, language, word_count, is_complete)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                article["canonical_url"],
                content_hash,
                OUTLET_ID,
                article.get("published_date"),
                article.get("published_date_precision", "day"),
                article.get("title"),
                article.get("author"),
                article.get("section"),
                article.get("article_type", "news"),
                body,
                article.get("body_html"),
                "direct_scrape",
                now,
                article.get("language", "en"),
                word_count,
                1 if word_count >= 100 else 0,
            ),
        )
        conn.commit()
        return cursor.lastrowid
    except sqlite3.IntegrityError:
        return None


def extract_article(html, url):
    """Extract article fields from HTML using trafilatura + BeautifulSoup."""
    result = {}

    metadata = trafilatura.extract(
        html,
        output_format="json",
        url=url,
        include_comments=False,
        include_tables=True,
        include_links=False,
    )
    if metadata:
        try:
            import json
            meta = json.loads(metadata)
            result["title"] = meta.get("title")
            result["author"] = meta.get("author")
            result["published_date"] = meta.get("date")
            result["body_text"] = meta.get("text")
        except (json.JSONDecodeError, TypeError):
            pass

    if not result.get("body_text"):
        result["body_text"] = trafilatura.extract(
            html,
            include_comments=False,
            include_tables=True,
            include_links=False,
            url=url,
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
        for meta_name in ["author", "article:author"]:
            meta = soup.find("meta", attrs={"name": meta_name}) or soup.find(
                "meta", property=meta_name
            )
            if meta and meta.get("content"):
                result["author"] = meta["content"].strip()
                break
        if not result.get("author"):
            author_tag = soup.find("span", class_=re.compile(r"author|byline", re.I))
            if author_tag:
                result["author"] = author_tag.get_text(strip=True)

    if not result.get("published_date"):
        for meta_name in ["article:published_time", "datePublished"]:
            meta = soup.find("meta", property=meta_name) or soup.find(
                "meta", attrs={"name": meta_name}
            )
            if meta and meta.get("content"):
                result["published_date"] = meta["content"][:10]
                break

    if "/opinion" in url or "/editorial" in url:
        result["article_type"] = "opinion"
    elif "/explained" in url:
        result["article_type"] = "analysis"
    else:
        result["article_type"] = "news"

    result["body_html"] = html
    return result


def get_article_links(session, section_url):
    """Get article links from a section listing page."""
    links = set()
    try:
        resp = session.get(section_url, timeout=30)
        if resp.status_code != 200:
            logger.warning(f"  HTTP {resp.status_code} for {section_url}")
            return links
        soup = BeautifulSoup(resp.text, "lxml")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            full_url = urljoin(BASE_URL, href)
            # Indian Express article URLs contain /article/ and end with a numeric ID
            if "/article/" in full_url and re.search(r"\d+/?$", full_url):
                links.add(full_url)
        logger.info(f"  Found {len(links)} article links on {section_url}")
    except Exception as e:
        logger.warning(f"  Error fetching {section_url}: {e}")
    return links


def scrape_section(session, conn, section_path, max_pages=500):
    """Scrape all pages of a section, returning count of new articles."""
    new_count = 0
    for page in range(1, max_pages + 1):
        if page == 1:
            url = f"{BASE_URL}{section_path}"
        else:
            url = f"{BASE_URL}{section_path}page/{page}/"

        logger.info(f"Fetching {url}")
        links = get_article_links(session, url)

        if not links:
            logger.info(f"  No links found at page {page}, stopping section.")
            break

        skipped = 0
        for article_url in sorted(links):
            if article_exists(conn, article_url):
                skipped += 1
                continue

            try:
                time.sleep(3)
                resp = session.get(article_url, timeout=30)
                if resp.status_code != 200:
                    continue

                extracted = extract_article(resp.text, article_url)
                if not extracted:
                    continue

                extracted["canonical_url"] = article_url
                section_name = section_path.strip("/").split("/")[-1]
                extracted["section"] = section_name

                aid = insert_article(conn, extracted)
                if aid:
                    new_count += 1
                    if new_count % 50 == 0:
                        logger.info(f"  [{section_path}] {new_count} new articles so far")
            except Exception as e:
                logger.debug(f"Error scraping {article_url}: {e}")

        logger.info(f"  Page {page}: {len(links)} links, {skipped} already in DB, {new_count} total new so far")
        time.sleep(2)  # Brief pause between listing pages

    return new_count


def main():
    conn = get_db()

    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0
    for section_path in SECTIONS:
        logger.info(f"=== Scraping section: {section_path} ===")
        count = scrape_section(session, conn, section_path)
        total_new += count
        logger.info(f"  Section {section_path}: {count} new articles")

    # Report final stats
    total = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)
    ).fetchone()[0]
    logger.info(f"=== DONE: {total_new} new articles scraped ===")
    logger.info(f"Total Indian Express articles in DB: {total}")
    conn.close()


if __name__ == "__main__":
    main()
