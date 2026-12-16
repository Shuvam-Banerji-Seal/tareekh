"""Pure availability API scraper - no CDX needed.

Generates thousands of candidate URLs based on known patterns,
checks availability API (1s delay), fetches from Wayback.
Uses 8 concurrent workers for availability checks.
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
import random
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from datetime import date, timedelta
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("scrape_2000_avail2.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

AVAIL_API = "http://archive.org/wayback/available"
WB_BASE = "http://web.archive.org/web"
YEAR = 2000
SHARD_ID = 4
MIN_BODY_LEN = 100
AVAIL_WORKERS = 8
FETCH_WORKERS = 4
AVAIL_DELAY = 0.8
FETCH_DELAY = 2

write_lock = Lock()
stats_lock = Lock()
stats = {"added": 0, "errors": 0, "checked": 0, "found": 0, "avail_err": 0}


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


def check_avail(session, url):
    """Check availability - thread-safe."""
    time.sleep(AVAIL_DELAY)
    try:
        resp = session.get(AVAIL_API, params={"url": url, "timestamp": "20000615"}, timeout=20)
        if resp.status_code == 200:
            data = resp.json()
            closest = data.get("archived_snapshots", {}).get("closest", {})
            if closest.get("available") and closest.get("status") == "200":
                wb_url = closest.get("url", "")
                ts = closest.get("timestamp", "")
                # Only return if timestamp is in year 2000
                if ts and 20000101 <= int(ts[:8]) <= 20001231:
                    return wb_url, ts
    except:
        with stats_lock:
            stats["avail_err"] += 1
    return None, None


def fetch_and_extract(session, wb_url, original_url, timestamp, slug):
    """Fetch from Wayback and extract."""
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
        if not date_str and timestamp:
            date_str = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"

        article_data = {
            "canonical_url": original_url,
            "title": title,
            "body_text": body,
            "published_date": date_str or "2000-01-01",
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


# ====== URL Pattern Generators ======

def gen_thehindu():
    """The Hindu 2000 URL patterns."""
    urls = []
    # Pattern 1: /2000/MM/DD/stories/XXXXXXXX.htm
    # Observed: 0426401j, 03260004, 04262232, 0426401g
    # Format: 0XMMDDXXX where X varies
    for month in range(1, 13):
        for day in range(1, 32):
            try:
                d = date(2000, month, day)
            except:
                continue
            mm = f"{month:02d}"
            dd = f"{day:02d}"
            # Various story indices
            for idx in range(1, 50):
                idx_str = f"{idx:04d}"
                urls.append(f"http://www.thehindu.com/2000/{mm}/{dd}/stories/{idx_str}.htm")
            # Section-prefixed indices
            for sec in ["01", "02", "03", "04", "05", "06", "07", "08"]:
                for num in ["0001", "0002", "0003", "0004", "0005", "0010", "0020", "0050", "0100", "0200", "2232", "4010", "401j"]:
                    urls.append(f"http://www.thehindu.com/2000/{mm}/{dd}/stories/{sec}{num[:2]}{dd}{mm}{num[2:]}.htm")
            # Headline pages
            for hf in ["01hdline", "02hdline", "03hdline", "04hdline", "05hdline", "06hdline", "07hdline", "08hdline"]:
                urls.append(f"http://www.thehindu.com/2000/{mm}/{dd}/{hf}.htm")
            # Front page
            urls.append(f"http://www.thehindu.com/2000/{mm}/{dd}/01hdline.htm")
    return urls


def gen_rediff():
    """Rediff 2000 URL patterns."""
    urls = []
    months = ["jan", "feb", "mar", "apr", "may", "jun",
              "jul", "aug", "sep", "oct", "nov", "dec"]
    suffixes = [
        "story", "news", "edit", "spec", "rep", "int", "feat",
        "01", "02", "03", "04", "05", "06", "07", "08", "09", "10",
        "sat", "sun", "mon", "tue", "wed", "thu", "fri",
        "lead", "top", "main", "pol", "ind", "wor", "spo", "biz",
    ]
    sections = ["news", "cricket", "business", "movies", "sports", "money",
                "interview", "special", "election", "tech", "scitech"]
    for mi, month in enumerate(months):
        for day in range(1, 32):
            dd = f"{day:02d}"
            for suffix in suffixes:
                urls.append(f"http://www.rediff.com/news/2000/{month}/{dd}{suffix}.htm")
                urls.append(f"http://www.rediff.com/news/2000/{month}/{dd}{suffix}1.htm")
            for section in sections:
                urls.append(f"http://www.rediff.com/{section}/2000/{month}/{dd}.htm")
                urls.append(f"http://www.rediff.com/{section}/2000/{month}/{dd}story.htm")
                urls.append(f"http://www.rediff.com/{section}/2000/{month}/{dd}news.htm")
                urls.append(f"http://www.rediff.com/{section}/2000/{month}/{dd}edit.htm")
    return urls


def gen_tribune():
    """Tribune India 2000 URL patterns."""
    urls = []
    sections = ["nation", "world", "business", "sports", "edit", "opinion",
                "himachal", "punjab", "haryana", "chandigarh", "jammu",
                "spectrum", "travel", "health", "education", "it",
                "top", "main", "lead", "editorial", "front", "page1",
                "topstory", "headline", "feature", "interview", "special"]
    start = date(2000, 1, 1)
    end = date(2000, 12, 31)
    d = start
    while d <= end:
        yyyymmdd = d.strftime("%Y%m%d")
        for section in sections:
            urls.append(f"http://www.tribuneindia.com/{yyyymmdd}/{section}.htm")
        d += timedelta(days=1)
    return urls


def gen_telegraph():
    """Telegraph India 2000 URL patterns."""
    urls = []
    sections = ["front_pa", "national", "international", "business", "sports",
                "edit", "opinion", "entertainment", "calcutta", "west_bengal",
                "kolkata", "science", "education", "life", "metro",
                "main", "lead", "front", "page1", "top", "editpage"]
    start = date(2000, 1, 1)
    end = date(2000, 12, 31)
    d = start
    while d <= end:
        yymmdd = d.strftime("%y%m%d")
        mmdd = d.strftime("%m%d")
        for section in sections:
            urls.append(f"http://www.telegraphindia.com/{yymmdd}/{section}.htm")
            urls.append(f"http://www.telegraphindia.com/archive/100{mmdd}/{section}.htm")
            urls.append(f"http://www.telegraphindia.com/100{mmdd}/{section}.htm")
        d += timedelta(days=1)
    return urls


def gen_tehelka():
    """Tehelka 2000 URL patterns."""
    urls = []
    channels = ["ane", "Investigation", "national", "world", "sports", "business",
                "politics", "society", "media", "art", "culture"]
    months = ["jan", "feb", "mar", "apr", "may", "jun",
              "jul", "aug", "sep", "oct", "nov", "dec"]
    month_nums = ["01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12"]
    for mi, (month, mm) in enumerate(zip(months, month_nums)):
        for day in range(1, 32):
            dd = str(day)
            ddp = f"{day:02d}"
            for channel in channels:
                urls.append(f"http://www.tehelka.com/channels/{channel}/2000/{month}/{dd}/printable/{channel}{mm}{ddp}00.htm")
                urls.append(f"http://www.tehelka.com/channels/{channel}/2000/{month}/{dd}/{channel}{mm}{ddp}00.htm")
                urls.append(f"http://www.tehelka.com/channels/{channel}/2000/{month}/{dd}/{channel}{mm}{ddp}00pr.htm")
    return urls


def gen_statesman():
    """The Statesman 2000 URL patterns."""
    urls = []
    sections = ["national", "international", "business", "sports", "edit",
                "opinion", "feature", "kolkata", "calcutta", "bengal"]
    start = date(2000, 1, 1)
    end = date(2000, 12, 31)
    d = start
    while d <= end:
        ddmmyyyy = d.strftime("%d%m%Y")
        ddmmyy = d.strftime("%d%m%y")
        mmdd = d.strftime("%m%d")
        for section in sections:
            urls.append(f"http://www.thestatesman.net/{ddmmyyyy}/{section}.htm")
            urls.append(f"http://www.thestatesman.net/{ddmmyy}/{section}.htm")
            urls.append(f"http://thestatesman.net/{ddmmyyyy}/{section}.htm")
        d += timedelta(days=1)
    return urls


def gen_ht():
    """Hindustan Times 2000 URL patterns."""
    urls = []
    sections = ["news", "topnews", "india", "world", "business", "sports",
                "edit", "opinion", "entertainment", "lifestyle"]
    start = date(2000, 1, 1)
    end = date(2000, 12, 31)
    d = start
    while d <= end:
        mm = d.strftime("%m")
        dd = d.strftime("%d")
        yyyymmdd = d.strftime("%Y%m%d")
        for section in sections:
            urls.append(f"http://www.hindustantimes.com/2000/{mm}/{dd}/{section}/01{dd}{mm}0001.html")
            urls.append(f"http://www.hindustantimes.com/2000/{mm}/{dd}/{section}/story01{dd}{mm}0001.html")
            urls.append(f"http://www.hindustantimes.com/2000/{mm}/{dd}/{section}/{dd}{mm}200001.html")
        d += timedelta(days=1)
    return urls


def gen_ndtv():
    """NDTV 2000 URL patterns."""
    urls = []
    start = date(2000, 1, 1)
    end = date(2000, 12, 31)
    d = start
    while d <= end:
        mm = d.strftime("%m")
        dd = d.strftime("%d")
        for i in range(1, 20):
            urls.append(f"http://www.ndtv.com/news/2000/{mm}/{dd}/story{i:04d}.htm")
            urls.append(f"http://ndtv.com/news/2000/{mm}/{dd}/story{i:04d}.htm")
        d += timedelta(days=1)
    return urls


def gen_ndtv_more():
    """NDTV additional patterns."""
    urls = []
    sections = ["news", "india", "world", "business", "sports", "cricket",
                "entertainment", "science", "technology", "opinion"]
    start = date(2000, 1, 1)
    end = date(2000, 12, 31)
    d = start
    while d <= end:
        mm = d.strftime("%m")
        dd = d.strftime("%d")
        yyyymmdd = d.strftime("%Y%m%d")
        for section in sections:
            urls.append(f"http://www.ndtv.com/{section}/2000/{mm}/{dd}/story{dd}{mm}0001.htm")
            urls.append(f"http://ndtv.com/{section}/2000/{mm}/{dd}/story{dd}{mm}0001.htm")
        d += timedelta(days=1)
    return urls


def gen_outlook():
    """Outlook India 2000 URL patterns."""
    urls = []
    start = date(2000, 1, 1)
    end = date(2000, 12, 31)
    d = start
    while d <= end:
        yyyymmdd = d.strftime("%Y%m%d")
        mm = d.strftime("%m")
        dd = d.strftime("%d")
        urls.append(f"http://www.outlookindia.com/full.asp?fodname={yyyymmdd}&fname=news")
        urls.append(f"http://www.outlookindia.com/full.asp?fodname={yyyymmdd}&fname=special")
        urls.append(f"http://www.outlookindia.com/article.aspx?{yyyymmdd}")
        urls.append(f"http://www.outlookindia.com/fullstory.asp?fodname={yyyymmdd}")
        d += timedelta(days=1)
    return urls


def gen_deccanherald():
    """Deccan Herald 2000 URL patterns."""
    urls = []
    sections = ["topstory", "nation", "world", "business", "sports",
                "edit", "opinion", "karnataka", "bangalore", "feature"]
    start = date(2000, 1, 1)
    end = date(2000, 12, 31)
    d = start
    while d <= end:
        mm = d.strftime("%m")
        dd = d.strftime("%d")
        yyyymmdd = d.strftime("%Y%m%d")
        for section in sections:
            urls.append(f"http://www.deccanherald.com/2000/{mm}/{dd}/{section}{dd}{mm}20001.html")
            urls.append(f"http://www.deccanherald.com/2000/{mm}/{dd}/{section}.htm")
        d += timedelta(days=1)
    return urls


def gen_ie():
    """Indian Express 2000 URL patterns."""
    urls = []
    sections = ["news", "india", "world", "business", "sports", "edit",
                "opinion", "entertainment", "technology", "lifestyle"]
    start = date(2000, 1, 1)
    end = date(2000, 12, 31)
    d = start
    while d <= end:
        yyyymmdd = d.strftime("%Y%m%d")
        mm = d.strftime("%m")
        dd = d.strftime("%d")
        for section in sections:
            urls.append(f"http://www.indianexpress.com/ie/daily/{yyyymmdd}/news01.html")
            urls.append(f"http://indianexpress.com/res/web/ie/2000/{mm}/{dd}/stories/{dd}{mm}0001.html")
            urls.append(f"http://www.indianexpress.com/ie/daily/{yyyymmdd}/{section}01.html")
        d += timedelta(days=1)
    return urls


def gen_toi():
    """Times of India 2000 URL patterns."""
    urls = []
    sections = ["articleshow", "news", "india", "world", "business",
                "sports", "cricket", "entertainment", "science"]
    start = date(2000, 1, 1)
    end = date(2000, 12, 31)
    d = start
    article_id = 10000
    while d <= end:
        mm = d.strftime("%m")
        dd = d.strftime("%d")
        yyyymmdd = d.strftime("%Y%m%d")
        for i in range(5):
            aid = article_id + i
            urls.append(f"http://timesofindia.indiatimes.com/articleshow/{aid}.cms")
        article_id += 10
        urls.append(f"http://timesofindia.indiatimes.com/2000/{mm}/{dd}/news/{dd}{mm}200001.cms")
        d += timedelta(days=1)
    return urls


def gen_sify():
    """Sify 2000 URL patterns."""
    urls = []
    sections = ["news", "india", "world", "business", "sports", "cricket", "technology"]
    start = date(2000, 1, 1)
    end = date(2000, 12, 31)
    d = start
    while d <= end:
        mm = d.strftime("%m")
        dd = d.strftime("%d")
        for section in sections:
            urls.append(f"http://www.sify.com/news/{section}/fullstory.php?id={dd}{mm}2000")
        d += timedelta(days=1)
    return urls


def main():
    session = get_session()
    existing_urls = get_existing_urls()

    generators = [
        ("the_hindu", gen_thehindu),
        ("rediff", gen_rediff),
        ("the_tribune", gen_tribune),
        ("the_telegraph", gen_telegraph),
        ("tehelka", gen_tehelka),
        ("the_statesman", gen_statesman),
        ("hindustan_times", gen_ht),
        ("ndtv", gen_ndtv),
        ("ndtv", gen_ndtv_more),
        ("outlook", gen_outlook),
        ("deccan_herald", gen_deccanherald),
        ("indian_express", gen_ie),
        ("toi", gen_toi),
        ("sify", gen_sify),
    ]

    all_candidates = []
    for slug, gen_func in generators:
        urls = gen_func()
        # Deduplicate
        urls = list(set(urls) - existing_urls)
        random.shuffle(urls)
        # Limit per generator
        urls = urls[:3000]
        all_candidates.extend([(url, slug) for url in urls])
        logger.info(f"  {slug}: {len(urls)} candidates")

    logger.info(f"Total candidates: {len(all_candidates)}")

    # Phase 1: Check availability concurrently
    logger.info("=" * 60)
    logger.info("PHASE 1: Checking availability...")
    logger.info("=" * 60)

    available = []  # (wb_url, original_url, timestamp, slug)
    checked_set = set()

    def check_one(item):
        url, slug = item
        if url in checked_set:
            return None
        checked_set.add(url)
        wb_url, ts = check_avail(session, url)
        with stats_lock:
            stats["checked"] += 1
            if stats["checked"] % 500 == 0:
                logger.info(f"  Checked {stats['checked']}/{len(all_candidates)}, found {stats['found']}")
        if wb_url:
            with stats_lock:
                stats["found"] += 1
            return (wb_url, url, ts, slug)
        return None

    with ThreadPoolExecutor(max_workers=AVAIL_WORKERS) as executor:
        futures = {executor.submit(check_one, item): item for item in all_candidates}
        for f in as_completed(futures):
            result = f.result()
            if result:
                available.append(result)

    logger.info(f"Found {len(available)} available URLs from {stats['checked']} checked")

    # Phase 2: Fetch and extract
    logger.info("=" * 60)
    logger.info("PHASE 2: Fetching and extracting...")
    logger.info("=" * 60)

    def fetch_one(item):
        wb_url, orig_url, ts, slug = item
        return fetch_and_extract(session, wb_url, orig_url, ts, slug)

    with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as executor:
        futures = [executor.submit(fetch_one, item) for item in available]
        for f in as_completed(futures):
            f.result()

    # SUMMARY
    logger.info(f"\n{'='*60}")
    logger.info(f"FINAL: {stats['added']} added | Checked: {stats['checked']} | Found: {stats['found']} | Errors: {stats['errors']}")
    logger.info(f"{'='*60}")

    return stats["added"]


if __name__ == "__main__":
    total = main()
    print(f"\n=== TOTAL ENQUEUED: {total} ===")
