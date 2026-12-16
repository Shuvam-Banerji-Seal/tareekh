#!/usr/bin/env python3
"""Collect article URLs from CDX API with retry logic."""
import json, time, sys
import requests
from urllib.parse import quote

CDX_URL = 'https://web.archive.org/cdx/search/cdx'
OUTPUT = '/home/shuvam/codes/indian_news/cdx_urls_2001_fresh.jsonl'
RATE_LIMIT = 5
MAX_RETRIES = 3

# Focus on article-heavy URL patterns
QUERIES = [
    # Times of India - articleshow pages
    ('timesofindia.indiatimes.com/articleshow*', 'toi', 1000),
    ('timesofindia.indiatimes.com/news/*', 'toi', 500),
    ('timesofindia.indiatimes.com/india/*', 'toi', 500),
    
    # The Hindu - 2001 URL structure  
    ('www.thehindu.com/2001/*', 'the_hindu', 500),
    ('www.thehindu.com/news/*', 'the_hindu', 500),
    ('www.thehindu.com/india/*', 'the_hindu', 500),
    
    # Hindustan Times
    ('www.hindustantimes.com/news/*', 'hindustan_times', 500),
    ('www.hindustantimes.com/india/*', 'hindustan_times', 500),
    
    # NDTV
    ('ndtv.com/news/*', 'ndtv', 500),
    ('ndtv.com/india/*', 'ndtv', 500),
    
    # Indian Express / Express India
    ('www.expressindia.com/*', 'indian_express', 500),
    ('indianexpress.com/*', 'indian_express', 500),
    
    # Rediff
    ('www.rediff.com/news/*', 'rediff', 500),
    ('www.rediff.com/india/*', 'rediff', 500),
    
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
    
    # The Statesman
    ('www.thestatesman.net/*', 'the_statesman', 500),
    
    # Telegraph India
    ('telegraphindia.com/*', 'the_telegraph', 500),
    
    # DNA India
    ('www.dnaindia.com/*', 'dna_india', 500),
    
    # Livemint
    ('www.livemint.com/*', 'livemint', 500),
    
    # Moneycontrol
    ('www.moneycontrol.com/*', 'moneycontrol', 500),
    
    # Firstpost
    ('www.firstpost.com/*', 'firstpost', 500),
]

def query_cdx(url_pattern, limit=500):
    """Query CDX with retries."""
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
            resp = requests.get(CDX_URL, params=params, timeout=120)
            resp.raise_for_status()
            data = resp.json()
            if not data or len(data) <= 1:
                return []
            return data[1:]  # Skip header
        except Exception as e:
            print(f"  Attempt {attempt+1} failed: {e}", flush=True)
            if attempt < MAX_RETRIES - 1:
                time.sleep(10 * (attempt + 1))
    return []

def is_article_url(url):
    """Check if URL looks like an article."""
    url_lower = url.lower()
    
    # Skip non-article patterns
    skip = ['.css', '.js', '.jpg', '.png', '.gif', '.ico', '.xml', '.pdf',
            '/rss', '/feed', '/sitemap', '/search', '/login', '/register',
            '/about/', '/contact/', '/privacy/', '/terms/', '/archive/',
            '/category/', '/tag/', '/author/', '/page/']
    for s in skip:
        if s in url_lower:
            return False
    
    # Positive patterns
    article = ['articleshow', 'article', 'story', 'news', 'detail',
               'fullstory', 'art_id', 'artid', 'storyid', '/print/',
               '/2001/', '/jan/', '/feb/', '/mar/', '/apr/', '/may/',
               '/jun/', '/jul/', '/aug/', '/sep/', '/oct/', '/nov/', '/dec/',
               '/india/', '/world/', '/business/', '/politics/', '/opinion/',
               '/sports/', '/cricket/', '/entertainment/', '/science/',
               '/technology/', '/health/', '/education/']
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
    
    # Summary
    from collections import Counter
    outlet_counts = Counter(slug for _, slug in all_urls.values())
    for slug, count in outlet_counts.most_common():
        print(f"  {slug}: {count}", flush=True)

if __name__ == '__main__':
    main()
