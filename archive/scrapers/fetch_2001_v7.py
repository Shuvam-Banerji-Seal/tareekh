#!/usr/bin/env python3
"""Fetch 2001 articles with parser tuned for 2001-era HTML."""
import json, time, sqlite3, sys, re
import requests
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

DB_PATH = '/home/shuvam/codes/indian_news/data/news.db'
MAX_WORKERS = 8
TIMEOUT = 15
MAX_FETCH = 3000

def extract_article_2001(html, url, outlet_slug):
    """Extract article from 2001-era HTML."""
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
    
    # Strategy 1: Look for headline in bold tags
    for b in soup.find_all('b'):
        t = b.get_text(strip=True)
        if 15 < len(t) < 200:
            # Skip navigation/boilerplate
            if not any(skip in t.lower() for skip in ['search', 'login', 'register', 'subscribe', 
                                                       'channel partners', 'times group', 'reprint',
                                                       'copyright', 'entertainment', 'sports']):
                title = t
                break
    
    # Strategy 2: Look for headline in font tags
    if not title:
        for font in soup.find_all('font', size=True):
            if font.get('size') in ['4', '5', '6', '+1', '+2', '+3']:
                t = font.get_text(strip=True)
                if 15 < len(t) < 200:
                    title = t
                    break
    
    # Strategy 3: Look for class-based headlines
    if not title:
        for el in soup.find_all(class_=re.compile(r'(headline|title|head)', re.I)):
            t = el.get_text(strip=True)
            if 15 < len(t) < 200:
                title = t
                break
    
    if not title or len(title) < 10:
        return None
    
    # Skip non-article titles
    skip = ['page not found', 'error 404', 'the times of india', 'rediff.com',
            'the statesman', 'indian express', 'hindustan times', 'ndtv',
            'index of', 'directory listing']
    if title.lower().strip() in skip:
        return None
    
    # Body extraction
    body = ''
    
    # Strategy 1: Look for article content in table cells
    # 2001 sites often put content in specific table cells
    for td in soup.find_all('td'):
        t = td.get_text(strip=True)
        if len(t) > 200:
            # Check if it looks like article content (not navigation)
            if any(kw in t.lower() for kw in ['said', 'according', 'reported', 'told', 
                                                'news', 'network', 'bureau', 'correspondent']):
                body = t
                break
    
    # Strategy 2: Look for divs with substantial text
    if len(body) < 100:
        for div in soup.find_all('div'):
            t = div.get_text(strip=True)
            if len(t) > 300:
                if any(kw in t.lower() for kw in ['said', 'according', 'reported']):
                    body = t
                    break
    
    # Strategy 3: Look for font tags with size 2
    if len(body) < 100:
        for font in soup.find_all('font', size='2'):
            t = font.get_text(strip=True)
            if len(t) > 200:
                body = t
                break
    
    # Strategy 4: Collect all paragraphs
    if len(body) < 100:
        paras = soup.find_all('p')
        body = '\n\n'.join(p.get_text(strip=True) for p in paras if len(p.get_text(strip=True)) > 50)
    
    if len(body) < 100:
        return None
    
    # Clean body - remove navigation/boilerplate
    body = re.sub(r'^(NEWS|Home|India|Cities|World|Sports|Entertainment).*?$', '', body, flags=re.MULTILINE)
    body = re.sub(r'(Times Group Sites|Indiatimes|Channel Partners).*$', '', body, flags=re.I)
    body = re.sub(r'(Copyright ©|For reprint rights).*$', '', body, flags=re.I)
    body = re.sub(r'\s+', ' ', body).strip()
    
    if len(body) < 100:
        return None
    
    # Date extraction
    published_date = '2001-01-01'
    
    # Try meta tags
    for meta in soup.find_all('meta'):
        name = meta.get('name', '').lower()
        if name in ('date', 'publishdate'):
            content = meta.get('content', '')
            dm = re.search(r'(\d{4})[/-](\d{2})[/-](\d{2})', content)
            if dm:
                published_date = f"{dm.group(1)}-{dm.group(2)}-{dm.group(3)}"
                break
    
    # Try URL pattern
    if published_date == '2001-01-01':
        url_dm = re.search(r'/(\d{4})/(\d{2})/(\d{2})', url)
        if url_dm:
            published_date = f"{url_dm.group(1)}-{url_dm.group(2)}-{url_dm.group(3)}"
    
    # Try date text in page
    if published_date == '2001-01-01':
        date_match = re.search(r'(\d{1,2})\s*(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s*(\d{4})', html, re.I)
        if date_match:
            months = {'jan': '01', 'feb': '02', 'mar': '03', 'apr': '04', 'may': '05', 'jun': '06',
                      'jul': '07', 'aug': '08', 'sep': '09', 'oct': '10', 'nov': '11', 'dec': '12'}
            published_date = f"{date_match.group(3)}-{months.get(date_match.group(2).lower(), '01')}-{int(date_match.group(1)):02d}"
    
    return {
        'canonical_url': url,
        'title': title,
        'body_text': body,
        'published_date': published_date,
        'outlet_slug': outlet_slug,
        'source_type': 'wayback'
    }

def fetch_one(url, ts, slug):
    """Fetch and parse a single article."""
    wb_url = f'http://web.archive.org/web/{ts}/{url}'
    try:
        resp = requests.get(wb_url, timeout=TIMEOUT,
                          headers={'User-Agent': 'Mozilla/5.0 (compatible; research/1.0)'})
        if resp.status_code != 200:
            return None
        return extract_article_2001(resp.text, url, slug)
    except:
        return None

def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    existing = set(row[0] for row in conn.execute(
        'SELECT canonical_url FROM articles WHERE published_date LIKE "2001%"') if row[0])
    conn.close()
    print(f"Existing 2001 articles: {len(existing)}", flush=True)
    
    # Load all CDX data
    all_cdx = []
    for f in ['cdx_urls_2001_v3.jsonl', 'cdx_urls_2001_v5.jsonl']:
        try:
            with open(f) as fh:
                for line in fh:
                    d = json.loads(line)
                    all_cdx.append(d)
        except:
            pass
    
    # Filter to new URLs with article-like patterns
    tasks = []
    for d in all_cdx:
        url = d['url']
        if url not in existing:
            # Only fetch URLs that look like articles
            url_lower = url.lower()
            if any(p in url_lower for p in ['articleshow', '/news/', '/india/', '/world/', 
                                             '/business/', '/politics/', '/sports/',
                                             '/entertainment/', '/science/', '/technology/']):
                # Skip index pages
                if not url_lower.endswith('/') and len(url) > 60:
                    slug = d.get('outlet_slug', 'toi')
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
