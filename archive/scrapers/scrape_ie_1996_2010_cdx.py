"""Deep scrape Indian Express archives 1996-2010 (optimized).

Parallel fetching with rate limiting. Sitemaps for 2009-2010.
"""

import sys
import time
import json
import re
import logging
import gc
import os
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from db_queue import enqueue_to_shard

LOG_FILE = 'data/logs/ie_deep_1996_2010.log'
os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 14
MIN_BODY_LEN = 100
STATE_FILE = "data/ie_1996_2010_state.json"
SLUG = "indian_express"
MAX_WORKERS = 8
RATE_INTERVAL = 0.4  # seconds between requests (25 req/s global)

# Thread-safe lock for shared state
lock = threading.Lock()
rate_lock = threading.Lock()
last_request_time = [0.0]


def rate_limited_sleep():
    """Global rate limiter."""
    with rate_lock:
        now = time.time()
        elapsed = now - last_request_time[0]
        if elapsed < RATE_INTERVAL:
            time.sleep(RATE_INTERVAL - elapsed)
        last_request_time[0] = time.time()


def get_session():
    s = requests.Session()
    retries = Retry(total=2, backoff_factor=0.5, status_forcelist=[503, 429, 500, 502, 504])
    adapter = HTTPAdapter(max_retries=retries, pool_connections=20, pool_maxsize=20)
    s.mount('https://', adapter)
    s.mount('http://', adapter)
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })
    return s


def is_article_url(url):
    return "/article/" in url


def fetch_with_retry(session, url, retries=3):
    for attempt in range(retries):
        rate_limited_sleep()
        try:
            resp = session.get(url, timeout=20, allow_redirects=True)
            if resp.status_code == 200:
                return resp
            elif resp.status_code in (429, 503):
                time.sleep(5 * (attempt + 1))
                continue
            return None
        except:
            time.sleep(2)
    return None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < MIN_BODY_LEN:
        return None

    meta = extract_metadata(html, default_url=url)
    title = None
    if meta and meta.title:
        title = meta.title
    if not title:
        m = re.search(r'<title[^>]*>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
        if m:
            title = m.group(1).strip()
            for s in [' - Indian Express', ' | Indian Express', ' – Indian Express',
                       ' | The Indian Express', ' - The Indian Express']:
                title = title.replace(s, '')

    author = meta.author if meta and meta.author else ''
    date = meta.date if meta and meta.date else None
    if not date:
        m = re.search(r'archive article published on (\w+ \d+, \d{4})', html, re.IGNORECASE)
        if m:
            try:
                date = datetime.strptime(m.group(1), '%B %d, %Y').strftime('%Y-%m-%d')
            except:
                pass

    return {"title": title, "author": author, "date": date, "body_text": body}


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE) as f:
            return json.load(f)
    return {"processed_urls": [], "sitemap_urls": {}, "year_urls": {}}


def save_state(state):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)


def process_one_url(session, url, processed_set):
    """Fetch and process one article URL. Thread-safe."""
    with lock:
        if url in processed_set:
            return None

    resp = fetch_with_retry(session, url)
    if not resp:
        with lock:
            processed_set.add(url)
        return None

    article = extract_article(resp.text, url)
    if not article:
        with lock:
            processed_set.add(url)
        return None

    date_str = article.get("date") or "unknown"
    article_dict = {
        'canonical_url': url,
        'title': article.get("title", ""),
        'body_text': article.get("body_text", ""),
        'published_date': date_str,
        'outlet_slug': SLUG,
        'source_type': 'direct_scrape',
        'author': article.get("author", ""),
    }

    with lock:
        processed_set.add(url)
    enqueue_to_shard(article_dict, SHARD_ID)
    return article_dict


def collect_sitemap_urls(session, year):
    """Collect all article URLs from daily sitemaps."""
    urls = []
    start = datetime(year, 1, 1)
    end = datetime(year, 12, 31)
    current = start
    while current <= end:
        sitemap_url = f"https://indianexpress.com/sitemap.xml?yyyy={current.year}&mm={current.month:02d}&dd={current.day:02d}"
        try:
            resp = session.get(sitemap_url, timeout=30)
            if resp.status_code == 200:
                root = ET.fromstring(resp.content)
                ns = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
                for url_elem in root.findall('.//sm:url/sm:loc', ns):
                    if url_elem.text and is_article_url(url_elem.text):
                        urls.append(url_elem.text.strip())
        except:
            pass
        current += timedelta(days=1)
        time.sleep(0.2)

    seen = set()
    unique = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            unique.append(u)
    return unique


def main():
    state = load_state()
    processed_set = set(state.get("processed_urls", []))
    session = get_session()
    year_stats = {}

    # Phase 1: Sitemaps for 2009-2010
    for year in [2009, 2010]:
        logger.info(f"\n{'='*50}")
        logger.info(f"YEAR {year} (sitemap)")
        logger.info(f"{'='*50}")

        cache_key = f"sitemap_{year}"
        if cache_key in state.get("sitemap_urls", {}):
            urls = state["sitemap_urls"][cache_key]
            logger.info(f"Using cached: {len(urls)} URLs")
        else:
            urls = collect_sitemap_urls(session, year)
            if "sitemap_urls" not in state:
                state["sitemap_urls"] = {}
            state["sitemap_urls"][cache_key] = urls
            save_state(state)

        logger.info(f"Total URLs: {len(urls)}")

        # Filter unprocessed
        to_process = [u for u in urls if u not in processed_set]
        logger.info(f"Unprocessed: {len(to_process)}")

        year_new = 0
        year_errors = 0

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {executor.submit(process_one_url, session, url, processed_set): url
                      for url in to_process}
            
            for i, future in enumerate(as_completed(futures)):
                result = future.result()
                if result:
                    year_new += 1
                else:
                    year_errors += 1

                if (i + 1) % 100 == 0:
                    logger.info(f"  [{year_new} added / {i+1}/{len(to_process)} processed]")
                    with lock:
                        state["processed_urls"] = list(processed_set)
                    save_state(state)

        year_stats[year] = {"new": year_new, "skipped": 0, "errors": year_errors}
        logger.info(f"Year {year}: +{year_new} new, {year_errors} errors")
        with lock:
            state["processed_urls"] = list(processed_set)
        save_state(state)

    # Phase 2: Quick section crawl for 1996-2008
    SECTIONS = [
        "https://indianexpress.com/section/india/",
        "https://indianexpress.com/section/world/",
        "https://indianexpress.com/section/business/",
        "https://indianexpress.com/section/opinion/",
        "https://indianexpress.com/section/sports/",
        "https://indianexpress.com/article/india/",
        "https://indianexpress.com/article/world/",
        "https://indianexpress.com/article/business/",
        "https://indianexpress.com/article/opinion/",
        "https://indianexpress.com/article/sports/",
    ]

    all_section_links = set()
    for section_url in SECTIONS:
        for page in range(1, 10):
            url = section_url if page == 1 else f"{section_url}page/{page}/"
            rate_limited_sleep()
            resp = fetch_with_retry(session, url)
            if not resp:
                break
            links = re.findall(r'href="(https://indianexpress\.com/article/[^"]+)"', resp.text)
            if not links:
                break
            all_section_links.update(links)

    # Filter unprocessed and process
    section_to_process = [u for u in all_section_links if u not in processed_set]
    logger.info(f"\nSection links to process: {len(section_to_process)}")

    if section_to_process:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {executor.submit(process_one_url, session, url, processed_set): url
                      for url in section_to_process}
            
            section_new = 0
            for future in as_completed(futures):
                if future.result():
                    section_new += 1

            year_stats[0] = {"new": section_new, "skipped": 0, "errors": len(section_to_process) - section_new}
            logger.info(f"Section crawl: +{section_new} new")

    with lock:
        state["processed_urls"] = list(processed_set)
    save_state(state)

    # Summary
    logger.info(f"\n{'='*60}")
    logger.info(f"INDIAN EXPRESS 1996-2010 DEEP SCRAPE COMPLETE")
    logger.info(f"{'='*60}")

    total_new = 0
    for year in sorted(year_stats.keys()):
        s = year_stats[year]
        total_new += s["new"]
        yr_label = f"{year}" if year > 0 else "sections"
        logger.info(f"  {yr_label}: +{s['new']} new | {s['errors']} errors")

    logger.info(f"\nTOTAL: +{total_new} new articles")
    logger.info(f"Shard: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")

    return year_stats


if __name__ == "__main__":
    stats = main()
    print("\nSummary:")
    total = 0
    for year in sorted(stats.keys()):
        s = stats[year]
        total += s["new"]
        yr_label = f"{year}" if year > 0 else "sections"
        print(f"  {yr_label}: +{s['new']} new, {s['errors']} errors")
    print(f"\nTOTAL: +{total} new articles")
