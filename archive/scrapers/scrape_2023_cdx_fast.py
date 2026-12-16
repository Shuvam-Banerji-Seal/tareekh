#!/usr/bin/env python3
"""2023 Indian news CDX - FAST concurrent version.
Collects URLs from CDX, then fetches in parallel with ThreadPoolExecutor.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import json
import time
import re
import os
import sqlite3
import requests
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from db_queue import enqueue_to_shard, enqueue_batch_to_shard

SHARD_ID = 27
DB_PATH = "data/news.db"
CDX_BASE = "https://web.archive.org/cdx/search/cdx"
WB_BASE = "https://web.archive.org/web"
CDX_DELAY = 2
MAX_WORKERS = 8

DOMAIN_CONFIG = {
    "timesofindia.indiatimes.com": {
        "slug": "toi",
        "paths": [
            "timesofindia.indiatimes.com/india/*",
            "timesofindia.indiatimes.com/world/*",
            "timesofindia.indiatimes.com/business/*",
            "timesofindia.indiatimes.com/city/*",
            "timesofindia.indiatimes.com/sports/*",
        ],
        "filter": lambda u: 'articleshow/' in u,
    },
    "www.thehindu.com": {
        "slug": "the_hindu",
        "paths": [
            "www.thehindu.com/news/*",
            "www.thehindu.com/opinion/*",
            "www.thehindu.com/business/*",
            "www.thehindu.com/sport/*",
            "www.thehindu.com/features/*",
        ],
        "filter": lambda u: '.ece' in u,
    },
    "indianexpress.com": {
        "slug": "indian_express",
        "paths": [
            "indianexpress.com/article/*",
            "indianexpress.com/section/india/*",
            "indianexpress.com/section/world/*",
        ],
        "filter": lambda u: '/article/' in u,
    },
    "www.hindustantimes.com": {
        "slug": "hindustan_times",
        "paths": [
            "www.hindustantimes.com/india-news/*",
            "www.hindustantimes.com/world-news/*",
            "www.hindustantimes.com/opinion/*",
            "www.hindustantimes.com/business/*",
        ],
        "filter": lambda u: '/story-' in u or '/story/' in u,
    },
    "ndtv.com": {
        "slug": "ndtv",
        "paths": [
            "www.ndtv.com/india-news/*",
            "www.ndtv.com/world-news/*",
            "www.ndtv.com/business/*",
            "www.ndtv.com/science/*",
            "www.ndtv.com/sports/*",
        ],
        "filter": lambda u: bool(re.search(r'-\d{5,}$', u)),
    },
    "rediff.com": {
        "slug": "rediff",
        "paths": [
            "www.rediff.com/news/*",
            "www.rediff.com/column/*",
        ],
        "filter": lambda u: bool(re.search(r'rediff\.com/(news|column)/.+', u)),
    },
    "www.outlookindia.com": {
        "slug": "outlook",
        "paths": [
            "www.outlookindia.com/national/*",
            "www.outlookindia.com/website/story/*",
        ],
        "filter": lambda u: '/news/' in u or '/national/' in u or '/story/' in u,
    },
    "indiatoday.in": {
        "slug": "india_today",
        "paths": [
            "www.indiatoday.in/india/*",
            "www.indiatoday.in/world/*",
            "www.indiatoday.in/business/*",
        ],
        "filter": lambda u: '/story/' in u or '/news/' in u,
    },
    "www.deccanherald.com": {
        "slug": "deccan_herald",
        "paths": [
            "www.deccanherald.com/national/*",
            "www.deccanherald.com/international/*",
            "www.deccanherald.com/business/*",
        ],
        "filter": lambda u: '/content/' in u or '/article/' in u,
    },
    "www.tribuneindia.com": {
        "slug": "tribune",
        "paths": [
            "www.tribuneindia.com/news/*",
            "www.tribuneindia.com/news/nation/*",
            "www.tribuneindia.com/news/world/*",
        ],
        "filter": lambda u: '/news/' in u or '/story/' in u,
    },
    "economictimes.indiatimes.com": {
        "slug": "economic_times",
        "paths": [
            "economictimes.indiatimes.com/news/*",
            "economictimes.indiatimes.com/industry/*",
            "economictimes.indiatimes.com/markets/*",
        ],
        "filter": lambda u: 'articleshow/' in u,
    },
    "www.livemint.com": {
        "slug": "livemint",
        "paths": [
            "www.livemint.com/news/*",
            "www.livemint.com/politics/*",
            "www.livemint.com/companies/*",
        ],
        "filter": lambda u: '/news/' in u or '/Politics/' in u or '/companies/' in u,
    },
    "www.moneycontrol.com": {
        "slug": "moneycontrol",
        "paths": [
            "www.moneycontrol.com/news/business/*",
            "www.moneycontrol.com/news/politics/*",
            "www.moneycontrol.com/news/economy/*",
        ],
        "filter": lambda u: '/news/' in u and bool(re.search(r'-\d{5,}\.html', u)),
    },
    "theprint.in": {
        "slug": "the_print",
        "paths": [
            "theprint.in/*",
        ],
        "filter": lambda u: bool(re.search(r'theprint\.in/.+/\d+', u)),
    },
    "scroll.in": {
        "slug": "scroll",
        "paths": [
            "scroll.in/article/*",
        ],
        "filter": lambda u: '/article/' in u,
    },
    "thewire.in": {
        "slug": "the_wire",
        "paths": [
            "thewire.in/*",
        ],
        "filter": lambda u: bool(re.search(r'thewire\.in/\d+', u)),
    },
    "www.thequint.com": {
        "slug": "the_quint",
        "paths": [
            "www.thequint.com/news/*",
            "www.thequint.com/politics/*",
        ],
        "filter": lambda u: bool(re.search(r'thequint\.com/.+/.+', u)),
    },
    "www.firstpost.com": {
        "slug": "firstpost",
        "paths": [
            "www.firstpost.com/*",
        ],
        "filter": lambda u: '.html' in u and bool(re.search(r'firstpost\.com/\d{4}/\d{2}/', u)),
    },
}


SESSION = requests.Session()
SESSION.headers['User-Agent'] = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36'


def normalize_url(url):
    url = url.split('?')[0].split('#')[0]
    url = url.replace(':80/', '/')
    url = url.replace('http://www.', 'https://www.')
    url = url.replace('http://', 'https://')
    return url


def get_existing_urls():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    c = conn.cursor()
    c.execute("SELECT canonical_url FROM articles")
    urls = set()
    for r in c.fetchall():
        urls.add(normalize_url(r[0]))
    conn.close()
    return urls


def cdx_query(url_pattern, limit=300, retries=3):
    params = {
        'url': url_pattern,
        'output': 'json',
        'from': '20230101',
        'to': '20231231',
        'filter': 'statuscode:200',
        'limit': str(limit),
        'collapse': 'urlkey',
    }
    for attempt in range(retries):
        try:
            resp = SESSION.get(CDX_BASE, params=params, timeout=120)
            if resp.status_code == 200:
                data = resp.json()
                if data and len(data) > 1:
                    header = data[0]
                    orig_idx = header.index('original') if 'original' in header else 2
                    ts_idx = header.index('timestamp') if 'timestamp' in header else 1
                    return [(row[orig_idx], row[ts_idx]) for row in data[1:]]
            return []
        except Exception as e:
            wait = 10 * (attempt + 1)
            print(f"    CDX attempt {attempt+1} failed: {e}. Waiting {wait}s...", flush=True)
            time.sleep(wait)
    return []


def fetch_and_parse(url, timestamp):
    """Fetch from Wayback and extract title+body in one call."""
    wb_url = f"{WB_BASE}/{timestamp}id_/{url}"
    try:
        resp = SESSION.get(wb_url, timeout=20)
        if resp.status_code != 200:
            return None
        html = resp.text
    except:
        return None

    if not html or len(html) < 500:
        return None

    title = None
    m = re.search(r'<title[^>]*>(.*?)</title>', html, re.DOTALL | re.IGNORECASE)
    if m:
        title = re.sub(r'<[^>]+>', '', m.group(1)).strip()
        for sep in [' - ', ' | ', ' :: ', ' \u00bb ', ' \u2013 ', ' _ ']:
            if sep in title:
                parts = title.split(sep)
                title = parts[0].strip()
    if not title:
        m = re.search(r'<h1[^>]*>(.*?)</h1>', html, re.DOTALL | re.IGNORECASE)
        if m:
            title = re.sub(r'<[^>]+>', '', m.group(1)).strip()

    paragraphs = re.findall(r'<p[^>]*>(.*?)</p>', html, re.DOTALL | re.IGNORECASE)
    clean = []
    for p in paragraphs:
        text = re.sub(r'<[^>]+>', '', p).strip()
        text = re.sub(r'<!--.*?-->', '', text).strip()
        if len(text) > 30:
            clean.append(text)
    body = ' '.join(clean)
    body = re.sub(r'<!-- BEGIN WAYBACK TOOLBAR.*?END WAYBACK TOOLBAR INSERT -->', '', body, flags=re.DOTALL)

    if not title or len(title) < 5 or not body or len(body) < 100:
        return None

    date = None
    m = re.search(r'/(\d{4})/(\d{2})/(\d{2})/', url)
    if m:
        date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    if not date:
        for pattern in [
            r'"datePublished"\s*:\s*"(\d{4}-\d{2}-\d{2})',
            r'property="article:published_time"\s+content="(\d{4}-\d{2}-\d{2})',
            r'datePublished["\s:]+(\d{4}-\d{2}-\d{2})',
        ]:
            m = re.search(pattern, html)
            if m:
                date = m.group(1)
                break
    if not date:
        date = "2023-01-01"

    if not date.startswith("2023"):
        return None

    return {
        'canonical_url': normalize_url(url),
        'title': title,
        'body_text': body,
        'published_date': date,
    }


def process_domain(domain, config, existing_urls):
    slug = config["slug"]
    url_filter = config["filter"]

    print(f"\n  {domain} ({slug})", flush=True)

    all_entries = []
    for path_pattern in config["paths"]:
        print(f"    CDX: {path_pattern}", end="", flush=True)
        entries = cdx_query(path_pattern, limit=300)
        print(f" -> {len(entries)}", flush=True)
        all_entries.extend(entries)
        time.sleep(CDX_DELAY)

    if not all_entries:
        return 0

    seen = set()
    unique = []
    for url, ts in all_entries:
        norm = normalize_url(url)
        if norm not in seen:
            seen.add(norm)
            unique.append((url, ts, norm))

    article_urls = [(u, t, n) for u, t, n in unique if url_filter(u)]
    new_urls = [(u, t, n) for u, t, n in article_urls if n not in existing_urls]

    print(f"    Unique: {len(unique)}, Articles: {len(article_urls)}, New: {len(new_urls)}", flush=True)

    if not new_urls:
        return 0

    added = 0
    batch = []

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {}
        for url, ts, norm in new_urls:
            f = executor.submit(fetch_and_parse, url, ts)
            futures[f] = (url, ts, norm)

        for i, future in enumerate(as_completed(futures)):
            url, ts, norm = futures[future]
            try:
                result = future.result()
                if result:
                    result['outlet_slug'] = slug
                    result['source_type'] = 'wayback'
                    batch.append(result)
                    existing_urls.add(norm)
                    added += 1
            except:
                pass

            if len(batch) >= 50:
                enqueue_batch_to_shard(batch, SHARD_ID)
                batch = []

            if (i + 1) % 100 == 0:
                print(f"    [{i+1}/{len(new_urls)}] +{added} fetched", flush=True)

    if batch:
        enqueue_batch_to_shard(batch, SHARD_ID)

    print(f"    DONE: +{added} enqueued", flush=True)
    return added


def main():
    print("=" * 60, flush=True)
    print("2023 Indian News CDX - FAST Concurrent", flush=True)
    print("=" * 60, flush=True)

    existing = get_existing_urls()
    print(f"Existing URLs in DB: {len(existing)}", flush=True)

    total = 0
    for domain, config in DOMAIN_CONFIG.items():
        try:
            added = process_domain(domain, config, existing)
            total += added
        except KeyboardInterrupt:
            print("\nInterrupted!", flush=True)
            break
        except Exception as e:
            print(f"  ERROR {domain}: {e}", flush=True)
            import traceback; traceback.print_exc()

    print(f"\n{'='*60}", flush=True)
    print(f"TOTAL ENQUEUED: {total}", flush=True)
    print(f"{'='*60}", flush=True)


if __name__ == "__main__":
    main()
