"""Standalone scraper script for collecting articles from multiple sources.
Bypasses the CLI orchestrator issues and directly scrapes articles.
"""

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

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}


def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def compute_hash(text: str) -> str:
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
    """Insert article, return article_id or None."""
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
    article.setdefault("published_date_precision", "exact")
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
            f"INSERT INTO articles ({field_names}) VALUES ({placeholders})",
            values
        )
        conn.commit()
        return cursor.lastrowid
    except sqlite3.IntegrityError:
        return None


def extract_article(html, url):
    """Extract article content using trafilatura."""
    result = {}

    # trafilatura metadata extraction
    metadata = trafilatura.extract(
        html, output_format="json", url=url, include_comments=False,
        include_tables=True, include_links=False
    )

    if metadata:
        import json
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
        for meta_name in ["article:published_time", "datePublished", "publish-date"]:
            meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
            if meta and meta.get("content"):
                result["published_date"] = meta["content"][:10]
                break

    # Detect article type from URL
    if "/opinion" in url or "/editorial" in url or "/column" in url:
        result["article_type"] = "opinion"
    else:
        result["article_type"] = "news"

    # Language detection
    try:
        from langdetect import detect
        result["language"] = detect(result["body_text"][:1000])
    except Exception:
        result["language"] = "en"

    return result


def fetch(url, session, rate_limit=2.0):
    """Fetch URL with rate limiting."""
    time.sleep(rate_limit)
    try:
        resp = session.get(url, headers=HEADERS, timeout=30, allow_redirects=True)
        resp.raise_for_status()
        return resp.text
    except Exception as e:
        logger.debug(f"Failed to fetch {url}: {e}")
        return None


# ============================================================
# THE WIRE SCRAPER
# ============================================================

def scrape_the_wire(conn, start_page=1, max_pages=200):
    """Scrape The Wire via mobile site."""
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'the_wire'").fetchone()[0]
    session = requests.Session()

    sections = [
        "politics", "economy", "external-affairs", "science", "health",
        "environment", "gender", "caste", "media", "law", "education",
        "art-culture", "sports", "government", "communalism", "security",
        "business", "society", "culture", "world",
    ]

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    for section in sections:
        page = start_page
        stale = 0
        while page <= max_pages and stale < 3:
            url = f"https://m.thewire.in/{section}?page={page}"
            logger.info(f"[Wire] {section} page {page}")

            html = fetch(url, session, rate_limit=2.0)
            if not html:
                break

            soup = BeautifulSoup(html, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "/article/" in href:
                    full = href if href.startswith("http") else urljoin("https://m.thewire.in", href)
                    canonical = full.replace("m.thewire.in", "thewire.in")
                    if canonical not in links:
                        links.append(canonical)

            if not links:
                break

            found_new = False
            for link in links:
                stats["found"] += 1
                if article_exists(conn, link, outlet_id):
                    stats["dup"] += 1
                    continue

                # Fetch the article page (use mobile URL for fetching)
                mobile_link = link.replace("thewire.in", "m.thewire.in")
                article_html = fetch(mobile_link, session, rate_limit=2.0)
                if not article_html:
                    stats["err"] += 1
                    continue

                extracted = extract_article(article_html, link)
                if not extracted:
                    stats["err"] += 1
                    continue

                article_data = {
                    "canonical_url": link,
                    "outlet_id": outlet_id,
                    "title": extracted.get("title"),
                    "author": extracted.get("author"),
                    "published_date": extracted.get("published_date"),
                    "article_type": extracted.get("article_type", "news"),
                    "body_text": extracted.get("body_text"),
                    "body_html": article_html,
                    "language": extracted.get("language", "en"),
                    "source_type": "direct_scrape",
                }

                aid = insert_article(conn, article_data)
                if aid:
                    stats["new"] += 1
                    found_new = True
                    if stats["new"] % 50 == 0:
                        logger.info(f"[Wire] Progress: {stats['new']} new articles")
                else:
                    stats["dup"] += 1

            if not found_new:
                stale += 1
            else:
                stale = 0
            page += 1

    logger.info(f"[Wire] Complete: {stats}")
    return stats


# ============================================================
# NDTV SCRAPER
# ============================================================

def scrape_ndtv(conn, start_page=1, max_pages=200):
    """Scrape NDTV articles."""
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'ndtv'").fetchone()[0]
    session = requests.Session()

    sections = [
        "india", "world", "business", "science", "offbeat",
        "sports", "cities", "opinion", "education", "health",
    ]

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    for section in sections:
        page = start_page
        stale = 0
        while page <= max_pages and stale < 3:
            url = f"https://www.ndtv.com/{section}/page-{page}"
            logger.info(f"[NDTV] {section} page {page}")

            html = fetch(url, session, rate_limit=2.5)
            if not html:
                break

            soup = BeautifulSoup(html, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "ndtv.com" in href or href.startswith("/"):
                    full = urljoin("https://www.ndtv.com", href)
                    # NDTV article URLs have numeric IDs like /story-1234567 or -1234567
                    if re.search(r"-\d{5,}", full) and full not in links:
                        links.append(full)

            if not links:
                break

            found_new = False
            for link in links:
                stats["found"] += 1
                if article_exists(conn, link, outlet_id):
                    stats["dup"] += 1
                    continue

                article_html = fetch(link, session, rate_limit=2.5)
                if not article_html:
                    stats["err"] += 1
                    continue

                extracted = extract_article(article_html, link)
                if not extracted:
                    stats["err"] += 1
                    continue

                article_data = {
                    "canonical_url": link,
                    "outlet_id": outlet_id,
                    "title": extracted.get("title"),
                    "author": extracted.get("author"),
                    "published_date": extracted.get("published_date"),
                    "article_type": extracted.get("article_type", "news"),
                    "body_text": extracted.get("body_text"),
                    "body_html": article_html,
                    "language": extracted.get("language", "en"),
                    "source_type": "direct_scrape",
                }

                aid = insert_article(conn, article_data)
                if aid:
                    stats["new"] += 1
                    found_new = True
                    if stats["new"] % 50 == 0:
                        logger.info(f"[NDTV] Progress: {stats['new']} new articles")
                else:
                    stats["dup"] += 1

            if not found_new:
                stale += 1
            else:
                stale = 0
            page += 1

    logger.info(f"[NDTV] Complete: {stats}")
    return stats


# ============================================================
# SCROLL SCRAPER
# ============================================================

def scrape_scroll(conn, start_page=1, max_pages=200):
    """Scrape Scroll.in articles."""
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'scroll'").fetchone()[0]
    session = requests.Session()

    sections = [
        "politics", "economy", "technology", "environment",
        "culture", "sports", "national", "world",
    ]

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    for section in sections:
        page = start_page
        stale = 0
        while page <= max_pages and stale < 3:
            url = f"https://scroll.in/topic/{section}?page={page}"
            logger.info(f"[Scroll] {section} page {page}")

            html = fetch(url, session, rate_limit=2.0)
            if not html:
                break

            soup = BeautifulSoup(html, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "scroll.in/article/" in href or "scroll.in/long-reads/" in href:
                    full = href if href.startswith("http") else urljoin("https://scroll.in", href)
                    if full not in links:
                        links.append(full)

            if not links:
                break

            found_new = False
            for link in links:
                stats["found"] += 1
                if article_exists(conn, link, outlet_id):
                    stats["dup"] += 1
                    continue

                article_html = fetch(link, session, rate_limit=2.0)
                if not article_html:
                    stats["err"] += 1
                    continue

                extracted = extract_article(article_html, link)
                if not extracted:
                    stats["err"] += 1
                    continue

                article_data = {
                    "canonical_url": link,
                    "outlet_id": outlet_id,
                    "title": extracted.get("title"),
                    "author": extracted.get("author"),
                    "published_date": extracted.get("published_date"),
                    "article_type": extracted.get("article_type", "news"),
                    "body_text": extracted.get("body_text"),
                    "body_html": article_html,
                    "language": extracted.get("language", "en"),
                    "source_type": "direct_scrape",
                }

                aid = insert_article(conn, article_data)
                if aid:
                    stats["new"] += 1
                    found_new = True
                    if stats["new"] % 50 == 0:
                        logger.info(f"[Scroll] Progress: {stats['new']} new articles")
                else:
                    stats["dup"] += 1

            if not found_new:
                stale += 1
            else:
                stale = 0
            page += 1

    logger.info(f"[Scroll] Complete: {stats}")
    return stats


# ============================================================
# THE PRINT SCRAPER
# ============================================================

def scrape_the_print(conn, start_page=1, max_pages=200):
    """Scrape The Print articles."""
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'the_print'").fetchone()[0]
    session = requests.Session()

    sections = [
        "politics", "economy", "defence", "world", "science",
        "opinion", "india", "technology",
    ]

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    for section in sections:
        page = start_page
        stale = 0
        while page <= max_pages and stale < 3:
            url = f"https://theprint.in/{section}/page/{page}/"
            logger.info(f"[ThePrint] {section} page {page}")

            html = fetch(url, session, rate_limit=2.0)
            if not html:
                break

            soup = BeautifulSoup(html, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "theprint.in/" in href and re.search(r"/\d{4,}/", href):
                    full = href if href.startswith("http") else urljoin("https://theprint.in", href)
                    if full not in links:
                        links.append(full)

            if not links:
                break

            found_new = False
            for link in links:
                stats["found"] += 1
                if article_exists(conn, link, outlet_id):
                    stats["dup"] += 1
                    continue

                article_html = fetch(link, session, rate_limit=2.0)
                if not article_html:
                    stats["err"] += 1
                    continue

                extracted = extract_article(article_html, link)
                if not extracted:
                    stats["err"] += 1
                    continue

                article_data = {
                    "canonical_url": link,
                    "outlet_id": outlet_id,
                    "title": extracted.get("title"),
                    "author": extracted.get("author"),
                    "published_date": extracted.get("published_date"),
                    "article_type": extracted.get("article_type", "news"),
                    "body_text": extracted.get("body_text"),
                    "body_html": article_html,
                    "language": extracted.get("language", "en"),
                    "source_type": "direct_scrape",
                }

                aid = insert_article(conn, article_data)
                if aid:
                    stats["new"] += 1
                    found_new = True
                    if stats["new"] % 50 == 0:
                        logger.info(f"[ThePrint] Progress: {stats['new']} new articles")
                else:
                    stats["dup"] += 1

            if not found_new:
                stale += 1
            else:
                stale = 0
            page += 1

    logger.info(f"[ThePrint] Complete: {stats}")
    return stats


# ============================================================
# ALT NEWS SCRAPER
# ============================================================

def scrape_altnews(conn, start_page=1, max_pages=100):
    """Scrape Alt News articles."""
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'alt_news'").fetchone()[0]
    session = requests.Session()

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    page = start_page
    stale = 0
    while page <= max_pages and stale < 3:
        url = f"https://www.altnews.in/page/{page}/"
        logger.info(f"[AltNews] page {page}")

        html = fetch(url, session, rate_limit=2.0)
        if not html:
            break

        soup = BeautifulSoup(html, "lxml")
        links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "altnews.in/" in href and "page/" not in href and href.count("/") >= 4:
                full = href if href.startswith("http") else urljoin("https://www.altnews.in", href)
                if full not in links and "category" not in full and "tag" not in full:
                    links.append(full)

        if not links:
            break

        found_new = False
        for link in links:
            stats["found"] += 1
            if article_exists(conn, link, outlet_id):
                stats["dup"] += 1
                continue

            article_html = fetch(link, session, rate_limit=2.0)
            if not article_html:
                stats["err"] += 1
                continue

            extracted = extract_article(article_html, link)
            if not extracted:
                stats["err"] += 1
                continue

            article_data = {
                "canonical_url": link,
                "outlet_id": outlet_id,
                "title": extracted.get("title"),
                "author": extracted.get("author"),
                "published_date": extracted.get("published_date"),
                "article_type": "analysis",  # Alt News is fact-checking
                "body_text": extracted.get("body_text"),
                "body_html": article_html,
                "language": extracted.get("language", "en"),
                "source_type": "direct_scrape",
            }

            aid = insert_article(conn, article_data)
            if aid:
                stats["new"] += 1
                found_new = True
            else:
                stats["dup"] += 1

        if not found_new:
            stale += 1
        else:
            stale = 0
        page += 1

    logger.info(f"[AltNews] Complete: {stats}")
    return stats


# ============================================================
# INDIAN EXPRESS SCRAPER
# ============================================================

def scrape_indian_express(conn, start_page=1, max_pages=200):
    """Scrape Indian Express articles."""
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'indian_express'").fetchone()[0]
    session = requests.Session()

    sections = [
        "politics", "india", "world", "business", "technology",
        "opinion", "editorial", "explained", "sports",
    ]

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    for section in sections:
        page = start_page
        stale = 0
        while page <= max_pages and stale < 3:
            url = f"https://indianexpress.com/section/{section}/page/{page}/"
            logger.info(f"[IE] {section} page {page}")

            html = fetch(url, session, rate_limit=2.5)
            if not html:
                break

            soup = BeautifulSoup(html, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "indianexpress.com/article/" in href or "indianexpress.com/express-" in href:
                    full = href if href.startswith("http") else urljoin("https://indianexpress.com", href)
                    if full not in links:
                        links.append(full)

            if not links:
                break

            found_new = False
            for link in links:
                stats["found"] += 1
                if article_exists(conn, link, outlet_id):
                    stats["dup"] += 1
                    continue

                article_html = fetch(link, session, rate_limit=2.5)
                if not article_html:
                    stats["err"] += 1
                    continue

                extracted = extract_article(article_html, link)
                if not extracted:
                    stats["err"] += 1
                    continue

                article_data = {
                    "canonical_url": link,
                    "outlet_id": outlet_id,
                    "title": extracted.get("title"),
                    "author": extracted.get("author"),
                    "published_date": extracted.get("published_date"),
                    "article_type": extracted.get("article_type", "news"),
                    "body_text": extracted.get("body_text"),
                    "body_html": article_html,
                    "language": extracted.get("language", "en"),
                    "source_type": "direct_scrape",
                }

                aid = insert_article(conn, article_data)
                if aid:
                    stats["new"] += 1
                    found_new = True
                    if stats["new"] % 50 == 0:
                        logger.info(f"[IE] Progress: {stats['new']} new articles")
                else:
                    stats["dup"] += 1

            if not found_new:
                stale += 1
            else:
                stale = 0
            page += 1

    logger.info(f"[IE] Complete: {stats}")
    return stats


# ============================================================
# INDIA TODAY SCRAPER
# ============================================================

def scrape_india_today(conn, start_page=1, max_pages=200):
    """Scrape India Today articles."""
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'india_today'").fetchone()[0]
    session = requests.Session()

    sections = [
        "india", "world", "business", "science", "technology",
        "opinion", "politics", "environment",
    ]

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    for section in sections:
        page = start_page
        stale = 0
        while page <= max_pages and stale < 3:
            url = f"https://www.indiatoday.in/{section}/page/{page}"
            logger.info(f"[IndiaToday] {section} page {page}")

            html = fetch(url, session, rate_limit=2.5)
            if not html:
                break

            soup = BeautifulSoup(html, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "indiatoday.in/" in href and re.search(r"/story/", href) is None:
                    full = href if href.startswith("http") else urljoin("https://www.indiatoday.in", href)
                    if full not in links and full.count("/") >= 5:
                        links.append(full)

            if not links:
                break

            found_new = False
            for link in links:
                stats["found"] += 1
                if article_exists(conn, link, outlet_id):
                    stats["dup"] += 1
                    continue

                article_html = fetch(link, session, rate_limit=2.5)
                if not article_html:
                    stats["err"] += 1
                    continue

                extracted = extract_article(article_html, link)
                if not extracted:
                    stats["err"] += 1
                    continue

                article_data = {
                    "canonical_url": link,
                    "outlet_id": outlet_id,
                    "title": extracted.get("title"),
                    "author": extracted.get("author"),
                    "published_date": extracted.get("published_date"),
                    "article_type": extracted.get("article_type", "news"),
                    "body_text": extracted.get("body_text"),
                    "body_html": article_html,
                    "language": extracted.get("language", "en"),
                    "source_type": "direct_scrape",
                }

                aid = insert_article(conn, article_data)
                if aid:
                    stats["new"] += 1
                    found_new = True
                else:
                    stats["dup"] += 1

            if not found_new:
                stale += 1
            else:
                stale = 0
            page += 1

    logger.info(f"[IndiaToday] Complete: {stats}")
    return stats


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":
    conn = get_db()

    target = sys.argv[1] if len(sys.argv) > 1 else "all"

    if target == "wire" or target == "all":
        scrape_the_wire(conn)

    if target == "ndtv" or target == "all":
        scrape_ndtv(conn)

    if target == "scroll" or target == "all":
        scrape_scroll(conn)

    if target == "theprint" or target == "all":
        scrape_the_print(conn)

    if target == "altnews" or target == "all":
        scrape_altnews(conn)

    if target == "ie" or target == "all":
        scrape_indian_express(conn)

    if target == "indiatoday" or target == "all":
        scrape_india_today(conn)

    # Print final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_outlet = conn.execute(
        """SELECT o.slug, COUNT(a.article_id) as cnt
           FROM outlets o LEFT JOIN articles a ON o.outlet_id = a.outlet_id
           GROUP BY o.outlet_id ORDER BY cnt DESC"""
    ).fetchall()
    logger.info(f"Total articles in DB: {total}")
    for row in by_outlet:
        if row[1] > 0:
            logger.info(f"  {row[0]}: {row[1]}")

    conn.close()
