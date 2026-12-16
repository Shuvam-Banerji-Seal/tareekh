#!/usr/bin/env python3
"""Fetch 2001 articles with improved old-style HTML parsing."""
import json, time, sqlite3, sys, re
import requests
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

DB_PATH = '/home/shuvam/codes/indian_news/data/news.db'
CDX_FILE = '/home/shuvam/codes/indian_news/cdx_urls_2001_v5.jsonl'
MAX_WORKERS = 5
TIMEOUT = 20

def extract_article_old_style(html, url, outlet_slug):
    """Extract article from 2001-era HTML."""
    if not html or len(html) < 500:
        return None
    
    soup = BeautifulSoup(html, 'html.parser')
    
    # Remove wayback toolbar
    for tag in soup.find_all(['script', 'style', 'iframe', 'noscript']):
        tag.decompose()
    for wb_id in ['wm-ipp-base', 'wm-ipp']:
        wb = soup.find(id=wb_id)
        if wb:
            wb.decompose()
    
    # Title extraction - multiple strategies
    title = ''
    
    # Strategy 1: Look for main headline patterns
    # TOI uses class="mainHead" or class="Head"
    for el in soup.find_all(class_=re.compile(r'(mainHead|Head|headline|articleHeadline|storyHeadline)', re.I)):
        t = el.get_text(strip=True)
        if 10 < len(t) < 500:
            title = t
            break
    
    # Strategy 2: Look for large font tags
    if not title:
        for font in soup.find_all('font', size=True):
            if font.get('size') in ['4', '5', '6', '+1', '+2', '+3']:
                t = font.get_text(strip=True)
                if 10 < len(t) < 500 and not any(skip in t.lower() for skip in ['search', 'login', 'register', 'subscribe']):
                    title = t
                    break
    
    # Strategy 3: Look for bold text that looks like a headline
    if not title:
        for b in soup.find_all('b'):
            t = b.get_text(strip=True)
            if 20 < len(t) < 200:
                # Check if it's near the top of the page
                parent = b.parent
                if parent and parent.name in ['td', 'div', 'font']:
                    title = t
                    break
    
    # Strategy 4: Look for specific TOI patterns
    if not title:
        # TOI often puts headline in a specific font combination
        for font in soup.find_all('font', face=True):
            face = font.get('face', '').lower()
            if 'arial' in face or 'helvetica' in face:
                t = font.get_text(strip=True)
                if 20 < len(t) < 300:
                    # Check if it's bold
                    if font.find('b') or font.find('strong'):
                        title = t
                        break
    
    # Strategy 5: Look for text that appears to be a headline
    if not title:
        for el in soup.find_all(['td', 'div']):
            t = el.get_text(strip=True)
            if 20 < len(t) < 200:
                # Check if it contains common headline patterns
                if any(kw in t.lower() for kw in ['india', 'pakistan', 'attack', 'earthquake', 'parliament', 'summit']):
                    title = t
                    break
    
    if not title:
        return None
    
    # Clean title
    title = re.sub(r'\s+', ' ', title).strip()
    title = re.sub(r'^(ENTERTAINMENT|SPORTS|WORLD|INDIA|BUSINESS|CRICKET):\s*', '', title, flags=re.I)
    
    if len(title) < 10:
        return None
    
    # Body extraction
    body = ''
    
    # Strategy 1: Look for article body classes
    for el in soup.find_all(class_=re.compile(r'(article|story|content|body|text)', re.I)):
        paras = el.find_all('p')
        if paras:
            body = '\n\n'.join(p.get_text(strip=True) for p in paras if p.get_text(strip=True))
            if len(body) > 100:
                break
    
    # Strategy 2: Look for font tags with specific attributes
    if len(body) < 100:
        for font in soup.find_all('font', size='2'):
            t = font.get_text(strip=True)
            if len(t) > 200:
                body = t
                break
    
    # Strategy 3: Look for text in table cells
    if len(body) < 100:
        for td in soup.find_all('td'):
            t = td.get_text(strip=True)
            if len(t) > 300:
                # Check if it looks like article content
                if any(kw in t.lower() for kw in ['said', 'according', 'reported', 'told']):
                    body = t
                    break
    
    # Strategy 4: Collect all substantial paragraphs
    if len(body) < 100:
        paras = soup.find_all('p')
        body = '\n\n'.join(p.get_text(strip=True) for p in paras if len(p.get_text(strip=True)) > 50)
    
    if len(body) < 100:
        return None
    
    # Clean body
    body = re.sub(r'\s+', ' ', body).strip()
    body = re.sub(r'(Click here|Subscribe|Sign up|Login|Register).*$', '', body, flags=re.I)
    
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
        return extract_article_old_style(resp.text, url, slug)
    except:
        return None

def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    existing = set(row[0] for row in conn.execute(
        'SELECT canonical_url FROM articles WHERE published_date LIKE "2001%"') if row[0])
    conn.close()
    print(f"Existing 2001 articles: {len(existing)}", flush=True)
    
    tasks = []
    with open(CDX_FILE) as f:
        for line in f:
            d = json.loads(line)
            url = d['url']
            if url not in existing:
                slug = d.get('outlet_slug', 'toi')
                tasks.append((url, d['ts'], slug))
    
    print(f"URLs to fetch: {len(tasks)}", flush=True)
    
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
            
            if (i + 1) % 100 == 0:
                print(f"  [{i+1}/{len(tasks)}] Added: {added}, Skipped: {skipped}, Errors: {errors}",
                      flush=True)
    
    print(f"\n{'='*50}", flush=True)
    print(f"COMPLETE: Added {added}, Skipped {skipped}, Errors {errors}", flush=True)

if __name__ == '__main__':
    main()
