#!/usr/bin/env python3
"""Fetch and parse 2001 articles from existing CDX URLs."""
import json, time, sqlite3, sys, os, re
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

DB_PATH = '/home/shuvam/codes/indian_news/data/news.db'
CDX_FILE = '/home/shuvam/codes/indian_news/cdx_urls_2001_v3.jsonl'
RATE_LIMIT = 2
MAX_FETCH = 2000  # Max articles to fetch this run

# Map domains to outlet slugs (with and without port)
DOMAIN_SLUGS = {
    'www.rediff.com': 'rediff',
    'rediff.com': 'rediff',
    'www.rediff.com:80': 'rediff',
    'rediff.com:80': 'rediff',
    'www.expressindia.com': 'indian_express',
    'expressindia.com': 'indian_express',
    'www.expressindia.com:80': 'indian_express',
    'expressindia.com:80': 'indian_express',
    'www.thestatesman.net': 'the_statesman',
    'thestatesman.net': 'the_statesman',
    'www.thestatesman.net:80': 'the_statesman',
    'thestatesman.net:80': 'the_statesman',
    'timesofindia.indiatimes.com': 'toi',
    'www.timesofindia.indiatimes.com': 'toi',
    'timesofindia.indiatimes.com:80': 'toi',
    'www.timesofindia.indiatimes.com:80': 'toi',
}

def extract_article(html, url, outlet_slug):
    """Extract article content from HTML."""
    if not html or len(html) < 500:
        return None
    
    soup = BeautifulSoup(html, 'html.parser')
    
    # Remove scripts, styles, Wayback toolbar
    for tag in soup.find_all(['script', 'style', 'iframe', 'noscript']):
        tag.decompose()
    for wb_id in ['wm-ipp-base', 'wm-ipp', 'wm-ipp-inside']:
        wb = soup.find(id=wb_id)
        if wb:
            wb.decompose()
    
    # Extract title
    title = ''
    for sel in ['h1', '.headline', '.article-title', '.story-title', 
                '.articleHeadline', '.storyHeadline', 'title']:
        el = soup.select_one(sel)
        if el:
            t = el.get_text(strip=True)
            # Clean up title
            t = re.sub(r'\s*-\s*(Rediff|Times of India|The Statesman|Indian Express|Express India).*$', '', t, flags=re.IGNORECASE)
            if len(t) > 10 and len(t) < 500:
                title = t
                break
    
    if not title:
        return None
    
    # Skip non-article pages
    skip_titles = ['page not found', 'error 404', 'page cannot be found',
                   'rediff.com', 'times of india', 'the statesman',
                   'indian express', 'express india']
    if title.lower().strip() in skip_titles:
        return None
    
    # Extract body
    body = ''
    
    # Rediff-specific
    if 'rediff' in outlet_slug:
        for sel in ['.article-body', '.artiiclebody', '#articlebody',
                    '.article_content', '.contentarticle']:
            el = soup.select_one(sel)
            if el:
                paragraphs = el.find_all('p')
                if paragraphs:
                    body = '\n\n'.join(p.get_text(strip=True) for p in paragraphs if p.get_text(strip=True))
                    if len(body) > 100:
                        break
    
    # Generic extraction
    if not body or len(body) < 100:
        for sel in ['.article-body', '.story-body', '.content-body', '.article-content',
                    '.story-content', '#article-body', '.body', '.content', 'article',
                    '.articlebody', '.storybody', '.news-content']:
            el = soup.select_one(sel)
            if el:
                paragraphs = el.find_all('p')
                if paragraphs:
                    body = '\n\n'.join(p.get_text(strip=True) for p in paragraphs if p.get_text(strip=True))
                    if len(body) > 100:
                        break
    
    # Fallback: all <p> tags
    if not body or len(body) < 100:
        paragraphs = soup.find_all('p')
        body = '\n\n'.join(p.get_text(strip=True) for p in paragraphs 
                          if len(p.get_text(strip=True)) > 30)
    
    if len(body) < 100:
        return None
    
    # Skip if body is mostly navigation/boilerplate
    if any(phrase in body.lower() for phrase in ['click here', 'subscribe now', 'sign up for']):
        if len(body) < 300:
            return None
    
    # Extract date
    published_date = '2001-01-01'
    date_found = False
    
    # Try meta tags
    for meta in soup.find_all('meta'):
        name = meta.get('name', '').lower()
        prop = meta.get('property', '').lower()
        if name in ('date', 'publishdate', 'article:published_time') or \
           prop in ('article:published_time', 'og:article:published_time'):
            content = meta.get('content', '')
            if content:
                dm = re.search(r'(\d{4})[/-](\d{2})[/-](\d{2})', content)
                if dm:
                    published_date = f"{dm.group(1)}-{dm.group(2)}-{dm.group(3)}"
                    date_found = True
                    break
    
    # Try date elements
    if not date_found:
        for sel in ['.date', '.published-date', '.article-date', '.story-date',
                    '.articleDate', '.storyDate', 'time', '.byline']:
            el = soup.select_one(sel)
            if el:
                date_text = el.get('datetime', '') or el.get_text(strip=True)
                dm = re.search(r'(\d{4})[/-](\d{2})[/-](\d{2})', date_text)
                if dm:
                    published_date = f"{dm.group(1)}-{dm.group(2)}-{dm.group(3)}"
                    date_found = True
                    break
                # Try other formats
                months = {'jan': '01', 'feb': '02', 'mar': '03', 'apr': '04', 'may': '05', 'jun': '06',
                          'jul': '07', 'aug': '08', 'sep': '09', 'oct': '10', 'nov': '11', 'dec': '12'}
                mm = re.search(r'(\d{1,2})\s*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\s*(\d{4})', date_text.lower())
                if mm:
                    published_date = f"{mm.group(3)}-{months.get(mm.group(2), '01')}-{int(mm.group(1)):02d}"
                    date_found = True
                    break
    
    # Try URL patterns
    if not date_found:
        url_dm = re.search(r'/(\d{4})/(\d{2})/(\d{2})', url)
        if url_dm:
            published_date = f"{url_dm.group(1)}-{url_dm.group(2)}-{url_dm.group(3)}"
            date_found = True
    
    return {
        'canonical_url': url,
        'title': title,
        'body_text': body,
        'published_date': published_date,
        'outlet_slug': outlet_slug,
        'source_type': 'wayback'
    }

def fetch_wayback(url, timestamp):
    """Fetch content from Wayback Machine."""
    wb_url = f'http://web.archive.org/web/{timestamp}/{url}'
    try:
        resp = requests.get(wb_url, timeout=30, 
                          headers={'User-Agent': 'Mozilla/5.0 (compatible; research bot)'})
        if resp.status_code == 200:
            return resp.text
    except:
        pass
    return None

def get_outlet_slug(url):
    """Get outlet slug from URL domain."""
    try:
        domain = urlparse(url).netloc.lower()
        return DOMAIN_SLUGS.get(domain, None)
    except:
        return None

def main():
    # Load existing URLs from DB
    conn = sqlite3.connect(DB_PATH, timeout=60)
    existing = set()
    for row in conn.execute('SELECT canonical_url FROM articles WHERE published_date LIKE "2001%"'):
        if row[0]:
            existing.add(row[0])
    conn.close()
    
    print(f"Existing 2001 articles in DB: {len(existing)}", flush=True)
    
    # Load CDX URLs
    urls_to_fetch = []
    with open(CDX_FILE) as f:
        for line in f:
            d = json.loads(line)
            url = d['url']
            if url not in existing:
                slug = get_outlet_slug(url)
                if slug:
                    urls_to_fetch.append((url, d['ts'], slug))
    
    print(f"URLs to fetch: {len(urls_to_fetch)}", flush=True)
    
    # Limit to MAX_FETCH
    if len(urls_to_fetch) > MAX_FETCH:
        # Prioritize diverse outlets
        from collections import defaultdict
        by_outlet = defaultdict(list)
        for url, ts, slug in urls_to_fetch:
            by_outlet[slug].append((url, ts, slug))
        
        # Take proportional samples
        urls_to_fetch = []
        per_outlet = MAX_FETCH // len(by_outlet) + 1
        for slug, items in by_outlet.items():
            urls_to_fetch.extend(items[:per_outlet])
        urls_to_fetch = urls_to_fetch[:MAX_FETCH]
    
    print(f"Will fetch: {len(urls_to_fetch)} URLs", flush=True)
    
    added = 0
    skipped = 0
    errors = 0
    
    for i, (url, ts, slug) in enumerate(urls_to_fetch):
        # Check if already exists (in case of concurrent runs)
        conn = sqlite3.connect(DB_PATH, timeout=60)
        exists = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
        conn.close()
        if exists:
            skipped += 1
            continue
        
        # Fetch from Wayback
        html = fetch_wayback(url, ts)
        if not html:
            errors += 1
            time.sleep(1)
            continue
        
        # Parse article
        article = extract_article(html, url, slug)
        if not article:
            skipped += 1
            time.sleep(1)
            continue
        
        # Enqueue
        enqueue_to_shard(article, 5)
        added += 1
        
        if (i + 1) % 50 == 0:
            print(f"  Progress: {i+1}/{len(urls_to_fetch)} - Added: {added}, Skipped: {skipped}, Errors: {errors}", flush=True)
        
        time.sleep(RATE_LIMIT)
    
    print(f"\n{'='*50}", flush=True)
    print(f"COMPLETE: Added {added}, Skipped {skipped}, Errors {errors}", flush=True)

if __name__ == '__main__':
    main()
