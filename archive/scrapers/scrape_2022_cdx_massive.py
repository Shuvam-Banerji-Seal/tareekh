#!/usr/bin/env python3
"""Massive CDX-based scrape for 2022 Indian news articles.
Key events: Hijab controversy, Agnipath, BJP wins UP, Russia-Ukraine impact on India.
Targets all 18 major Indian news domains via Wayback Machine CDX API.
Writes to shard 26.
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
from db_queue import enqueue_to_shard, enqueue_batch_to_shard

SHARD_ID = 26
DB_PATH = "data/news.db"
CDX_URL = "http://web.archive.org/cdx/search/cdx"
WAYBACK_BASE = "https://web.archive.org/web"
RATE_LIMIT = 2.0
MIN_BODY = 200
SESSION = requests.Session()
SESSION.headers.update({
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
})

DOMAINS = [
    "timesofindia.indiatimes.com",
    "www.thehindu.com",
    "indianexpress.com",
    "www.hindustantimes.com",
    "ndtv.com",
    "rediff.com",
    "www.outlookindia.com",
    "indiatoday.in",
    "www.deccanherald.com",
    "www.tribuneindia.com",
    "economictimes.indiatimes.com",
    "www.livemint.com",
    "www.moneycontrol.com",
    "theprint.in",
    "thequint.com",
    "www.firstpost.com",
    "theWire.in",
    "scroll.in",
]

SLUG_MAP = {
    "timesofindia.indiatimes.com": "toi",
    "www.thehindu.com": "the_hindu",
    "indianexpress.com": "indian_express",
    "www.hindustantimes.com": "hindustan_times",
    "ndtv.com": "ndtv",
    "rediff.com": "rediff",
    "www.outlookindia.com": "outlook",
    "indiatoday.in": "india_today",
    "www.deccanherald.com": "deccan_herald",
    "www.tribuneindia.com": "tribune",
    "economictimes.indiatimes.com": "economic_times",
    "www.livemint.com": "livemint",
    "www.moneycontrol.com": "moneycontrol",
    "theprint.in": "the_print",
    "thequint.com": "the_quint",
    "www.firstpost.com": "firstpost",
    "theWire.in": "the_wire",
    "scroll.in": "scroll",
}

SKIP_PATTERNS = [
    '/topic/', '/topics/', '/tag/', '/tags/', '/category/',
    '/author/', '/authors/', '/search/', '/login/', '/signup/',
    '/rss', '/feed', '/sitemap', '/robots.txt', '/favicon',
    '/static/', '/css/', '/js/', '/images/', '/img/',
    '/advertisement', '/about', '/contact', '/privacy', '/terms',
    '/gallery/', '/photos/', '/videos/', '/podcast/',
    '/live-tv', '/live-tv/', '/trending', '/latest-news',
    '/slideshow/', '/poll/', '/quiz/',
    '.xml', '.json', '.txt', '.css', '.js', '.png', '.jpg', '.gif',
    '.ico', '.svg', '.woff', '.woff2', '.ttf',
    '/wp-admin', '/wp-content', '/wp-includes',
    '/amp/', '/print/',
]


def get_existing_urls():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2022%'")
    urls = set(r[0] for r in c.fetchall())
    conn.close()
    return urls


def fetch_cdx_urls(domain, limit=300, offset=0):
    """Fetch CDX URLs for a domain in 2022."""
    params = {
        'url': f'{domain}/*',
        'output': 'json',
        'from': '20220101',
        'to': '20221231',
        'filter': 'statuscode:200',
        'limit': str(limit),
        'offset': str(offset),
        'collapse': 'urlkey',
        'fl': 'timestamp,original',
    }
    try:
        resp = SESSION.get(CDX_URL, params=params, timeout=60)
        resp.raise_for_status()
        data = resp.json()
        if not data or len(data) < 2:
            return []
        return data[1:]  # skip header
    except Exception as e:
        print(f"  CDX error for {domain} (offset={offset}): {e}")
        return []


def is_article_url(url, domain):
    """Check if URL looks like an article."""
    url_lower = url.lower()
    parsed = urlparse(url)
    path = parsed.path.lower()

    for pattern in SKIP_PATTERNS:
        if pattern in path:
            return False

    parts = [p for p in path.split('/') if p and p != 'www']
    if len(parts) < 2:
        return False
    if len(path) < 15:
        return False

    # Domain-specific patterns
    if 'timesofindia' in domain or 'economictimes' in domain:
        if '/articleshow/' in url_lower or '.cms' in url_lower:
            return True
        if re.search(r'/\d{4}/\d{2}/\d{2}/', path):
            return True
        return False

    if 'thehindu' in domain:
        if '.ece' in url_lower or '/article' in url_lower:
            return True
        if re.search(r'/\d{4}/\d{2}/\d{2}/', path):
            return True
        return False

    if 'indianexpress' in domain:
        if '/article/' in url_lower:
            return True
        if re.search(r'/\d{4}/\d{2}/\d{2}/', path):
            return True
        return False

    if 'hindustantimes' in domain:
        if '/story-' in url_lower or '/story/' in url_lower:
            return True
        if re.search(r'/\d{4}/\d{2}/\d{2}/', path):
            return True
        return False

    if 'ndtv' in domain:
        if re.search(r'story-\d+', url_lower):
            return True
        if re.search(r'/\d{4}/\d{2}/\d{2}/', path):
            return True
        return False

    if 'rediff' in domain:
        if '/news/' in url_lower or '/column/' in url_lower or '/news/' in path:
            return True
        return False

    if 'outlookindia' in domain:
        if '/news/' in url_lower or '/story/' in url_lower or '/national/' in url_lower:
            return True
        return False

    if 'indiatoday' in domain:
        if '/story/' in url_lower or '/news/' in url_lower:
            return True
        return False

    if 'deccanherald' in domain:
        if '/article/' in url_lower or '/news/' in url_lower:
            return True
        return False

    if 'tribuneindia' in domain:
        if '/news/' in url_lower or '/story/' in url_lower:
            return True
        return False

    if 'firstpost' in domain:
        if '/news/' in url_lower or '/politics/' in url_lower or '/article/' in url_lower:
            return True
        return False

    if 'livemint' in domain:
        if '/news/' in url_lower or '/article/' in url_lower:
            return True
        return False

    if 'moneycontrol' in domain:
        if '/news/' in url_lower or '/article/' in url_lower:
            return True
        return False

    if 'theprint' in domain:
        if '/' in path and len(parts) >= 3:
            return True
        return False

    if 'thequint' in domain:
        if '/news/' in url_lower or '/politics/' in url_lower or '/story/' in url_lower:
            return True
        return False

    if 'thewire' in domain:
        if '/news/' in url_lower or '/politics/' in url_lower or '/story/' in url_lower:
            return True
        return False

    if 'scroll' in domain:
        if '/article/' in url_lower or '/news/' in url_lower:
            return True
        return False

    # Generic: 3+ segments with numbers
    if len(parts) >= 3 and re.search(r'\d', path):
        return True

    return False


def extract_date_from_url(url):
    """Extract publication date from URL."""
    m = re.search(r'/(\d{4})/(\d{2})/(\d{2})/', url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.search(r'/(\d{4})/(\d{2})/', url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-01"
    return "2022-01-01"


def fetch_wayback_content(orig_url, timestamp):
    """Fetch article content from Wayback Machine."""
    wb_url = f"{WAYBACK_BASE}/{timestamp}id_/{orig_url}"
    try:
        resp = SESSION.get(wb_url, timeout=30)
        if resp.status_code != 200:
            return None
        html = resp.text
        # Remove Wayback toolbar
        html = re.sub(r'<!-- BEGIN WAYBACK TOOLBAR INSERT -->.*?<!-- END WAYBACK TOOLBAR INSERT -->',
                      '', html, flags=re.DOTALL)
        return html
    except:
        return None


def parse_article(html, url):
    """Parse article HTML using trafilatura with regex fallback."""
    if not html or len(html) < 500:
        return None, None

    # Try trafilatura first
    try:
        from trafilatura import extract as trafilatura_extract
        from trafilatura.metadata import extract_metadata
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta and meta.title else None
        if body and len(body) >= MIN_BODY:
            if not title:
                m = re.search(r'<title[^>]*>(.*?)</title>', html, re.DOTALL | re.IGNORECASE)
                if m:
                    title = re.sub(r'<[^>]+>', '', m.group(1)).strip()
                    for sep in [' - ', ' | ', ' :: ', ' » ']:
                        if sep in title:
                            title = title.split(sep)[0].strip()
            if title and len(title) > 5:
                return title, body
    except:
        pass

    # Regex fallback
    title = None
    m = re.search(r'<title[^>]*>(.*?)</title>', html, re.DOTALL | re.IGNORECASE)
    if m:
        title = re.sub(r'<[^>]+>', '', m.group(1)).strip()
        for sep in [' - ', ' | ', ' :: ', ' » ']:
            if sep in title:
                title = title.split(sep)[0].strip()

    # Extract paragraphs
    paragraphs = re.findall(r'<p[^>]*>(.*?)</p>', html, re.DOTALL | re.IGNORECASE)
    clean_paras = []
    for p in paragraphs:
        text = re.sub(r'<[^>]+>', '', p).strip()
        if len(text) > 30:
            clean_paras.append(text)
    body = ' '.join(clean_paras)

    if not title or len(title) < 5:
        return None, None
    if not body or len(body) < MIN_BODY:
        return None, None

    title = re.sub(r'\s+', ' ', title).strip()
    body = re.sub(r'\s+', ' ', body).strip()
    return title, body


def process_domain(domain, existing_urls):
    """Process a single domain: fetch CDX, filter, fetch articles, parse, enqueue."""
    slug = SLUG_MAP.get(domain, domain.replace('.', '_').replace('www_', ''))
    print(f"\n{'='*60}")
    print(f"Processing: {domain} (slug: {slug})")
    print(f"{'='*60}")

    all_entries = []
    # Fetch multiple pages of CDX results
    for offset in range(0, 900, 300):
        entries = fetch_cdx_urls(domain, limit=300, offset=offset)
        if not entries:
            break
        all_entries.extend(entries)
        print(f"  CDX offset={offset}: got {len(entries)} entries (total: {len(all_entries)})")
        time.sleep(1)

    if not all_entries:
        print(f"  No CDX entries found")
        return 0

    # Deduplicate by URL
    seen_urls = set()
    unique_entries = []
    for entry in all_entries:
        url = entry[1] if len(entry) > 1 else entry[0]
        if url not in seen_urls:
            seen_urls.add(url)
            unique_entries.append(entry)

    print(f"  Unique CDX entries: {len(unique_entries)}")

    # Filter for article URLs
    article_urls = []
    for entry in unique_entries:
        timestamp = entry[0]
        url = entry[1]
        if is_article_url(url, domain):
            if url not in existing_urls:
                article_urls.append((url, timestamp))

    print(f"  Article URLs (not in DB): {len(article_urls)}")

    if not article_urls:
        return 0

    # Fetch and parse articles
    added = 0
    failed = 0
    batch = []

    for i, (url, timestamp) in enumerate(article_urls):
        if i > 0:
            time.sleep(RATE_LIMIT)

        html = fetch_wayback_content(url, timestamp)
        if not html:
            failed += 1
            continue

        title, body = parse_article(html, url)
        if not title or not body:
            failed += 1
            continue

        pub_date = extract_date_from_url(url)

        article = {
            'canonical_url': url,
            'title': title,
            'body_text': body,
            'published_date': pub_date,
            'outlet_slug': slug,
            'source_type': 'wayback',
        }

        batch.append(article)
        existing_urls.add(url)

        if len(batch) >= 50:
            enqueue_batch_to_shard(batch, SHARD_ID)
            added += len(batch)
            print(f"  [{i+1}/{len(article_urls)}] Enqueued {added} articles (failed: {failed})")
            batch = []

    # Flush remaining
    if batch:
        enqueue_batch_to_shard(batch, SHARD_ID)
        added += len(batch)

    print(f"  Done: {added} enqueued, {failed} failed")
    return added


def main():
    print("=" * 60)
    print("2022 Indian News CDX Mass Scrape")
    print("Key events: Hijab, Agnipath, BJP UP, Russia-Ukraine")
    print("=" * 60)

    existing_urls = get_existing_urls()
    print(f"Existing 2022 URLs in DB: {len(existing_urls)}")

    total_added = 0
    for domain in DOMAINS:
        try:
            added = process_domain(domain, existing_urls)
            total_added += added
        except Exception as e:
            print(f"  ERROR processing {domain}: {e}")
            import traceback
            traceback.print_exc()

    print(f"\n{'='*60}")
    print(f"TOTAL ARTICLES ENQUEUED: {total_added}")
    print(f"{'='*60}")
    return total_added


if __name__ == "__main__":
    main()
