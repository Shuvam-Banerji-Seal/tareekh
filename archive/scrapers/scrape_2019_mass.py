"""Mass scraper for 2019 Indian news articles using daily sitemaps.

Sources:
1. The Quint daily sitemaps (365 days × ~100 URLs each)
2. Deccan Herald daily sitemaps (365 days × ~150 URLs each)
3. AltNews sitemaps (filtered for 2019)
4. Other outlet sitemaps with 2019 data
"""

import sqlite3
import time
import logging
import re
import os
import sys
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlparse
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

LOG_DIR = "/home/shuvam/codes/indian_news/data/logs"
os.makedirs(LOG_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(f"{LOG_DIR}/scrape_2019_mass.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2.0
MIN_BODY = 200
SHARD_ID = 23
MAX_ARTICLES = 1500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

DOMAIN_SLUGS = {
    "thequint.com": "the_quint",
    "deccanherald.com": "deccan_herald",
    "altnews.in": "alt_news",
    "ndtv.com": "ndtv",
    "thehindu.com": "the_hindu",
    "indianexpress.com": "indian_express",
    "hindustantimes.com": "hindustan_times",
    "timesofindia.indiatimes.com": "toi",
    "firstpost.com": "firstpost",
    "thewire.in": "the_wire",
    "scroll.in": "scroll",
    "theprint.in": "the_print",
    "indiatoday.in": "india_today",
    "livemint.com": "livemint",
    "outlookindia.com": "outlook",
    "moneycontrol.com": "moneycontrol",
    "news18.com": "news18",
    "tribuneindia.com": "the_tribune",
    "frontline.in": "frontline",
    "newslaundry.com": "newslaundry",
    "newsclick.in": "newsclick",
    "business-standard.com": "business_standard",
    "caravanmagazine.in": "caravan",
    "boomlive.in": "boom_live",
    "countercurrents.org": "countercurrents",
    "republicworld.com": "republic",
    "dnaindia.com": "dna",
    "sabrangindia.in": "sabrang",
    "youthkiawaaz.com": "youth_ki_awaaz",
    "oneindia.com": "oneindia",
    "zeenews.india.com": "zee_news",
}

SKIP_PATTERNS = [
    "/category/", "/tag/", "/author/", "/page/", "/search",
    "/about", "/contact", "/privacy", "/terms", "/disclaimer",
    "/advertise", "/careers", "/jobs", "/login", "/signup",
    "/subscribe", "/newsletter", "/rss", "/feed",
    "/wp-content/", "/wp-includes/", "/wp-admin/",
    "/static/", "/assets/", "/images/", "/css/", "/js/",
    ".jpg", ".png", ".gif", ".css", ".js",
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


def slug_from_url(url):
    domain = urlparse(url).netloc.lower().replace("www.", "")
    for d, slug in DOMAIN_SLUGS.items():
        if d in domain:
            return slug
    return domain.replace(".", "_").replace("indiatimes_com", "toi")


def is_article_url(url):
    url_lower = url.lower()
    for pattern in SKIP_PATTERNS:
        if pattern in url_lower:
            return False
    parts = url.split("/")
    if len(parts) < 5:
        return False
    return True


def extract_article_data(session, url):
    """Fetch and extract article content with trafilatura."""
    try:
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None

        html = resp.text
        body = trafilatura_extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )
        if not body or len(body) < MIN_BODY:
            return None

        meta = extract_metadata(html, default_url=url)
        pub_date = meta.date if meta else None

        return {
            "body_text": body,
            "title": meta.title if meta else "",
            "author": meta.author if meta else "",
            "date": pub_date if pub_date else "2019-01-01",
            "word_count": len(body.split()),
        }
    except Exception:
        return None


def enqueue_article(url, data, source_type="direct_scrape"):
    slug = slug_from_url(url)
    article = {
        "canonical_url": url,
        "title": data.get("title", ""),
        "body_text": data.get("body_text", ""),
        "published_date": data.get("date", "2019-01-01"),
        "outlet_slug": slug,
        "source_type": source_type,
        "author": data.get("author", ""),
    }
    enqueue_to_shard(article, SHARD_ID)
    return True


def fetch_sitemap_urls(session, sitemap_url):
    """Fetch a sitemap and extract all URLs."""
    try:
        resp = session.get(sitemap_url, timeout=15)
        if resp.status_code != 200:
            return []
        urls = re.findall(r'<loc>\s*(https?://[^<]+)\s*</loc>', resp.text)
        return [u.strip() for u in urls]
    except Exception:
        return []


def collect_quint_urls(session):
    """Collect all 2019 article URLs from The Quint daily sitemaps."""
    logger.info("  Collecting Quint URLs...")
    all_urls = []

    # First get the main sitemap to find 2019 sub-sitemaps
    resp = session.get("https://www.thequint.com/sitemap.xml", timeout=15)
    if resp.status_code != 200:
        logger.warning("  Quint main sitemap failed")
        return []

    quint_2019_sitemaps = re.findall(r'<loc>([^<]*2019[^<]*)</loc>', resp.text)
    logger.info(f"  Found {len(quint_2019_sitemaps)} Quint daily sitemaps for 2019")

    for sitemap_url in quint_2019_sitemaps:
        urls = fetch_sitemap_urls(session, sitemap_url)
        # Filter to article URLs
        article_urls = [u for u in urls if is_article_url(u) and "thequint.com" in u]
        all_urls.extend(article_urls)
        time.sleep(0.5)  # Faster rate for sitemap fetching

    logger.info(f"  Quint total URLs: {len(all_urls)}")
    return all_urls


def collect_deccanherald_urls(session):
    """Collect all 2019 article URLs from Deccan Herald daily sitemaps."""
    logger.info("  Collecting Deccan Herald URLs...")
    all_urls = []

    # Generate all dates in 2019
    start = datetime(2019, 1, 1)
    end = datetime(2019, 12, 31)
    current = start

    while current <= end:
        date_str = current.strftime("%Y-%m-%d")
        sitemap_url = f"https://www.deccanherald.com/sitemap/sitemap-daily-{date_str}.xml"

        urls = fetch_sitemap_urls(session, sitemap_url)
        article_urls = [u for u in urls if is_article_url(u) and "deccanherald.com" in u]
        all_urls.extend(article_urls)

        current += timedelta(days=1)
        time.sleep(0.5)

    logger.info(f"  Deccan Herald total URLs: {len(all_urls)}")
    return all_urls


def collect_altnews_urls(session):
    """Collect 2019 article URLs from AltNews sitemaps."""
    logger.info("  Collecting AltNews URLs...")
    all_urls = []

    for i in range(1, 6):
        sitemap_url = f"https://www.altnews.in/post-sitemap{i}.xml"
        urls = fetch_sitemap_urls(session, sitemap_url)
        # Filter for 2019 URLs
        urls_2019 = [u for u in urls if "2019" in u and is_article_url(u)]
        all_urls.extend(urls_2019)
        time.sleep(1)

    logger.info(f"  AltNews total URLs: {len(all_urls)}")
    return all_urls


def collect_wire_sitemap_urls(session):
    """Try to collect URLs from The Wire sitemap."""
    logger.info("  Collecting Wire URLs...")
    all_urls = []

    # Wire uses a different sitemap structure
    resp = session.get("https://thewire.in/sitemap.xml", timeout=15)
    if resp.status_code == 200:
        # Check for sub-sitemaps
        sub_sitemaps = re.findall(r'<loc>([^<]+)</loc>', resp.text)
        for sitemap_url in sub_sitemaps:
            urls = fetch_sitemap_urls(session, sitemap_url)
            urls_2019 = [u for u in urls if "2019" in u and is_article_url(u)]
            all_urls.extend(urls_2019)
            time.sleep(1)

    # Also try direct section sitemaps
    sections = ["politics", "government", "india", "economy", "world", "science", "culture"]
    for section in sections:
        for sitemap_url in [
            f"https://thewire.in/{section}/sitemap.xml",
            f"https://thewire.in/sitemap-{section}.xml",
        ]:
            urls = fetch_sitemap_urls(session, sitemap_url)
            urls_2019 = [u for u in urls if "2019" in u and is_article_url(u)]
            all_urls.extend(urls_2019)
            time.sleep(0.5)

    logger.info(f"  Wire total URLs: {len(all_urls)}")
    return all_urls


def collect_scroll_sitemap_urls(session):
    """Try to collect URLs from Scroll sitemap."""
    logger.info("  Collecting Scroll URLs...")
    all_urls = []

    for sitemap_url in [
        "https://scroll.in/sitemap.xml",
        "https://scroll.in/sitemap_index.xml",
        "https://scroll.in/post-sitemap.xml",
    ]:
        resp = session.get(sitemap_url, timeout=15)
        if resp.status_code == 200:
            sub_sitemaps = re.findall(r'<loc>([^<]+)</loc>', resp.text)
            for sub_url in sub_sitemaps:
                urls = fetch_sitemap_urls(session, sub_url)
                urls_2019 = [u for u in urls if "2019" in u and is_article_url(u)]
                all_urls.extend(urls_2019)
                time.sleep(0.5)

    logger.info(f"  Scroll total URLs: {len(all_urls)}")
    return all_urls


def collect_other_sitemap_urls(session):
    """Try to collect 2019 URLs from other outlet sitemaps."""
    logger.info("  Collecting other outlet URLs...")
    all_urls = []

    # Try various sitemap patterns
    sitemap_tests = [
        ("https://www.livemint.com/sitemap.xml", "livemint.com"),
        ("https://www.news18.com/sitemap.xml", "news18.com"),
        ("https://www.moneycontrol.com/sitemap.xml", "moneycontrol.com"),
        ("https://www.hindustantimes.com/sitemap.xml", "hindustantimes.com"),
        ("https://www.firstpost.com/commonfeeds/v1/mfp/sitemap-index.xml", "firstpost.com"),
        ("https://caravanmagazine.in/sitemap.xml", "caravanmagazine.in"),
        ("https://www.boomlive.in/sitemap.xml", "boomlive.in"),
        ("https://countercurrents.org/sitemap.xml", "countercurrents.org"),
    ]

    for sitemap_url, domain in sitemap_tests:
        resp = session.get(sitemap_url, timeout=15)
        if resp.status_code != 200:
            continue

        sub_sitemaps = re.findall(r'<loc>([^<]+)</loc>', resp.text)
        for sub_url in sub_sitemaps:
            if "2019" in sub_url:
                urls = fetch_sitemap_urls(session, sub_url)
                article_urls = [u for u in urls if is_article_url(u) and domain in u]
                all_urls.extend(article_urls)
                time.sleep(0.5)

    logger.info(f"  Other outlets total URLs: {len(all_urls)}")
    return all_urls


def process_urls(session, conn, urls, source_name, source_type="direct_scrape"):
    """Process a list of URLs: extract and enqueue articles."""
    inserted = 0
    skipped = 0
    errors = 0
    seen = set()

    for url in urls:
        if inserted >= MAX_ARTICLES:
            break

        if url in seen:
            continue
        seen.add(url)

        if url_exists(conn, url):
            skipped += 1
            continue

        time.sleep(RATE_LIMIT)
        data = extract_article_data(session, url)
        if not data:
            errors += 1
            continue

        # Validate date is 2019
        pub_date = data.get("date", "")
        if pub_date and not pub_date.startswith("2019"):
            skipped += 1
            continue

        if enqueue_article(url, data, source_type):
            inserted += 1
            if inserted % 25 == 0:
                logger.info(f"    [{source_name}] +{inserted} inserted, {skipped} skipped, {errors} errors")

    logger.info(f"    [{source_name}] DONE: +{inserted} inserted, {skipped} skipped, {errors} errors")
    return inserted


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    # Check existing count
    c2019 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2019%'").fetchone()[0]
    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info("=" * 70)
    logger.info("MASS SCRAPER 2019 starting")
    logger.info(f"  Current 2019 articles: {c2019}")
    logger.info(f"  Total articles: {total_articles}")
    logger.info(f"  Target: +1000 for 2019")
    logger.info("=" * 70)

    grand_total = 0

    # Phase 1: Collect all URLs from sitemaps
    logger.info("\n── Phase 1: Collecting URLs from sitemaps ──")

    quint_urls = collect_quint_urls(session)
    deccanherald_urls = collect_deccanherald_urls(session)
    altnews_urls = collect_altnews_urls(session)
    wire_urls = collect_wire_sitemap_urls(session)
    scroll_urls = collect_scroll_sitemap_urls(session)
    other_urls = collect_other_sitemap_urls(session)

    all_urls = {
        "quint": quint_urls,
        "deccanherald": deccanherald_urls,
        "altnews": altnews_urls,
        "wire": wire_urls,
        "scroll": scroll_urls,
        "other": other_urls,
    }

    total_collected = sum(len(v) for v in all_urls.values())
    logger.info(f"\n  Total URLs collected: {total_collected}")
    for name, urls in all_urls.items():
        logger.info(f"    {name}: {len(urls)}")

    # Phase 2: Process URLs - prioritize by outlet
    logger.info("\n── Phase 2: Processing URLs ──")

    # Process in order of expected quality
    for source_name in ["quint", "deccanherald", "altnews", "wire", "scroll", "other"]:
        urls = all_urls[source_name]
        if not urls:
            continue

        logger.info(f"\n  Processing {source_name} ({len(urls)} URLs)...")
        n = process_urls(session, conn, urls, source_name)
        grand_total += n
        logger.info(f"  {source_name} done: +{n}")

        if grand_total >= MAX_ARTICLES:
            logger.info(f"  Reached target of {MAX_ARTICLES} articles!")
            break

    # Final stats
    c2019_final = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2019%'").fetchone()[0]
    total_final = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]

    logger.info("\n" + "=" * 70)
    logger.info("MASS SCRAPER COMPLETE")
    logger.info(f"  Articles enqueued to shard {SHARD_ID}: {grand_total}")
    logger.info(f"  2019 articles in DB: {c2019} -> {c2019_final}")
    logger.info(f"  Total in DB: {total_articles} -> {total_final}")
    logger.info("=" * 70)

    print(f"\nTOTAL ARTICLES ADDED: {grand_total}")
    conn.close()
    return grand_total


if __name__ == "__main__":
    main()
