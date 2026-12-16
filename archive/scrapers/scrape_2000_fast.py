"""Fast 2000 scraper with concurrent fetching.

Strategy:
- CDX queries: 5s delay (respectful but faster)
- Article fetching: 8 concurrent workers, 2s delay each
- Smart section queries (only for productive domains)
- Per-domain cap to keep diversity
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
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("scrape_2000_fast.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

CDX_BASE = "http://web.archive.org/cdx/search/cdx"
YEAR = 2000
SHARD_ID = 4
MIN_BODY_LEN = 100
CDX_DELAY = 5
FETCH_DELAY = 2
MAX_WORKERS = 8
PER_DOMAIN_CAP = 200

DOMAINS = [
    ("rediff.com", "rediff"),
    ("www.rediff.com", "rediff"),
    ("www.tribuneindia.com", "the_tribune"),
    ("www.deccanherald.com", "deccan_herald"),
    ("www.thestatesman.net", "the_statesman"),
    ("telegraphindia.com", "the_telegraph"),
    ("www.telegraphindia.com", "the_telegraph"),
    ("timesofindia.indiatimes.com", "toi"),
    ("www.thehindu.com", "the_hindu"),
    ("indianexpress.com", "indian_express"),
    ("www.indianexpress.com", "indian_express"),
    ("www.hindustantimes.com", "hindustan_times"),
    ("ndtv.com", "ndtv"),
    ("www.ndtv.com", "ndtv"),
    ("www.outlookindia.com", "outlook"),
    ("indiatoday.in", "india_today"),
    ("www.indiatoday.in", "india_today"),
    ("economictimes.indiatimes.com", "economic_times"),
    ("www.livemint.com", "livemint"),
    ("www.moneycontrol.com", "moneycontrol"),
    ("www.dnaindia.com", "dna"),
    ("www.dailypioneer.com", "dailypioneer"),
    ("www.firstpost.com", "firstpost"),
    ("www.sify.com", "sify"),
    ("www.oneindia.com", "oneindia"),
    ("frontline.thehindu.com", "frontline"),
    ("www.tehelka.com", "tehelka"),
]

SECTIONS = ["/news/", "/india/", "/politics/", "/world/", "/business/"]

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

write_lock = Lock()
stats_lock = Lock()
stats = {"added": 0, "errors": 0, "skipped": 0, "cdx_entries": 0}


def get_session():
    s = requests.Session()
    s.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Media Analysis Project)",
    })
    return s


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
    if re.search(r"\d{4}[-/]\d{2}[-/]\d{2}", url):
        return True
    if re.search(r"/\d{5,}", url):
        return True
    if re.search(r"/(article|story|news|india|politics|world|sport|cricket|report|feature|interview|editorial|opinion)/", url_lower):
        return True
    if len(path) > 15:
        return True
    return False


def is_good_date(timestamp):
    try:
        ts = int(timestamp[:8])
        return 20000101 <= ts <= 20001231
    except:
        return False


def fetch_article(session, wb_url, original_url, timestamp, slug):
    """Fetch and extract a single article. Thread-safe."""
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

        date = None
        if meta and meta.date:
            date = meta.date
        if not date:
            m = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", original_url)
            if m:
                date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

        date_str = date or f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"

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


def cdx_query(session, domain, path_filter="", limit=500):
    url_pattern = f"{domain}{path_filter}*" if path_filter else f"{domain}/*"
    cdx_url = (
        f"{CDX_BASE}?url={url_pattern}"
        f"&from={YEAR}0101&to={YEAR}1231"
        f"&output=json&fl=timestamp,original,statuscode,mimetype"
        f"&filter=statuscode:200&filter=mimetype:text/html"
        f"&limit={limit}&collapse=urlkey"
    )
    time.sleep(CDX_DELAY)
    try:
        resp = session.get(cdx_url, timeout=180)
        if resp.status_code != 200:
            return []
        data = resp.json()
        if len(data) < 2:
            return []
        return data[1:]
    except Exception as e:
        logger.warning(f"  CDX error: {e}")
        return []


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


def process_domain(session, domain, slug, existing_urls, seen_urls, limit=500, path_filter=""):
    """Process a single domain query and fetch articles concurrently."""
    label = f"{domain}{path_filter}" if path_filter else domain
    entries = cdx_query(session, domain, path_filter=path_filter, limit=limit)

    with stats_lock:
        stats["cdx_entries"] += len(entries)

    if not entries:
        return 0

    candidates = []
    for entry in entries:
        if len(entry) < 4:
            continue
        ts, orig_url = entry[0], entry[1]
        if is_good_date(ts) and is_article_url(orig_url):
            if orig_url not in seen_urls and orig_url not in existing_urls:
                with stats_lock:
                    seen_urls.add(orig_url)
                candidates.append((ts, orig_url))

    if not candidates:
        return 0

    logger.info(f"  {label}: {len(candidates)} candidates from {len(entries)} CDX entries")

    # Cap per domain
    if len(candidates) > PER_DOMAIN_CAP:
        candidates = candidates[:PER_DOMAIN_CAP]

    # Fetch concurrently
    added = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {}
        for ts, orig_url in candidates:
            wb_url = f"http://web.archive.org/web/{ts}id_/{orig_url}"
            f = executor.submit(fetch_article, session, wb_url, orig_url, ts, slug)
            futures[f] = orig_url

        for f in as_completed(futures):
            result = f.result()
            if result:
                added += 1

    return added


def main():
    session = get_session()
    seen_urls = set()
    existing_urls = get_existing_urls()

    # ============================================
    # PHASE 1: Main domain CDX queries
    # ============================================
    logger.info("=" * 60)
    logger.info("PHASE 1: Main domain CDX queries")
    logger.info("=" * 60)

    for domain, slug in DOMAINS:
        logger.info(f"\n--- {slug} ({domain}) ---")
        added = process_domain(session, domain, slug, existing_urls, seen_urls, limit=500)
        logger.info(f"  {slug}: +{added} articles")
        gc.collect()

    logger.info(f"\nPhase 1 done: {stats['added']} total")

    # ============================================
    # PHASE 2: Section queries for productive domains
    # ============================================
    logger.info("\n" + "=" * 60)
    logger.info("PHASE 2: Section-based CDX queries")
    logger.info("=" * 60)

    section_domains = [
        ("rediff.com", "rediff"),
        ("www.rediff.com", "rediff"),
        ("www.thehindu.com", "the_hindu"),
        ("www.tribuneindia.com", "the_tribune"),
        ("www.deccanherald.com", "deccan_herald"),
        ("telegraphindia.com", "the_telegraph"),
        ("www.telegraphindia.com", "the_telegraph"),
        ("timesofindia.indiatimes.com", "toi"),
        ("indianexpress.com", "indian_express"),
        ("www.hindustantimes.com", "hindustan_times"),
        ("www.outlookindia.com", "outlook"),
        ("ndtv.com", "ndtv"),
        ("www.ndtv.com", "ndtv"),
        ("economictimes.indiatimes.com", "economic_times"),
        ("www.sify.com", "sify"),
    ]

    for domain, slug in section_domains:
        for section in SECTIONS:
            logger.info(f"\n--- {slug} {section} ---")
            added = process_domain(session, domain, slug, existing_urls, seen_urls,
                                   limit=300, path_filter=section)
            if added > 0:
                logger.info(f"  {slug}{section}: +{added}")
            gc.collect()

    logger.info(f"\nPhase 2 done: {stats['added']} total")

    # ============================================
    # PHASE 3: Year-path queries
    # ============================================
    logger.info("\n" + "=" * 60)
    logger.info("PHASE 3: Year-path queries")
    logger.info("=" * 60)

    year_path_domains = [
        ("rediff.com", "rediff"),
        ("www.thehindu.com", "the_hindu"),
        ("www.tribuneindia.com", "the_tribune"),
        ("telegraphindia.com", "the_telegraph"),
        ("www.deccanherald.com", "deccan_herald"),
        ("timesofindia.indiatimes.com", "toi"),
        ("indianexpress.com", "indian_express"),
        ("www.hindustantimes.com", "hindustan_times"),
        ("www.outlookindia.com", "outlook"),
        ("ndtv.com", "ndtv"),
    ]

    year_paths = ["/2000/", "/news/2000/", "/india/2000/"]

    for domain, slug in year_path_domains:
        for path in year_paths:
            logger.info(f"\n--- {slug} {path} ---")
            added = process_domain(session, domain, slug, existing_urls, seen_urls,
                                   limit=300, path_filter=path)
            if added > 0:
                logger.info(f"  {slug}{path}: +{added}")
            gc.collect()

    logger.info(f"\nPhase 3 done: {stats['added']} total")

    # ============================================
    # PHASE 4: Monthly paths for best domains
    # ============================================
    logger.info("\n" + "=" * 60)
    logger.info("PHASE 4: Monthly paths")
    logger.info("=" * 60)

    months = [f"{m:02d}" for m in range(1, 13)]
    monthly_domains = [
        ("rediff.com", "rediff"),
        ("www.thehindu.com", "the_hindu"),
        ("www.tribuneindia.com", "the_tribune"),
        ("telegraphindia.com", "the_telegraph"),
        ("timesofindia.indiatimes.com", "toi"),
    ]

    for domain, slug in monthly_domains:
        for month in months:
            path = f"/{YEAR}/{month}/"
            logger.info(f"\n--- {slug} {path} ---")
            added = process_domain(session, domain, slug, existing_urls, seen_urls,
                                   limit=200, path_filter=path)
            if added > 0:
                logger.info(f"  {slug}{path}: +{added}")
            gc.collect()

    # ============================================
    # SUMMARY
    # ============================================
    logger.info(f"\n{'='*60}")
    logger.info(f"FINAL: {stats['added']} enqueued | CDX: {stats['cdx_entries']} | Errors: {stats['errors']} | Skipped: {stats['skipped']}")
    logger.info(f"{'='*60}")

    return stats["added"]


if __name__ == "__main__":
    total = main()
    print(f"\n=== TOTAL ENQUEUED: {total} ===")
