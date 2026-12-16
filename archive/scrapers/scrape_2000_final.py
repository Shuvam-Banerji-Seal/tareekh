"""Section-based CDX scraper for 2000 articles.

CDX API is back. Uses section-specific queries to avoid timeouts.
15s between CDX queries. Concurrent article fetching.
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
        logging.FileHandler("scrape_2000_sections_cdx.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

CDX_BASE = "http://web.archive.org/cdx/search/cdx"
WB_BASE = "http://web.archive.org/web"
SHARD_ID = 4
MIN_BODY_LEN = 100
CDX_DELAY = 12
FETCH_DELAY = 2
MAX_WORKERS = 6
CDX_LIMIT = 300
PROGRESS_FILE = "data/2000_sections_cdx_progress.json"

write_lock = Lock()
stats_lock = Lock()
stats = {"added": 0, "errors": 0, "skipped": 0, "cdx_entries": 0}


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


def cdx_query(session, url_pattern, limit=CDX_LIMIT):
    cdx_url = (
        f"{CDX_BASE}?url={url_pattern}"
        f"&from=20000101&to=20001231"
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
        elif resp.status_code == 504:
            logger.warning(f"  CDX 504 for {url_pattern}")
            time.sleep(60)
            # Retry once
            time.sleep(CDX_DELAY)
            resp = session.get(cdx_url, timeout=180)
            if resp.status_code == 200:
                data = resp.json()
                return data[1:] if len(data) >= 2 else []
        return []
    except Exception as e:
        logger.warning(f"  CDX error: {e}")
        return []


def is_good_url(url):
    """Check if URL looks like an article."""
    url_lower = url.lower()
    skip = ["/index.html", "/index.htm", "/sitemap", "/about", "/contact",
            "/privacy", "/terms", "/rss", "/feed", "/tag/", "/category/",
            "/author/", "/page/", ".css", ".js", ".jpg", ".png", ".gif",
            ".ico", ".xml", ".txt", "/search", "/login", "/signup",
            "/subscribe", "/advert", "/ads/", "/promo", "/gallery/",
            "/video/", "/podcast/", "/slideshow/", "/photo/",
            "/print/", "/email/", "/share/", "/comment/"]
    for p in skip:
        if p in url_lower:
            return False
    path = url.split("//", 1)[-1]
    if "/" in path:
        path = path.split("/", 1)[-1]
    if not path or path in ("", "index.html", "index.htm"):
        return False
    return True


def fetch_article(session, wb_url, original_url, timestamp, slug):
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


def load_progress():
    if os.path.exists(PROGRESS_FILE):
        with open(PROGRESS_FILE) as f:
            return json.load(f)
    return {"completed": []}


def save_progress(completed):
    os.makedirs(os.path.dirname(PROGRESS_FILE), exist_ok=True)
    with open(PROGRESS_FILE, "w") as f:
        json.dump({"completed": list(completed)}, f)


# All CDX queries to run
CDX_QUERIES = [
    # Rediff sections
    ("www.rediff.com/news/2000/*", "rediff"),
    ("www.rediff.com/cricket/2000/*", "rediff"),
    ("www.rediff.com/business/2000/*", "rediff"),
    ("www.rediff.com/movies/2000/*", "rediff"),
    ("www.rediff.com/sports/2000/*", "rediff"),
    ("www.rediff.com/money/2000/*", "rediff"),
    ("www.rediff.com/interview/2000/*", "rediff"),
    ("www.rediff.com/special/2000/*", "rediff"),
    ("www.rediff.com/election/2000/*", "rediff"),
    ("www.rediff.com/news/1999/*", "rediff"),
    ("www.rediff.com/news/2001/*", "rediff"),

    # The Hindu sections
    ("www.thehindu.com/2000/*", "the_hindu"),
    ("www.thehindu.com/news/2000/*", "the_hindu"),
    ("www.thehindu.com/sports/2000/*", "the_hindu"),
    ("www.thehindu.com/business/2000/*", "the_hindu"),
    ("www.thehindu.com/sci-tech/2000/*", "the_hindu"),
    ("www.thehindu.com/opinion/2000/*", "the_hindu"),
    ("www.thehindu.com/features/2000/*", "the_hindu"),
    ("www.thehindu.com/misc/2000/*", "the_hindu"),

    # Tribune sections
    ("www.tribuneindia.com/2000*/*", "the_tribune"),

    # Telegraph sections
    ("www.telegraphindia.com/100*/*", "the_telegraph"),
    ("www.telegraphindia.com/archive/100*/*", "the_telegraph"),

    # TOI
    ("timesofindia.indiatimes.com/2000/*", "toi"),
    ("timesofindia.indiatimes.com/articleshow/*", "toi"),

    # HT
    ("www.hindustantimes.com/2000/*", "hindustan_times"),

    # NDTV
    ("www.ndtv.com/news/2000/*", "ndtv"),
    ("ndtv.com/news/2000/*", "ndtv"),

    # Outlook
    ("www.outlookindia.com/*2000*", "outlook"),

    # Deccan Herald
    ("www.deccanherald.com/2000/*", "deccan_herald"),

    # Indian Express
    ("indianexpress.com/ie/daily/2000*", "indian_express"),
    ("indianexpress.com/res/web/ie/2000/*", "indian_express"),
    ("www.indianexpress.com/ie/daily/2000*", "indian_express"),

    # Statesman
    ("www.thestatesman.net/*", "the_statesman"),
    ("thestatesman.net/*", "the_statesman"),

    # Sify
    ("www.sify.com/*2000*", "sify"),

    # Tehelka
    ("www.tehelka.com/channels/*/2000/*", "tehelka"),
    ("tehelka.com/channels/*/2000/*", "tehelka"),

    # Other domains
    ("www.dnaindia.com/*2000*", "dna"),
    ("economictimes.indiatimes.com/*2000*", "economic_times"),
    ("www.moneycontrol.com/*", "moneycontrol"),
    ("www.indiatoday.in/*2000*", "india_today"),
    ("www.livemint.com/*", "livemint"),
    ("frontline.thehindu.com/*2000*", "frontline"),
    ("www.dailypioneer.com/*", "dailypioneer"),
    ("www.firstpost.com/*", "firstpost"),
    ("www.oneindia.com/*", "oneindia"),

    # Monthly sub-paths for key domains
    ("www.rediff.com/news/2000/jan/*", "rediff"),
    ("www.rediff.com/news/2000/feb/*", "rediff"),
    ("www.rediff.com/news/2000/mar/*", "rediff"),
    ("www.rediff.com/news/2000/apr/*", "rediff"),
    ("www.rediff.com/news/2000/may/*", "rediff"),
    ("www.rediff.com/news/2000/jun/*", "rediff"),
    ("www.rediff.com/news/2000/jul/*", "rediff"),
    ("www.rediff.com/news/2000/aug/*", "rediff"),
    ("www.rediff.com/news/2000/sep/*", "rediff"),
    ("www.rediff.com/news/2000/oct/*", "rediff"),
    ("www.rediff.com/news/2000/nov/*", "rediff"),
    ("www.rediff.com/news/2000/dec/*", "rediff"),
]


def main():
    session = get_session()
    existing_urls = get_existing_urls()
    progress = load_progress()
    completed = set(progress.get("completed", []))
    seen_urls = set(existing_urls)

    logger.info(f"Loaded {len(completed)} completed queries")

    for pattern, slug in CDX_QUERIES:
        if pattern in completed:
            continue

        logger.info(f"\n--- CDX: {pattern} ({slug}) ---")
        entries = cdx_query(session, pattern)
        completed.add(pattern)
        save_progress(completed)

        if not entries:
            logger.info(f"  No results")
            continue

        with stats_lock:
            stats["cdx_entries"] += len(entries)

        candidates = []
        for entry in entries:
            if len(entry) < 2:
                continue
            ts, url = entry[0], entry[1]
            try:
                if 20000101 <= int(ts[:8]) <= 20001231:
                    clean_url = re.sub(r':80(?=/|$)', '', url)
                    if clean_url not in seen_urls and is_good_url(clean_url):
                        seen_urls.add(clean_url)
                        candidates.append((ts, clean_url))
            except:
                pass

        if not candidates:
            logger.info(f"  {len(entries)} CDX entries, 0 new candidates")
            continue

        logger.info(f"  {len(entries)} CDX entries, {len(candidates)} new candidates")

        added = 0
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {}
            for ts, url in candidates:
                wb_url = f"{WB_BASE}/{ts}id_/{url}"
                f = executor.submit(fetch_article, session, wb_url, url, ts, slug)
                futures[f] = url
            for f in as_completed(futures):
                if f.result():
                    added += 1

        logger.info(f"  {slug} ({pattern}): +{added}")
        gc.collect()

    logger.info(f"\n{'='*60}")
    logger.info(f"FINAL: {stats['added']} added | CDX: {stats['cdx_entries']} | Errors: {stats['errors']}")
    logger.info(f"{'='*60}")

    return stats["added"]


if __name__ == "__main__":
    total = main()
    print(f"\n=== TOTAL ENQUEUED: {total} ===")
