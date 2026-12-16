#!/usr/bin/env python3
"""Fast article fetcher for 2004 URLs - improved HTML parsing."""

import json
import re
import sqlite3
import sys
import time
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

DB_PATH = '/home/shuvam/codes/indian_news/data/news.db'
SHARD_ID = 8
ADDED = 0
LOCK = threading.Lock()
EXISTING_URLS = set()

OUTLET_SLUGS = {
    'thehindu.com': 'the_hindu',
    'timesofindia.indiatimes.com': 'toi',
    'www1.timesofindia.indiatimes.com': 'toi',
    'hindustantimes.com': 'hindustan_times',
    'rediff.com': 'rediff',
    'in.rediff.com': 'rediff',
    'ndtv.com': 'ndtv',
    'indianexpress.com': 'indian_express',
    'www.indianexpress.com': 'indian_express',
    'outlookindia.com': 'outlook_india',
    'indiatoday.intoday.in': 'india_today',
    'deccanherald.com': 'deccan_herald',
    'tribuneindia.com': 'tribune_india',
    'economictimes.indiatimes.com': 'economic_times',
    'moneycontrol.com': 'moneycontrol',
    'thestatesman.net': 'the_statesman',
    'telegraphindia.com': 'telegraph_india',
    'sify.com': 'sify',
    'www.sify.com': 'sify',
    'tehelka.com': 'tehelka',
    'firstpost.com': 'firstpost',
    'livemint.com': 'livemint',
}


def normalize_url(url):
    url = url.replace(':80/', '/').replace(':443/', '/').replace(':80', '').replace(':443', '')
    if '://' in url:
        scheme, rest = url.split('://', 1)
        domain = rest.split('/')[0].lower()
        path = rest[len(domain):]
        return f"{scheme}://{domain}{path}"
    return url


def extract_date_from_url(url):
    m = re.search(r'/(\d{4})/(\d{2})/(\d{2})', url)
    if m and m.group(1) == '2004':
        return f"{m.group(1)}{m.group(2)}{m.group(3)}"
    m = re.search(r'/(\d{4})/(\w{3})/(\d{2})', url)
    if m:
        months = {'jan':'01','feb':'02','mar':'03','apr':'04','may':'05','jun':'06',
                  'jul':'07','aug':'08','sep':'09','oct':'10','nov':'11','dec':'12'}
        mon = months.get(m.group(2).lower(), '')
        if mon and m.group(1) == '2004':
            return f"2004{mon}{m.group(3).zfill(2)}"
    m = re.search(r'(\d{8})\d{6}', url)
    if m and m.group(1).startswith('2004'):
        return m.group(1)
    return None


def get_slug(url):
    try:
        domain = url.split('://', 1)[-1].split('/')[0].lower()
        for key, slug in OUTLET_SLUGS.items():
            if key in domain:
                return slug
    except:
        pass
    return 'unknown'


def extract_article(html):
    """Extract title and body from HTML using multiple strategies."""
    title = ""
    body = ""

    # Title extraction
    m = re.search(r'<meta[^>]*property=["\']og:title["\'][^>]*content=["\'](.*?)["\']', html, re.I)
    if m:
        title = m.group(1)
    if not title:
        m = re.search(r'<title>(.*?)</title>', html, re.I | re.S)
        if m:
            title = m.group(1).split('-')[0].strip()
    if not title:
        m = re.search(r'<h1[^>]*>(.*?)</h1>', html, re.I | re.S)
        if m:
            title = re.sub(r'<[^>]+>', '', m.group(1)).strip()

    # Body extraction - multiple strategies
    # Strategy 1: Look for article/story containers
    containers = re.findall(
        r'<(?:article|div|section|td|table)[^>]*(?:class|id)=["\'][^"\']*(?:article|story|content|body|main|post|arttext|storycontent|normal|articlebody|entry-content)[^"\']*["\'][^>]*>(.*?)</(?:article|div|section|td|table)>',
        html, re.I | re.S
    )
    for container in containers:
        text = re.sub(r'<script[^>]*>.*?</script>', '', container, flags=re.I | re.S)
        text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.I | re.S)
        text = re.sub(r'<[^>]+>', ' ', text)
        text = re.sub(r'\s+', ' ', text).strip()
        if len(text) > len(body):
            body = text

    # Strategy 2: Extract all paragraphs
    if len(body) < 200:
        paragraphs = re.findall(r'<p[^>]*>(.*?)</p>', html, re.I | re.S)
        clean = []
        for p in paragraphs:
            text = re.sub(r'<[^>]+>', '', p).strip()
            if len(text) > 30:
                clean.append(text)
        if clean:
            body = ' '.join(clean)

    # Strategy 3: Strip all tags and find text blocks
    if len(body) < 200:
        # Remove scripts, styles, nav, header, footer
        clean_html = re.sub(r'<script[^>]*>.*?</script>', '', html, flags=re.I | re.S)
        clean_html = re.sub(r'<style[^>]*>.*?</style>', '', clean_html, flags=re.I | re.S)
        clean_html = re.sub(r'<!--.*?-->', '', clean_html, flags=re.S)
        # Remove nav/header/footer
        clean_html = re.sub(r'<nav[^>]*>.*?</nav>', '', clean_html, flags=re.I | re.S)
        clean_html = re.sub(r'<header[^>]*>.*?</header>', '', clean_html, flags=re.I | re.S)
        clean_html = re.sub(r'<footer[^>]*>.*?</footer>', '', clean_html, flags=re.I | re.S)
        
        text = re.sub(r'<[^>]+>', '\n', clean_html)
        lines = [l.strip() for l in text.split('\n') if len(l.strip()) > 30]
        # Filter out wayback machine boilerplate
        lines = [l for l in lines if not any(k in l.lower() for k in [
            'crawl data donated', 'wayback machine', 'web.archive.org',
            'alexa internet', 'not publicly accessible', 'save page now',
            'calendar', 'sign up', 'log in', 'skip to main',
        ])]
        if lines:
            body = ' '.join(lines)

    # Clean title
    title = re.sub(r'<[^>]+>', '', title).strip()
    title = title.replace('&amp;', '&').replace('&#39;', "'").replace('&quot;', '"')
    title = title.replace('&nbsp;', ' ').replace('&rsquo;', "'").replace('&lsquo;', "'")
    title = title.replace('&rdquo;', '"').replace('&ldquo;', '"')
    title = title.replace('&ndash;', '-').replace('&mdash;', '-')
    title = re.sub(r'\s+', ' ', title).strip()

    # Clean body
    body = body.replace('&amp;', '&').replace('&#39;', "'").replace('&quot;', '"')
    body = body.replace('&nbsp;', ' ').replace('&rsquo;', "'").replace('&lsquo;', "'")
    body = body.replace('&rdquo;', '"').replace('&ldquo;', '"')
    body = body.replace('&ndash;', '-').replace('&mdash;', '-')
    body = re.sub(r'\s+', ' ', body).strip()

    return title, body


def fetch_and_parse(original_url):
    global ADDED
    norm = normalize_url(original_url)

    with LOCK:
        if norm in EXISTING_URLS:
            return None

    wb_url = f"https://web.archive.org/web/2004/{original_url}"
    try:
        req = urllib.request.Request(wb_url, headers={'User-Agent': 'Mozilla/5.0 (compatible; research/1.0)'})
        with urllib.request.urlopen(req, timeout=25) as resp:
            html = resp.read().decode('utf-8', errors='replace')
    except:
        return None

    if not html or len(html) < 500:
        return None

    title, body = extract_article(html)

    if not title or len(title) < 5:
        return None
    if not body or len(body) < 80:
        return None

    date_str = extract_date_from_url(original_url)
    if not date_str:
        m = re.search(r'/web/(\d{8})', wb_url)
        if m:
            date_str = m.group(1)
    pub_date = f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:8]}" if date_str and len(date_str) == 8 else '2004-01-01'
    if not pub_date.startswith('2004'):
        pub_date = '2004-01-01'

    slug = get_slug(original_url)
    canonical = normalize_url(original_url)

    article = {
        'canonical_url': canonical,
        'title': title[:500],
        'body_text': body[:50000],
        'published_date': pub_date,
        'outlet_slug': slug,
        'source_type': 'wayback',
        'language': 'en',
    }

    conn = sqlite3.connect(DB_PATH, timeout=60)
    exists = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (canonical,)).fetchone()
    if not exists:
        alt1 = canonical.replace('.com/', '.com:80/')
        alt2 = canonical.replace('.in/', '.in:80/')
        exists = conn.execute("SELECT 1 FROM articles WHERE canonical_url IN (?, ?)", (alt1, alt2)).fetchone()
    conn.close()

    if not exists:
        enqueue_to_shard(article, SHARD_ID)
        with LOCK:
            EXISTING_URLS.add(canonical)
            ADDED += 1
        return canonical
    return None


def main():
    global ADDED

    conn = sqlite3.connect(DB_PATH, timeout=60)
    for row in conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2004%'"):
        if row[0]:
            url = row[0].replace(':80/', '/').replace(':443/', '/').replace(':80', '').replace(':443', '')
            EXISTING_URLS.add(url)
    conn.close()
    print(f"Loaded {len(EXISTING_URLS)} existing 2004 URLs")

    with open('/home/shuvam/codes/indian_news/new_urls_2004.txt') as f:
        urls = [line.strip() for line in f if line.strip()]
    print(f"URLs to process: {len(urls)}")

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = {executor.submit(fetch_and_parse, url): url for url in urls}
        for i, future in enumerate(as_completed(futures)):
            try:
                result = future.result()
                if result:
                    print(f"  +{ADDED}: {result[:70]}")
            except:
                pass
            if (i + 1) % 50 == 0:
                print(f"  Progress: {i+1}/{len(urls)}, Added: {ADDED}")

    print(f"\n{'='*60}")
    print(f"Articles added: {ADDED}")
    print(f"{'='*60}")


if __name__ == '__main__':
    main()
