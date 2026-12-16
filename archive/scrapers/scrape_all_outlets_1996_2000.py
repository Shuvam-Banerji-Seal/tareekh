"""Scrape ALL major Indian news outlets for 1996-2000 via CDX API.

Strategy:
1. Section-specific CDX queries (user's spec) - fast, may return 0 for early years
2. Year-in-URL CDX queries - catches outlets that used /YYYY/ paths
3. matchType=host CDX queries for smaller domains - catches everything
4. Existing CDX URL data files as fallback source
Extracts with trafilatura, checks duplicates, enqueues to shard.

Log: data/logs/all_outlets_1996_2000.log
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
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from db_queue import enqueue_to_shard

LOG_PATH = "data/logs/all_outlets_1996_2000.log"
import os
os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

CDX_BASE = "http://web.archive.org/cdx/search/cdx"
CDX_DELAY = 5
FETCH_DELAY = 2
MAX_WORKERS = 5
MIN_BODY_LEN = 100
SHARD_ID = 7
PER_QUERY_CAP = 500
CDX_TIMEOUT = 120

SKIP_PATTERNS = [
    "/index.html", "/index.htm", "/sitemap", "/about", "/contact",
    "/privacy", "/terms", "/rss", "/feed", "/tag/", "/category/",
    "/author/", "/page/", ".css", ".js", ".jpg", ".png", ".gif",
    ".ico", ".xml", ".txt", "/search", "/login", "/signup",
    "/subscribe", "/advert", "/ads/", "/promo", "/gallery/",
    "/video/", "/podcast/", "/slideshow/", "/photo/",
    "/print/", "/email/", "/share/", "/comment/",
    "/forum/", "/poll/", "/weather", "/horoscope",
    "/astrology", "/entertainment/", "/bollywood/", "/movies/",
    "/lifestyle/", "/health/", "/education/", "/technology/",
]

# Section-specific CDX queries (user's spec)
SECTION_QUERIES = [
    ("timesofindia.indiatimes.com", ["/news/", "/india/", "/business/", "/sports/"], "toi"),
    ("www.thehindu.com", ["/news/", "/business/", "/opinion/"], "the_hindu"),
    ("indianexpress.com", ["/news/", "/india/"], "indian_express"),
    ("www.hindustantimes.com", ["/india-news/", "/world-news/"], "hindustan_times"),
    ("ndtv.com", ["/india-news/", "/world-news/"], "ndtv"),
    ("www.outlookindia.com", ["/national/", "/international/"], "outlook"),
    ("indiatoday.in", ["/india/", "/world/"], "india_today"),
    ("www.deccanherald.com", ["/india/", "/world/"], "deccan_herald"),
    ("www.tribuneindia.com", ["/news/", "/nation/"], "the_tribune"),
    ("www.thestatesman.net", ["/nation/", "/world/"], "the_statesman"),
    ("www.dnaindia.com", ["/report/", "/nation/"], "dna"),
]

# Year-in-URL CDX queries (outlets that used /YYYY/ paths)
YEAR_IN_URL_QUERIES = [
    ("thehindu.com", "the_hindu"),
    ("www.thehindu.com", "the_hindu"),
    ("timesofindia.indiatimes.com", "toi"),
    ("indianexpress.com", "indian_express"),
    ("www3.indianexpress.com", "indian_express"),
    ("hindustantimes.com", "hindustan_times"),
    ("www.hindustantimes.com", "hindustan_times"),
    ("ndtv.com", "ndtv"),
    ("outlookindia.com", "outlook"),
    ("www.outlookindia.com", "outlook"),
    ("indiatoday.in", "india_today"),
    ("deccanherald.com", "deccan_herald"),
    ("www.deccanherald.com", "deccan_herald"),
    ("tribuneindia.com", "the_tribune"),
    ("www.tribuneindia.com", "the_tribune"),
    ("thestatesman.net", "the_statesman"),
    ("www.thestatesman.net", "the_statesman"),
    ("dnaindia.com", "dna"),
    ("www.dnaindia.com", "dna"),
]

# Slug to outlet mapping for DB
SLUG_TO_OUTLET = {
    "toi": "toi",
    "the_hindu": "the_hindu",
    "indian_express": "indian_express",
    "hindustan_times": "hindustan_times",
    "ndtv": "ndtv",
    "outlook": "outlook",
    "india_today": "india_today",
    "deccan_herald": "deccan_herald",
    "the_tribune": "the_tribune",
    "the_statesman": "the_statesman",
    "dna": "dna",
}

write_lock = Lock()
stats_lock = Lock()
stats = {
    "added": 0,
    "errors": 0,
    "cdx_queries": 0,
    "cdx_entries": 0,
    "cdx_empty": 0,
    "cdx_timeout": 0,
    "per_outlet_year": defaultdict(lambda: defaultdict(int)),
}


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
        for year in range(1996, 2001):
            rows = conn.execute(
                "SELECT canonical_url FROM articles WHERE published_date >= ? AND published_date <= ?",
                (f"{year}-01-01", f"{year}-12-31")
            ).fetchall()
            for row in rows:
                if row[0]:
                    urls.add(row[0])
        conn.close()
        logger.info(f"Loaded {len(urls)} existing URLs for 1996-2000")
    except Exception as e:
        logger.warning(f"Could not load existing URLs: {e}")
    return urls


def is_article_url(url):
    url_lower = url.lower()
    for p in SKIP_PATTERNS:
        if p in url_lower:
            return False
    path = url.split("//", 1)[-1]
    if "/" in path:
        path = path.split("/", 1)[-1]
    else:
        path = ""
    if not path or path in ("", "index.html", "index.htm", "default.asp"):
        return False
    full_path = url.split("//", 1)[-1]
    if full_path.count("/") < 2:
        return False
    if re.search(r"/\d{5,}", url):
        return True
    if re.search(r"/(article|story|news|india|politics|world|sport|cricket|report|feature|interview|editorial|opinion|national)/", url_lower):
        return True
    if len(path) > 15:
        return True
    return False


def is_date_in_year(timestamp, year):
    try:
        ts = int(timestamp[:8])
        return int(f"{year}0101") <= ts <= int(f"{year}1231")
    except:
        return False


def cdx_query(session, url_pattern, year, limit=500, use_date_filter=True):
    """Query CDX API. Returns list of [timestamp, original]."""
    params = {
        "url": url_pattern,
        "output": "json",
        "fl": "timestamp,original",
        "filter": "statuscode:200",
        "limit": str(limit),
        "collapse": "urlkey",
    }
    if use_date_filter:
        params["from"] = f"{year}0101"
        params["to"] = f"{year}1231"

    time.sleep(CDX_DELAY)
    try:
        resp = session.get(CDX_BASE, params=params, timeout=CDX_TIMEOUT)
        with stats_lock:
            stats["cdx_queries"] += 1
        if resp.status_code == 200:
            data = resp.json()
            if len(data) < 2:
                with stats_lock:
                    stats["cdx_empty"] += 1
                return []
            with stats_lock:
                stats["cdx_entries"] += len(data) - 1
            return data[1:]
        elif resp.status_code in (503, 504):
            with stats_lock:
                stats["cdx_timeout"] += 1
            return []
        else:
            return []
    except requests.exceptions.Timeout:
        with stats_lock:
            stats["cdx_timeout"] += 1
            stats["cdx_queries"] += 1
        return []
    except Exception:
        with stats_lock:
            stats["cdx_queries"] += 1
        return []


def fetch_article(session, wb_url, original_url, timestamp, slug, year):
    """Fetch and extract a single article from Wayback Machine."""
    try:
        time.sleep(FETCH_DELAY)
        resp = session.get(wb_url, timeout=45)
        if resp.status_code != 200:
            return None

        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                   include_links=False, url=original_url)
        if not body or len(body) < MIN_BODY_LEN:
            return None

        meta = extract_metadata(resp.text, default_url=original_url)
        title = ""
        if meta and meta.title:
            title = meta.title
        if not title:
            m = re.search(r'<title[^>]*>(.*?)</title>', resp.text, re.IGNORECASE | re.DOTALL)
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
        if not date_str:
            date_str = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"

        if not date_str.startswith(str(year)):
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
            stats["per_outlet_year"][slug][year] += 1
            if stats["added"] % 25 == 0:
                logger.info(f"  [TOTAL {stats['added']}] {slug} {year}: {title[:60]}")

        return article_data

    except Exception as e:
        with stats_lock:
            stats["errors"] += 1
        return None


def process_cdx_results(session, entries, slug, year, existing_urls, seen_urls):
    """Filter, dedup, fetch articles from CDX results."""
    candidates = []
    for entry in entries:
        if len(entry) < 2:
            continue
        ts, orig_url = entry[0], entry[1]
        if is_date_in_year(ts, year) and is_article_url(orig_url):
            if orig_url not in seen_urls and orig_url not in existing_urls:
                seen_urls.add(orig_url)
                candidates.append((ts, orig_url))

    if not candidates:
        return 0

    added = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {}
        for ts, orig_url in candidates:
            wb_url = f"http://web.archive.org/web/{ts}id_/{orig_url}"
            f = executor.submit(fetch_article, session, wb_url, orig_url, ts, slug, year)
            futures[f] = orig_url

        for f in as_completed(futures):
            result = f.result()
            if result:
                added += 1

    return added


def load_cdx_url_files(year, existing_urls, seen_urls):
    """Load URLs from existing CDX data files."""
    urls = []
    files_to_try = [
        f"data/cdx_urls_{year}.jsonl",
        f"cdx_urls_{year}.jsonl",
    ]
    for filepath in files_to_try:
        if os.path.exists(filepath):
            logger.info(f"  Loading CDX file: {filepath}")
            with open(filepath) as f:
                for line in f:
                    try:
                        a = json.loads(line)
                        url = a.get("url", "")
                        ts = a.get("ts", a.get("timestamp", ""))
                        slug = a.get("slug", "")
                        if url and ts and url not in seen_urls and url not in existing_urls:
                            seen_urls.add(url)
                            urls.append((ts, url, slug))
                    except:
                        pass
            logger.info(f"  Loaded {len(urls)} URLs from file")
    return urls


def main():
    session = get_session()
    existing_urls = get_existing_urls()
    seen_urls = set()

    for year in range(1996, 2001):
        logger.info(f"\n{'='*60}")
        logger.info(f"YEAR {year}")
        logger.info(f"{'='*60}")

        year_added = 0

        # ============================================
        # PHASE 1: Section-specific CDX queries
        # ============================================
        logger.info(f"\n--- Phase 1: Section-specific queries ---")
        for domain, sections, slug in SECTION_QUERIES:
            for section in sections:
                url_pattern = f"{domain}{section}"
                entries = cdx_query(session, url_pattern, year, limit=PER_QUERY_CAP)
                if entries:
                    added = process_cdx_results(session, entries, slug, year, existing_urls, seen_urls)
                    year_added += added
                    if added > 0:
                        logger.info(f"  {url_pattern}: +{added} ({len(entries)} CDX)")
                gc.collect()

        # ============================================
        # PHASE 2: Year-in-URL CDX queries
        # ============================================
        logger.info(f"\n--- Phase 2: Year-in-URL queries ---")
        for domain, slug in YEAR_IN_URL_QUERIES:
            url_pattern = f"{domain}/{year}/*"
            entries = cdx_query(session, url_pattern, year, limit=PER_QUERY_CAP)
            if entries:
                added = process_cdx_results(session, entries, slug, year, existing_urls, seen_urls)
                year_added += added
                if added > 0:
                    logger.info(f"  {url_pattern}: +{added} ({len(entries)} CDX)")
            gc.collect()

        # ============================================
        # PHASE 3: Load from existing CDX URL files
        # ============================================
        logger.info(f"\n--- Phase 3: CDX URL files ---")
        file_urls = load_cdx_url_files(year, existing_urls, seen_urls)
        if file_urls:
            logger.info(f"  Processing {len(file_urls)} URLs from files")
            # Filter by year and slug
            for ts, url, slug in file_urls:
                if not slug or slug == "unknown":
                    continue
                if not is_date_in_year(ts, year):
                    continue
                if not is_article_url(url):
                    continue
                # Try to fetch
                wb_url = f"http://web.archive.org/web/{ts}id_/{url}"
                result = fetch_article(session, wb_url, url, ts, slug, year)
                if result:
                    year_added += 1
                gc.collect()

        # Year subtotal
        year_total = sum(stats["per_outlet_year"][s][year] for s in stats["per_outlet_year"])
        logger.info(f"\n--- Year {year} subtotal: {year_total} ---")

    # ============================================
    # FINAL SUMMARY
    # ============================================
    logger.info(f"\n{'='*60}")
    logger.info(f"FINAL SUMMARY")
    logger.info(f"{'='*60}")
    logger.info(f"Total enqueued: {stats['added']}")
    logger.info(f"CDX queries: {stats['cdx_queries']}")
    logger.info(f"CDX entries scanned: {stats['cdx_entries']}")
    logger.info(f"CDX empty: {stats['cdx_empty']}")
    logger.info(f"CDX timeouts: {stats['cdx_timeout']}")
    logger.info(f"Fetch errors: {stats['errors']}")
    logger.info("")

    all_slugs = sorted(stats["per_outlet_year"].keys())
    header = f"{'outlet':<20}" + "".join(f"{y:>8}" for y in range(1996, 2001)) + f"{'TOTAL':>8}"
    logger.info(header)
    logger.info("-" * len(header))
    grand_total = 0
    for slug in all_slugs:
        row_total = 0
        line = f"{slug:<20}"
        for y in range(1996, 2001):
            cnt = stats["per_outlet_year"][slug][y]
            line += f"{cnt:>8}"
            row_total += cnt
        line += f"{row_total:>8}"
        logger.info(line)
        grand_total += row_total

    logger.info("-" * len(header))
    totals_line = f"{'TOTAL':<20}" + "".join(
        f"{sum(stats['per_outlet_year'][s][y] for s in all_slugs):>8}" for y in range(1996, 2001)
    ) + f"{grand_total:>8}"
    logger.info(totals_line)

    print(f"\n=== GRAND TOTAL ENQUEUED: {stats['added']} ===")
    print(f"\n{header}")
    print("-" * len(header))
    for slug in all_slugs:
        row_total = 0
        line = f"{slug:<20}"
        for y in range(1996, 2001):
            cnt = stats["per_outlet_year"][slug][y]
            line += f"{cnt:>8}"
            row_total += cnt
        line += f"{row_total:>8}"
        print(line)
    print("-" * len(header))
    print(totals_line)

    return stats["added"]


if __name__ == "__main__":
    total = main()
    print(f"\n=== TOTAL ENQUEUED: {total} ===")
