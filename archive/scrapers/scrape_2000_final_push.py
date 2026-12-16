"""Final push to get 2000 articles from 1,220 to 2,500+.

Strategies:
1. CDX per domain (one at a time, 10s delays)
2. Section-based CDX: /news/, /india/, /politics/, /world/, /business/
3. Event-specific CDX searches
4. Lower body threshold (100 chars) for year 2000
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
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("scrape_2000_final_push.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

CDX_BASE = "https://web.archive.org/cdx/search/cdx"
YEAR = 2000
SHARD_ID = 4
MIN_BODY_LEN = 100

# All domains to try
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

# Section paths to try for each domain
SECTIONS = [
    "/news/", "/india/", "/politics/", "/world/", "/business/",
    "/report/", "/article/", "/sports/", "/cricket/",
    "/national/", "/international/", "/editorial/",
    "/opinion/", "/features/", "/special/",
]

# Event-specific paths
EVENT_PATHS = [
    "/2000/", "/news/2000/", "/india/2000/",
    "/jan/", "/feb/", "/mar/", "/apr/", "/may/", "/jun/",
    "/jul/", "/aug/", "/sep/", "/oct/", "/nov/", "/dec/",
    "/january/", "/february/", "/march/", "/april/",
    "/june/", "/july/", "/august/", "/september/",
    "/october/", "/november/", "/december/",
]

SKIP_PATTERNS = [
    "/index.html", "/index.htm", "/sitemap", "/about", "/contact",
    "/privacy", "/terms", "/rss", "/feed", "/tag/", "/category/",
    "/author/", "/page/", ".css", ".js", ".jpg", ".png", ".gif",
    ".ico", ".xml", ".txt", "/search", "/login", "/signup",
    "/subscribe", "/advert", "/ads/", "/promo", "/gallery/",
    "/video/", "/podcast/", "/slideshow/", "/photo/",
    "/print/", "/email/", "/share/", "/comment/",
    "/forum/", "/poll/", "/survey", "/weather", "/horoscope",
    "/astrology", "/entertainment/", "/bollywood/", "/movies/",
    "/lifestyle/", "/health/", "/education/", "/technology/",
]


def get_session():
    s = requests.Session()
    s.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Media Analysis Project)",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })
    return s


def is_article_url(url):
    url_lower = url.lower()
    for pattern in SKIP_PATTERNS:
        if pattern in url_lower:
            return False
    path = url.split("//", 1)[-1]
    if "/" in path:
        path = path.split("/", 1)[-1]
    else:
        path = ""
    if not path or path in ("", "index.html", "index.htm", "default.asp", "default.aspx"):
        return False
    # Must have some depth
    full_path = url.split("//", 1)[-1]
    if full_path.count("/") < 2:
        return False
    # Good signals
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


def fetch_with_retry(session, url, retries=3):
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=45)
            if resp.status_code == 200:
                return resp
            elif resp.status_code in (503, 429):
                wait = 2 ** (attempt + 2)
                logger.warning(f"HTTP {resp.status_code}, waiting {wait}s...")
                time.sleep(wait)
                continue
            else:
                return None
        except requests.exceptions.Timeout:
            time.sleep(3)
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            time.sleep(2)
    return None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < MIN_BODY_LEN:
        return None

    meta = extract_metadata(html, default_url=url)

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

    date = None
    if meta and meta.date:
        date = meta.date
    if not date:
        m = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", url)
        if m:
            date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    return {
        "body_text": body,
        "title": title,
        "author": author,
        "date": date,
    }


def cdx_query(session, domain, path_filter="", limit=500, delay=10):
    """Query CDX API with configurable delay."""
    url_pattern = f"{domain}{path_filter}*" if path_filter else f"{domain}/*"
    cdx_url = (
        f"{CDX_BASE}?url={url_pattern}"
        f"&from={YEAR}0101&to={YEAR}1231"
        f"&output=json&fl=timestamp,original,statuscode,mimetype"
        f"&filter=statuscode:200&filter=mimetype:text/html"
        f"&limit={limit}&collapse=urlkey"
    )
    logger.info(f"  CDX: {url_pattern} (limit={limit})")
    time.sleep(delay)
    try:
        resp = session.get(cdx_url, timeout=180)
        if resp.status_code != 200:
            logger.warning(f"  CDX HTTP {resp.status_code} for {domain}{path_filter}")
            return []
        data = resp.json()
        if len(data) < 2:
            return []
        return data[1:]
    except Exception as e:
        logger.warning(f"  CDX error for {domain}{path_filter}: {e}")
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
        logger.info(f"Loaded {len(urls)} existing 2000 URLs from DB")
    except Exception as e:
        logger.warning(f"Could not load existing URLs: {e}")
    return urls


def process_candidates(session, candidates, existing_urls, seen_urls, stats):
    """Fetch and enqueue article candidates."""
    for timestamp, original_url in candidates:
        if original_url in seen_urls or original_url in existing_urls:
            stats["skipped"] += 1
            continue
        seen_urls.add(original_url)

        wb_url = f"https://web.archive.org/web/{timestamp}id_/{original_url}"
        time.sleep(3)
        resp = fetch_with_retry(session, wb_url)
        if not resp:
            stats["errors"] += 1
            continue

        article = extract_article(resp.text, original_url)
        if not article:
            stats["errors"] += 1
            continue

        date_str = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"

        article_data = {
            "canonical_url": original_url,
            "title": article.get("title", ""),
            "body_text": article.get("body_text", ""),
            "published_date": article.get("date") or date_str,
            "outlet_slug": stats["current_slug"],
            "source_type": "wayback",
            "author": article.get("author", ""),
        }

        enqueue_to_shard(article_data, SHARD_ID)
        stats["added"] += 1

        if stats["added"] % 25 == 0:
            title = article.get("title", "untitled")[:60]
            logger.info(f"  [TOTAL {stats['added']}] {date_str}: {title}")


def main():
    session = get_session()
    stats = {"added": 0, "errors": 0, "skipped": 0, "cdx_entries": 0, "current_slug": ""}
    seen_urls = set()
    existing_urls = get_existing_urls()

    # ============================================
    # PHASE 1: Main domain CDX queries (10s delay)
    # ============================================
    logger.info("=" * 60)
    logger.info("PHASE 1: Main domain CDX queries")
    logger.info("=" * 60)

    for domain, slug in DOMAINS:
        stats["current_slug"] = slug
        site_added = 0
        logger.info(f"\n--- {slug} ({domain}) ---")

        entries = cdx_query(session, domain, limit=500, delay=10)
        stats["cdx_entries"] += len(entries)
        logger.info(f"  CDX returned {len(entries)} entries")

        candidates = []
        for entry in entries:
            if len(entry) < 4:
                continue
            ts, orig_url, sc, mt = entry[0], entry[1], entry[2], entry[3]
            if is_good_date(ts) and is_article_url(orig_url):
                candidates.append((ts, orig_url))

        logger.info(f"  {len(candidates)} article candidates")
        before = stats["added"]
        process_candidates(session, candidates, existing_urls, seen_urls, stats)
        site_added = stats["added"] - before
        logger.info(f"  {slug}: +{site_added} articles")
        gc.collect()

    logger.info(f"\nPhase 1 complete: {stats['added']} articles added")

    # ============================================
    # PHASE 2: Section-based CDX queries
    # ============================================
    logger.info("\n" + "=" * 60)
    logger.info("PHASE 2: Section-based CDX queries")
    logger.info("=" * 60)

    # Focus on domains that had good results in phase 1 or are known to work
    priority_domains = [
        ("rediff.com", "rediff"),
        ("www.rediff.com", "rediff"),
        ("www.thehindu.com", "the_hindu"),
        ("www.tribuneindia.com", "the_tribune"),
        ("www.deccanherald.com", "deccan_herald"),
        ("www.thestatesman.net", "the_statesman"),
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

    for domain, slug in priority_domains:
        stats["current_slug"] = slug
        for section in SECTIONS:
            logger.info(f"\n--- {slug} {section} ---")
            entries = cdx_query(session, domain, path_filter=section, limit=300, delay=10)
            stats["cdx_entries"] += len(entries)

            if not entries:
                continue

            candidates = []
            for entry in entries:
                if len(entry) < 4:
                    continue
                ts, orig_url = entry[0], entry[1]
                if is_good_date(ts) and is_article_url(orig_url):
                    candidates.append((ts, orig_url))

            if candidates:
                logger.info(f"  {len(candidates)} article candidates")
                before = stats["added"]
                process_candidates(session, candidates, existing_urls, seen_urls, stats)
                added = stats["added"] - before
                if added > 0:
                    logger.info(f"  {slug}{section}: +{added} articles")
            gc.collect()

    logger.info(f"\nPhase 2 complete: {stats['added']} total articles added")

    # ============================================
    # PHASE 3: Event-specific CDX queries
    # ============================================
    logger.info("\n" + "=" * 60)
    logger.info("PHASE 3: Event-specific CDX queries")
    logger.info("=" * 60)

    event_queries = [
        # Domain + path patterns for 2000 events
        ("rediff.com", "/news/2000/", "rediff"),
        ("rediff.com", "/india/2000/", "rediff"),
        ("rediff.com", "/cricket/2000/", "rediff"),
        ("www.thehindu.com", "/2000/", "the_hindu"),
        ("www.thehindu.com", "/news/2000/", "the_hindu"),
        ("www.thehindu.com", "/sports/2000/", "the_hindu"),
        ("www.tribuneindia.com", "/2000/", "the_tribune"),
        ("www.tribuneindia.com", "/news/2000/", "the_tribune"),
        ("www.deccanherald.com", "/2000/", "deccan_herald"),
        ("www.deccanherald.com", "/news/2000/", "deccan_herald"),
        ("telegraphindia.com", "/2000/", "the_telegraph"),
        ("telegraphindia.com", "/news/2000/", "the_telegraph"),
        ("timesofindia.indiatimes.com", "/2000/", "toi"),
        ("timesofindia.indiatimes.com", "/news/2000/", "toi"),
        ("indianexpress.com", "/2000/", "indian_express"),
        ("indianexpress.com", "/news/2000/", "indian_express"),
        ("www.hindustantimes.com", "/2000/", "hindustan_times"),
        ("www.hindustantimes.com", "/news/2000/", "hindustan_times"),
        ("www.outlookindia.com", "/2000/", "outlook"),
        ("www.outlookindia.com", "/news/2000/", "outlook"),
        ("ndtv.com", "/2000/", "ndtv"),
        ("www.ndtv.com", "/news/2000/", "ndtv"),
        ("economictimes.indiatimes.com", "/2000/", "economic_times"),
        ("www.sify.com", "/2000/", "sify"),
        ("www.rediff.com", "/news/2000/", "rediff"),
        ("www.rediff.com", "/cricket/2000/", "rediff"),
        ("www.rediff.com", "/election/2000/", "rediff"),
        ("www.thestatesman.net", "/2000/", "the_statesman"),
        ("www.dnaindia.com", "/2000/", "dna"),
        ("www.moneycontrol.com", "/2000/", "moneycontrol"),
    ]

    for domain, path, slug in event_queries:
        stats["current_slug"] = slug
        logger.info(f"\n--- {slug} {path} ---")
        entries = cdx_query(session, domain, path_filter=path, limit=300, delay=10)
        stats["cdx_entries"] += len(entries)

        if not entries:
            continue

        candidates = []
        for entry in entries:
            if len(entry) < 4:
                continue
            ts, orig_url = entry[0], entry[1]
            if is_good_date(ts) and is_article_url(orig_url):
                candidates.append((ts, orig_url))

        if candidates:
            logger.info(f"  {len(candidates)} article candidates")
            before = stats["added"]
            process_candidates(session, candidates, existing_urls, seen_urls, stats)
            added = stats["added"] - before
            if added > 0:
                logger.info(f"  {slug}{path}: +{added} articles")
        gc.collect()

    logger.info(f"\nPhase 3 complete: {stats['added']} total articles added")

    # ============================================
    # PHASE 4: Expanded domain list with monthly paths
    # ============================================
    logger.info("\n" + "=" * 60)
    logger.info("PHASE 4: Monthly path queries for key domains")
    logger.info("=" * 60)

    months = ["01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12"]
    monthly_domains = [
        ("rediff.com", "rediff"),
        ("www.thehindu.com", "the_hindu"),
        ("www.tribuneindia.com", "the_tribune"),
        ("telegraphindia.com", "the_telegraph"),
        ("www.deccanherald.com", "deccan_herald"),
        ("timesofindia.indiatimes.com", "toi"),
    ]

    for domain, slug in monthly_domains:
        for month in months:
            path = f"/{YEAR}/{month}/"
            stats["current_slug"] = slug
            logger.info(f"\n--- {slug} {path} ---")
            entries = cdx_query(session, domain, path_filter=path, limit=200, delay=10)
            stats["cdx_entries"] += len(entries)

            if not entries:
                continue

            candidates = []
            for entry in entries:
                if len(entry) < 4:
                    continue
                ts, orig_url = entry[0], entry[1]
                if is_good_date(ts) and is_article_url(orig_url):
                    candidates.append((ts, orig_url))

            if candidates:
                logger.info(f"  {len(candidates)} article candidates")
                before = stats["added"]
                process_candidates(session, candidates, existing_urls, seen_urls, stats)
                added = stats["added"] - before
                if added > 0:
                    logger.info(f"  {slug}{path}: +{added} articles")
            gc.collect()

    logger.info(f"\nPhase 4 complete: {stats['added']} total articles added")

    # ============================================
    # SUMMARY
    # ============================================
    logger.info(f"\n{'='*60}")
    logger.info(f"FINAL SUMMARY")
    logger.info(f"{'='*60}")
    logger.info(f"Total articles enqueued: {stats['added']}")
    logger.info(f"CDX entries fetched: {stats['cdx_entries']}")
    logger.info(f"Errors: {stats['errors']}")
    logger.info(f"Skipped (dup): {stats['skipped']}")
    logger.info(f"Shard: {SHARD_ID}")

    return stats["added"]


if __name__ == "__main__":
    total = main()
    print(f"\n=== TOTAL ARTICLES ENQUEUED: {total} ===")
