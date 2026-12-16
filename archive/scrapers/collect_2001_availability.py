#!/usr/bin/env python3
"""Find 2001 articles using Wayback availability API."""
import json, time, sqlite3, sys, re
import requests

DB_PATH = '/home/shuvam/codes/indian_news/data/news.db'
OUTPUT = '/home/shuvam/codes/indian_news/cdx_urls_2001_availability.jsonl'
WAYBACK_API = 'https://archive.org/wayback/available'
RATE_LIMIT = 2

# Known article URL patterns to try
URL_PATTERNS = {
    'the_hindu': [
        'http://www.thehindu.com/2001/{month:02d}/{day:02d}/stories/{id}.htm',
        'http://www.thehindu.com/2001/{month:02d}/{day:02d}/news/{id}.htm',
        'http://www.thehindu.com/2001/{month:02d}/{day:02d}/india/{id}.htm',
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
    ],
    'deccan_herald': [
        'http://www.deccanherald.com/news/2001/{month:02d}/{day:02d}/{story_id}.htm',
    ],
    'the_tribune': [
        'http://www.tribuneindia.com/2001/{month:02d}/{day:02d}/{section}/{story_id}.htm',
    ],
    'outlook': [
        'http://www.outlookindia.com/news/2001/{month:02d}/{story_id}.htm',
    ],
    'india_today': [
        'http://indiatoday.in/news/2001/{month:02d}/{story_id}.htm',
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

def check_wayback(url):
    """Check if URL is available in Wayback Machine."""
    try:
        resp = requests.get(WAYBACK_API, params={'url': url, 'timestamp': '20010101'}, timeout=10)
        data = resp.json()
        if 'archived_snapshots' in data and 'closest' in data['archived_snapshots']:
            closest = data['archived_snapshots']['closest']
            if closest.get('status') == '200' and closest.get('available'):
                return closest.get('url'), closest.get('timestamp')
    except:
        pass
    return None, None

def generate_urls():
    """Generate URLs to check."""
    urls = []
    for outlet, patterns in URL_PATTERNS.items():
        for pattern in patterns:
            for month in range(1, 13):
                for day in range(1, 32):
                    if month == 2 and day > 28:
                        continue
                    if month in [4, 6, 9, 11] and day > 30:
                        continue
                    for story_id in range(1, 10):
                        try:
                            url = pattern.format(month=month, day=day, 
                                               story_id=f"{story_id:04d}",
                                               id=f"{story_id:04d}",
                                               section='news')
                            urls.append((url, outlet, month, day))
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
    
    # Generate URLs
    all_urls = generate_urls()
    print(f"Generated {len(all_urls)} URLs to check", flush=True)
    
    # Filter out existing
    urls_to_check = [(url, outlet, m, d) for url, outlet, m, d in all_urls if url not in existing]
    print(f"URLs to check: {len(urls_to_check)}", flush=True)
    
    found = []
    checked = 0
    
    for url, outlet, month, day in urls_to_check:
        checked += 1
        
        wb_url, ts = check_wayback(url)
        if wb_url and ts:
            found.append({'url': url, 'ts': ts, 'outlet_slug': outlet})
            
            if len(found) % 10 == 0:
                print(f"  [{checked}/{len(urls_to_check)}] Found: {len(found)}", flush=True)
        
        time.sleep(RATE_LIMIT)
        
        # Stop after finding enough
        if len(found) >= 500:
            break
    
    # Save
    with open(OUTPUT, 'w') as f:
        for item in found:
            f.write(json.dumps(item) + '\n')
    
    print(f"\n{'='*50}", flush=True)
    print(f"COMPLETE: Found {len(found)} archived URLs", flush=True)
    
    from collections import Counter
    outlet_counts = Counter(item['outlet_slug'] for item in found)
    for slug, count in outlet_counts.most_common():
        print(f"  {slug}: {count}", flush=True)

if __name__ == '__main__':
    main()
