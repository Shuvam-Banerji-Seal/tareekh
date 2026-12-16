"""2000 scraper using Wayback availability API + URL pattern generation.

Since CDX API is rate-limited, we:
1. Generate candidate URLs based on known patterns for Indian news sites
2. Check availability via archive.org/wayback/available
3. Fetch and extract content from available snapshots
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
        logging.FileHandler("scrape_2000_avail.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

AVAIL_API = "http://archive.org/wayback/available"
WB_BASE = "http://web.archive.org/web"
YEAR = 2000
SHARD_ID = 4
MIN_BODY_LEN = 100
CHECK_DELAY = 1.5
FETCH_DELAY = 2
MAX_WORKERS = 6
PROGRESS_FILE = "data/2000_avail_progress.json"

write_lock = Lock()
stats_lock = Lock()
stats = {"added": 0, "errors": 0, "checked": 0, "found": 0}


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


def generate_thehindu_urls():
    """Generate thehindu.com URLs for 2000."""
    urls = []
    sections = ["news", "sports", "business", "sci-tech", "opinion", "features", "misc"]
    for month in range(1, 13):
        for day in range(1, 32):
            try:
                from datetime import date
                d = date(2000, month, day)
            except:
                continue
            mm = f"{month:02d}"
            dd = f"{day:02d}"
            # The Hindu story format
            for section in sections:
                urls.append(f"http://www.thehindu.com/{section}/{mm}/{dd}/stories/{dd}{mm}000100.htm")
                urls.append(f"http://www.thehindu.com/{section}/{mm}/{dd}/stories/{dd}{mm}000200.htm")
            urls.append(f"http://www.thehindu.com/2000/{mm}/{dd}/stories/01{dd}{mm}000100.htm")
            urls.append(f"http://www.thehindu.com/2000/{mm}/{dd}/stories/{dd}{mm}000100.htm")
    return urls


def generate_rediff_urls():
    """Generate rediff.com URLs for 2000."""
    urls = []
    months = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    for mi, month in enumerate(months, 1):
        for day in range(1, 32):
            dd = f"{day:02d}"
            for suffix in ["story", "spec", "news", "edit", "interview", "feature", "rep"]:
                urls.append(f"http://www.rediff.com/news/2000/{month}/{dd}{suffix}.htm")
                urls.append(f"http://www.rediff.com/news/2000/{month}/{dd}{suffix}1.htm")
                urls.append(f"http://www.rediff.com/cricket/2000/{month}/{dd}{suffix}.htm")
            for section in ["news", "cricket", "business", "movies", "sports"]:
                urls.append(f"http://www.rediff.com/{section}/2000/{month}/{dd}.htm")
    return urls


def generate_toi_urls():
    """Generate Times of India URLs for 2000."""
    urls = []
    for month in range(1, 13):
        for day in range(1, 32):
            try:
                from datetime import date
                d = date(2000, month, day)
            except:
                continue
            mm = f"{month:02d}"
            dd = f"{day:02d}"
            urls.append(f"http://timesofindia.indiatimes.com/articleshow/{mm}{dd}2000.cms")
            urls.append(f"http://timesofindia.indiatimes.com/articleshow/2000{mm}{dd}.cms")
    return urls


def generate_tribune_urls():
    """Generate Tribune India URLs for 2000."""
    urls = []
    months = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    for mi, month in enumerate(months, 1):
        for day in range(1, 32):
            dd = f"{day:02d}"
            for section in ["nation", "world", "business", "sports", "edit", "opinion"]:
                urls.append(f"http://www.tribuneindia.com/2000/{month}/{dd}/{section}.htm")
                urls.append(f"http://www.tribuneindia.com/2000/{month}/{dd}/head{dd}.htm")
                urls.append(f"http://www.tribuneindia.com/{year}/{month}/{dd}/top.htm")
    return urls


def generate_hindustantimes_urls():
    """Generate Hindustan Times URLs for 2000."""
    urls = []
    months = ["01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12"]
    for month in months:
        for day in range(1, 32):
            dd = f"{day:02d}"
            urls.append(f"http://www.hindustantimes.com/2000/{month}/{dd}/news/01{dd}{month}0001.html")
            urls.append(f"http://www.hindustantimes.com/2000/{month}/{dd}/topnews/01{dd}{month}0001.html")
    return urls


def generate_ndtv_urls():
    """Generate NDTV URLs for 2000."""
    urls = []
    for month in range(1, 13):
        for day in range(1, 32):
            try:
                from datetime import date
                d = date(2000, month, day)
            except:
                continue
            mm = f"{month:02d}"
            dd = f"{day:02d}"
            urls.append(f"http://www.ndtv.com/news/2000/{mm}/{dd}/story{dd}{mm}0001.htm")
            urls.append(f"http://ndtv.com/news/2000/{mm}/{dd}/story{dd}{mm}0001.htm")
    return urls


def generate_ie_urls():
    """Generate Indian Express URLs for 2000."""
    urls = []
    months = ["01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12"]
    for month in months:
        for day in range(1, 32):
            dd = f"{day:02d}"
            urls.append(f"http://www.indianexpress.com/ie/daily/2000{month}{dd}/news01.html")
            urls.append(f"http://indianexpress.com/res/web/ie/2000/{month}/{dd}/stories/{dd}{month}0001.html")
    return urls


def generate_deccanherald_urls():
    """Generate Deccan Herald URLs for 2000."""
    urls = []
    months = ["01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12"]
    for month in months:
        for day in range(1, 32):
            dd = f"{day:02d}"
            urls.append(f"http://www.deccanherald.com/2000/{month}/{dd}/topstory{dd}{month}20001.html")
            urls.append(f"http://www.deccanherald.com/2000/{month}/{dd}/nation{dd}{month}20001.html")
    return urls


def generate_outlook_urls():
    """Generate Outlook India URLs for 2000."""
    urls = []
    for month in range(1, 13):
        for day in range(1, 32):
            try:
                from datetime import date
                d = date(2000, month, day)
            except:
                continue
            mm = f"{month:02d}"
            dd = f"{day:02d}"
            urls.append(f"http://www.outlookindia.com/full.asp?fodname=2000{mm}{dd}&fname=news")
            urls.append(f"http://www.outlookindia.com/article.aspx?2000{mm}{dd}")
    return urls


def check_availability(session, url):
    """Check if URL is available in Wayback Machine."""
    time.sleep(CHECK_DELAY)
    try:
        resp = session.get(AVAIL_API, params={"url": url, "timestamp": "20000101"}, timeout=30)
        if resp.status_code == 200:
            data = resp.json()
            snapshots = data.get("archived_snapshots", {})
            closest = snapshots.get("closest", {})
            if closest.get("available") and closest.get("status") == "200":
                return closest.get("url"), closest.get("timestamp")
    except:
        pass
    return None, None


def fetch_article(session, wb_url, original_url, timestamp, slug):
    """Fetch and extract a single article."""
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


def load_progress():
    if os.path.exists(PROGRESS_FILE):
        with open(PROGRESS_FILE) as f:
            return json.load(f)
    return {"checked_urls": []}


def save_progress(checked):
    os.makedirs(os.path.dirname(PROGRESS_FILE), exist_ok=True)
    with open(PROGRESS_FILE, "w") as f:
        json.dump({"checked_urls": list(checked)}, f)


def process_url_batch(session, urls, slug, existing_urls, checked_urls):
    """Check and fetch a batch of URLs."""
    added = 0
    for url in urls:
        if url in checked_urls or url in existing_urls:
            continue
        checked_urls.add(url)

        with stats_lock:
            stats["checked"] += 1

        wb_url, timestamp = check_availability(session, url)
        if not wb_url:
            continue

        with stats_lock:
            stats["found"] += 1

        result = fetch_article(session, wb_url, url, timestamp, slug)
        if result:
            added += 1

    return added


def main():
    session = get_session()
    existing_urls = get_existing_urls()
    progress = load_progress()
    checked_urls = set(progress.get("checked_urls", []))
    logger.info(f"Loaded {len(checked_urls)} previously checked URLs")

    generators = [
        ("the_hindu", generate_thehindu_urls),
        ("rediff", generate_rediff_urls),
        ("toi", generate_toi_urls),
        ("the_tribune", generate_tribune_urls),
        ("hindustan_times", generate_hindustantimes_urls),
        ("ndtv", generate_ndtv_urls),
        ("indian_express", generate_ie_urls),
        ("deccan_herald", generate_deccanherald_urls),
        ("outlook", generate_outlook_urls),
    ]

    for slug, gen_func in generators:
        logger.info(f"\n=== {slug} ===")
        urls = gen_func()
        logger.info(f"  Generated {len(urls)} candidate URLs")

        before = stats["added"]
        added = process_url_batch(session, urls, slug, existing_urls, checked_urls)
        logger.info(f"  {slug}: +{added} articles (checked {stats['checked']}, found {stats['found']})")

        # Save progress periodically
        save_progress(checked_urls)
        gc.collect()

    logger.info(f"\n{'='*60}")
    logger.info(f"FINAL: {stats['added']} added | Checked: {stats['checked']} | Found: {stats['found']} | Errors: {stats['errors']}")
    logger.info(f"{'='*60}")

    return stats["added"]


if __name__ == "__main__":
    total = main()
    print(f"\n=== TOTAL ENQUEUED: {total} ===")
