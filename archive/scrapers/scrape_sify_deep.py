"""Deep scrape Sify archives from Wayback Machine (1996-2010) v11.

CDX text output, fullstory.php filter only (highest quality).
Conservative 45s CDX delay to avoid rate limiting.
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
from db_queue import enqueue_to_shard

CDX_URL = "https://web.archive.org/cdx/search/cdx"
WB_URL = "http://web.archive.org/web"
DB_PATH = "data/news.db"
SHARD_ID = 8
UA = "IndianNewsResearch/1.0 (Academic Research)"

CDX_DELAY = 45
FETCH_DELAY = 1.5
MIN_BODY = 100

BAD_TITLES = {
    'welcome to sify.com', 'sify.com', '', 'home', 'sify',
    'error', 'not found', 'page not found', '404', 'under construction',
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("data/logs/sify_deep.log", mode="w"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


def cdx_fullstory(from_date, to_date, limit=3000):
    """CDX query for fullstory.php URLs."""
    params = [
        ("url", "sify.com"), ("output", "text"),
        ("from", from_date), ("to", to_date),
        ("filter", "statuscode:200"), ("filter", "original:.*fullstory.*"),
        ("limit", str(limit)), ("fl", "timestamp,original"),
        ("matchType", "host"), ("collapse", "urlkey"),
    ]
    for attempt in range(4):
        try:
            resp = requests.get(CDX_URL, params=params, timeout=180,
                                headers={"User-Agent": UA})
            if resp.status_code == 200:
                lines = resp.text.strip().split('\n')
                results = []
                for line in lines[1:]:
                    parts = line.strip().split(' ', 1)
                    if len(parts) == 2:
                        results.append((parts[0], parts[1]))
                return results
            elif resp.status_code in (429, 503, 504):
                wait = 90 * (2 ** attempt)
                logger.warning(f"  CDX {resp.status_code}, wait {wait}s")
                time.sleep(wait)
            else:
                return []
        except Exception as e:
            logger.warning(f"  CDX err: {e}")
            time.sleep(60 * (attempt + 1))
    return []


def cdx_id_urls(from_date, to_date, limit=3000):
    """CDX query for URLs with article IDs."""
    params = [
        ("url", "sify.com"), ("output", "text"),
        ("from", from_date), ("to", to_date),
        ("filter", "statuscode:200"), ("filter", "original:.*id=\\d{5,}.*"),
        ("limit", str(limit)), ("fl", "timestamp,original"),
        ("matchType", "host"), ("collapse", "urlkey"),
    ]
    for attempt in range(4):
        try:
            resp = requests.get(CDX_URL, params=params, timeout=180,
                                headers={"User-Agent": UA})
            if resp.status_code == 200:
                lines = resp.text.strip().split('\n')
                results = []
                for line in lines[1:]:
                    parts = line.strip().split(' ', 1)
                    if len(parts) == 2:
                        results.append((parts[0], parts[1]))
                return results
            elif resp.status_code in (429, 503, 504):
                wait = 90 * (2 ** attempt)
                time.sleep(wait)
            else:
                return []
        except:
            time.sleep(60 * (attempt + 1))
    return []


def fetch_wb(url, ts):
    for attempt in range(3):
        try:
            r = requests.get(f"{WB_URL}/{ts}id_/{url}", timeout=45,
                             headers={"User-Agent": UA}, allow_redirects=True)
            if r.status_code == 200:
                return r.text
            if r.status_code in (429, 503):
                time.sleep(5 * (2 ** attempt))
                continue
            if r.status_code == 404:
                try:
                    r2 = requests.get(f"{WB_URL}/{ts}/{url}", timeout=45,
                                      headers={"User-Agent": UA}, allow_redirects=True)
                    if r2.status_code == 200:
                        return r2.text
                except:
                    pass
                return None
            return None
        except:
            time.sleep(3 * (attempt + 1))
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
        return {"title": title, "author": author or "", "date": date, "body": body}
    except:
        return None


def ts_to_date(ts):
    if ts and len(ts) >= 8:
        return f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
    return ""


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


def main():
    logger.info("=" * 60)
    logger.info("SIFY DEEP SCRAPER v11 - 1996-2010")
    logger.info("=" * 60)

    existing = get_existing_urls()
    logger.info(f"Existing Sify URLs in DB: {len(existing)}")

    # Phase 1: Collect article URLs per year
    logger.info("\n[PHASE 1] CDX URL collection")
    all_urls = []
    seen = set()

    for year in range(1996, 2011):
        from_d = f"{year}0101"
        to_d = f"{year}1231"
        year_urls = 0

        # Query 1: fullstory.php
        time.sleep(CDX_DELAY)
        results = cdx_fullstory(from_d, to_d, limit=3000)
        for ts, url in results:
            if url not in seen:
                seen.add(url)
                all_urls.append((url, ts, year))
                year_urls += 1
        logger.info(f"  {year}: fullstory={year_urls}")

        # Query 2: id= URLs (may overlap, but catches more)
        time.sleep(CDX_DELAY)
        results = cdx_id_urls(from_d, to_d, limit=3000)
        id_count = 0
        for ts, url in results:
            if url not in seen:
                seen.add(url)
                all_urls.append((url, ts, year))
                id_count += 1
        year_urls += id_count
        if id_count > 0:
            logger.info(f"  {year}: +id={id_count}, total={year_urls}")

    logger.info(f"\nTotal unique URLs: {len(all_urls)}")

    # Filter out existing
    article_urls = [(u, t, y) for u, t, y in all_urls if u not in existing]
    logger.info(f"New to fetch: {len(article_urls)}")

    # Phase 2: Fetch and extract
    logger.info("\n[PHASE 2] Fetching from Wayback Machine")
    added = 0
    skipped = 0
    errors = 0

    for i, (url, ts, year) in enumerate(article_urls):
        time.sleep(FETCH_DELAY)

        html = fetch_wb(url, ts)
        if not html:
            errors += 1
            continue

        data = extract(html, url)
        if not data:
            skipped += 1
            del html
            gc.collect()
            continue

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
            skipped += 1
            del html, data
            gc.collect()
            continue

        enqueue_to_shard(article, SHARD_ID)
        added += 1
        existing.add(url)

        if added % 10 == 0:
            logger.info(f"  [{i+1}/{len(article_urls)}] +{added} skip={skipped} err={errors}")

        del html, data
        gc.collect()

    logger.info("\n" + "=" * 60)
    logger.info(f"DONE: +{added} skip={skipped} err={errors}")
    logger.info("=" * 60)
    return added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal added to shard {SHARD_ID}: {total}")
