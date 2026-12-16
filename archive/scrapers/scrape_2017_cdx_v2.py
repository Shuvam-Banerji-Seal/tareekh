#!/usr/bin/env python3
"""Robust 2017 Indian news scraper using Wayback Machine CDX API (HTTPS).
Uses domain-specific URL patterns and fetches content from Wayback snapshots.
Writes to shard 21 via db_queue.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import json
import time
import re
import os
import sqlite3
import requests
from urllib.parse import urlparse, urljoin
from db_queue import enqueue_to_shard

SHARD_ID = 21
DB_PATH = "data/news.db"
CDX_BASE = "https://web.archive.org/cdx/search/cdx"
WB_BASE = "https://web.archive.org/web"
RATE_LIMIT = 2.0

# Domain -> (slug, CDX path patterns to try, article URL regex)
DOMAIN_CONFIG = {
    "ndtv.com": {
        "slug": "ndtv",
        "paths": [
            "www.ndtv.com/india-news/*",
            "www.ndtv.com/world-news/*",
            "www.ndtv.com/business/*",
            "www.ndtv.com/india/*",
            "www.ndtv.com/topic/*",
        ],
        "article_re": re.compile(r'ndtv\.com/.+/\d{5,}'),
    },
    "thehindu.com": {
        "slug": "the_hindu",
        "paths": [
            "www.thehindu.com/news/*",
            "www.thehindu.com/opinion/*",
            "www.thehindu.com/business/*",
            "www.thehindu.com/sport/*",
        ],
        "article_re": re.compile(r'/article\d+\.ece'),
    },
    "indianexpress.com": {
        "slug": "indian_express",
        "paths": [
            "indianexpress.com/article/*",
            "indianexpress.com/section/*",
        ],
        "article_re": re.compile(r'/article/.+/\d+'),
    },
    "timesofindia.indiatimes.com": {
        "slug": "toi",
        "paths": [
            "timesofindia.indiatimes.com/india/*",
            "timesofindia.indiatimes.com/world/*",
            "timesofindia.indiatimes.com/business/*",
            "timesofindia.indiatimes.com/city/*",
        ],
        "article_re": re.compile(r'articleshow/\d+\.cms'),
    },
    "hindustantimes.com": {
        "slug": "hindustan_times",
        "paths": [
            "www.hindustantimes.com/india-news/*",
            "www.hindustantimes.com/world-news/*",
            "www.hindustantimes.com/opinion/*",
        ],
        "article_re": re.compile(r'/story-'),
    },
    "economictimes.indiatimes.com": {
        "slug": "economic_times",
        "paths": [
            "economictimes.indiatimes.com/news/*",
            "economictimes.indiatimes.com/industry/*",
            "economictimes.indiatimes.com/markets/*",
        ],
        "article_re": re.compile(r'articleshow/\d+\.cms'),
    },
    "scroll.in": {
        "slug": "scroll",
        "paths": [
            "scroll.in/article/*",
            "scroll.in/category/*",
        ],
        "article_re": re.compile(r'/article/\d+'),
    },
    "thewire.in": {
        "slug": "the_wire",
        "paths": [
            "thewire.in/politics/*",
            "thewire.in/india/*",
            "thewire.in/world/*",
            "thewire.in/economy/*",
        ],
        "article_re": re.compile(r'thewire\.in/\d+'),
    },
    "thequint.com": {
        "slug": "the_quint",
        "paths": [
            "www.thequint.com/news/*",
            "www.thequint.com/politics/*",
        ],
        "article_re": re.compile(r'thequint\.com/.+/.+'),
    },
    "firstpost.com": {
        "slug": "firstpost",
        "paths": [
            "www.firstpost.com/category/india/*",
            "www.firstpost.com/category/politics/*",
            "www.firstpost.com/category/business/*",
        ],
        "article_re": re.compile(r'firstpost\.com/.+\.html'),
    },
    "indiatoday.in": {
        "slug": "india_today",
        "paths": [
            "www.indiatoday.in/india/*",
            "www.indiatoday.in/world/*",
        ],
        "article_re": re.compile(r'indiatoday\.in/.+/story/'),
    },
    "deccanherald.com": {
        "slug": "deccan_herald",
        "paths": [
            "www.deccanherald.com/content/*",
        ],
        "article_re": re.compile(r'deccanherald\.com/content/'),
    },
    "outlookindia.com": {
        "slug": "outlook",
        "paths": [
            "www.outlookindia.com/national/*",
            "www.outlookindia.com/magazine/*",
        ],
        "article_re": re.compile(r'outlookindia\.com/.+'),
    },
    "rediff.com": {
        "slug": "rediff",
        "paths": [
            "www.rediff.com/news/*",
            "www.rediff.com/column/*",
        ],
        "article_re": re.compile(r'rediff\.com/(news|column)/'),
    },
    "livemint.com": {
        "slug": "livemint",
        "paths": [
            "www.livemint.com/news/*",
            "www.livemint.com/Politics/*",
        ],
        "article_re": re.compile(r'livemint\.com/.+'),
    },
    "moneycontrol.com": {
        "slug": "moneycontrol",
        "paths": [
            "www.moneycontrol.com/news/business/*",
            "www.moneycontrol.com/news/economy/*",
        ],
        "article_re": re.compile(r'moneycontrol\.com/news/'),
    },
    "theprint.in": {
        "slug": "the_print",
        "paths": [
            "theprint.in/*",
        ],
        "article_re": re.compile(r'theprint\.in/.+/\d+'),
    },
    "tribuneindia.com": {
        "slug": "tribune",
        "paths": [
            "www.tribuneindia.com/news/*",
        ],
        "article_re": re.compile(r'tribuneindia\.com/news/'),
    },
}


def get_existing_urls():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    c = conn.cursor()
    c.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2017%'")
    urls = set(r[0] for r in c.fetchall())
    conn.close()
    return urls


def cdx_query(url_pattern, limit=300):
    """Query CDX API over HTTPS with retries."""
    params = {
        'url': url_pattern,
        'output': 'json',
        'from': '20170101',
        'to': '20171231',
        'filter': 'statuscode:200',
        'filter': 'mimetype:text/html',
        'limit': str(limit),
        'collapse': 'urlkey',
    }
    for attempt in range(3):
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
            if attempt < 2:
                time.sleep(5)
            else:
                print(f"    CDX failed after 3 attempts: {e}")
                return []
    return []


def fetch_wayback(url, timestamp):
    """Fetch page content from Wayback Machine."""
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
    """Extract title and body from HTML using simple parsing."""
    if not html or len(html) < 500:
        return None, None

    # Title
    title = None
    m = re.search(r'<title[^>]*>(.*?)</title>', html, re.DOTALL | re.IGNORECASE)
    if m:
        title = re.sub(r'<[^>]+>', '', m.group(1)).strip()
        for sep in [' - ', ' | ', ' :: ', ' » ', ' – ']:
            if sep in title:
                title = title.split(sep)[0].strip()

    if not title:
        m = re.search(r'<h1[^>]*>(.*?)</h1>', html, re.DOTALL | re.IGNORECASE)
        if m:
            title = re.sub(r'<[^>]+>', '', m.group(1)).strip()

    # Body paragraphs
    paragraphs = re.findall(r'<p[^>]*>(.*?)</p>', html, re.DOTALL | re.IGNORECASE)
    clean = []
    for p in paragraphs:
        text = re.sub(r'<[^>]+>', '', p).strip()
        text = re.sub(r'<!--.*?-->', '', text).strip()
        if len(text) > 30:
            clean.append(text)
    body = ' '.join(clean)

    # Remove wayback artifacts
    body = re.sub(r'function\s*__wm\(', '', body)
    body = re.sub(r'<!-- BEGIN WAYBACK TOOLBAR.*?END WAYBACK TOOLBAR INSERT -->', '', body, flags=re.DOTALL)

    if title and len(title) > 5 and body and len(body) > 100:
        return title.strip(), body.strip()
    return None, None


def extract_date(url, html=None):
    """Extract publication date from URL or HTML."""
    # From URL
    m = re.search(r'/(\d{4})/(\d{2})/(\d{2})/', url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    # From HTML meta
    if html:
        for pattern in [
            r'"datePublished"\s*:\s*"(\d{4}-\d{2}-\d{2})',
            r'property="article:published_time"\s+content="(\d{4}-\d{2}-\d{2})',
            r'name="publish-date"\s+content="(\d{4}-\d{2}-\d{2})',
            r'"date"\s*:\s*"(\d{4}-\d{2}-\d{2})',
        ]:
            m = re.search(pattern, html)
            if m:
                return m.group(1)

    return "2017-01-01"


def process_domain(domain, config, existing_urls):
    """Process one domain with all its CDX path patterns."""
    slug = config["slug"]
    article_re = config["article_re"]

    print(f"\n{'='*60}")
    print(f"  {domain} ({slug})")
    print(f"{'='*60}")

    all_entries = []
    for path_pattern in config["paths"]:
        print(f"  CDX: {path_pattern}")
        entries = cdx_query(path_pattern, limit=300)
        print(f"    -> {len(entries)} entries")
        all_entries.extend(entries)
        time.sleep(1)

    # Deduplicate
    seen = set()
    unique = []
    for url, ts in all_entries:
        norm = url.split('?')[0].split('#')[0]
        if norm not in seen:
            seen.add(norm)
            unique.append((url, ts))

    print(f"  Unique URLs: {len(unique)}")

    # Filter for articles
    article_urls = [(u, t) for u, t in unique if article_re.search(u)]
    print(f"  Article URLs: {len(article_urls)}")

    # Remove existing
    new_urls = [(u, t) for u, t in article_urls if u not in existing_urls and u.split('?')[0] not in existing_urls]
    print(f"  New (not in DB): {len(new_urls)}")

    if not new_urls:
        return 0

    # Fetch and enqueue
    added = 0
    failed = 0
    skipped_date = 0

    for i, (url, timestamp) in enumerate(new_urls):
        if i > 0:
            time.sleep(RATE_LIMIT)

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
            'canonical_url': url.split('?')[0],
            'title': title,
            'body_text': body,
            'published_date': date,
            'outlet_slug': slug,
            'source_type': 'wayback',
        }

        enqueue_to_shard(article, SHARD_ID)
        existing_urls.add(url.split('?')[0])
        added += 1

        if (i + 1) % 50 == 0:
            print(f"    [{i+1}/{len(new_urls)}] +{added} enqueued, {failed} failed, {skipped_date} wrong date")

    print(f"  DONE: {added} enqueued, {failed} failed, {skipped_date} wrong date")
    return added


def main():
    print("=" * 60)
    print("2017 Indian News - Wayback CDX Mass Scrape")
    print("=" * 60)

    existing = get_existing_urls()
    print(f"Existing 2017 URLs: {len(existing)}")

    total = 0
    for domain, config in DOMAIN_CONFIG.items():
        try:
            added = process_domain(domain, config, existing)
            total += added
        except Exception as e:
            print(f"  ERROR {domain}: {e}")
            import traceback; traceback.print_exc()

    print(f"\n{'='*60}")
    print(f"TOTAL ENQUEUED: {total}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
