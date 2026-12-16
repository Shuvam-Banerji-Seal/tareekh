#!/usr/bin/env python3
"""Boost 2001 coverage for underrepresented Indian news outlets via CDX API."""
import json, time, sqlite3, sys, os, re
import requests
from urllib.parse import urlparse
from bs4 import BeautifulSoup

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

DB_PATH = '/home/shuvam/codes/indian_news/data/news.db'
CDX_URL = 'http://web.archive.org/cdx/search/cdx'
RATE_LIMIT = 3

# Domains to boost (currently underrepresented)
DOMAINS = [
    ('www.thehindu.com', 'the_hindu', ['/news/', '/india/', '/politics/', '/world/', '/business/', '/sci-tech/', '/opinion/']),
    ('www.hindustantimes.com', 'hindustan_times', ['/news/', '/india/', '/world/', '/business/', '/politics/']),
    ('ndtv.com', 'ndtv', ['/news/', '/india/', '/world/', '/business/', '/politics/', '/south/']),
    ('indianexpress.com', 'indian_express', ['/news/', '/india/', '/world/', '/business/', '/politics/', '/opinion/']),
    ('www.deccanherald.com', 'deccan_herald', ['/news/', '/india/', '/world/', '/business/', '/politics/']),
    ('www.tribuneindia.com', 'the_tribune', ['/news/', '/india/', '/world/', '/business/', '/politics/']),
    ('timesofindia.indiatimes.com', 'toi', ['/news/', '/india/', '/world/', '/business/', '/politics/', '/city/']),
    ('economictimes.indiatimes.com', 'economic_times', ['/news/', '/markets/', '/industry/', '/economy/']),
    ('www.outlookindia.com', 'outlook', ['/news/', '/india/', '/world/', '/politics/', '/business/']),
    ('indiatoday.in', 'india_today', ['/news/', '/india/', '/world/', '/business/', '/politics/']),
    ('www.firstpost.com', 'firstpost', ['/news/', '/india/', '/world/', '/business/', '/politics/']),
    ('www.livemint.com', 'livemint', ['/news/', '/industry/', '/markets/', '/economy/']),
    ('www.moneycontrol.com', 'moneycontrol', ['/news/', '/markets/', '/industry/', '/economy/']),
    ('www.thestatesman.net', 'the_statesman', ['/news/', '/india/', '/world/', '/business/']),
    ('telegraphindia.com', 'the_telegraph', ['/news/', '/india/', '/world/', '/business/', '/politics/']),
    ('rediff.com', 'rediff', ['/news/', '/india/', '/world/', '/business/']),
]

def query_cdx(domain, url_prefix='*', limit=500):
    """Query CDX API for URLs from a domain."""
    params = {
        'url': f'{domain}/{url_prefix}',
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
        print(f"  CDX error for {domain}: {e}")
        return []

def query_cdx_section(domain, section, limit=300):
    """Query CDX for a specific section."""
    params = {
        'url': f'{domain}{section}*',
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
        return data[1:]
    except Exception as e:
        print(f"  CDX error for {domain}{section}: {e}")
        return []

def fetch_wayback(url, timestamp):
    """Fetch content from Wayback Machine."""
    wb_url = f'http://web.archive.org/web/{timestamp}/{url}'
    try:
        resp = requests.get(wb_url, timeout=30, headers={'User-Agent': 'Mozilla/5.0 (research bot)'})
        if resp.status_code == 200:
            return resp.text
    except Exception as e:
        pass
    return None

def extract_article(html, url, outlet_slug):
    """Extract article content from HTML."""
    if not html:
        return None
    
    soup = BeautifulSoup(html, 'html.parser')
    
    # Remove Wayback toolbar
    for tag in soup.find_all(['script', 'style', 'iframe']):
        tag.decompose()
    wb_bar = soup.find(id='wm-ipp-base')
    if wb_bar:
        wb_bar.decompose()
    wb_bar = soup.find(id='wm-ipp')
    if wb_bar:
        wb_bar.decompose()
    
    # Extract title
    title = ''
    for sel in ['h1', '.headline', '.article-title', '.story-title', 'title']:
        el = soup.select_one(sel)
        if el:
            t = el.get_text(strip=True)
            if len(t) > 10:
                title = t
                break
    
    if not title:
        return None
    
    # Extract body
    body = ''
    for sel in ['.article-body', '.story-body', '.content-body', '.article-content',
                '.story-content', '#article-body', '.body', '.content', 'article']:
        el = soup.select_one(sel)
        if el:
            paragraphs = el.find_all('p')
            if paragraphs:
                body = '\n\n'.join(p.get_text(strip=True) for p in paragraphs if p.get_text(strip=True))
                if len(body) > 100:
                    break
    
    if not body or len(body) < 100:
        # Fallback: all <p> tags
        paragraphs = soup.find_all('p')
        body = '\n\n'.join(p.get_text(strip=True) for p in paragraphs if len(p.get_text(strip=True)) > 30)
    
    if len(body) < 100:
        return None
    
    # Extract date
    date_str = ''
    for sel in ['.date', '.published-date', '.article-date', '.story-date', 'time']:
        el = soup.select_one(sel)
        if el:
            d = el.get('datetime', '') or el.get_text(strip=True)
            if d:
                date_str = d
                break
    
    # Try to parse date from URL or text
    if not date_str:
        date_match = re.search(r'2001[/-]?(0[1-9]|1[0-2])[/-]?(0[1-9]|[12]\d|3[01])', url)
        if date_match:
            date_str = f"2001-{date_match.group(1)}-{date_match.group(2)}"
    
    # Format date
    published_date = ''
    if date_str:
        dm = re.search(r'(\d{4})[/-](\d{2})[/-](\d{2})', date_str)
        if dm:
            published_date = f"{dm.group(1)}-{dm.group(2)}-{dm.group(3)}"
        else:
            # Try other formats
            months = {'jan': '01', 'feb': '02', 'mar': '03', 'apr': '04', 'may': '05', 'jun': '06',
                      'jul': '07', 'aug': '08', 'sep': '09', 'oct': '10', 'nov': '11', 'dec': '12'}
            mm = re.search(r'(\d{1,2})\s*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\s*(\d{4})', date_str.lower())
            if mm:
                published_date = f"{mm.group(3)}-{months.get(mm.group(2), '01')}-{int(mm.group(1)):02d}"
    
    if not published_date:
        published_date = '2001-01-01'
    
    return {
        'canonical_url': url,
        'title': title,
        'body_text': body,
        'published_date': published_date,
        'outlet_slug': outlet_slug,
        'source_type': 'wayback'
    }

def url_is_article(url):
    """Check if URL looks like an article (not index/category page)."""
    url_lower = url.lower()
    
    # Skip non-article patterns
    skip_patterns = [
        '/archives/', '/archive/', '/sitemap', '/rss', '/feed',
        '/category/', '/tag/', '/author/', '/page/', '/search',
        '.css', '.js', '.jpg', '.png', '.gif', '.pdf', '.xml',
        '/about/', '/contact/', '/privacy/', '/terms/',
        '/subscribe/', '/newsletter/', '/login/', '/register/',
    ]
    for p in skip_patterns:
        if p in url_lower:
            return False
    
    # Positive patterns for articles
    article_patterns = [
        'articleshow', 'article', 'story', 'news', 'storyid',
        'art_id', 'artid', '/article/', '/story/', '/news/',
        'detail', 'content', 'print', 'fullstory',
    ]
    for p in article_patterns:
        if p in url_lower:
            return True
    
    # Check for date patterns in URL
    if re.search(r'/2001/', url_lower) or re.search(r'/\d{8}', url_lower):
        return True
    
    # Check for numeric ID patterns
    if re.search(r'\d{5,}', url):
        return True
    
    return False

def main():
    total_added = 0
    total_skipped = 0
    
    for domain, outlet_slug, sections in DOMAINS:
        print(f"\n{'='*60}")
        print(f"Processing: {domain} -> {outlet_slug}")
        print(f"{'='*60}")
        
        # Collect URLs from CDX
        all_urls = set()
        
        # Query main domain
        results = query_cdx(domain, '*', 500)
        for r in results:
            url = r[2]
            if url_is_article(url):
                all_urls.add((url, r[1]))
        
        print(f"  Main query: {len(results)} results, {len(all_urls)} articles")
        
        # Query sections
        for section in sections:
            time.sleep(RATE_LIMIT)
            results = query_cdx_section(domain, section, 300)
            for r in results:
                url = r[2]
                if url_is_article(url):
                    all_urls.add((url, r[1]))
            print(f"  Section {section}: {len(results)} results, total articles: {len(all_urls)}")
        
        print(f"  Total unique article URLs: {len(all_urls)}")
        
        # Check which URLs already exist in DB
        conn = sqlite3.connect(DB_PATH, timeout=60)
        existing_urls = set()
        for url, ts in all_urls:
            if conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone():
                existing_urls.add(url)
        conn.close()
        
        new_urls = [(url, ts) for url, ts in all_urls if url not in existing_urls]
        print(f"  Already in DB: {len(existing_urls)}, New to fetch: {len(new_urls)}")
        
        # Fetch and process articles
        added = 0
        skipped = 0
        
        for url, ts in new_urls:
            time.sleep(RATE_LIMIT)
            
            html = fetch_wayback(url, ts)
            if not html:
                skipped += 1
                continue
            
            article = extract_article(html, url, outlet_slug)
            if not article:
                skipped += 1
                continue
            
            # Check duplicate again
            conn = sqlite3.connect(DB_PATH, timeout=60)
            exists = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
            conn.close()
            
            if exists:
                skipped += 1
                continue
            
            enqueue_to_shard(article, 5)
            added += 1
            
            if added % 10 == 0:
                print(f"    Progress: {added} added, {skipped} skipped")
        
        print(f"  Result: {added} added, {skipped} skipped")
        total_added += added
        total_skipped += skipped
    
    print(f"\n{'='*60}")
    print(f"TOTAL: {total_added} articles added, {total_skipped} skipped")
    print(f"{'='*60}")

if __name__ == '__main__':
    main()
