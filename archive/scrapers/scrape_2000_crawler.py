"""Wayback Machine crawler for 2000 Indian news articles.

Fetches archived section pages from 2000, extracts article links,
then fetches and extracts each article.
No CDX API needed - works entirely through the Wayback web interface.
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
        logging.FileHandler("scrape_2000_crawler.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

WB_BASE = "http://web.archive.org/web"
YEAR = 2000
SHARD_ID = 4
MIN_BODY_LEN = 100
FETCH_DELAY = 2.5
NAV_DELAY = 3
MAX_WORKERS = 5

write_lock = Lock()
stats_lock = Lock()
stats = {"added": 0, "errors": 0, "pages_fetched": 0, "links_found": 0, "articles_fetched": 0}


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


def fetch_page(session, url, timeout=60):
    """Fetch a page, following redirects."""
    time.sleep(NAV_DELAY)
    try:
        resp = session.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code == 200:
            return resp.text, resp.url  # Return final URL after redirects
    except:
        pass
    return None, None


def extract_article_links(html, source_domain):
    """Extract article links from an archived page."""
    links = set()
    # Find all href links, including Wayback-wrapped ones
    for m in re.finditer(r'href=["\']([^"\']+)["\']', html, re.IGNORECASE):
        href = m.group(1)

        # Skip non-article patterns
        skip = ["javascript:", "mailto:", "#", ".css", ".js", ".jpg", ".png",
                ".gif", ".ico", ".xml", ".txt", "archive.org", "web-static"]
        if any(s in href.lower() for s in skip):
            continue

        # Extract original URL from Wayback wrapper
        wb_match = re.search(r'/web/\d+(?:id_)?/(https?://[^\s"\'<>]+)', href)
        if wb_match:
            original_url = wb_match.group(1)
        elif href.startswith("http"):
            original_url = href
        elif href.startswith("/"):
            continue  # Skip relative URLs (can't resolve without base)
        else:
            continue

        # Must contain the source domain or be a known Indian news domain
        known_domains = ["rediff.com", "thehindu.com", "tribuneindia.com",
                        "telegraphindia.com", "tehelka.com", "timesofindia.indiatimes.com",
                        "hindustantimes.com", "ndtv.com", "outlookindia.com",
                        "deccanherald.com", "indianexpress.com", "thestatesman.net",
                        "sify.com", "dnaindia.com", "moneycontrol.com",
                        "economictimes.indiatimes.com", "livemint.com",
                        "firstpost.com", "oneindia.com", "dailypioneer.com",
                        "indiatoday.in", "frontline.thehindu.com"]
        if not any(d in original_url.lower() for d in known_domains):
            continue

        # Clean the URL - remove :80 port
        original_url = re.sub(r':80(?=/|$)', '', original_url)

        # Must look like an article URL
        path = urlparse(original_url).path.lower()
        if any(p in path for p in ["/index.html", "/sitemap", "/about", "/contact",
                                    "/privacy", "/terms", "/rss", "/feed", "/login",
                                    "/subscribe", "/ads/", "/gallery/", "/video/"]):
            continue

        # Must have some path depth
        if path.count("/") < 2:
            continue

        links.add(original_url)

    return links


def extract_article_content(session, wb_url, original_url, slug):
    """Fetch article from Wayback and extract content."""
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

        # Get timestamp from final URL
        ts_match = re.search(r'/web/(\d{14})', resp.url)
        ts = ts_match.group(1) if ts_match else "20000101000000"
        if not date_str:
            date_str = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"

        # Only keep 2000 articles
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


def get_slug_from_url(url):
    """Derive outlet slug from URL."""
    url_lower = url.lower()
    if "rediff.com" in url_lower: return "rediff"
    if "thehindu.com" in url_lower: return "the_hindu"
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


# ====== Wayback entry points (archived section pages) ======

# Format: (wayback_url, domain_to_match)
ENTRY_PAGES = [
    # Rediff news sections by month
    "http://web.archive.org/web/20000115/http://www.rediff.com:80/news/",
    "http://web.archive.org/web/20000215/http://www.rediff.com:80/news/",
    "http://web.archive.org/web/20000315/http://www.rediff.com:80/news/",
    "http://web.archive.org/web/20000415/http://www.rediff.com:80/news/",
    "http://web.archive.org/web/20000515/http://www.rediff.com:80/news/",
    "http://web.archive.org/web/20000615/http://www.rediff.com:80/news/",
    "http://web.archive.org/web/20000715/http://www.rediff.com:80/news/",
    "http://web.archive.org/web/20000815/http://www.rediff.com:80/news/",
    "http://web.archive.org/web/20000915/http://www.rediff.com:80/news/",
    "http://web.archive.org/web/20001015/http://www.rediff.com:80/news/",
    "http://web.archive.org/web/20001115/http://www.rediff.com:80/news/",
    "http://web.archive.org/web/20001215/http://www.rediff.com:80/news/",
    "http://web.archive.org/web/20000115/http://www.rediff.com:80/cricket/",
    "http://web.archive.org/web/20000315/http://www.rediff.com:80/cricket/",
    "http://web.archive.org/web/20000615/http://www.rediff.com:80/cricket/",
    "http://web.archive.org/web/20000915/http://www.rediff.com:80/cricket/",
    "http://web.archive.org/web/20001215/http://www.rediff.com:80/cricket/",
    "http://web.archive.org/web/20000115/http://www.rediff.com:80/business/",
    "http://web.archive.org/web/20000615/http://www.rediff.com:80/business/",
    "http://web.archive.org/web/20000115/http://www.rediff.com:80/",
    "http://web.archive.org/web/20000615/http://www.rediff.com:80/",
    "http://web.archive.org/web/20001215/http://www.rediff.com:80/",

    # The Hindu
    "http://web.archive.org/web/20000115/http://www.thehindu.com:80/",
    "http://web.archive.org/web/20000215/http://www.thehindu.com:80/",
    "http://web.archive.org/web/20000315/http://www.thehindu.com:80/",
    "http://web.archive.org/web/20000415/http://www.thehindu.com:80/",
    "http://web.archive.org/web/20000515/http://www.thehindu.com:80/",
    "http://web.archive.org/web/20000615/http://www.thehindu.com:80/",
    "http://web.archive.org/web/20000715/http://www.thehindu.com:80/",
    "http://web.archive.org/web/20000815/http://www.thehindu.com:80/",
    "http://web.archive.org/web/20000915/http://www.thehindu.com:80/",
    "http://web.archive.org/web/20001015/http://www.thehindu.com:80/",
    "http://web.archive.org/web/20001115/http://www.thehindu.com:80/",
    "http://web.archive.org/web/20001215/http://www.thehindu.com:80/",
    "http://web.archive.org/web/20000615/http://www.thehindu.com:80/news/",
    "http://web.archive.org/web/20000615/http://www.thehindu.com:80/sports/",
    "http://web.archive.org/web/20000615/http://www.thehindu.com:80/business/",

    # Tribune India
    "http://web.archive.org/web/20000115/http://www.tribuneindia.com:80/",
    "http://web.archive.org/web/20000315/http://www.tribuneindia.com:80/",
    "http://web.archive.org/web/20000615/http://www.tribuneindia.com:80/",
    "http://web.archive.org/web/20000915/http://www.tribuneindia.com:80/",
    "http://web.archive.org/web/20001215/http://www.tribuneindia.com:80/",

    # The Telegraph
    "http://web.archive.org/web/20000115/http://www.telegraphindia.com:80/",
    "http://web.archive.org/web/20000315/http://www.telegraphindia.com:80/",
    "http://web.archive.org/web/20000615/http://www.telegraphindia.com:80/",
    "http://web.archive.org/web/20000915/http://www.telegraphindia.com:80/",
    "http://web.archive.org/web/20001215/http://www.telegraphindia.com:80/",

    # Times of India
    "http://web.archive.org/web/20000115/http://timesofindia.indiatimes.com:80/",
    "http://web.archive.org/web/20000315/http://timesofindia.indiatimes.com:80/",
    "http://web.archive.org/web/20000615/http://timesofindia.indiatimes.com:80/",
    "http://web.archive.org/web/20000915/http://timesofindia.indiatimes.com:80/",
    "http://web.archive.org/web/20001215/http://timesofindia.indiatimes.com:80/",

    # Hindustan Times
    "http://web.archive.org/web/20000115/http://www.hindustantimes.com:80/",
    "http://web.archive.org/web/20000315/http://www.hindustantimes.com:80/",
    "http://web.archive.org/web/20000615/http://www.hindustantimes.com:80/",
    "http://web.archive.org/web/20000915/http://www.hindustantimes.com:80/",
    "http://web.archive.org/web/20001215/http://www.hindustantimes.com:80/",

    # NDTV
    "http://web.archive.org/web/20000115/http://www.ndtv.com:80/",
    "http://web.archive.org/web/20000615/http://www.ndtv.com:80/",
    "http://web.archive.org/web/20001215/http://www.ndtv.com:80/",

    # Outlook India
    "http://web.archive.org/web/20000115/http://www.outlookindia.com:80/",
    "http://web.archive.org/web/20000615/http://www.outlookindia.com:80/",
    "http://web.archive.org/web/20001215/http://www.outlookindia.com:80/",

    # Deccan Herald
    "http://web.archive.org/web/20000115/http://www.deccanherald.com:80/",
    "http://web.archive.org/web/20000615/http://www.deccanherald.com:80/",
    "http://web.archive.org/web/20001215/http://www.deccanherald.com:80/",

    # Indian Express
    "http://web.archive.org/web/20000115/http://indianexpress.com:80/",
    "http://web.archive.org/web/20000615/http://indianexpress.com:80/",
    "http://web.archive.org/web/20001215/http://indianexpress.com:80/",

    # The Statesman
    "http://web.archive.org/web/20000115/http://www.thestatesman.net:80/",
    "http://web.archive.org/web/20000615/http://www.thestatesman.net:80/",
    "http://web.archive.org/web/20001215/http://www.thestatesman.net:80/",

    # Sify
    "http://web.archive.org/web/20000115/http://www.sify.com:80/",
    "http://web.archive.org/web/20000615/http://www.sify.com:80/",
    "http://web.archive.org/web/20001215/http://www.sify.com:80/",

    # DNA India
    "http://web.archive.org/web/20000615/http://www.dnaindia.com:80/",
    "http://web.archive.org/web/20001215/http://www.dnaindia.com:80/",

    # Economic Times
    "http://web.archive.org/web/20000615/http://economictimes.indiatimes.com:80/",
    "http://web.archive.org/web/20001215/http://economictimes.indiatimes.com:80/",

    # Moneycontrol
    "http://web.archive.org/web/20000615/http://www.moneycontrol.com:80/",
    "http://web.archive.org/web/20001215/http://www.moneycontrol.com:80/",

    # India Today
    "http://web.archive.org/web/20000615/http://www.indiatoday.in:80/",
    "http://web.archive.org/web/20001215/http://www.indiatoday.in:80/",

    # Frontline
    "http://web.archive.org/web/20000615/http://frontline.thehindu.com:80/",
    "http://web.archive.org/web/20001215/http://frontline.thehindu.com:80/",

    # Livemint
    "http://web.archive.org/web/20000615/http://www.livemint.com:80/",
    "http://web.archive.org/web/20001215/http://www.livemint.com:80/",

    # Daily Pioneer
    "http://web.archive.org/web/20000615/http://www.dailypioneer.com:80/",
    "http://web.archive.org/web/20001215/http://www.dailypioneer.com:80/",

    # OneIndia
    "http://web.archive.org/web/20000615/http://www.oneindia.com:80/",
    "http://web.archive.org/web/20001215/http://www.oneindia.com:80/",
]


def main():
    session = get_session()
    existing_urls = get_existing_urls()
    discovered_links = set()

    # ============================================
    # PHASE 1: Crawl entry pages to discover links
    # ============================================
    logger.info("=" * 60)
    logger.info("PHASE 1: Crawling entry pages for article links")
    logger.info("=" * 60)

    for entry_url in ENTRY_PAGES:
        logger.info(f"  Fetching: {entry_url[:80]}...")
        html, final_url = fetch_page(session, entry_url)
        if not html:
            logger.info(f"    FAILED")
            continue

        with stats_lock:
            stats["pages_fetched"] += 1

        # Extract the domain from the entry URL
        domain_match = re.search(r'http://([^:/]+)', entry_url.split("/web/")[1] if "/web/" in entry_url else entry_url)
        source_domain = domain_match.group(1) if domain_match else ""

        links = extract_article_links(html, source_domain)
        new_links = links - existing_urls - discovered_links
        discovered_links.update(new_links)

        with stats_lock:
            stats["links_found"] += len(links)

        logger.info(f"    Found {len(links)} links, {len(new_links)} new (total discovered: {len(discovered_links)})")

        # Stop early if we have enough
        if len(discovered_links) >= 3000:
            logger.info(f"  Reached 3000 discovered links, stopping crawl")
            break

    logger.info(f"\nPhase 1 done: {len(discovered_links)} unique article links discovered")

    # ============================================
    # PHASE 2: Fetch and extract articles
    # ============================================
    logger.info("\n" + "=" * 60)
    logger.info("PHASE 2: Fetching and extracting articles")
    logger.info("=" * 60)

    links_list = list(discovered_links)
    logger.info(f"  Processing {len(links_list)} article URLs")

    def fetch_one(url):
        slug = get_slug_from_url(url)
        # Construct Wayback URL
        wb_url = f"http://web.archive.org/web/2000/{url}"
        return extract_article_content(session, wb_url, url, slug)

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(fetch_one, url): url for url in links_list}
        for f in as_completed(futures):
            result = f.result()
            with stats_lock:
                stats["articles_fetched"] += 1
                if stats["articles_fetched"] % 100 == 0:
                    logger.info(f"  Fetched {stats['articles_fetched']}/{len(links_list)}, added {stats['added']}")

    # SUMMARY
    logger.info(f"\n{'='*60}")
    logger.info(f"FINAL: {stats['added']} added | Pages crawled: {stats['pages_fetched']} | Links found: {stats['links_found']} | Errors: {stats['errors']}")
    logger.info(f"{'='*60}")

    return stats["added"]


if __name__ == "__main__":
    total = main()
    print(f"\n=== TOTAL ENQUEUED: {total} ===")
