#!/usr/bin/env python3
"""Fast fetch 2001 articles from CDX URLs using concurrent requests."""
import json, time, sqlite3, sys, os, re
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

DB_PATH = '/home/shuvam/codes/indian_news/data/news.db'
CDX_FILE = '/home/shuvam/codes/indian_news/cdx_urls_2001_v3.jsonl'
MAX_WORKERS = 5
TIMEOUT = 20
MAX_FETCH = 3000

DOMAIN_SLUGS = {
    'www.rediff.com:80': 'rediff', 'rediff.com:80': 'rediff',
    'www.expressindia.com:80': 'indian_express', 'expressindia.com:80': 'indian_express',
    'www.thestatesman.net:80': 'the_statesman', 'thestatesman.net:80': 'the_statesman',
    'timesofindia.indiatimes.com:80': 'toi',
}

def get_slug(url):
    try:
        domain = urlparse(url).netloc.lower()
        return DOMAIN_SLUGS.get(domain)
    except:
        return None

def fetch_one(url, ts, slug):
    """Fetch and parse a single article."""
    wb_url = f'http://web.archive.org/web/{ts}/{url}'
    try:
        resp = requests.get(wb_url, timeout=TIMEOUT, 
                          headers={'User-Agent': 'Mozilla/5.0 (compatible; research/1.0)'})
        if resp.status_code != 200:
            return None
        html = resp.text
    except:
        return None
    
    if not html or len(html) < 500:
        return None
    
    soup = BeautifulSoup(html, 'html.parser')
    
    # Remove scripts/styles/wayback
    for tag in soup.find_all(['script', 'style', 'iframe', 'noscript']):
        tag.decompose()
    for wb_id in ['wm-ipp-base', 'wm-ipp', 'wm-ipp-inside']:
        wb = soup.find(id=wb_id)
        if wb:
            wb.decompose()
    
    # Title
    title = ''
    for sel in ['h1', '.headline', '.article-title', '.story-title', 'title']:
        el = soup.select_one(sel)
        if el:
            t = el.get_text(strip=True)
            t = re.sub(r'\s*-\s*(Rediff|Times of India|The Statesman|Indian Express).*$', '', t, flags=re.I)
            if 10 < len(t) < 500:
                title = t
                break
    if not title:
        return None
    
    # Body
    body = ''
    for sel in ['.article-body', '.story-body', '.content-body', 'article',
                '.articlebody', '.storybody', '#articlebody']:
        el = soup.select_one(sel)
        if el:
            paras = el.find_all('p')
            if paras:
                body = '\n\n'.join(p.get_text(strip=True) for p in paras if p.get_text(strip=True))
                if len(body) > 100:
                    break
    
    if len(body) < 100:
        paras = soup.find_all('p')
        body = '\n\n'.join(p.get_text(strip=True) for p in paras if len(p.get_text(strip=True)) > 30)
    
    if len(body) < 100:
        return None
    
    # Date
    published_date = '2001-01-01'
    for meta in soup.find_all('meta'):
        name = meta.get('name', '').lower()
        prop = meta.get('property', '').lower()
        if name in ('date', 'publishdate') or 'published' in prop:
            content = meta.get('content', '')
            dm = re.search(r'(\d{4})[/-](\d{2})[/-](\d{2})', content)
            if dm:
                published_date = f"{dm.group(1)}-{dm.group(2)}-{dm.group(3)}"
                break
    
    if published_date == '2001-01-01':
        url_dm = re.search(r'/(\d{4})/(\d{2})/(\d{2})', url)
        if url_dm:
            published_date = f"{url_dm.group(1)}-{url_dm.group(2)}-{url_dm.group(3)}"
    
    return {
        'canonical_url': url,
        'title': title,
        'body_text': body,
        'published_date': published_date,
        'outlet_slug': slug,
        'source_type': 'wayback'
    }

def main():
    # Get existing URLs
    conn = sqlite3.connect(DB_PATH, timeout=60)
    existing = set(row[0] for row in conn.execute(
        'SELECT canonical_url FROM articles WHERE published_date LIKE "2001%"') if row[0])
    conn.close()
    print(f"Existing 2001 articles: {len(existing)}", flush=True)
    
    # Load CDX URLs
    tasks = []
    with open(CDX_FILE) as f:
        for line in f:
            d = json.loads(line)
            url = d['url']
            if url not in existing:
                slug = get_slug(url)
                if slug:
                    tasks.append((url, d['ts'], slug))
    
    # Shuffle and limit
    import random
    random.shuffle(tasks)
    tasks = tasks[:MAX_FETCH]
    print(f"Will fetch: {len(tasks)} URLs", flush=True)
    
    added = 0
    skipped = 0
    errors = 0
    
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(fetch_one, url, ts, slug): (url, slug) 
                   for url, ts, slug in tasks}
        
        for i, future in enumerate(as_completed(futures)):
            url, slug = futures[future]
            try:
                article = future.result()
                if article:
                    # Double-check DB
                    conn = sqlite3.connect(DB_PATH, timeout=60)
                    exists = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", 
                                         (url,)).fetchone()
                    conn.close()
                    if not exists:
                        enqueue_to_shard(article, 5)
                        added += 1
                    else:
                        skipped += 1
                else:
                    skipped += 1
            except Exception as e:
                errors += 1
            
            if (i + 1) % 100 == 0:
                print(f"  [{i+1}/{len(tasks)}] Added: {added}, Skipped: {skipped}, Errors: {errors}", 
                      flush=True)
    
    print(f"\n{'='*50}", flush=True)
    print(f"COMPLETE: Added {added}, Skipped {skipped}, Errors {errors}", flush=True)

if __name__ == '__main__':
    main()
