#!/usr/bin/env python3
"""2017 Indian news scraper using Wayback Machine CDX API.
Fixed URL patterns based on actual CDX results.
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
from db_queue import enqueue_to_shard

SHARD_ID = 21
DB_PATH = "data/news.db"
CDX_BASE = "https://web.archive.org/cdx/search/cdx"
WB_BASE = "https://web.archive.org/web"
CDX_DELAY = 5  # seconds between CDX queries
FETCH_DELAY = 2  # seconds between article fetches

# Domain -> (slug, CDX path patterns, article URL filter function)
DOMAIN_CONFIG = {
    "ndtv.com": {
        "slug": "ndtv",
        "paths": [
            "www.ndtv.com/india-news/*",
            "www.ndtv.com/world-news/*",
            "www.ndtv.com/business/*",
            "www.ndtv.com/science/*",
            "www.ndtv.com/sports/*",
        ],
        "filter": lambda u: bool(re.search(r'-\d{6,}$', u)),
    },
    "thehindu.com": {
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
        "filter": lambda u: '/article/' in u and bool(re.search(r'/\d{4,}', u)),
    },
    "timesofindia.indiatimes.com": {
        "slug": "toi",
        "paths": [
            "timesofindia.indiatimes.com/india/*",
            "timesofindia.indiatimes.com/world/*",
            "timesofindia.indiatimes.com/business/*",
            "timesofindia.indiatimes.com/city/*",
        ],
        "filter": lambda u: 'articleshow/' in u,
    },
    "hindustantimes.com": {
        "slug": "hindustan_times",
        "paths": [
            "www.hindustantimes.com/india-news/*",
            "www.hindustantimes.com/world-news/*",
            "www.hindustantimes.com/opinion/*",
            "www.hindustantimes.com/business/*",
        ],
        "filter": lambda u: '/story-' in u or '/story/' in u,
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
    "scroll.in": {
        "slug": "scroll",
        "paths": [
            "scroll.in/article/*",
        ],
        "filter": lambda u: '/article/' in u and bool(re.search(r'/\d{5,}', u)),
    },
    "thewire.in": {
        "slug": "the_wire",
        "paths": [
            "thewire.in/*",
        ],
        "filter": lambda u: bool(re.search(r'thewire\.in/\d+', u)),
    },
    "thequint.com": {
        "slug": "the_quint",
        "paths": [
            "www.thequint.com/news/*",
            "www.thequint.com/politics/*",
        ],
        "filter": lambda u: bool(re.search(r'thequint\.com/.+/.+', u)) and '/news/' in u or '/politics/' in u,
    },
    "firstpost.com": {
        "slug": "firstpost",
        "paths": [
            "www.firstpost.com/*",
        ],
        "filter": lambda u: '.html' in u and bool(re.search(r'firstpost\.com/\d{4}/\d{2}/', u)),
    },
    "indiatoday.in": {
        "slug": "india_today",
        "paths": [
            "www.indiatoday.in/india/*",
            "www.indiatoday.in/world/*",
            "www.indiatoday.in/india-today-*",
        ],
        "filter": lambda u: '/story/' in u or '/news/' in u,
    },
    "deccanherald.com": {
        "slug": "deccan_herald",
        "paths": [
            "www.deccanherald.com/*",
        ],
        "filter": lambda u: '/content/' in u or '/article/' in u,
    },
    "outlookindia.com": {
        "slug": "outlook",
        "paths": [
            "www.outlookindia.com/*",
        ],
        "filter": lambda u: '/news/' in u or '/national/' in u or '/story/' in u,
    },
    "rediff.com": {
        "slug": "rediff",
        "paths": [
            "www.rediff.com/news/*",
            "www.rediff.com/column/*",
        ],
        "filter": lambda u: bool(re.search(r'rediff\.com/(news|column)/.+', u)),
    },
    "livemint.com": {
        "slug": "livemint",
        "paths": [
            "www.livemint.com/*",
        ],
        "filter": lambda u: '/news/' in u or '/Politics/' in u or '/companies/' in u,
    },
    "moneycontrol.com": {
        "slug": "moneycontrol",
        "paths": [
            "www.moneycontrol.com/news/*",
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
    "tribuneindia.com": {
        "slug": "tribune",
        "paths": [
            "www.tribuneindia.com/news/*",
            "www.tribuneindia.com/*",
        ],
        "filter": lambda u: '/news/' in u or '/story/' in u,
    },
}


def normalize_url(url):
    """Normalize URL for dedup."""
    url = url.split('?')[0].split('#')[0]
    url = url.replace(':80/', '/')
    url = url.replace('http://www.', 'https://www.')
    url = url.replace('http://', 'https://')
    return url


def get_existing_urls():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    c = conn.cursor()
    c.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2017%'")
    urls = set()
    for r in c.fetchall():
        urls.add(normalize_url(r[0]))
    conn.close()
    return urls


def cdx_query(url_pattern, limit=300, retries=3):
    """Query CDX API over HTTPS with retries and backoff."""
    params = {
        'url': url_pattern,
        'output': 'json',
        'from': '20170101',
        'to': '20171231',
        'filter': 'statuscode:200',
        'limit': str(limit),
        'collapse': 'urlkey',
    }
    for attempt in range(retries):
        try:
            resp = requests.get(CDX_BASE, params=params, timeout=120)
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
            print(f"    CDX attempt {attempt+1} failed: {e}. Waiting {wait}s...")
            time.sleep(wait)
    return []


def fetch_wayback(url, timestamp):
    """Fetch page from Wayback Machine."""
    wb_url = f"{WB_BASE}/{timestamp}id_/{url}"
    try:
        resp = requests.get(wb_url, timeout=30, headers={
            'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36'
        })
        if resp.status_code == 200:
            return resp.text
    except:
        pass
    return None


def extract_title_body(html):
    """Extract title and body from HTML."""
    if not html or len(html) < 500:
        return None, None

    title = None
    m = re.search(r'<title[^>]*>(.*?)</title>', html, re.DOTALL | re.IGNORECASE)
    if m:
        title = re.sub(r'<[^>]+>', '', m.group(1)).strip()
        for sep in [' - ', ' | ', ' :: ', ' » ', ' – ', ' _ ']:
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

    # Remove wayback artifacts
    body = re.sub(r'<!-- BEGIN WAYBACK TOOLBAR.*?END WAYBACK TOOLBAR INSERT -->', '', body, flags=re.DOTALL)

    if title and len(title) > 5 and body and len(body) > 100:
        return title.strip(), body.strip()
    return None, None


def extract_date(url, html=None):
    """Extract date from URL or HTML."""
    m = re.search(r'/(\d{4})/(\d{2})/(\d{2})/', url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    if html:
        for pattern in [
            r'"datePublished"\s*:\s*"(\d{4}-\d{2}-\d{2})',
            r'property="article:published_time"\s+content="(\d{4}-\d{2}-\d{2})',
            r'name="publish-date"\s+content="(\d{4}-\d{2}-\d{2})',
            r'"date"\s*:\s*"(\d{4}-\d{2}-\d{2})',
            r'datePublished["\s:]+(\d{4}-\d{2}-\d{2})',
        ]:
            m = re.search(pattern, html)
            if m:
                return m.group(1)

    return "2017-01-01"


def process_domain(domain, config, existing_urls):
    """Process one domain."""
    slug = config["slug"]
    url_filter = config["filter"]

    print(f"\n{'='*60}")
    print(f"  {domain} ({slug})")
    print(f"{'='*60}")

    all_entries = []
    for path_pattern in config["paths"]:
        print(f"  CDX: {path_pattern}")
        entries = cdx_query(path_pattern, limit=300)
        print(f"    -> {len(entries)} entries")
        all_entries.extend(entries)
        time.sleep(CDX_DELAY)

    if not all_entries:
        print(f"  No CDX data for {domain}")
        return 0

    # Normalize and deduplicate
    seen = set()
    unique = []
    for url, ts in all_entries:
        norm = normalize_url(url)
        if norm not in seen:
            seen.add(norm)
            unique.append((url, ts, norm))

    print(f"  Unique URLs: {len(unique)}")

    # Filter for articles
    article_urls = [(u, t, n) for u, t, n in unique if url_filter(u)]
    print(f"  Article URLs: {len(article_urls)}")

    # Remove existing
    new_urls = [(u, t, n) for u, t, n in article_urls if n not in existing_urls]
    print(f"  New (not in DB): {len(new_urls)}")

    if not new_urls:
        return 0

    # Fetch and enqueue
    added = 0
    failed = 0
    skipped_date = 0

    for i, (url, timestamp, norm_url) in enumerate(new_urls):
        if i > 0:
            time.sleep(FETCH_DELAY)

        html = fetch_wayback(url, timestamp)
        if not html:
            failed += 1
            continue

        title, body = extract_title_body(html)
        if not title or not body:
            failed += 1
            continue

        date = extract_date(url, html)
        if not date.startswith("2017"):
            skipped_date += 1
            continue

        article = {
            'canonical_url': norm_url,
            'title': title,
            'body_text': body,
            'published_date': date,
            'outlet_slug': slug,
            'source_type': 'wayback',
        }

        enqueue_to_shard(article, SHARD_ID)
        existing_urls.add(norm_url)
        added += 1

        if (i + 1) % 25 == 0:
            print(f"    [{i+1}/{len(new_urls)}] +{added} enqueued, {failed} failed, {skipped_date} wrong date")

    print(f"  DONE: {added} enqueued, {failed} failed, {skipped_date} wrong date")
    return added


def main():
    print("=" * 60)
    print("2017 Indian News - Wayback CDX Mass Scrape v2")
    print("=" * 60)

    existing = get_existing_urls()
    print(f"Existing 2017 URLs: {len(existing)}")

    total = 0
    for domain, config in DOMAIN_CONFIG.items():
        try:
            added = process_domain(domain, config, existing)
            total += added
        except KeyboardInterrupt:
            print("\nInterrupted!")
            break
        except Exception as e:
            print(f"  ERROR {domain}: {e}")
            import traceback; traceback.print_exc()

    print(f"\n{'='*60}")
    print(f"TOTAL ENQUEUED: {total}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
