#!/usr/bin/env python3
"""Phase 1: Collect CDX URLs for 2001 Indian news outlets."""
import json, time, sys, os
import requests

CDX_URL = 'http://web.archive.org/cdx/search/cdx'
OUTPUT = '/home/shuvam/codes/indian_news/cdx_urls_2001_boost.jsonl'
RATE_LIMIT = 2

# Domains with sections to query
QUERIES = [
    # The Hindu - major 2001 coverage
    ('www.thehindu.com', 'the_hindu', [
        '*', '/news/*', '/india/*', '/2001/*', '/feb/*', '/mar/*', '/apr/*',
        '/may/*', '/jun/*', '/jul/*', '/aug/*', '/sep/*', '/oct/*', '/nov/*', '/dec/*',
        '/jan/*', '/iabl/*', '/in/*', '/mp/*', '/op/*', '/wk/*', '/sl/*', '/st/*',
    ]),
    # Hindustan Times
    ('www.hindustantimes.com', 'hindustan_times', [
        '*', '/news/*', '/india/*', '/world/*', '/business/*',
    ]),
    # NDTV
    ('ndtv.com', 'ndtv', [
        '*', '/news/*', '/india/*', '/world/*', '/business/*', '/south/*',
    ]),
    # Indian Express
    ('indianexpress.com', 'indian_express', [
        '*', '/news/*', '/india/*', '/world/*', '/express/*', '/ie/*',
    ]),
    # Deccan Herald
    ('www.deccanherald.com', 'deccan_herald', [
        '*', '/news/*', '/india/*', '/world/*', '/deccan/*',
    ]),
    # Tribune India
    ('www.tribuneindia.com', 'the_tribune', [
        '*', '/news/*', '/india/*', '/2001/*',
    ]),
    # Times of India - more sections
    ('timesofindia.indiatimes.com', 'toi', [
        '/articleshow*', '/news/*', '/india/*', '/world/*', '/business/*',
        '/city/*', '/delhi-times/*', '/mumbai-times/*',
    ]),
    # Economic Times
    ('economictimes.indiatimes.com', 'economic_times', [
        '*', '/news/*', '/markets/*', '/industry/*', '/economy/*',
    ]),
    # Outlook India
    ('www.outlookindia.com', 'outlook', [
        '*', '/news/*', '/india/*', '/world/*', '/politics/*',
    ]),
    # India Today
    ('indiatoday.in', 'india_today', [
        '*', '/news/*', '/india/*', '/world/*', '/business/*',
    ]),
    # Rediff
    ('rediff.com', 'rediff', [
        '*', '/news/*', '/india/*', '/world/*', '/business/*',
    ]),
    # Firstpost
    ('www.firstpost.com', 'firstpost', [
        '*', '/news/*', '/india/*', '/world/*',
    ]),
    # Livemint
    ('www.livemint.com', 'livemint', [
        '*', '/news/*', '/industry/*', '/markets/*',
    ]),
    # Moneycontrol
    ('www.moneycontrol.com', 'moneycontrol', [
        '*', '/news/*', '/markets/*', '/industry/*',
    ]),
    # The Statesman
    ('www.thestatesman.net', 'the_statesman', [
        '*', '/news/*', '/india/*', '/world/*',
    ]),
    # Telegraph India
    ('telegraphindia.com', 'the_telegraph', [
        '*', '/news/*', '/india/*', '/world/*', '/business/*',
    ]),
    # DNA India
    ('www.dnaindia.com', 'dna_india', [
        '*', '/news/*', '/india/*', '/world/*',
    ]),
]

def query_cdx(domain, path, limit=500):
    """Query CDX API."""
    url_pattern = f'{domain}{path}' if path != '*' else f'{domain}/*'
    params = {
        'url': url_pattern,
        'output': 'json',
        'from': '20010101',
        'to': '20011231',
        'filter': 'statuscode:200',
        'limit': limit,
        'collapse': 'urlkey'
    }
    try:
        resp = requests.get(CDX_URL, params=params, timeout=60)
        resp.raise_for_status()
        data = resp.json()
        if not data or len(data) <= 1:
            return []
        return data[1:]  # Skip header
    except Exception as e:
        print(f"  Error: {e}", flush=True)
        return []

def url_is_article(url):
    """Check if URL looks like an article."""
    url_lower = url.lower()
    
    skip = ['/css/', '/js/', '/images/', '/img/', '/rss', '/feed',
            '.css', '.js', '.jpg', '.png', '.gif', '.ico', '.xml',
            '/sitemap', '/search', '/login', '/register', '/subscribe',
            '/about/', '/contact/', '/privacy/', '/terms/', '/archive/']
    for s in skip:
        if s in url_lower:
            return False
    
    article = ['articleshow', 'article', 'story', 'news', 'detail',
               'fullstory', 'art_id', 'artid', 'storyid', '/print/',
               '/2001/', '/jan/', '/feb/', '/mar/', '/apr/', '/may/',
               '/jun/', '/jul/', '/aug/', '/sep/', '/oct/', '/nov/', '/dec/']
    for a in article:
        if a in url_lower:
            return True
    
    if '/\d{5,}' in url_lower:
        return True
    
    return False

def main():
    all_urls = {}  # url -> (timestamp, outlet_slug)
    total_queries = sum(len(paths) for _, _, paths in QUERIES)
    query_num = 0
    
    for domain, outlet_slug, paths in QUERIES:
        print(f"\n{'='*50}", flush=True)
        print(f"Domain: {domain} ({outlet_slug})", flush=True)
        
        domain_count = 0
        for path in paths:
            query_num += 1
            print(f"  [{query_num}/{total_queries}] {domain}{path}...", end='', flush=True)
            
            results = query_cdx(domain, path)
            new_count = 0
            for r in results:
                url = r[2]
                if url_is_article(url) and url not in all_urls:
                    all_urls[url] = (r[1], outlet_slug)
                    new_count += 1
            
            print(f" {len(results)} results, {new_count} new", flush=True)
            domain_count += new_count
            time.sleep(RATE_LIMIT)
        
        print(f"  Subtotal: {domain_count} new URLs for {outlet_slug}", flush=True)
    
    # Write to file
    with open(OUTPUT, 'w') as f:
        for url, (ts, slug) in all_urls.items():
            f.write(json.dumps({'url': url, 'ts': ts, 'outlet_slug': slug}) + '\n')
    
    print(f"\n{'='*50}", flush=True)
    print(f"TOTAL: {len(all_urls)} unique article URLs written to {OUTPUT}", flush=True)
    
    # Summary by outlet
    from collections import Counter
    outlet_counts = Counter(slug for _, slug in all_urls.values())
    for slug, count in outlet_counts.most_common():
        print(f"  {slug}: {count}", flush=True)

if __name__ == '__main__':
    main()
