"""Resilient 2000 scraper with retry, cooldown, and progress save/restore.

CDX API is rate-sensitive and gives 504s. This script:
- Saves fetched CDX URLs to disk (resume capability)
- Retries CDX queries with exponential backoff
- Uses 15s between CDX queries
- Concurrent article fetching (6 workers)
- Cooldown on 504 errors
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
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("scrape_2000_resilient.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

CDX_BASE = "http://web.archive.org/cdx/search/cdx"
WB_BASE = "http://web.archive.org/web"
YEAR = 2000
SHARD_ID = 4
MIN_BODY_LEN = 100
CDX_DELAY = 15
FETCH_DELAY = 2.5
MAX_WORKERS = 6
CDX_LIMIT = 150
PROGRESS_FILE = "data/2000_cdx_progress.json"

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
MONTHS = [f"{m:02d}" for m in range(1, 13)]

SKIP_PATTERNS = [
    "/index.html", "/index.htm", "/sitemap", "/about", "/contact",
    "/privacy", "/terms", "/rss", "/feed", "/tag/", "/category/",
    "/author/", "/page/", ".css", ".js", ".jpg", ".png", ".gif",
    ".ico", ".xml", ".txt", "/search", "/login", "/signup",
    "/subscribe", "/advert", "/ads/", "/promo", "/gallery/",
    "/video/", "/podcast/", "/slideshow/", "/photo/",
    "/print/", "/email/", "/share/", "/comment/",
    "/forum/", "/poll/", "/weather", "/horoscope",
    "/astrology", "/entertainment/", "/bollywood/",
    "/lifestyle/", "/health/", "/education/",
]

write_lock = Lock()
stats_lock = Lock()
stats = {"added": 0, "errors": 0, "skipped": 0, "cdx_entries": 0, "cdx_failures": 0}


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
    if not path or path in ("", "index.html", "index.htm", "default.asp", "default.aspx"):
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
        return 20000101 <= int(timestamp[:8]) <= 20001231
    except:
        return False


def load_progress():
    if os.path.exists(PROGRESS_FILE):
        with open(PROGRESS_FILE) as f:
            return json.load(f)
    return {"completed_queries": [], "total_added": 0}


def save_progress(progress):
    os.makedirs(os.path.dirname(PROGRESS_FILE), exist_ok=True)
    with open(PROGRESS_FILE, "w") as f:
        json.dump(progress, f)


def cdx_query(session, domain, path_filter="", limit=CDX_LIMIT):
    """Query CDX with retry on 504."""
    url_pattern = f"{domain}{path_filter}*" if path_filter else f"{domain}/*"
    cdx_url = (
        f"{CDX_BASE}?url={url_pattern}"
        f"&from={YEAR}0101&to={YEAR}1231"
        f"&output=json&fl=timestamp,original,statuscode,mimetype"
        f"&filter=statuscode:200&filter=mimetype:text/html"
        f"&limit={limit}&collapse=urlkey"
    )

    for attempt in range(3):
        time.sleep(CDX_DELAY)
        try:
            resp = session.get(cdx_url, timeout=180)
            if resp.status_code == 200:
                try:
                    data = resp.json()
                    if len(data) >= 2:
                        return data[1:]
                    return []
                except json.JSONDecodeError:
                    logger.warning(f"  CDX JSON decode error for {url_pattern}")
                    return []
            elif resp.status_code == 504:
                wait = 60 * (attempt + 1)
                logger.warning(f"  CDX 504 for {url_pattern}, cooling down {wait}s (attempt {attempt+1}/3)")
                time.sleep(wait)
                continue
            else:
                logger.warning(f"  CDX HTTP {resp.status_code} for {url_pattern}")
                return []
        except requests.exceptions.Timeout:
            logger.warning(f"  CDX timeout for {url_pattern}, attempt {attempt+1}/3")
            time.sleep(30)
        except Exception as e:
            logger.warning(f"  CDX error: {e}")
            time.sleep(10)

    with stats_lock:
        stats["cdx_failures"] += 1
    return []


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


def process_query(session, domain, slug, existing_urls, seen_urls, path_filter=""):
    """Process a single CDX query + fetch articles."""
    label = f"{domain}{path_filter}" if path_filter else domain
    entries = cdx_query(session, domain, path_filter=path_filter)

    with stats_lock:
        stats["cdx_entries"] += len(entries)

    if not entries:
        return 0

    candidates = []
    for entry in entries:
        if len(entry) < 2:
            continue
        ts, orig_url = entry[0], entry[1]
        if is_good_date(ts) and is_article_url(orig_url):
            with stats_lock:
                if orig_url not in seen_urls and orig_url not in existing_urls:
                    seen_urls.add(orig_url)
                    candidates.append((ts, orig_url))

    if not candidates:
        return 0

    logger.info(f"  {label}: {len(candidates)} candidates from {len(entries)} CDX")

    added = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {}
        for ts, orig_url in candidates:
            wb_url = f"{WB_BASE}/{ts}id_/{orig_url}"
            f = executor.submit(fetch_article, session, wb_url, orig_url, ts, slug)
            futures[f] = orig_url

        for f in as_completed(futures):
            if f.result():
                added += 1

    return added


def main():
    session = get_session()
    seen_urls = set()
    existing_urls = get_existing_urls()
    progress = load_progress()
    completed = set(progress.get("completed_queries", []))
    logger.info(f"Loaded progress: {len(completed)} completed queries, {progress.get('total_added',0)} previously added")

    def query_key(domain, path=""):
        return f"{domain}|{path}"

    def mark_done(key):
        completed.add(key)
        progress["completed_queries"] = list(completed)
        progress["total_added"] = stats["added"]
        save_progress(progress)

    # ============================================
    # PHASE 1: Main domain queries
    # ============================================
    logger.info("=" * 60)
    logger.info("PHASE 1: Main domain CDX queries")
    logger.info("=" * 60)

    for domain, slug in DOMAINS:
        key = query_key(domain)
        if key in completed:
            logger.info(f"  SKIP {domain} (already done)")
            continue
        logger.info(f"\n--- {slug} ({domain}) ---")
        added = process_query(session, domain, slug, existing_urls, seen_urls)
        logger.info(f"  {slug}: +{added}")
        mark_done(key)
        gc.collect()

    logger.info(f"\nPhase 1 done: {stats['added']} total")

    # ============================================
    # PHASE 2: Section queries for priority domains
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
            key = query_key(domain, section)
            if key in completed:
                continue
            logger.info(f"\n--- {slug} {section} ---")
            added = process_query(session, domain, slug, existing_urls, seen_urls, path_filter=section)
            if added > 0:
                logger.info(f"  {slug}{section}: +{added}")
            mark_done(key)
            gc.collect()

    logger.info(f"\nPhase 2 done: {stats['added']} total")

    # ============================================
    # PHASE 3: Year-path queries
    # ============================================
    logger.info("\n" + "=" * 60)
    logger.info("PHASE 3: Year-path queries")
    logger.info("=" * 60)

    year_domains = [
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

    for domain, slug in year_domains:
        for path in year_paths:
            key = query_key(domain, path)
            if key in completed:
                continue
            logger.info(f"\n--- {slug} {path} ---")
            added = process_query(session, domain, slug, existing_urls, seen_urls, path_filter=path)
            if added > 0:
                logger.info(f"  {slug}{path}: +{added}")
            mark_done(key)
            gc.collect()

    logger.info(f"\nPhase 3 done: {stats['added']} total")

    # ============================================
    # PHASE 4: Monthly paths
    # ============================================
    logger.info("\n" + "=" * 60)
    logger.info("PHASE 4: Monthly paths")
    logger.info("=" * 60)

    monthly_domains = [
        ("rediff.com", "rediff"),
        ("www.thehindu.com", "the_hindu"),
        ("www.tribuneindia.com", "the_tribune"),
        ("telegraphindia.com", "the_telegraph"),
        ("timesofindia.indiatimes.com", "toi"),
    ]

    for domain, slug in monthly_domains:
        for month in MONTHS:
            path = f"/{YEAR}/{month}/"
            key = query_key(domain, path)
            if key in completed:
                continue
            logger.info(f"\n--- {slug} {path} ---")
            added = process_query(session, domain, slug, existing_urls, seen_urls, path_filter=path)
            if added > 0:
                logger.info(f"  {slug}{path}: +{added}")
            mark_done(key)
            gc.collect()

    # ============================================
    # SUMMARY
    # ============================================
    logger.info(f"\n{'='*60}")
    logger.info(f"FINAL: {stats['added']} enqueued | CDX: {stats['cdx_entries']} | Errors: {stats['errors']} | CDX failures: {stats['cdx_failures']}")
    logger.info(f"{'='*60}")

    return stats["added"]


if __name__ == "__main__":
    total = main()
    print(f"\n=== TOTAL ENQUEUED: {total} ===")
