"""Expanded 2000 crawler with deeper link discovery.

Crawls more entry points and follows links 2 levels deep.
Also tries CDX with long delays for domains that might work.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import re
import json
import logging
import gc
import sqlite3
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from datetime import date, timedelta
from urllib.parse import urljoin, urlparse
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("scrape_2000_deep.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

WB_BASE = "http://web.archive.org/web"
CDX_BASE = "http://web.archive.org/cdx/search/cdx"
YEAR = 2000
SHARD_ID = 4
MIN_BODY_LEN = 100
FETCH_DELAY = 2
NAV_DELAY = 2.5
CDX_DELAY = 25
MAX_WORKERS = 5

write_lock = Lock()
stats_lock = Lock()
stats = {"added": 0, "errors": 0, "pages_crawled": 0, "links_found": 0}


def get_session():
    s = requests.Session()
    s.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Media Analysis Project)",
    })
    return s


def get_existing_urls():
    urls = set()
    try:
        conn = sqlite3.connect('/home/shuvam/codes/indian_news/data/news.db', timeout=60)
        rows = conn.execute(
            "SELECT canonical_url FROM articles WHERE published_date >= '2000-01-01' AND published_date <= '2000-12-31'"
        ).fetchall()
        for row in rows:
            if row[0]:
                urls.add(row[0])
        conn.close()
        logger.info(f"Loaded {len(urls)} existing 2000 URLs")
    except Exception as e:
        logger.warning(f"Could not load existing URLs: {e}")
    return urls


KNOWN_DOMAINS = [
    "rediff.com", "thehindu.com", "tribuneindia.com",
    "telegraphindia.com", "tehelka.com", "timesofindia.indiatimes.com",
    "hindustantimes.com", "ndtv.com", "outlookindia.com",
    "deccanherald.com", "indianexpress.com", "thestatesman.net",
    "sify.com", "dnaindia.com", "moneycontrol.com",
    "economictimes.indiatimes.com", "livemint.com",
    "firstpost.com", "oneindia.com", "dailypioneer.com",
    "indiatoday.in", "frontline.thehindu.com"
]


def is_known_domain(url):
    return any(d in url.lower() for d in KNOWN_DOMAINS)


def get_slug_from_url(url):
    url_lower = url.lower()
    if "rediff.com" in url_lower: return "rediff"
    if "thehindu.com" in url_lower and "frontline" not in url_lower: return "the_hindu"
    if "tribuneindia.com" in url_lower: return "the_tribune"
    if "telegraphindia.com" in url_lower: return "the_telegraph"
    if "tehelka.com" in url_lower: return "tehelka"
    if "timesofindia.indiatimes.com" in url_lower: return "toi"
    if "hindustantimes.com" in url_lower: return "hindustan_times"
    if "ndtv.com" in url_lower: return "ndtv"
    if "outlookindia.com" in url_lower: return "outlook"
    if "deccanherald.com" in url_lower: return "deccan_herald"
    if "indianexpress.com" in url_lower: return "indian_express"
    if "thestatesman.net" in url_lower: return "the_statesman"
    if "sify.com" in url_lower: return "sify"
    if "dnaindia.com" in url_lower: return "dna"
    if "moneycontrol.com" in url_lower: return "moneycontrol"
    if "economictimes" in url_lower: return "economic_times"
    if "livemint.com" in url_lower: return "livemint"
    if "firstpost.com" in url_lower: return "firstpost"
    if "oneindia.com" in url_lower: return "oneindia"
    if "dailypioneer.com" in url_lower: return "dailypioneer"
    if "indiatoday.in" in url_lower: return "india_today"
    if "frontline.thehindu.com" in url_lower: return "frontline"
    return "unknown"


def fetch_page(session, url, timeout=60):
    time.sleep(NAV_DELAY)
    try:
        resp = session.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code == 200:
            return resp.text, resp.url
    except:
        pass
    return None, None


def extract_links(html, base_url=None):
    """Extract article links from an archived page."""
    links = set()
    for m in re.finditer(r'href=["\']([^"\']+)["\']', html, re.IGNORECASE):
        href = m.group(1)
        skip = ["javascript:", "mailto:", "#", ".css", ".js", ".jpg", ".png",
                ".gif", ".ico", ".xml", ".txt", "archive.org/_static",
                "web-static.archive.org", "support.archive.org"]
        if any(s in href.lower() for s in skip):
            continue
        # Extract from Wayback wrapper
        wb_match = re.search(r'/web/\d+(?:id_)?/(https?://[^\s"\'<>]+)', href)
        if wb_match:
            original_url = wb_match.group(1)
        elif href.startswith("http") and is_known_domain(href):
            original_url = href
        else:
            continue
        original_url = re.sub(r':80(?=/|$)', '', original_url)
        path = urlparse(original_url).path.lower()
        if any(p in path for p in ["/index.html", "/sitemap", "/about", "/contact",
                                    "/privacy", "/terms", "/rss", "/feed", "/login",
                                    "/subscribe", "/ads/", "/gallery/", "/video/",
                                    "/podcast/", "/photo/", "/print/"]):
            continue
        if path.count("/") < 2:
            continue
        links.add(original_url)
    return links


def extract_article_content(session, wb_url, original_url, slug):
    try:
        time.sleep(FETCH_DELAY)
        resp = session.get(wb_url, timeout=45, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                   include_links=False, url=original_url)
        if not body or len(body) < MIN_BODY_LEN:
            return None
        meta = extract_metadata(html, default_url=original_url)
        title = ""
        if meta and meta.title:
            title = meta.title
        if not title:
            m = re.search(r'<title[^>]*>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
            if m:
                title = m.group(1).strip()[:200]
        author = ""
        if meta and meta.author:
            author = meta.author
        date_str = None
        if meta and meta.date:
            date_str = meta.date
        if not date_str:
            m = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", original_url)
            if m:
                date_str = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        ts_match = re.search(r'/web/(\d{14})', resp.url)
        ts = ts_match.group(1) if ts_match else "20000101000000"
        if not date_str:
            date_str = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
        if date_str and not date_str.startswith("2000"):
            return None
        article_data = {
            "canonical_url": original_url,
            "title": title,
            "body_text": body,
            "published_date": date_str,
            "outlet_slug": slug,
            "source_type": "wayback",
            "author": author,
        }
        with write_lock:
            enqueue_to_shard(article_data, SHARD_ID)
        with stats_lock:
            stats["added"] += 1
            if stats["added"] % 25 == 0:
                logger.info(f"  [TOTAL {stats['added']}] {date_str}: {title[:60]}")
        return article_data
    except Exception as e:
        with stats_lock:
            stats["errors"] += 1
        return None


def generate_entry_urls():
    """Generate massive list of Wayback entry point URLs."""
    entries = []

    # Generate dates: every 3rd day of 2000
    d = date(2000, 1, 1)
    end = date(2000, 12, 31)
    dates = []
    while d <= end:
        dates.append(d.strftime("%Y%m%d"))
        d += timedelta(days=3)

    # Rediff - multiple sections
    for ts in dates:
        for section in ["news", "cricket", "business", "movies", "sports", "money"]:
            entries.append(f"http://web.archive.org/web/{ts}/http://www.rediff.com:80/{section}/")

    # The Hindu
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.thehindu.com:80/")
        entries.append(f"http://web.archive.org/web/{ts}/http://www.thehindu.com:80/news/")
        entries.append(f"http://web.archive.org/web/{ts}/http://www.thehindu.com:80/sports/")

    # Tribune
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.tribuneindia.com:80/")

    # Telegraph
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.telegraphindia.com:80/")

    # TOI
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://timesofindia.indiatimes.com:80/")

    # HT
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.hindustantimes.com:80/")

    # NDTV
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.ndtv.com:80/")

    # Outlook
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.outlookindia.com:80/")

    # Deccan Herald
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.deccanherald.com:80/")

    # Indian Express
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://indianexpress.com:80/")

    # Statesman
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.thestatesman.net:80/")

    # Sify
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.sify.com:80/")

    # Tehelka
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.tehelka.com:80/")

    # Other domains
    for ts in dates[::2]:  # Every 6th day for less common domains
        entries.append(f"http://web.archive.org/web/{ts}/http://www.dnaindia.com:80/")
        entries.append(f"http://web.archive.org/web/{ts}/http://economictimes.indiatimes.com:80/")
        entries.append(f"http://web.archive.org/web/{ts}/http://www.moneycontrol.com:80/")
        entries.append(f"http://web.archive.org/web/{ts}/http://www.indiatoday.in:80/")
        entries.append(f"http://web.archive.org/web/{ts}/http://www.livemint.com:80/")
        entries.append(f"http://web.archive.org/web/{ts}/http://frontline.thehindu.com:80/")
        entries.append(f"http://web.archive.org/web/{ts}/http://www.dailypioneer.com:80/")

    return entries


def cdx_query(session, domain, limit=200):
    """Try CDX query with long delay."""
    cdx_url = (
        f"{CDX_BASE}?url={domain}/*"
        f"&from={YEAR}0101&to={YEAR}1231"
        f"&output=json&fl=timestamp,original,statuscode,mimetype"
        f"&filter=statuscode:200&filter=mimetype:text/html"
        f"&limit={limit}&collapse=urlkey"
    )
    time.sleep(CDX_DELAY)
    try:
        resp = session.get(cdx_url, timeout=180)
        if resp.status_code == 200:
            data = resp.json()
            return data[1:] if len(data) >= 2 else []
    except:
        pass
    return []


def main():
    session = get_session()
    existing_urls = get_existing_urls()
    discovered_links = set()
    crawled_pages = set()

    # ============================================
    # PHASE 1: Try CDX for key domains
    # ============================================
    logger.info("=" * 60)
    logger.info("PHASE 1: CDX queries (long delay)")
    logger.info("=" * 60)

    cdx_domains = [
        ("www.moneycontrol.com", "moneycontrol"),
        ("www.dnaindia.com", "dna"),
        ("www.oneindia.com", "oneindia"),
        ("www.firstpost.com", "firstpost"),
        ("indiatoday.in", "india_today"),
        ("www.indiatoday.in", "india_today"),
        ("www.dailypioneer.com", "dailypioneer"),
        ("www.livemint.com", "livemint"),
        ("economictimes.indiatimes.com", "economic_times"),
        ("www.hindustantimes.com", "hindustan_times"),
        ("www.ndtv.com", "ndtv"),
        ("www.outlookindia.com", "outlook"),
        ("www.deccanherald.com", "deccan_herald"),
        ("indianexpress.com", "indian_express"),
        ("www.indianexpress.com", "indian_express"),
        ("www.rediff.com", "rediff"),
        ("www.thehindu.com", "the_hindu"),
        ("timesofindia.indiatimes.com", "toi"),
        ("www.tribuneindia.com", "the_tribune"),
        ("www.telegraphindia.com", "the_telegraph"),
    ]

    for domain, slug in cdx_domains:
        logger.info(f"\n--- CDX: {slug} ---")
        entries = cdx_query(session, domain)
        if not entries:
            logger.info(f"  No CDX results")
            continue

        for entry in entries:
            if len(entry) >= 4:
                ts, url = entry[0], entry[1]
                try:
                    if 20000101 <= int(ts[:8]) <= 20001231:
                        clean_url = re.sub(r':80(?=/|$)', '', url)
                        if clean_url not in existing_urls:
                            discovered_links.add((clean_url, slug, ts))
                except:
                    pass

        logger.info(f"  Found {len(entries)} CDX entries, {len(discovered_links)} total discovered")
        gc.collect()

    logger.info(f"\nPhase 1 done: {len(discovered_links)} from CDX")

    # ============================================
    # PHASE 2: Crawl entry pages
    # ============================================
    logger.info("\n" + "=" * 60)
    logger.info("PHASE 2: Crawling entry pages")
    logger.info("=" * 60)

    entry_urls = generate_entry_urls()
    logger.info(f"  Generated {len(entry_urls)} entry point URLs")

    for entry_url in entry_urls:
        if entry_url in crawled_pages:
            continue
        crawled_pages.add(entry_url)

        html, final_url = fetch_page(session, entry_url)
        if not html:
            continue

        with stats_lock:
            stats["pages_crawled"] += 1

        links = extract_links(html, entry_url)
        for link in links:
            if link not in existing_urls:
                slug = get_slug_from_url(link)
                # Extract timestamp from entry URL
                ts_match = re.search(r'/web/(\d{8})', entry_url)
                ts = ts_match.group(1) + "000000" if ts_match else "20000101000000"
                discovered_links.add((link, slug, ts))

        with stats_lock:
            stats["links_found"] += len(links)

        if stats["pages_crawled"] % 50 == 0:
            logger.info(f"  Crawled {stats['pages_crawled']} pages, {len(discovered_links)} links discovered")

        # Stop if we have enough
        if len(discovered_links) >= 5000:
            logger.info(f"  Reached 5000 links, stopping crawl")
            break

    logger.info(f"\nPhase 2 done: {len(discovered_links)} total links")

    # ============================================
    # PHASE 3: Fetch and extract articles
    # ============================================
    logger.info("\n" + "=" * 60)
    logger.info("PHASE 3: Fetching articles")
    logger.info("=" * 60)

    articles_to_fetch = [(url, slug, ts) for url, slug, ts in discovered_links
                         if url not in existing_urls]
    logger.info(f"  Processing {len(articles_to_fetch)} article URLs")

    def fetch_one(item):
        url, slug, ts = item
        wb_url = f"http://web.archive.org/web/{ts}id_/{url}"
        return extract_article_content(session, wb_url, url, slug)

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(fetch_one, item): item for item in articles_to_fetch}
        for f in as_completed(futures):
            f.result()
            with stats_lock:
                stats["pages_crawled"] += 0  # reuse counter
                total_processed = stats["added"] + stats["errors"]
                if total_processed % 100 == 0 and total_processed > 0:
                    logger.info(f"  Progress: {total_processed}/{len(articles_to_fetch)}, added {stats['added']}")

    # SUMMARY
    logger.info(f"\n{'='*60}")
    logger.info(f"FINAL: {stats['added']} added | Pages: {stats['pages_crawled']} | Links: {stats['links_found']} | Errors: {stats['errors']}")
    logger.info(f"{'='*60}")

    return stats["added"]


if __name__ == "__main__":
    total = main()
    print(f"\n=== TOTAL ENQUEUED: {total} ===")
