"""Scrape historical Indian newspaper articles from Wayback Machine.

Targets dormant/archived newspaper content from pre-2010 that is no longer
available on live websites. Uses the Wayback Machine CDX API to find
archived snapshots and extracts full article text.
"""

import sqlite3
import re
import time
import json
import hashlib
import logging
import os
from datetime import datetime
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("data/logs/wayback_archives.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
WAYBACK_CDX = "https://web.archive.org/cdx/search/cdx"
WAYBACK_BASE = "https://web.archive.org"
RATE_LIMIT = 3.0  # Be respectful to archive.org
MIN_BODY_LEN = 500

HEADERS = {
    "User-Agent": "IndianNewsResearch/1.0 (Academic research on Indian media history)",
    "Accept": "text/html,application/xhtml+xml",
}

# Domains to search on Wayback Machine
WAYBACK_TARGETS = [
    # Major English dailies (pre-2010 archives)
    {"domain": "timesofindia.indiatimes.com", "slug": "toi", "name": "Times of India",
     "outlet_id": 1, "years": range(1998, 2010)},
    {"domain": "www.thehindu.com", "slug": "the_hindu", "name": "The Hindu",
     "outlet_id": 2, "years": range(2000, 2010)},
    {"domain": "indianexpress.com", "slug": "indian_express", "name": "Indian Express",
     "outlet_id": 3, "years": range(2000, 2010)},
    {"domain": "www.hindustantimes.com", "slug": "hindustan_times", "name": "Hindustan Times",
     "outlet_id": 4, "years": range(2000, 2010)},
    {"domain": "economictimes.indiatimes.com", "slug": "economic_times", "name": "Economic Times",
     "outlet_id": 5, "years": range(2000, 2010)},
    {"domain": "www.ndtv.com", "slug": "ndtv", "name": "NDTV",
     "outlet_id": 7, "years": range(2000, 2010)},
    {"domain": "www.rediff.com", "slug": "rediff", "name": "Rediff",
     "outlet_id": None, "years": range(1998, 2010)},
    {"domain": "www.sify.com", "slug": "sify", "name": "Sify News",
     "outlet_id": None, "years": range(2000, 2010)},
    {"domain": "www.dnaindia.com", "slug": "dna", "name": "DNA",
     "outlet_id": None, "years": range(2005, 2010)},
    {"domain": "www.millenniumpost.in", "slug": "millennium_post", "name": "Millennium Post",
     "outlet_id": None, "years": range(2008, 2010)},
    {"domain": "www.deccanherald.com", "slug": "deccan_herald", "name": "Deccan Herald",
     "outlet_id": None, "years": range(2000, 2010)},
    {"domain": "www.telegraphindia.com", "slug": "the_telegraph", "name": "The Telegraph",
     "outlet_id": None, "years": range(2002, 2010)},
    {"domain": "www.asianage.com", "slug": "asian_age", "name": "The Asian Age",
     "outlet_id": None, "years": range(2001, 2010)},
    {"domain": "www.tribuneindia.com", "slug": "the_tribune", "name": "The Tribune",
     "outlet_id": None, "years": range(2000, 2010)},
    {"domain": "www.dailypioneer.com", "slug": "the_pioneer", "name": "The Pioneer",
     "outlet_id": None, "years": range(2003, 2010)},
    # News portals
    {"domain": "www.outlookindia.com", "slug": "outlook", "name": "Outlook",
     "outlet_id": None, "years": range(2000, 2010)},
    {"domain": "www.tehelka.com", "slug": "tehelka", "name": "Tehelka",
     "outlet_id": None, "years": range(2003, 2010)},
    {"domain": "www.frontline.in", "slug": "frontline", "name": "Frontline",
     "outlet_id": None, "years": range(2000, 2010)},
    # Hindi newspapers
    {"domain": "www.amarujala.com", "slug": "amar_ujala", "name": "Amar Ujala",
     "outlet_id": None, "years": range(2004, 2010)},
    {"domain": "www.jagran.com", "slug": "dainik_jagran", "name": "Dainik Jagran",
     "outlet_id": None, "years": range(2004, 2010)},
    {"domain": "www.punjabkesari.in", "slug": "punjab_kesari", "name": "Punjab Kesari",
     "outlet_id": None, "years": range(2005, 2010)},
    # Regional
    {"domain": "www.lokmat.com", "slug": "lokmat", "name": "Lokmat",
     "outlet_id": None, "years": range(2005, 2010)},
    {"domain": "www.mathrubhumi.com", "slug": "mathrubhumi", "name": "Mathrubhumi",
     "outlet_id": None, "years": range(2005, 2010)},
    {"domain": "www.dinamalar.com", "slug": "dinamalar", "name": "Dinamalar",
     "outlet_id": None, "years": range(2003, 2010)},
    {"domain": "www.eenadu.net", "slug": "eenadu", "name": "Eenadu",
     "outlet_id": None, "years": range(2003, 2010)},
    {"domain": "www.prajavani.net", "slug": "prajavani", "name": "Prajavani",
     "outlet_id": None, "years": range(2004, 2010)},
]

# Sections/paths to look for articles
SECTION_PATHS = [
    "/news", "/news/national", "/news/international", "/news/world",
    "/news/politics", "/news/business", "/news/sports",
    "/india", "/world", "/politics", "/business", "/sports",
    "/opinion", "/editorial", "/columns",
    "/national", "/international",
]


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch_page(session, url, retries=2):
    for attempt in range(retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=60, allow_redirects=True)
            if resp.status_code == 200:
                return resp
        except Exception as e:
            logger.debug(f"Attempt {attempt+1} failed: {e}")
            time.sleep(2)
    return None


def ensure_outlet(conn, target):
    """Ensure outlet exists, return outlet_id."""
    if target["outlet_id"]:
        # Verify it exists
        row = conn.execute(
            "SELECT outlet_id FROM outlets WHERE outlet_id = ?",
            (target["outlet_id"],)
        ).fetchone()
        if row:
            return row[0]

    # Check by slug
    row = conn.execute(
        "SELECT outlet_id FROM outlets WHERE slug = ?", (target["slug"],)
    ).fetchone()
    if row:
        target["outlet_id"] = row[0]
        return row[0]

    # Create new outlet
    try:
        cur = conn.execute(
            """INSERT INTO outlets (name, slug, type, language, city, owner_group, base_url)
               VALUES (?, ?, 'print', 'en', '', '', ?)""",
            (target["name"], target["slug"], f"https://{target['domain']}")
        )
        conn.commit()
        target["outlet_id"] = cur.lastrowid
        return cur.lastrowid
    except Exception as e:
        logger.debug(f"Outlet insert error: {e}")
        return None


def article_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    return row is not None


def get_wayback_urls(session, domain, year, section_paths):
    """Query Wayback CDX API for archived URLs."""
    urls = []

    for section in section_paths:
        target_url = f"https://{domain}{section}/*"

        params = {
            "url": target_url,
            "from": f"{year}0101",
            "to": f"{year}1231",
            "output": "json",
            "limit": 100,
            "filter": "statuscode:200",
            "fl": "timestamp,original",
            "collapse": "urlkey",
        }

        try:
            time.sleep(RATE_LIMIT)
            resp = requests.get(WAYBACK_CDX, params=params, timeout=60, headers=HEADERS)
            if resp.status_code != 200:
                continue

            data = resp.json()
            if len(data) <= 1:  # Just header row
                continue

            for row in data[1:]:  # Skip header
                timestamp = row[0]
                original = row[1]

                # Build Wayback URL
                wayback_url = f"{WAYBACK_BASE}/web/{timestamp}/{original}"

                # Filter: only article-like URLs
                path = urlparse(original).path
                if path.count("/") < 2:
                    continue

                # Skip non-article paths
                skip = ["/tag/", "/category/", "/author/", "/page/", "/search",
                        "/login", "/register", "/rss", "/feed", "/gallery/",
                        "/video/", "/podcast/", "/static/", "/css/", "/js/",
                        "/images/", "/img/", "/wp-content/"]
                if any(s in path.lower() for s in skip):
                    continue

                urls.append({
                    "wayback_url": wayback_url,
                    "original_url": original,
                    "timestamp": timestamp,
                })

        except Exception as e:
            logger.debug(f"CDX error for {domain}{section} {year}: {e}")

    return urls


def extract_from_wayback(session, wayback_url):
    """Fetch Wayback snapshot and extract article data."""
    resp = fetch_page(session, wayback_url)
    if not resp:
        return None

    html = resp.text

    # Remove Wayback Machine toolbar/marker
    html = re.sub(r'<!-- BEGIN WAYBACK TOOLBAR INSERT -->.*?<!-- END WAYBACK TOOLBAR INSERT -->', '', html, flags=re.DOTALL)
    html = re.sub(r'<script[^>]*>.*?wbinfo.*?</script>', '', html, flags=re.DOTALL)

    # Extract body text
    body = trafilatura_extract(
        html,
        include_comments=False,
        include_tables=True,
        include_links=False,
        url=wayback_url
    )
    if not body or len(body) < MIN_BODY_LEN:
        return None

    # Extract metadata
    meta = extract_metadata(html, default_url=wayback_url)
    soup = BeautifulSoup(html, "lxml")

    # Title
    title = None
    if meta and meta.title:
        title = meta.title
    else:
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"]
        elif soup.find("h1"):
            title = soup.find("h1").get_text(strip=True)

    if not title or len(title) < 5:
        return None

    # Clean Wayback artifacts from title
    title = re.sub(r'\s*\|\s*The\s+.*$', '', title)
    title = re.sub(r'\s*-\s*The\s+.*$', '', title)

    # Author
    author = None
    if meta and meta.author:
        author = meta.author
    else:
        for meta_name in ["author", "article:author"]:
            tag = soup.find("meta", attrs={"name": meta_name})
            if tag and tag.get("content"):
                author = tag["content"]
                break

    # Date
    published_date = None
    if meta and meta.date:
        published_date = meta.date[:10]
    else:
        for meta_name in ["article:published_time", "datePublished", "date"]:
            tag = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if tag and tag.get("content"):
                published_date = tag["content"][:10]
                break

    # Language detection
    language = "en"
    try:
        from langdetect import detect
        language = detect(body[:1000])
    except:
        pass

    return {
        "title": title[:500],
        "author": author[:200] if author else None,
        "body_text": body,
        "published_date": published_date,
        "word_count": len(body.split()),
        "language": language,
        "article_type": "news",
    }


def insert_article(conn, data, outlet_id, original_url, wayback_timestamp):
    """Insert article into database."""
    if article_exists(conn, original_url):
        return None

    content_hash = hashlib.sha256(data["body_text"].encode("utf-8")).hexdigest()

    # Check for duplicate content
    row = conn.execute(
        "SELECT 1 FROM articles WHERE content_hash = ?", (content_hash,)
    ).fetchone()
    if row:
        return None

    try:
        cur = conn.execute(
            """INSERT INTO articles
               (canonical_url, content_hash, outlet_id, published_date, title, author,
                body_text, source_type, language, word_count, is_complete, article_type,
                published_date_precision, collection_date, wayback_timestamp)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'wayback', ?, ?, 1, ?, ?, ?, ?)""",
            (original_url, content_hash, outlet_id, data["published_date"],
             data["title"], data["author"], data["body_text"],
             data["language"], data["word_count"], data["article_type"],
             "day" if data["published_date"] else None,
             datetime.utcnow().isoformat(), wayback_timestamp)
        )
        conn.commit()
        return cur.lastrowid
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return None


def scrape_target(conn, session, target):
    """Scrape a single newspaper from Wayback Machine."""
    outlet_id = ensure_outlet(conn, target)
    if not outlet_id:
        logger.error(f"Could not create outlet for {target['name']}")
        return 0

    domain = target["domain"]
    total_new = 0

    for year in target["years"]:
        logger.info(f"[{target['name']}] Year {year}")

        urls = get_wayback_urls(session, domain, year, SECTION_PATHS)
        if not urls:
            continue

        logger.info(f"  Found {len(urls)} archived URLs for {year}")

        new_this_year = 0
        for entry in urls:
            if article_exists(conn, entry["original_url"]):
                continue

            data = extract_from_wayback(session, entry["wayback_url"])
            if not data:
                continue

            article_id = insert_article(
                conn, data, outlet_id,
                entry["original_url"], entry["timestamp"]
            )
            if article_id:
                new_this_year += 1
                total_new += 1

                if total_new % 10 == 0:
                    logger.info(f"  [{target['name']}] {total_new} total new articles")

        if new_this_year > 0:
            logger.info(f"  {target['name']} {year}: +{new_this_year} articles")

    return total_new


def main():
    conn = get_db()
    session = get_session()

    os.makedirs("data/logs", exist_ok=True)

    total_new = 0
    logger.info(f"Starting Wayback Machine archive scrape: {len(WAYBACK_TARGETS)} sources")

    for i, target in enumerate(WAYBACK_TARGETS):
        logger.info(f"\n{'='*60}")
        logger.info(f"[{i+1}/{len(WAYBACK_TARGETS)}] {target['name']} ({target['domain']})")
        logger.info(f"  Years: {min(target['years'])}-{max(target['years'])}")

        try:
            new = scrape_target(conn, session, target)
            total_new += new
            logger.info(f"[{target['name']}] Done: +{new} articles")
        except Exception as e:
            logger.error(f"[{target['name']}] FAILED: {e}")

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    wayback_count = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE source_type = 'wayback'"
    ).fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"WAYBACK ARCHIVE SCRAPE COMPLETE")
    logger.info(f"  New articles from Wayback: {total_new}")
    logger.info(f"  Total Wayback articles in DB: {wayback_count}")
    logger.info(f"  Total articles in DB: {total}")

    conn.close()


if __name__ == "__main__":
    main()
