"""CDX-based scraper for 2019 Indian news articles across 18 domains.

Uses Wayback Machine CDX API to discover URLs, then fetches and extracts
article content. Targets 3000+ total articles for 2019.
"""

import json
import sqlite3
import time
import logging
import os
import sys
import re
from urllib.parse import urlparse

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard, enqueue_batch_to_shard

LOG_DIR = "/home/shuvam/codes/indian_news/data/logs"
os.makedirs(LOG_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(f"{LOG_DIR}/scrape_2019_cdx.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
SHARD_ID = 23
RATE_LIMIT = 2.0
MIN_BODY = 150
CDX_LIMIT = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}

# Domain -> list of URL prefixes to query for article pages
DOMAIN_QUERIES = {
    "www.thehindu.com": [
        "www.thehindu.com/news/",
        "www.thehindu.com/business/",
        "www.thehindu.com/sport/",
        "www.thehindu.com/sci-tech/",
        "www.thehindu.com/opinion/",
    ],
    "indianexpress.com": [
        "indianexpress.com/india/",
        "indianexpress.com/explained/",
        "indianexpress.com/opinion/",
        "indianexpress.com/business/",
    ],
    "www.hindustantimes.com": [
        "www.hindustantimes.com/india-news/",
        "www.hindustantimes.com/world-news/",
        "www.hindustantimes.com/business/",
        "www.hindustantimes.com/analysis/",
    ],
    "ndtv.com": [
        "www.ndtv.com/india-news/",
        "www.ndtv.com/business/",
        "www.ndtv.com/india/",
        "www.ndtv.com/health/",
    ],
    "timesofindia.indiatimes.com": [
        "timesofindia.indiatimes.com/india/",
        "timesofindia.indiatimes.com/world/",
        "timesofindia.indiatimes.com/business/",
        "timesofindia.indiatimes.com/city/",
    ],
    "economictimes.indiatimes.com": [
        "economictimes.indiatimes.com/news/",
        "economictimes.indiatimes.com/markets/",
    ],
    "www.livemint.com": [
        "www.livemint.com/news/",
        "www.livemint.com/industry/",
        "www.livemint.com/politics/",
    ],
    "www.moneycontrol.com": [
        "www.moneycontrol.com/news/",
    ],
    "thewire.in": [
        "thewire.in/politics/",
        "thewire.in/government/",
        "thewire.in/external-affairs/",
        "thewire.in/rights/",
        "thewire.in/science/",
        "thewire.in/health/",
    ],
    "scroll.in": [
        "scroll.in/article/",
    ],
    "theprint.in": [
        "theprint.in/politics/",
        "theprint.in/governance/",
        "theprint.in/india/",
        "theprint.in/opinion/",
    ],
    "www.thequint.com": [
        "www.thequint.com/news/",
        "www.thequint.com/politics/",
        "www.thequint.com/india/",
        "www.thequint.com/explainers/",
    ],
    "www.deccanherald.com": [
        "www.deccanherald.com/national/",
        "www.deccanherald.com/business/",
        "www.deccanherald.com/sport/",
        "www.deccanherald.com/opinion/",
    ],
    "www.tribuneindia.com": [
        "www.tribuneindia.com/news/",
        "www.tribuneindia.com/business/",
    ],
    "indiatoday.in": [
        "indiatoday.in/india/",
        "indiatoday.in/world/",
        "indiatoday.in/business/",
    ],
    "www.outlookindia.com": [
        "www.outlookindia.com/national/",
        "www.outlookindia.com/business/",
        "www.outlookindia.com/website/story/",
    ],
    "rediff.com": [
        "news.rediff.com/",
        "www.rediff.com/business/",
    ],
    "www.altnews.in": [
        "www.altnews.in/",
    ],
}

DOMAIN_SLUGS = {
    "timesofindia.indiatimes.com": "toi",
    "www.thehindu.com": "the_hindu",
    "indianexpress.com": "indian_express",
    "www.hindustantimes.com": "hindustan_times",
    "ndtv.com": "ndtv",
    "rediff.com": "rediff",
    "www.outlookindia.com": "outlook",
    "indiatoday.in": "india_today",
    "www.deccanherald.com": "deccan_herald",
    "www.tribuneindia.com": "the_tribune",
    "economictimes.indiatimes.com": "economic_times",
    "www.livemint.com": "livemint",
    "www.moneycontrol.com": "moneycontrol",
    "thewire.in": "the_wire",
    "scroll.in": "scroll",
    "theprint.in": "the_print",
    "www.thequint.com": "the_quint",
    "www.altnews.in": "alt_news",
}

SKIP_PATTERNS = [
    "/category/", "/tag/", "/author/", "/page/", "/search",
    "/about", "/contact", "/privacy", "/terms", "/disclaimer",
    "/advertise", "/careers", "/jobs", "/login", "/signup",
    "/subscribe", "/newsletter", "/rss", "/feed",
    "/wp-content/", "/wp-includes/", "/wp-admin/",
    "/static/", "/assets/", "/images/", "/css/", "/js/",
    ".jpg", ".png", ".gif", ".css", ".js", ".xml", ".json",
    "/video/", "/gallery/", "/photos/", "/podcast/",
    "/sitemap", "/post-sitemap",
]


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-64000")
    return conn


def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def slug_for_domain(domain):
    if domain in DOMAIN_SLUGS:
        return DOMAIN_SLUGS[domain]
    return domain.replace("www.", "").replace(".", "_").replace("indiatimes_com", "toi")


def is_article_url(url):
    url_lower = url.lower()
    for pattern in SKIP_PATTERNS:
        if pattern in url_lower:
            return False
    path = urlparse(url).path
    parts = [p for p in path.split("/") if p]
    if len(parts) < 2:
        return False
    if any(p in url_lower for p in ["index.html", "index.php", "default.aspx"]):
        return False
    return True


def fetch_cdx_urls(session, prefix):
    """Fetch article URLs from CDX API for a URL prefix."""
    cdx_url = (
        f"http://web.archive.org/cdx/search/cdx"
        f"?url={prefix}*"
        f"&output=json"
        f"&from=20190101&to=20191231"
        f"&filter=statuscode:200"
        f"&filter=mimetype:text/html"
        f"&limit={CDX_LIMIT}"
        f"&collapse=urlkey"
    )
    try:
        resp = session.get(cdx_url, timeout=120)
        if resp.status_code != 200:
            return []

        data = resp.json()
        if len(data) < 2:
            return []

        urls = []
        for row in data[1:]:
            original_url = row[2]
            if is_article_url(original_url):
                urls.append(original_url)

        return urls

    except Exception as e:
        logger.warning(f"  CDX error for {prefix}: {e}")
        return []


def extract_article(session, url, domain):
    """Fetch URL from Wayback Machine and extract content."""
    wb_url = f"https://web.archive.org/web/2019/{url}"
    try:
        resp = session.get(wb_url, timeout=30, allow_redirects=True)
        if resp.status_code != 200:
            return None

        html = resp.text

        # Remove Wayback toolbar
        html = re.sub(
            r'<!-- BEGIN WAYBACK TOOLBAR INSERT -->.*?<!-- END WAYBACK TOOLBAR INSERT -->',
            '', html, flags=re.DOTALL
        )

        body = trafilatura_extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )
        if not body or len(body) < MIN_BODY:
            return None

        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        pub_date = meta.date if meta and meta.date else ""

        # Fix date
        if pub_date and not pub_date.startswith("2019"):
            date_match = re.search(r'2019[/-](\d{2})[/-](\d{2})', url)
            if date_match:
                pub_date = f"2019-{date_match.group(1)}-{date_match.group(2)}"
            else:
                pub_date = "2019-01-01"
        elif not pub_date:
            date_match = re.search(r'2019[/-](\d{2})[/-](\d{2})', url)
            if date_match:
                pub_date = f"2019-{date_match.group(1)}-{date_match.group(2)}"
            else:
                pub_date = "2019-01-01"

        return {
            "title": title,
            "body_text": body,
            "author": author,
            "published_date": pub_date,
            "word_count": len(body.split()),
        }

    except Exception:
        return None


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    c2019_start = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2019%'").fetchone()[0]
    total_start = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info("=" * 70)
    logger.info("CDX SCRAPER 2019 starting")
    logger.info(f"  Current 2019 articles: {c2019_start}")
    logger.info(f"  Total articles: {total_start}")
    logger.info(f"  Target gap: {3000 - c2019_start}+ more articles")
    logger.info(f"  Domains: {len(DOMAIN_QUERIES)}")
    logger.info("=" * 70)

    # Phase 1: Collect all CDX URLs
    logger.info("\n── Phase 1: CDX URL collection ──")
    all_urls = {}  # domain -> set of URLs (deduped)
    query_count = 0

    for domain, prefixes in DOMAIN_QUERIES.items():
        domain_urls = set()
        for prefix in prefixes:
            logger.info(f"  CDX: {prefix}...")
            urls = fetch_cdx_urls(session, prefix)
            domain_urls.update(urls)
            query_count += 1
            time.sleep(2)  # Rate limit CDX API
        all_urls[domain] = list(domain_urls)
        logger.info(f"  {domain}: {len(domain_urls)} unique URLs")

    total_cdx = sum(len(v) for v in all_urls.values())
    logger.info(f"\n  Total CDX queries: {query_count}")
    logger.info(f"  Total CDX URLs: {total_cdx}")

    # Phase 2: Deduplicate against DB
    logger.info("\n── Phase 2: Deduplication ──")
    new_urls = {}
    total_new = 0
    for domain, urls in all_urls.items():
        new = [u for u in urls if not url_exists(conn, u)]
        new_urls[domain] = new
        total_new += len(new)
        logger.info(f"  {domain}: {len(urls)} CDX, {len(urls)-len(new)} exist, {len(new)} new")

    logger.info(f"  Total new URLs to process: {total_new}")

    # Phase 3: Fetch and enqueue articles
    logger.info("\n── Phase 3: Fetching articles ──")
    grand_total = 0
    batch = []
    BATCH_SIZE = 50

    priority_order = [
        "www.thehindu.com", "indianexpress.com", "www.hindustantimes.com",
        "ndtv.com", "timesofindia.indiatimes.com", "economictimes.indiatimes.com",
        "www.livemint.com", "www.moneycontrol.com", "thewire.in",
        "scroll.in", "theprint.in", "www.thequint.com", "www.deccanherald.com",
        "www.tribuneindia.com", "indiatoday.in", "www.outlookindia.com",
        "rediff.com", "www.altnews.in",
    ]

    for domain in priority_order:
        urls = new_urls.get(domain, [])
        if not urls:
            continue

        slug = slug_for_domain(domain)
        logger.info(f"\n  Processing {domain} ({len(urls)} new URLs)...")
        inserted = 0
        errors = 0

        for url in urls:
            time.sleep(RATE_LIMIT)

            data = extract_article(session, url, domain)
            if not data:
                errors += 1
                continue

            article = {
                "canonical_url": url,
                "title": data["title"],
                "body_text": data["body_text"],
                "published_date": data["published_date"],
                "outlet_slug": slug,
                "source_type": "wayback",
                "author": data.get("author", ""),
            }

            batch.append(article)
            inserted += 1

            if len(batch) >= BATCH_SIZE:
                enqueue_batch_to_shard(batch, SHARD_ID)
                grand_total += len(batch)
                logger.info(f"    [{domain}] +{inserted} ok, {errors} err | Total: {grand_total}")
                batch = []

        if batch:
            enqueue_batch_to_shard(batch, SHARD_ID)
            grand_total += len(batch)
            batch = []

        logger.info(f"    [{domain}] DONE: +{inserted} ok, {errors} err")

    # Final flush
    if batch:
        enqueue_batch_to_shard(batch, SHARD_ID)
        grand_total += len(batch)

    c2019_end = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2019%'").fetchone()[0]
    total_end = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]

    logger.info("\n" + "=" * 70)
    logger.info("CDX SCRAPER COMPLETE")
    logger.info(f"  Articles enqueued to shard {SHARD_ID}: {grand_total}")
    logger.info(f"  2019 articles in DB: {c2019_start} -> {c2019_end}")
    logger.info(f"  Total in DB: {total_start} -> {total_end}")
    logger.info("=" * 70)

    print(f"\nTOTAL ARTICLES ADDED: {grand_total}")
    conn.close()
    return grand_total


if __name__ == "__main__":
    main()
