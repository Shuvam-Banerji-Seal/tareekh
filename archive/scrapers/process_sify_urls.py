"""Process Sify CDX URLs - fast concurrent version.

Reads URLs from /tmp/sify_cdx_urls.json, fetches from Wayback Machine,
extracts with trafilatura, enqueues to shard 8.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import logging
import re
import gc
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor, as_completed
from db_queue import enqueue_to_shard

WB_URL = "http://web.archive.org/web"
DB_PATH = "data/news.db"
SHARD_ID = 8
UA = "IndianNewsResearch/1.0 (Academic Research)"
CDX_FILE = "/tmp/sify_cdx_urls.json"

FETCH_DELAY = 2.0
MIN_BODY = 100
WORKERS = 2
BATCH_LOG = 25

BAD_TITLES = {
    'welcome to sify.com', 'sify.com', '', 'home', 'sify',
    'error', 'not found', 'page not found', '404', 'under construction',
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("data/logs/sify_deep.log", mode="a"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


def fetch_wb(url, ts):
    for attempt in range(2):
        try:
            r = requests.get(f"{WB_URL}/{ts}id_/{url}", timeout=30,
                             headers={"User-Agent": UA}, allow_redirects=True)
            if r.status_code == 200:
                return r.text
            if r.status_code in (429, 503):
                time.sleep(3 * (2 ** attempt))
                continue
            if r.status_code == 404:
                try:
                    r2 = requests.get(f"{WB_URL}/{ts}/{url}", timeout=30,
                                      headers={"User-Agent": UA}, allow_redirects=True)
                    if r2.status_code == 200:
                        return r2.text
                except:
                    pass
                return None
            return None
        except:
            time.sleep(2 * (attempt + 1))
    return None


def extract(html, url):
    try:
        from trafilatura import extract as te
        body = te(html, include_comments=False, include_tables=True,
                  include_links=False, url=url)
        if not body or len(body) < MIN_BODY:
            return None

        title = author = date = None
        try:
            from trafilatura.metadata import extract_metadata
            meta = extract_metadata(html, default_url=url)
            if meta:
                title, author, date = meta.title, meta.author, meta.date
        except:
            pass

        if not title:
            m = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', html, re.I)
            if m:
                title = m.group(1).strip()
            else:
                m = re.search(r'<title[^>]*>(.*?)</title>', html, re.I | re.S)
                if m:
                    title = re.sub(r'\s+', ' ', m.group(1)).strip()

        if not title or len(title) < 5:
            return None
        if title.lower().strip() in BAD_TITLES:
            return None
        if '<--' in title or '-->' in title:
            return None
        return {"title": title, "author": author or "", "date": date, "body": body}
    except:
        return None


def ts_to_date(ts):
    if ts and len(ts) >= 8:
        return f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
    return ""


def should_skip_url(url):
    """Pre-filter obviously bad URLs."""
    low = url.lower()
    if low.endswith('fullstory.php') or low.endswith('fullstory.php?'):
        return True
    if '/affiliates/' in low:
        return True
    if 'category.php' in low:
        return True
    if 'astrology.php' in low:
        return True
    return False


def get_existing_urls():
    urls = set()
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        rows = conn.execute(
            "SELECT canonical_url FROM articles WHERE outlet_id IN "
            "(SELECT outlet_id FROM outlets WHERE slug='sify')"
        ).fetchall()
        for r in rows:
            if r[0]:
                urls.add(r[0])
        conn.close()
    except:
        pass
    return urls


def process_one(item):
    """Process a single URL. Returns (article_dict or None, status)."""
    url, ts, year = item
    if should_skip_url(url):
        return None, "skip_prefilter"

    html = fetch_wb(url, ts)
    if not html:
        return None, "fetch_err"

    data = extract(html, url)
    del html
    gc.collect()

    if not data:
        return None, "extract_fail"

    pub_date = data.get("date", "") or ts_to_date(ts)
    if not pub_date or not str(pub_date).startswith(str(year)):
        d = ts_to_date(ts)
        pub_date = d if d.startswith(str(year)) else f"{year}-01-01"

    article = {
        'canonical_url': url,
        'title': data["title"],
        'body_text': data["body"],
        'published_date': str(pub_date)[:10],
        'outlet_slug': 'sify',
        'source_type': 'wayback',
        'author': data["author"],
    }

    if len(article['body_text']) < MIN_BODY:
        return None, "body_short"

    return article, "ok"


def main():
    logger.info("=" * 60)
    logger.info("SIFY URL PROCESSOR v2 - Fast Concurrent")
    logger.info("=" * 60)

    existing = get_existing_urls()
    logger.info(f"Existing Sify URLs in DB: {len(existing)}")

    with open(CDX_FILE) as f:
        cdx_data = json.load(f)

    total_cdx = sum(len(v) for v in cdx_data.values())
    logger.info(f"CDX URLs loaded: {total_cdx}")

    # Flatten, deduplicate, filter
    all_urls = []
    seen = set()
    for year_str in sorted(cdx_data.keys()):
        for ts, url in cdx_data[year_str]:
            if url not in seen and url not in existing:
                seen.add(url)
                all_urls.append((url, ts, int(year_str)))

    logger.info(f"New URLs to fetch: {len(all_urls)}")

    added = 0
    skipped = 0
    errors = 0
    stats = {"ok": 0, "skip_prefilter": 0, "fetch_err": 0, "extract_fail": 0, "body_short": 0}

    for i in range(0, len(all_urls), WORKERS):
        batch = all_urls[i:i+WORKERS]
        with ThreadPoolExecutor(max_workers=WORKERS) as executor:
            futures = {executor.submit(process_one, item): item for item in batch}
            for future in as_completed(futures):
                try:
                    article, status = future.result()
                    stats[status] = stats.get(status, 0) + 1
                    if status == "ok" and article:
                        enqueue_to_shard(article, SHARD_ID)
                        added += 1
                        existing.add(article['canonical_url'])
                    elif status in ("fetch_err",):
                        errors += 1
                    else:
                        skipped += 1
                except Exception as e:
                    errors += 1

        if (i + WORKERS) % (BATCH_LOG * WORKERS) == 0:
            logger.info(f"  [{i+WORKERS}/{len(all_urls)}] +{added} skip={skipped} err={errors} | {stats}")

        time.sleep(FETCH_DELAY)

    logger.info("\n" + "=" * 60)
    logger.info(f"DONE: +{added} skip={skipped} err={errors}")
    logger.info(f"Stats: {stats}")
    logger.info("=" * 60)
    return added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal added to shard {SHARD_ID}: {total}")
