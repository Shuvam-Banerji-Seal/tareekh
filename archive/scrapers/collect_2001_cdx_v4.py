#!/usr/bin/env python3
"""Collect 2001 article URLs from CDX API with browser user agent."""
import json, time, sys, requests

CDX_URL = 'https://web.archive.org/cdx/search/cdx'
OUTPUT = '/home/shuvam/codes/indian_news/cdx_urls_2001_v4.jsonl'
HEADERS = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
RATE_LIMIT = 5
MAX_RETRIES = 3

# Queries to run - focused on article paths
QUERIES = [
    # The Hindu - stories directory (known good pattern)
    ('www.thehindu.com/2001/*/stories/*', 'the_hindu', 2000),
    ('www.thehindu.com/2001/*/news/*', 'the_hindu', 500),
    ('www.thehindu.com/2001/*/india/*', 'the_hindu', 500),
    ('www.thehindu.com/2001/*/world/*', 'the_hindu', 500),
    ('www.thehindu.com/2001/*/business/*', 'the_hindu', 500),
    ('www.thehindu.com/2001/*/sci-tech/*', 'the_hindu', 300),
    ('www.thehindu.com/2001/*/opinion/*', 'the_hindu', 300),
    
    # Hindustan Times
    ('www.hindustantimes.com/news/*', 'hindustan_times', 500),
    ('www.hindustantimes.com/india/*', 'hindustan_times', 500),
    ('www.hindustantimes.com/world/*', 'hindustan_times', 500),
    
    # NDTV
    ('ndtv.com/news/*', 'ndtv', 500),
    ('ndtv.com/india/*', 'ndtv', 500),
    ('www.ndtv.com/*', 'ndtv', 500),
    
    # Indian Express
    ('indianexpress.com/*', 'indian_express', 500),
    
    # Deccan Herald
    ('www.deccanherald.com/*', 'deccan_herald', 500),
    
    # Tribune India
    ('www.tribuneindia.com/*', 'the_tribune', 500),
    
    # Outlook India
    ('www.outlookindia.com/*', 'outlook', 500),
    
    # India Today
    ('indiatoday.in/*', 'india_today', 500),
    
    # Economic Times
    ('economictimes.indiatimes.com/*', 'economic_times', 500),
    
    # Livemint
    ('www.livemint.com/*', 'livemint', 300),
    
    # Moneycontrol
    ('www.moneycontrol.com/*', 'moneycontrol', 300),
    
    # The Statesman
    ('www.thestatesman.net/*', 'the_statesman', 500),
    
    # Telegraph India
    ('telegraphindia.com/*', 'the_telegraph', 500),
    
    # DNA India
    ('www.dnaindia.com/*', 'dna_india', 300),
    
    # Firstpost
    ('www.firstpost.com/*', 'firstpost', 300),
    
    # Times of India - more sections
    ('timesofindia.indiatimes.com/articleshow/*', 'toi', 1000),
    ('timesofindia.indiatimes.com/news/*', 'toi', 500),
    ('timesofindia.indiatimes.com/india/*', 'toi', 500),
    ('timesofindia.indiatimes.com/city/*', 'toi', 500),
    
    # Rediff
    ('www.rediff.com/news/*', 'rediff', 500),
    ('www.rediff.com/india/*', 'rediff', 500),
]

def query_cdx(url_pattern, limit=500):
    """Query CDX API."""
    params = {
        'url': url_pattern,
        'output': 'json',
        'from': '20010101',
        'to': '20011231',
        'filter': 'statuscode:200',
        'limit': limit,
        'collapse': 'urlkey'
    }
    
    for attempt in range(MAX_RETRIES):
        try:
            resp = requests.get(CDX_URL, params=params, headers=HEADERS, timeout=120)
            resp.raise_for_status()
            data = resp.json()
            if not data or len(data) <= 1:
                return []
            return data[1:]
        except Exception as e:
            print(f"  Attempt {attempt+1} failed: {e}", flush=True)
            if attempt < MAX_RETRIES - 1:
                time.sleep(15 * (attempt + 1))
    return []

def is_article_url(url):
    """Check if URL looks like an article."""
    url_lower = url.lower()
    
    skip = ['.css', '.js', '.jpg', '.png', '.gif', '.ico', '.xml', '.pdf',
            '/rss', '/feed', '/sitemap', '/search', '/login', '/register',
            '/about/', '/contact/', '/privacy/', '/terms/', '/archive/',
            '/images/', '/img/', '/static/', '/scripts/', '/css/']
    for s in skip:
        if s in url_lower:
            return False
    
    article = ['articleshow', 'article', 'story', 'news', 'detail',
               'fullstory', 'art_id', 'artid', 'storyid', '/print/',
               '/stories/', '/2001/', '/india/', '/world/', '/business/',
               '/politics/', '/opinion/', '/sports/', '/cricket/',
               '/entertainment/', '/science/', '/technology/', '/health/']
    for a in article:
        if a in url_lower:
            return True
    
    return False

def main():
    all_urls = {}  # url -> (ts, slug)
    
    for i, (pattern, slug, limit) in enumerate(QUERIES):
        print(f"[{i+1}/{len(QUERIES)}] {pattern}...", end='', flush=True)
        
        results = query_cdx(pattern, limit)
        new_count = 0
        
        for r in results:
            url = r[2]
            if is_article_url(url) and url not in all_urls:
                all_urls[url] = (r[1], slug)
                new_count += 1
        
        print(f" {len(results)} results, {new_count} new (total: {len(all_urls)})", flush=True)
        time.sleep(RATE_LIMIT)
    
    # Write to file
    with open(OUTPUT, 'w') as f:
        for url, (ts, slug) in all_urls.items():
            f.write(json.dumps({'url': url, 'ts': ts, 'outlet_slug': slug}) + '\n')
    
    print(f"\n{'='*50}", flush=True)
    print(f"TOTAL: {len(all_urls)} unique article URLs", flush=True)
    
    from collections import Counter
    outlet_counts = Counter(slug for _, slug in all_urls.values())
    for slug, count in outlet_counts.most_common():
        print(f"  {slug}: {count}", flush=True)

if __name__ == '__main__':
    main()
