"""Targeted 2000 scraper using real URL patterns from existing data.

Based on actual URLs in the database:
- The Hindu: /2000/MM/DD/stories/XXXXXXXX.htm, /2000/MM/DD/XXhdline.htm
- Rediff: /news/2000/mon/XXname.htm
- Tribune: /YYYYMMDD/section.htm
- Telegraph: /YYMMDD/section.htm, /archive/YYMMDD/section.htm
- Tehelka: /channels/CHANNEL/2000/mon/DD/XXname.htm

Uses availability API to check, then fetches from Wayback.
CDX queries with 20s delays as backup.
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
        logging.FileHandler("scrape_2000_targeted.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

AVAIL_API = "http://archive.org/wayback/available"
CDX_BASE = "http://web.archive.org/cdx/search/cdx"
WB_BASE = "http://web.archive.org/web"
YEAR = 2000
SHARD_ID = 4
MIN_BODY_LEN = 100
CDX_DELAY = 20
AVAIL_DELAY = 1
FETCH_DELAY = 2
MAX_WORKERS = 6

write_lock = Lock()
stats_lock = Lock()
stats = {"added": 0, "errors": 0, "checked": 0, "found": 0, "cdx_ok": 0}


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
    """Check availability via API."""
    time.sleep(AVAIL_DELAY)
    try:
        resp = session.get(AVAIL_API, params={"url": url, "timestamp": "20000615"}, timeout=30)
        if resp.status_code == 200:
            data = resp.json()
            closest = data.get("archived_snapshots", {}).get("closest", {})
            if closest.get("available") and closest.get("status") == "200":
                return closest.get("url"), closest.get("timestamp")
    except:
        pass
    return None, None


def fetch_and_extract(session, wb_url, original_url, timestamp, slug):
    """Fetch from Wayback and extract article."""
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


def process_url_list(session, urls, slug, existing_urls, checked_urls):
    """Check availability and fetch for a list of URLs."""
    added = 0
    for url in urls:
        if url in checked_urls or url in existing_urls:
            continue
        checked_urls.add(url)

        with stats_lock:
            stats["checked"] += 1

        wb_url, ts = check_avail(session, url)
        if not wb_url:
            continue

        with stats_lock:
            stats["found"] += 1

        result = fetch_and_extract(session, wb_url, url, ts, slug)
        if result:
            added += 1

    return added


def cdx_query_with_retry(session, domain, path_filter="", limit=200):
    """CDX query with long delay and retry."""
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
                    return data[1:] if len(data) >= 2 else []
                except json.JSONDecodeError:
                    return []
            elif resp.status_code == 504:
                wait = 90 * (attempt + 1)
                logger.warning(f"  CDX 504, cooling {wait}s ({attempt+1}/3)")
                time.sleep(wait)
                continue
        except requests.exceptions.Timeout:
            time.sleep(30)
        except Exception as e:
            logger.debug(f"  CDX error: {e}")
            time.sleep(15)

    return []


# ====== URL Generators based on real patterns ======

def gen_thehindu_stories():
    """The Hindu story URLs: /2000/MM/DD/stories/XXXXXXXX.htm"""
    urls = []
    # Pattern: /2000/MM/DD/stories/0XMMDDXXX.htm or /2000/MM/DD/stories/XXMMDDXXX.htm
    sections = ["01", "02", "03", "04", "05", "06", "07", "08"]
    suffixes = ["0001", "0002", "0003", "0004", "0005", "0010", "0015",
                "0100", "0200", "0300", "0400", "0500",
                "2232", "4010", "401j", "4020", "4030"]
    for month in range(1, 13):
        for day in range(1, 32):
            try:
                d = date(2000, month, day)
            except:
                continue
            mm = f"{month:02d}"
            dd = f"{day:02d}"
            for sec in sections:
                for suf in suffixes:
                    urls.append(f"http://www.thehindu.com/2000/{mm}/{dd}/stories/{sec}{suf[:2]}{dd}{mm}{suf[2:]}.htm")
            # hdline pattern
            urls.append(f"http://www.thehindu.com/2000/{mm}/{dd}/08hdline.htm")
            urls.append(f"http://www.thehindu.com/2000/{mm}/{dd}/05hdline.htm")
            urls.append(f"http://www.thehindu.com/2000/{mm}/{dd}/01hdline.htm")
    return urls


def gen_thehindu_by_index():
    """Try common index patterns for The Hindu."""
    urls = []
    for month in range(1, 13):
        for day in range(1, 32):
            try:
                d = date(2000, month, day)
            except:
                continue
            mm = f"{month:02d}"
            dd = f"{day:02d}"
            for i in range(1, 20):
                idx = f"{i:04d}"
                urls.append(f"http://www.thehindu.com/2000/{mm}/{dd}/stories/{idx}.htm")
            # Section-based indices
            for section in ["news", "sports", "business", "sci-tech", "opinion", "features"]:
                urls.append(f"http://www.thehindu.com/{section}/{mm}/{dd}/stories/01{dd}{mm}0001.htm")
                urls.append(f"http://www.thehindu.com/{section}/{mm}/{dd}/stories/01{dd}{mm}0002.htm")
    return urls


def gen_rediff_patterns():
    """Rediff URLs: /news/2000/mon/XXname.htm"""
    urls = []
    months = ["jan", "feb", "mar", "apr", "may", "jun",
              "jul", "aug", "sep", "oct", "nov", "dec"]
    names = [
        "01", "02", "03", "04", "05", "06", "07", "08", "09", "10",
        "story", "edit", "news", "spec", "rep", "int", "feat",
        "sat", "sun", "mon", "tue", "wed", "thu", "fri",
    ]
    sections = ["news", "cricket", "business", "movies", "sports", "money", "interview"]
    for mi, month in enumerate(months):
        for day in range(1, 32):
            dd = f"{day:02d}"
            for name in names:
                for suffix in ["", "1", "2"]:
                    urls.append(f"http://www.rediff.com/news/2000/{month}/{dd}{name}{suffix}.htm")
            for section in sections:
                urls.append(f"http://www.rediff.com/{section}/2000/{month}/{dd}.htm")
                urls.append(f"http://www.rediff.com/{section}/2000/{month}/{dd}story.htm")
                urls.append(f"http://www.rediff.com/{section}/2000/{month}/{dd}news.htm")
    return urls


def gen_tribune_patterns():
    """Tribune India: /YYYYMMDD/section.htm"""
    urls = []
    sections = ["nation", "world", "business", "sports", "edit", "opinion",
                "himachal", "punjab", "haryana", "chandigarh", "jammu",
                "spectrum", "travel", "health", "education", "it",
                "top", "main", "lead"]
    start = date(2000, 1, 1)
    end = date(2000, 12, 31)
    d = start
    while d <= end:
        yyyymmdd = d.strftime("%Y%m%d")
        for section in sections:
            urls.append(f"http://www.tribuneindia.com/{yyyymmdd}/{section}.htm")
        # Also try slash format
        mm = d.strftime("%m")
        dd = d.strftime("%d")
        for section in sections:
            urls.append(f"http://www.tribuneindia.com/2000/{mm}/{dd}/{section}.htm")
        d += timedelta(days=1)
    return urls


def gen_telegraph_patterns():
    """Telegraph India: /YYMMDD/section.htm"""
    urls = []
    sections = ["front_pa", "national", "international", "business", "sports",
                "edit", "opinion", "entertainment", "calcutta", "west_bengal",
                "kolkata", "science", "education", "life"]
    start = date(2000, 1, 1)
    end = date(2000, 12, 31)
    d = start
    while d <= end:
        yymmdd = d.strftime("%y%m%d")
        for section in sections:
            urls.append(f"http://www.telegraphindia.com/{yymmdd}/{section}.htm")
            urls.append(f"http://www.telegraphindia.com/archive/100{d.strftime('%m%d')}/{section}.htm")
        d += timedelta(days=1)
    return urls


def gen_tehelka_patterns():
    """Tehelka: /channels/CHANNEL/2000/mon/DD/XXname.htm"""
    urls = []
    channels = ["ane", "Investigation", "national", "world", "sports", "business"]
    months = ["jan", "feb", "mar", "apr", "may", "jun",
              "jul", "aug", "sep", "oct", "nov", "dec"]
    for mi, month in enumerate(months, 1):
        for day in range(1, 32):
            dd = str(day)
            for channel in channels:
                for suffix in ["", "pr", "pr2"]:
                    urls.append(f"http://www.tehelka.com/channels/{channel}/2000/{month}/{dd}/{channel}{mi:02d}{dd:02d}00{suffix}.htm")
    return urls


def gen_ht_patterns():
    """Hindustan Times: various patterns."""
    urls = []
    sections = ["news", "topnews", "india", "world", "business", "sports", "edit"]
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
        d += timedelta(days=1)
    return urls


def gen_ndtv_patterns():
    """NDTV: /news/2000/MM/DD/storyXXXX.htm"""
    urls = []
    start = date(2000, 1, 1)
    end = date(2000, 12, 31)
    d = start
    while d <= end:
        mm = d.strftime("%m")
        dd = d.strftime("%d")
        for i in range(1, 10):
            urls.append(f"http://www.ndtv.com/news/2000/{mm}/{dd}/story{i:04d}.htm")
        d += timedelta(days=1)
    return urls


def main():
    session = get_session()
    existing_urls = get_existing_urls()
    checked_urls = set()

    # Try CDX first for domains that might work
    logger.info("=" * 60)
    logger.info("PHASE 1: CDX queries (20s delay, retry on 504)")
    logger.info("=" * 60)

    cdx_domains = [
        ("www.moneycontrol.com", "moneycontrol"),
        ("www.dnaindia.com", "dna"),
        ("www.dailypioneer.com", "dailypioneer"),
        ("www.firstpost.com", "firstpost"),
        ("www.oneindia.com", "oneindia"),
        ("www.livemint.com", "livemint"),
        ("indiatoday.in", "india_today"),
        ("www.indiatoday.in", "india_today"),
        ("www.outlookindia.com", "outlook"),
        ("frontline.thehindu.com", "frontline"),
        ("www.hindustantimes.com", "hindustan_times"),
        ("www.ndtv.com", "ndtv"),
        ("ndtv.com", "ndtv"),
        ("www.thehindu.com", "the_hindu"),
        ("timesofindia.indiatimes.com", "toi"),
        ("indianexpress.com", "indian_express"),
        ("www.indianexpress.com", "indian_express"),
        ("www.deccanherald.com", "deccan_herald"),
        ("economictimes.indiatimes.com", "economic_times"),
        ("www.rediff.com", "rediff"),
    ]

    for domain, slug in cdx_domains:
        logger.info(f"\n--- CDX: {slug} ({domain}) ---")
        entries = cdx_query_with_retry(session, domain, limit=200)
        if not entries:
            logger.info(f"  No CDX results for {domain}")
            continue

        candidates = []
        for entry in entries:
            if len(entry) >= 4:
                ts, url = entry[0], entry[1]
                try:
                    if 20000101 <= int(ts[:8]) <= 20001231:
                        if url not in checked_urls and url not in existing_urls:
                            checked_urls.add(url)
                            candidates.append((ts, url))
                except:
                    pass

        if not candidates:
            continue

        logger.info(f"  {len(candidates)} new candidates from {len(entries)} CDX")
        added = 0
        for ts, url in candidates:
            wb_url = f"{WB_BASE}/{ts}id_/{url}"
            result = fetch_and_extract(session, wb_url, url, ts, slug)
            if result:
                added += 1
        logger.info(f"  {slug} CDX: +{added}")
        gc.collect()

    logger.info(f"\nCDX phase done: {stats['added']} total")

    # PHASE 2: Availability API with pattern-based URLs
    logger.info("\n" + "=" * 60)
    logger.info("PHASE 2: Pattern-based URL generation + availability check")
    logger.info("=" * 60)

    generators = [
        ("the_hindu", gen_thehindu_stories),
        ("the_hindu", gen_thehindu_by_index),
        ("rediff", gen_rediff_patterns),
        ("the_tribune", gen_tribune_patterns),
        ("the_telegraph", gen_telegraph_patterns),
        ("tehelka", gen_tehelka_patterns),
        ("hindustan_times", gen_ht_patterns),
        ("ndtv", gen_ndtv_patterns),
    ]

    for slug, gen_func in generators:
        logger.info(f"\n--- {slug} (availability check) ---")
        urls = gen_func()
        logger.info(f"  Generated {len(urls)} candidate URLs")

        # Shuffle to avoid always checking the same dates first
        random.shuffle(urls)

        before = stats["added"]
        added = process_url_list(session, urls[:5000], slug, existing_urls, checked_urls)
        logger.info(f"  {slug}: +{added} articles (checked {stats['checked']}, found {stats['found']})")
        gc.collect()

    # SUMMARY
    logger.info(f"\n{'='*60}")
    logger.info(f"FINAL: {stats['added']} added | Checked: {stats['checked']} | Found: {stats['found']} | Errors: {stats['errors']}")
    logger.info(f"{'='*60}")

    return stats["added"]


if __name__ == "__main__":
    total = main()
    print(f"\n=== TOTAL ENQUEUED: {total} ===")
