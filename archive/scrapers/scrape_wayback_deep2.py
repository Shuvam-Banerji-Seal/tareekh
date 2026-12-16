"""Scrape historical Indian news articles from Wayback Machine CDX API."""

import sqlite3
import re
import time
import logging
import requests
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
CDX_API = "https://web.archive.org/cdx/search/cdx"
WAYBACK_FETCH = "https://web.archive.org/web/{timestamp}id_/{url}"
RATE_LIMIT = 3

DOMAINS = {
    "timesofindia.indiatimes.com/news/": "toi",
    "thehindu.com/": "the_hindu",
    "indianexpress.com/": "indian_express",
    "hindustantimes.com/": "hindustan_times",
    "ndtv.com/": "ndtv",
    "rediff.com/news/": "rediff",
    "sify.com/news/": "sify",
    "dnaindia.com/": "dna_india",
    "deccanherald.com/": "deccan_herald",
    "telegraphindia.com/": "the_telegraph",
    "tribuneindia.com/": "tribune",
    "outlookindia.com/": "outlook",
    "frontline.in/": "frontline",
    "tehelka.com/": "tehelka",
    "indiatoday.in/": "india_today",
}

YEARS = list(range(1996, 2011))

# Patterns to exclude (not articles)
SKIP_PATTERNS = [
    r"/(tag|category|author|page|search|login|register|subscribe|contact|about|privacy|terms|sitemap|rss|feed|xml|json|css|js|jpg|png|gif|ico|pdf|mp3|mp4|zip)",
    r"/\d{4}/?$",  # year-only pages
    r"/\d{4}/\d{2}/?$",  # month-only pages
]


def is_article_url(url):
    """Check if URL looks like an article (not homepage/section)."""
    url_lower = url.lower()
    for pat in SKIP_PATTERNS:
        if re.search(pat, url_lower):
            return False
    # Must have some path beyond domain
    parts = url.split("/")
    if len(parts) < 4:
        return False
    # Must have a slug-like segment
    last = parts[-1].split("?")[0].split("#")[0]
    if not last or len(last) < 5:
        return False
    return True


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    conn.execute(
        "INSERT OR IGNORE INTO outlets (name, slug, type, language) VALUES (?, ?, 'archive', 'en')",
        (slug.replace("_", " ").title(), slug)
    )
    conn.commit()
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def query_cdx(domain, year, session, retries=3):
    """Query CDX API for snapshots of a domain in a given year."""
    params = {
        "url": f"{domain}*",
        "output": "json",
        "from": f"{year}0101",
        "to": f"{year}1231",
        "filter": "statuscode:200",
        "limit": 100,
        "fl": "original,timestamp,statuscode",
    }
    for attempt in range(retries):
        try:
            resp = session.get(CDX_API, params=params, timeout=30)
            if resp.status_code == 200:
                lines = resp.json()
                if len(lines) > 1:  # First line is header
                    return lines[1:]  # Each is [original, timestamp, statuscode]
            elif resp.status_code == 503:
                wait = RATE_LIMIT * (2 ** attempt)
                logger.warning(f"CDX 503, waiting {wait}s")
                time.sleep(wait)
            else:
                logger.warning(f"CDX {resp.status_code} for {domain} {year}")
                return []
        except Exception as e:
            logger.warning(f"CDX error: {e}")
            time.sleep(RATE_LIMIT)
    return []


def fetch_wayback(url, timestamp, session, retries=3):
    """Fetch an archived page from Wayback Machine."""
    wb_url = WAYBACK_FETCH.format(timestamp=timestamp, url=url)
    for attempt in range(retries):
        try:
            resp = session.get(wb_url, timeout=30)
            if resp.status_code == 200:
                return resp.text
            elif resp.status_code == 503:
                wait = RATE_LIMIT * (2 ** attempt)
                time.sleep(wait)
            else:
                return None
        except Exception as e:
            logger.warning(f"Fetch error: {e}")
            time.sleep(RATE_LIMIT)
    return None


def extract_article(html, url):
    """Extract article content from HTML."""
    body = trafilatura_extract(html, include_comments=False, include_tables=True, url=url)
    if not body or len(body) < 500:
        return None

    # Extract date from URL
    date_match = re.search(r"/(\d{4})[/-](\d{2})[/-](\d{2})/", url)
    date = None
    if date_match:
        y, m, d = date_match.groups()
        if 1990 <= int(y) <= 2030:
            date = f"{y}-{m}-{d}"

    # Try to get title
    import trafilatura.metadata as meta
    try:
        metadata = meta.extract_metadata(html, default_url=url)
        title = metadata.title if metadata else None
        author = metadata.author if metadata else None
    except:
        title = None
        author = None

    return {
        "body_text": body,
        "title": title,
        "author": author,
        "published_date": date,
        "word_count": len(body.split()),
    }


def insert_article(conn, url, outlet_id, data):
    """Insert article into database."""
    try:
        conn.execute("""
            INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, title, author, published_date, body_text,
             source_type, language, word_count, is_complete, collection_date)
            VALUES (?, ?, ?, ?, ?, ?, 'wayback', 'en', ?, 1, datetime('now'))
        """, (
            url, outlet_id, data.get("title"), data.get("author"),
            data.get("published_date"), data["body_text"], data["word_count"]
        ))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Research)"
    })

    stats = {"found": 0, "new": 0, "skipped": 0, "errors": 0}

    for domain, slug in DOMAINS.items():
        outlet_id = get_outlet_id(conn, slug)
        if not outlet_id:
            logger.error(f"No outlet_id for {slug}")
            continue

        for year in YEARS:
            logger.info(f"=== {domain} {year} ===")
            snapshots = query_cdx(domain, year, session)
            logger.info(f"  Found {len(snapshots)} snapshots")

            for entry in snapshots:
                url = entry[0]
                timestamp = entry[1]

                if not is_article_url(url):
                    stats["skipped"] += 1
                    continue

                if url_exists(conn, url):
                    stats["skipped"] += 1
                    continue

                stats["found"] += 1
                time.sleep(RATE_LIMIT)

                html = fetch_wayback(url, timestamp, session)
                if not html:
                    stats["errors"] += 1
                    continue

                data = extract_article(html, url)
                if not data:
                    stats["errors"] += 1
                    continue

                if insert_article(conn, url, outlet_id, data):
                    stats["new"] += 1
                    if stats["new"] % 5 == 0:
                        logger.info(f"  Progress: {stats['new']} new articles")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {stats['new']} new articles. Total in DB: {total}")
    conn.close()


if __name__ == "__main__":
    main()
