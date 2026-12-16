#!/usr/bin/env python3
"""Fetch 2001 articles from Rediff CDX URLs."""
import json, time, sqlite3, sys, re
import requests
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

DB_PATH = '/home/shuvam/codes/indian_news/data/news.db'
MAX_WORKERS = 8
TIMEOUT = 15
MAX_FETCH = 2000

def extract_rediff_article(html, url):
    """Extract article from Rediff 2001 HTML."""
    if not html or len(html) < 500:
        return None
    
    soup = BeautifulSoup(html, 'html.parser')
    
    for tag in soup.find_all(['script', 'style', 'iframe', 'noscript']):
        tag.decompose()
    for wb_id in ['wm-ipp-base', 'wm-ipp']:
        wb = soup.find(id=wb_id)
        if wb:
            wb.decompose()
    
    # Title extraction
    title = ''
    
    # Rediff often uses bold tags for headlines
    for b in soup.find_all('b'):
        t = b.get_text(strip=True)
        if 15 < len(t) < 200:
            if not any(skip in t.lower() for skip in ['search', 'login', 'register', 'subscribe',
                                                       'rediff', 'news', 'sports', 'business',
                                                       'entertainment', 'technology']):
                title = t
                break
    
    # Try font tags
    if not title:
        for font in soup.find_all('font', size=True):
            if font.get('size') in ['4', '5', '6', '+1', '+2', '+3']:
                t = font.get_text(strip=True)
                if 15 < len(t) < 200:
                    title = t
                    break
    
    if not title or len(title) < 10:
        return None
    
    # Body extraction
    body = ''
    
    # Rediff often puts content in table cells
    for td in soup.find_all('td'):
        t = td.get_text(strip=True)
        if len(t) > 200:
            if any(kw in t.lower() for kw in ['said', 'according', 'reported', 'told',
                                                'news', 'agency', 'correspondent']):
                body = t
                break
    
    # Try divs
    if len(body) < 100:
        for div in soup.find_all('div'):
            t = div.get_text(strip=True)
            if len(t) > 300:
                if any(kw in t.lower() for kw in ['said', 'according', 'reported']):
                    body = t
                    break
    
    # Try paragraphs
    if len(body) < 100:
        paras = soup.find_all('p')
        body = '\n\n'.join(p.get_text(strip=True) for p in paras if len(p.get_text(strip=True)) > 50)
    
    if len(body) < 100:
        return None
    
    # Clean body
    body = re.sub(r'(Rediff\.com|Get Rediff|Subscribe|Sign up).*$', '', body, flags=re.I)
    body = re.sub(r'\s+', ' ', body).strip()
    
    if len(body) < 100:
        return None
    
    # Date extraction from URL
    published_date = '2001-01-01'
    url_dm = re.search(r'/(\d{4})/(\w{3})/(\d{2})', url)
    if url_dm:
        months = {'jan': '01', 'feb': '02', 'mar': '03', 'apr': '04', 'may': '05', 'jun': '06',
                  'jul': '07', 'aug': '08', 'sep': '09', 'oct': '10', 'nov': '11', 'dec': '12'}
        month = months.get(url_dm.group(2).lower(), '01')
        published_date = f"{url_dm.group(1)}-{month}-{int(url_dm.group(3)):02d}"
    
    return {
        'canonical_url': url,
        'title': title,
        'body_text': body,
        'published_date': published_date,
        'outlet_slug': 'rediff',
        'source_type': 'wayback'
    }

def fetch_one(url, ts):
    """Fetch and parse a single article."""
    wb_url = f'http://web.archive.org/web/{ts}/{url}'
    try:
        resp = requests.get(wb_url, timeout=TIMEOUT,
                          headers={'User-Agent': 'Mozilla/5.0 (compatible; research/1.0)'})
        if resp.status_code != 200:
            return None
        return extract_rediff_article(resp.text, url)
    except:
        return None

def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    existing = set(row[0] for row in conn.execute(
        'SELECT canonical_url FROM articles WHERE published_date LIKE "2001%"') if row[0])
    conn.close()
    print(f"Existing 2001 articles: {len(existing)}", flush=True)
    
    # Load Rediff URLs
    tasks = []
    with open('cdx_urls_2001_v3.jsonl') as f:
        for line in f:
            d = json.loads(line)
            url = d['url']
            if 'rediff' in url.lower() and '/news/' in url.lower():
                if url not in existing:
                    # Skip index pages
                    if not url.endswith('/') and len(url) > 60:
                        tasks.append((url, d['ts']))
    
    # Shuffle and limit
    import random
    random.shuffle(tasks)
    tasks = tasks[:MAX_FETCH]
    print(f"Will fetch: {len(tasks)} Rediff URLs", flush=True)
    
    added = 0
    skipped = 0
    errors = 0
    
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(fetch_one, url, ts): url
                   for url, ts in tasks}
        
        for i, future in enumerate(as_completed(futures)):
            url = futures[future]
            try:
                article = future.result()
                if article:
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
            except:
                errors += 1
            
            if (i + 1) % 200 == 0:
                print(f"  [{i+1}/{len(tasks)}] Added: {added}, Skipped: {skipped}, Errors: {errors}",
                      flush=True)
    
    print(f"\n{'='*50}", flush=True)
    print(f"COMPLETE: Added {added}, Skipped {skipped}, Errors {errors}", flush=True)

if __name__ == '__main__':
    main()
