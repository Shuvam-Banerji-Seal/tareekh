#!/usr/bin/env python3
"""Scrape 2022 Indian news articles from Common Crawl index.
Gets URLs from CC index, fetches from live web, falls back to CC WARC.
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
CC_INDEX_BASE = "https://index.commoncrawl.org"
RATE_LIMIT = 1.5
MIN_BODY = 200
SESSION = requests.Session()
SESSION.headers.update({
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
})

# CC crawls from 2022
CC_CRAWLS = [
    "CC-MAIN-2022-05",  # Jan 2022
    "CC-MAIN-2022-21",  # May 2022
    "CC-MAIN-2022-27",  # Jun-Jul 2022
    "CC-MAIN-2022-33",  # Aug 2022
    "CC-MAIN-2022-40",  # Sep-Oct 2022
    "CC-MAIN-2022-49",  # Nov-Dec 2022
]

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
    "thewire.in",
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
    "thewire.in": "the_wire",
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
        if '/news/' in url_lower or '/column/' in url_lower:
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


def query_cc_index(domain, crawl, limit=100):
    """Query Common Crawl index for a domain."""
    index_url = f"{CC_INDEX_BASE}/{crawl}-index"
    params = {
        'url': f'{domain}/*',
        'output': 'json',
        'limit': str(limit),
    }
    try:
        resp = SESSION.get(index_url, params=params, timeout=30)
        if resp.status_code != 200:
            return []
        lines = resp.text.strip().split('\n')
        results = []
        for line in lines:
            if line.strip():
                try:
                    results.append(json.loads(line))
                except:
                    pass
        return results
    except Exception as e:
        print(f"  CC index error for {domain}/{crawl}: {e}")
        return []


def fetch_from_cc_warc(record):
    """Fetch article content from Common Crawl WARC file."""
    try:
        offset = int(record['offset'])
        length = int(record['length'])
        warc_file = record['filename']
        
        # CC HTTP server URL
        warc_url = f"https://data.commoncrawl.org/{warc_file}"
        headers = {'Range': f'bytes={offset}-{offset + length - 1}'}
        
        resp = SESSION.get(warc_url, headers=headers, timeout=30)
        if resp.status_code not in (200, 206):
            return None
        
        # Parse WARC response - skip WARC headers, then HTTP headers, then body
        content = resp.text
        # Find the HTTP response body (after double newline)
        body_start = content.find('\r\n\r\n')
        if body_start == -1:
            body_start = content.find('\n\n')
            if body_start == -1:
                return None
            body_start += 2
        else:
            body_start += 4
        
        html = content[body_start:]
        if len(html) < 500:
            return None
        return html
    except Exception as e:
        return None


def fetch_from_web(url):
    """Fetch article from live web."""
    try:
        resp = SESSION.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None
        return resp.text
    except:
        return None


def parse_article(html, url):
    """Parse article HTML."""
    if not html or len(html) < 500:
        return None, None

    # Try trafilatura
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
    """Process a single domain using Common Crawl."""
    slug = SLUG_MAP.get(domain, domain.replace('.', '_').replace('www_', ''))
    print(f"\n{'='*60}")
    print(f"Processing: {domain} (slug: {slug})")
    print(f"{'='*60}")

    all_urls = {}  # url -> record (from CC)

    # Query all CC crawls for this domain
    for crawl in CC_CRAWLS:
        records = query_cc_index(domain, crawl, limit=100)
        print(f"  {crawl}: {len(records)} records")
        
        for rec in records:
            url = rec.get('url', '')
            status = rec.get('status', '')
            if status != '200':
                continue
            if not is_article_url(url, domain):
                continue
            if url in existing_urls:
                continue
            if url not in all_urls:
                all_urls[url] = rec
        
        time.sleep(1)

    print(f"  Unique article URLs: {len(all_urls)}")

    if not all_urls:
        return 0

    # Fetch and parse articles
    added = 0
    failed = 0
    batch = []

    for i, (url, rec) in enumerate(all_urls.items()):
        if i > 0:
            time.sleep(RATE_LIMIT)

        # Try live web first
        html = fetch_from_web(url)
        
        # Fall back to CC WARC
        if not html:
            html = fetch_from_cc_warc(rec)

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
            'source_type': 'common_crawl',
        }

        batch.append(article)
        existing_urls.add(url)

        if len(batch) >= 50:
            enqueue_batch_to_shard(batch, SHARD_ID)
            added += len(batch)
            print(f"  [{i+1}/{len(all_urls)}] Enqueued {added} articles (failed: {failed})")
            batch = []

    # Flush remaining
    if batch:
        enqueue_batch_to_shard(batch, SHARD_ID)
        added += len(batch)

    print(f"  Done: {added} enqueued, {failed} failed")
    return added


def main():
    print("=" * 60)
    print("2022 Indian News Common Crawl Scrape")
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
