#!/usr/bin/env python3
"""Fetch 2001 articles using known URL patterns for Indian news outlets."""
import json, time, sqlite3, sys, os, re
import requests
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

DB_PATH = '/home/shuvam/codes/indian_news/data/news.db'
MAX_WORKERS = 3
TIMEOUT = 25

# Known URL patterns for 2001 articles
URL_PATTERNS = {
    'the_hindu': [
        # The Hindu 2001 URL patterns
        'http://www.thehindu.com/2001/{month:02d}/{day:02d}/stories/{id}.htm',
        'http://www.thehindu.com/2001/{month:02d}/{day:02d}/news/{id}.htm',
        'http://www.thehindu.com/2001/{month:02d}/{day:02d}/india/{id}.htm',
        'http://www.thehindu.com/2001/{month:02d}/{day:02d}/world/{id}.htm',
        'http://www.thehindu.com/2001/{month:02d}/{day:02d}/business/{id}.htm',
        'http://www.thehindu.com/2001/{month:02d}/{day:02d}/sci-tech/{id}.htm',
        'http://www.thehindu.com/2001/{month:02d}/{day:02d}/opinion/{id}.htm',
    ],
    'hindustan_times': [
        'http://www.hindustantimes.com/news/2001/{month:02d}/{story_id}.htm',
        'http://www.hindustantimes.com/india/2001/{month:02d}/{story_id}.htm',
    ],
    'ndtv': [
        'http://www.ndtv.com/news/2001/{month:02d}/{story_id}.asp',
        'http://www.ndtv.com/india/2001/{month:02d}/{story_id}.asp',
    ],
    'indian_express': [
        'http://www.expressindia.com/news/2001/{month:02d}/{day:02d}/{story_id}.htm',
        'http://www.expressindia.com/ie/2001/{month:02d}/{day:02d}/{story_id}.htm',
    ],
    'deccan_herald': [
        'http://www.deccanherald.com/news/2001/{month:02d}/{day:02d}/{story_id}.htm',
        'http://www.deccanherald.com/india/2001/{month:02d}/{day:02d}/{story_id}.htm',
    ],
    'the_tribune': [
        'http://www.tribuneindia.com/2001/{month:02d}/{day:02d}/{section}/{story_id}.htm',
    ],
    'outlook': [
        'http://www.outlookindia.com/news/2001/{month:02d}/{story_id}.htm',
        'http://www.outlookindia.com/india/2001/{month:02d}/{story_id}.htm',
    ],
    'india_today': [
        'http://indiatoday.in/news/2001/{month:02d}/{story_id}.htm',
        'http://indiatoday.in/india/2001/{month:02d}/{story_id}.htm',
    ],
    'economic_times': [
        'http://economictimes.indiatimes.com/articleshow/{story_id}.cms',
    ],
    'the_statesman': [
        'http://www.thestatesman.net/news/2001/{month:02d}/{day:02d}/{story_id}.htm',
    ],
    'the_telegraph': [
        'http://www.telegraphindia.com/2001/{month:02d}/{day:02d}/{story_id}.htm',
    ],
}

# Wayback Machine search API
WAYBACK_SEARCH = 'https://web.archive.org/__wb/sparkline'

def fetch_wayback_url(url):
    """Try to fetch a URL from Wayback Machine."""
    wb_url = f'http://web.archive.org/web/2001/{url}'
    try:
        resp = requests.get(wb_url, timeout=TIMEOUT, 
                          headers={'User-Agent': 'Mozilla/5.0 (compatible; research/1.0)'})
        if resp.status_code == 200 and len(resp.text) > 500:
            return resp.text
    except:
        pass
    return None

def extract_article(html, url, outlet_slug):
    """Extract article from HTML."""
    if not html or len(html) < 500:
        return None
    
    soup = BeautifulSoup(html, 'html.parser')
    
    for tag in soup.find_all(['script', 'style', 'iframe', 'noscript']):
        tag.decompose()
    for wb_id in ['wm-ipp-base', 'wm-ipp']:
        wb = soup.find(id=wb_id)
        if wb:
            wb.decompose()
    
    # Title
    title = ''
    for sel in ['h1', '.headline', '.article-title', '.story-title', 'title']:
        el = soup.select_one(sel)
        if el:
            t = el.get_text(strip=True)
            t = re.sub(r'\s*-\s*(The Hindu|Hindustan Times|NDTV|Indian Express|Deccan Herald|Tribune|Outlook|India Today|Economic Times|The Statesman|Telegraph).*$', '', t, flags=re.I)
            if 10 < len(t) < 500:
                title = t
                break
    
    if not title or len(title) < 10:
        return None
    
    # Skip non-article titles
    skip = ['page not found', 'error 404', 'the hindu', 'hindustan times', 
            'ndtv', 'indian express', 'deccan herald']
    if title.lower().strip() in skip:
        return None
    
    # Body
    body = ''
    for sel in ['.article-body', '.story-body', '.content-body', 'article',
                '.articlebody', '.storybody', '#articlebody', '.body', '.content']:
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
    published_date = f'2001-{month:02d}-{day:02d}' if 'month' in dir() else '2001-01-01'
    for meta in soup.find_all('meta'):
        name = meta.get('name', '').lower()
        if name in ('date', 'publishdate'):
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
        'outlet_slug': outlet_slug,
        'source_type': 'wayback'
    }

def generate_urls(outlet_slug, patterns, months=range(1, 13), days=range(1, 32)):
    """Generate URLs based on patterns."""
    urls = []
    for month in months:
        for day in days:
            if month == 2 and day > 28:
                continue
            if month in [4, 6, 9, 11] and day > 30:
                continue
            for pattern in patterns:
                # Generate multiple IDs per day
                for story_id in range(1, 20):
                    try:
                        url = pattern.format(month=month, day=day, 
                                           story_id=f"{story_id:04d}",
                                           id=f"{story_id:04d}",
                                           section='news')
                        urls.append((url, outlet_slug, month, day))
                    except:
                        pass
    return urls

def main():
    # Get existing URLs
    conn = sqlite3.connect(DB_PATH, timeout=60)
    existing = set(row[0] for row in conn.execute(
        'SELECT canonical_url FROM articles WHERE published_date LIKE "2001%"') if row[0])
    conn.close()
    print(f"Existing 2001 articles: {len(existing)}", flush=True)
    
    # Generate URLs for underrepresented outlets
    target_outlets = ['the_hindu', 'hindustan_times', 'ndtv', 'indian_express', 
                      'deccan_herald', 'the_tribune', 'outlook', 'india_today',
                      'economic_times', 'the_statesman', 'the_telegraph']
    
    all_tasks = []
    for outlet in target_outlets:
        if outlet in URL_PATTERNS:
            patterns = URL_PATTERNS[outlet]
            urls = generate_urls(outlet, patterns, months=range(1, 13))
            all_tasks.extend(urls)
    
    # Filter out existing URLs
    tasks = [(url, slug, m, d) for url, slug, m, d in all_tasks if url not in existing]
    print(f"Generated {len(tasks)} URLs to try", flush=True)
    
    # Shuffle to distribute across outlets/dates
    import random
    random.shuffle(tasks)
    tasks = tasks[:5000]  # Limit
    
    added = 0
    checked = 0
    
    for url, slug, month, day in tasks:
        checked += 1
        
        html = fetch_wayback_url(url)
        if not html:
            continue
        
        article = extract_article(html, url, slug)
        if not article:
            continue
        
        # Check DB again
        conn = sqlite3.connect(DB_PATH, timeout=60)
        exists = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
        conn.close()
        if exists:
            continue
        
        enqueue_to_shard(article, 5)
        added += 1
        
        if added % 10 == 0:
            print(f"  [{checked}/{len(tasks)}] Added: {added}", flush=True)
        
        time.sleep(2)
    
    print(f"\n{'='*50}", flush=True)
    print(f"COMPLETE: Added {added} articles", flush=True)

if __name__ == '__main__':
    main()
