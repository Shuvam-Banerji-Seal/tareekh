#!/usr/bin/env python3
"""Massive CDX-based scrape for 2017 Indian news articles.
Queries Wayback Machine CDX API for all major Indian news domains,
fetches article content, and enqueues to shard 21.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import json
import time
import re
import os
import sqlite3
import requests
from urllib.parse import urlparse, unquote
from html.parser import HTMLParser
from concurrent.futures import ThreadPoolExecutor, as_completed
from db_queue import enqueue_to_shard

SHARD_ID = 21
DB_PATH = "data/news.db"
CDX_URL = "http://web.archive.org/cdx/search/cdx"
WAYBACK_BASE = "https://web.archive.org/web"
RATE_LIMIT = 2.0  # seconds between requests

# All 18 domains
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
    "www.firstpost.com",
    "economictimes.indiatimes.com",
    "www.livemint.com",
    "www.moneycontrol.com",
    "theprint.in",
    "thequint.com",
]

# Outlet slug mapping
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
    "www.firstpost.com": "firstpost",
    "economictimes.indiatimes.com": "economic_times",
    "www.livemint.com": "livemint",
    "www.moneycontrol.com": "moneycontrol",
    "theprint.in": "the_print",
    "thequint.com": "the_quint",
}

# URL patterns to skip (not articles)
SKIP_PATTERNS = [
    '/topic/', '/topics/', '/tag/', '/tags/', '/category/',
    '/author/', '/authors/', '/search/', '/login/', '/signup/',
    '/rss', '/feed', '/sitemap', '/robots.txt', '/favicon',
    '/static/', '/css/', '/js/', '/images/', '/img/',
    '/advertisement', '/about', '/contact', '/privacy', '/terms',
    '/gallery/', '/photos/', '/videos/', '/podcast/',
    '/live-tv', '/live-tv/', '/trending', '/latest-news',
    '/news/',  # generic news listing pages
    '/sports/', '/entertainment/', '/lifestyle/',
    '/city/', '/cities/',
    '.xml', '.json', '.txt', '.css', '.js', '.png', '.jpg', '.gif',
    '/slideshow/', '/poll/', '/quiz/',
]


class ArticleParser(HTMLParser):
    """Simple HTML parser to extract title and body text from news articles."""

    def __init__(self):
        super().__init__()
        self.title = ""
        self.body_parts = []
        self._in_title = False
        self._in_article = False
        self._in_p = False
        self._in_h1 = False
        self._skip = False
        self._depth = 0
        self._article_depth = 0
        self._tag_stack = []

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        cls = attrs_dict.get('class', '').lower()
        id_attr = attrs_dict.get('id', '').lower()

        if tag == 'title':
            self._in_title = True

        # Detect article body containers
        if tag in ('article', 'div', 'section'):
            article_indicators = [
                'article', 'story', 'content', 'body', 'main',
                'article-body', 'story-body', 'content-body',
                'article-content', 'story-content', 'entry-content',
                'post-content', 'article-text', 'story-text',
            ]
            combined = cls + ' ' + id_attr
            if any(ind in combined for ind in article_indicators):
                self._in_article = True
                self._article_depth = self._depth
                self._skip = False

        # Skip non-content areas
        if tag in ('nav', 'header', 'footer', 'aside', 'form', 'script', 'style', 'noscript'):
            self._skip = True

        if tag == 'p' and (self._in_article or not self._skip):
            self._in_p = True

        if tag == 'h1':
            self._in_h1 = True

        self._depth += 1
        self._tag_stack.append(tag)

    def handle_endtag(self, tag):
        self._depth -= 1
        if self._tag_stack and self._tag_stack[-1] == tag:
            self._tag_stack.pop()

        if tag == 'title':
            self._in_title = False
        if tag == 'p':
            self._in_p = False
        if tag == 'h1':
            self._in_h1 = False
        if tag in ('nav', 'header', 'footer', 'aside', 'form', 'script', 'style', 'noscript'):
            self._skip = False
        if self._in_article and self._depth <= self._article_depth:
            self._in_article = False

    def handle_data(self, data):
        text = data.strip()
        if not text:
            return

        if self._in_title and not self.title:
            self.title = text

        if self._in_h1 and not self.title:
            self.title = text

        if self._in_p and not self._skip:
            self.body_parts.append(text)

    def get_body(self):
        return ' '.join(self.body_parts)


def get_existing_urls():
    """Get set of existing 2017 article URLs from DB."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2017%'")
    urls = set(r[0] for r in c.fetchall())
    conn.close()
    return urls


def fetch_cdx_urls(domain, limit=300):
    """Fetch CDX URLs for a domain in 2017."""
    params = {
        'url': f'{domain}/*',
        'output': 'json',
        'from': '20170101',
        'to': '20171231',
        'filter': 'statuscode:200',
        'limit': str(limit),
        'collapse': 'urlkey',
    }
    try:
        resp = requests.get(CDX_URL, params=params, timeout=60)
        resp.raise_for_status()
        data = resp.json()
        if not data or len(data) < 2:
            return []
        # First row is header
        header = data[0]
        url_idx = header.index('urlkey') if 'urlkey' in header else 0
        timestamp_idx = header.index('timestamp') if 'timestamp' in header else 1
        orig_url_idx = header.index('original') if 'original' in header else 2
        
        urls = []
        for row in data[1:]:
            orig_url = row[orig_url_idx]
            timestamp = row[timestamp_idx]
            urls.append((orig_url, timestamp))
        return urls
    except Exception as e:
        print(f"  CDX error for {domain}: {e}")
        return []


def is_article_url(url, domain):
    """Check if URL looks like an article (not a listing/homepage)."""
    url_lower = url.lower()
    parsed = urlparse(url)
    path = parsed.path.lower()

    # Skip non-article patterns
    for pattern in SKIP_PATTERNS:
        if pattern in path:
            return False

    # Must have some path depth (articles typically have date/title paths)
    parts = [p for p in path.split('/') if p and p != 'www']
    if len(parts) < 2:
        return False

    # Skip very short paths (likely index/listing pages)
    if len(path) < 15:
        return False

    # Domain-specific article patterns
    if 'timesofindia' in domain or 'economictimes' in domain:
        # TOI/ET: /city/topic/article.cms or /articleshow/12345.cms
        if '/articleshow/' in url_lower or '.cms' in url_lower:
            return True
        if re.search(r'/\d{4}/\d{2}/\d{2}/', path):
            return True
        return False

    if 'thehindu' in domain:
        # The Hindu: /news/national/.../article12345.ece
        if '.ece' in url_lower or '/article' in url_lower:
            return True
        if re.search(r'/\d{4}/\d{2}/\d{2}/', path):
            return True
        return False

    if 'indianexpress' in domain:
        # IE: /article/.../12345/
        if '/article/' in url_lower:
            return True
        if re.search(r'/\d{4}/\d{2}/\d{2}/', path):
            return True
        return False

    if 'hindustantimes' in domain:
        # HT: /topic/story or /city/story
        if '/story-' in url_lower or re.search(r'/story/', path):
            return True
        if re.search(r'/\d{4}/\d{2}/\d{2}/', path):
            return True
        return False

    if 'ndtv' in domain:
        # NDTV: /topic/story-1234567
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
        if '/news/' in url_lower or '/story/' in url_lower:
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
        if '/news/' in url_lower or '/politics/' in url_lower:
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
        if '/news/' in url_lower or '/politics/' in url_lower:
            return True
        return False

    # Generic: if path has 3+ segments and contains numbers, likely article
    if len(parts) >= 3 and re.search(r'\d', path):
        return True

    return False


def fetch_wayback_content(orig_url, timestamp):
    """Fetch article content from Wayback Machine."""
    wb_url = f"{WAYBACK_BASE}/{timestamp}/{orig_url}"
    try:
        resp = requests.get(wb_url, timeout=30, headers={
            'User-Agent': 'Mozilla/5.0 (compatible; research bot)'
        })
        if resp.status_code != 200:
            return None
        return resp.text
    except Exception as e:
        return None


def parse_article(html, url):
    """Parse article HTML to extract title and body."""
    if not html or len(html) < 500:
        return None, None

    parser = ArticleParser()
    try:
        parser.feed(html)
    except Exception:
        return None, None

    title = parser.title.strip()
    body = parser.get_body().strip()

    # Fallback: try regex extraction
    if not title:
        m = re.search(r'<title[^>]*>(.*?)</title>', html, re.DOTALL | re.IGNORECASE)
        if m:
            title = re.sub(r'<[^>]+>', '', m.group(1)).strip()
            # Remove site name suffix
            for sep in [' - ', ' | ', ' :: ', ' » ']:
                if sep in title:
                    title = title.split(sep)[0].strip()

    if not body or len(body) < 100:
        # Fallback: extract all <p> tags
        paragraphs = re.findall(r'<p[^>]*>(.*?)</p>', html, re.DOTALL | re.IGNORECASE)
        clean_paras = []
        for p in paragraphs:
            text = re.sub(r'<[^>]+>', '', p).strip()
            if len(text) > 30:
                clean_paras.append(text)
        body = ' '.join(clean_paras)

    if not title or len(title) < 5:
        return None, None
    if not body or len(body) < 100:
        return None, None

    # Clean up Wayback Machine artifacts
    title = re.sub(r'\s+', ' ', title).strip()
    body = re.sub(r'\s+', ' ', body).strip()

    # Remove wayback toolbar artifacts
    body = re.sub(r'<!-- BEGIN WAYBACK TOOLBAR INSERT -->.*?<!-- END WAYBACK TOOLBAR INSERT -->', '', body, flags=re.DOTALL)

    return title, body


def extract_date_from_url(url):
    """Try to extract date from URL."""
    # Common date patterns in URLs
    m = re.search(r'/(\d{4})/(\d{2})/(\d{2})/', url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    m = re.search(r'/(\d{4})/(\d{2})/', url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-01"

    # CMS article IDs - can't extract date from these
    return "2017-01-01"


def process_domain(domain, existing_urls):
    """Process a single domain: fetch CDX, filter, fetch articles, parse, enqueue."""
    slug = SLUG_MAP.get(domain, domain.replace('.', '_'))
    print(f"\n{'='*60}")
    print(f"Processing: {domain} (slug: {slug})")
    print(f"{'='*60}")

    # Fetch CDX URLs
    cdx_entries = fetch_cdx_urls(domain, limit=500)
    print(f"  CDX returned {len(cdx_entries)} entries")

    # Filter for article URLs
    article_urls = []
    for orig_url, timestamp in cdx_entries:
        if is_article_url(orig_url, domain):
            # Normalize URL
            canonical = orig_url
            if canonical not in existing_urls:
                article_urls.append((canonical, timestamp))

    print(f"  Article URLs (not in DB): {len(article_urls)}")

    if not article_urls:
        return 0

    # Fetch and parse articles
    added = 0
    failed = 0
    batch = []

    for i, (url, timestamp) in enumerate(article_urls):
        # Rate limit
        if i > 0:
            time.sleep(RATE_LIMIT)

        # Fetch from Wayback
        html = fetch_wayback_content(url, timestamp)
        if not html:
            failed += 1
            continue

        # Parse
        title, body = parse_article(html, url)
        if not title or not body:
            failed += 1
            continue

        # Extract date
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
        existing_urls.add(url)  # Prevent re-fetching

        # Flush batch every 50 articles
        if len(batch) >= 50:
            for a in batch:
                enqueue_to_shard(a, SHARD_ID)
            added += len(batch)
            print(f"  [{i+1}/{len(article_urls)}] Enqueued {added} articles (failed: {failed})")
            batch = []

    # Flush remaining
    if batch:
        for a in batch:
            enqueue_to_shard(a, SHARD_ID)
        added += len(batch)

    print(f"  Done: {added} enqueued, {failed} failed")
    return added


def main():
    print("=" * 60)
    print("2017 Indian News CDX Mass Scrape")
    print("=" * 60)

    existing_urls = get_existing_urls()
    print(f"Existing 2017 URLs in DB: {len(existing_urls)}")

    total_added = 0
    for domain in DOMAINS:
        try:
            added = process_domain(domain, existing_urls)
            total_added += added
        except Exception as e:
            print(f"  ERROR processing {domain}: {e}")

    print(f"\n{'='*60}")
    print(f"TOTAL ARTICLES ENQUEUED: {total_added}")
    print(f"{'='*60}")
    return total_added


if __name__ == "__main__":
    main()
