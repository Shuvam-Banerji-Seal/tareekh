"""Fetch and enqueue articles from 2021 CDX URLs."""
import json, time, re, sys, os
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

YEAR = 2021
SHARD_ID = 25
URL_FILE = "cdx_urls_2021.jsonl"
RATE_LIMIT = 2
BATCH_LOG = 50

session = requests.Session()
session.headers.update({
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.5',
})

DOMAIN_SLUG_MAP = {
    "timesofindia.indiatimes.com": "toi",
    "www.thehindu.com": "the_hindu",
    "indianexpress.com": "indian_express",
    "www.hindustantimes.com": "hindustan_times",
    "ndtv.com": "ndtv",
    "rediff.com": "rediff",
    "www.outlookindia.com": "outlook",
    "indiatoday.in": "india_today",
    "www.deccanherald.com": "deccan_herald",
    "www.tribuneindia.com": "the_tribune",
    "economictimes.indiatimes.com": "economic_times",
    "www.livemint.com": "livemint",
    "www.moneycontrol.com": "moneycontrol",
    "theprint.in": "the_print",
    "www.thequint.com": "the_quint",
    "www.altnews.in": "alt_news",
    "www.firstpost.com": "firstpost",
    "scroll.in": "scroll",
    "thewire.in": "the_wire",
    "www.countercurrents.org": "countercurrents",
}

def get_slug(url):
    url_lower = url.lower()
    for domain, slug in DOMAIN_SLUG_MAP.items():
        if domain in url_lower:
            return slug
    # Fallback heuristics
    if "timesofindia" in url_lower or "indiatimes.com" in url_lower:
        return "toi"
    if "thehindu" in url_lower:
        return "the_hindu"
    if "indianexpress" in url_lower:
        return "indian_express"
    if "hindustantimes" in url_lower:
        return "hindustan_times"
    if "ndtv" in url_lower:
        return "ndtv"
    if "rediff" in url_lower:
        return "rediff"
    if "outlook" in url_lower:
        return "outlook"
    if "indiatoday" in url_lower:
        return "india_today"
    if "deccanherald" in url_lower:
        return "deccan_herald"
    if "tribuneindia" in url_lower:
        return "the_tribune"
    if "economictimes" in url_lower:
        return "economic_times"
    if "livemint" in url_lower:
        return "livemint"
    if "moneycontrol" in url_lower:
        return "moneycontrol"
    if "theprint" in url_lower:
        return "the_print"
    if "thequint" in url_lower:
        return "the_quint"
    if "altnews" in url_lower:
        return "alt_news"
    if "firstpost" in url_lower:
        return "firstpost"
    if "scroll" in url_lower:
        return "scroll"
    if "thewire" in url_lower:
        return "the_wire"
    if "countercurrents" in url_lower:
        return "countercurrents"
    return "unknown"

def extract_date_from_url(url, year):
    """Try to extract date from URL patterns."""
    # Common patterns: /2021/04/15/, /2021-04-15/, /2021/04/, /15-04-2021/
    patterns = [
        rf'/{year}[-/](\d{{2}})[-/](\d{{2}})',
        rf'/{year}[-/](\d{{2}})',
        rf'/(\d{{2}})[-/](\d{{2}})[-/]{year}',
    ]
    for pat in patterns:
        m = re.search(pat, url)
        if m:
            groups = m.groups()
            if len(groups) == 2 and len(groups[0]) == 2 and len(groups[1]) == 2:
                return f"{year}-{groups[0]}-{groups[1]}"
            elif len(groups) == 1:
                return f"{year}-{groups[0]}-01"
    return f"{year}-01-01"

def fetch_article(original_url):
    """Fetch article from Wayback Machine."""
    wayback_url = f"https://web.archive.org/web/{YEAR}/{original_url}"
    try:
        resp = session.get(wayback_url, timeout=45)
        if resp.status_code != 200:
            return None
        
        html = resp.text
        
        # Extract body
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=original_url)
        if not body or len(body) < 100:
            return None
        
        # Extract metadata
        meta = extract_metadata(html, default_url=original_url)
        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        date = meta.date if meta and meta.date else ""
        
        # Validate/fix date
        if isinstance(date, str) and len(date) >= 4:
            if not date.startswith(str(YEAR)):
                date = extract_date_from_url(original_url, YEAR)
        else:
            date = extract_date_from_url(original_url, YEAR)
        
        # Skip if title is too generic
        if title and len(title) < 10:
            title = ""
        
        return {
            "canonical_url": original_url,
            "title": title,
            "body_text": body,
            "published_date": date,
            "outlet_slug": get_slug(original_url),
            "source_type": "wayback",
            "author": author,
        }
    except requests.exceptions.Timeout:
        return None
    except Exception as e:
        return None

# Load URLs
if not os.path.exists(URL_FILE):
    print(f"No URL file: {URL_FILE}")
    sys.exit(1)

urls = []
with open(URL_FILE) as f:
    for line in f:
        try:
            d = json.loads(line.strip())
            urls.append(d["url"])
        except:
            pass

print(f"Loaded {len(urls)} URLs for {YEAR}", flush=True)

total_added = 0
total_skipped = 0
total_errors = 0

for i, original_url in enumerate(urls):
    article = fetch_article(original_url)
    
    if article:
        enqueue_to_shard(article, SHARD_ID)
        total_added += 1
    else:
        total_skipped += 1
    
    if (i + 1) % BATCH_LOG == 0:
        print(f"[{i+1}/{len(urls)}] Added: {total_added}, Skipped: {total_skipped}, Errors: {total_errors}", flush=True)
    
    time.sleep(RATE_LIMIT)

print(f"\n=== FINAL RESULT ===", flush=True)
print(f"Total URLs processed: {len(urls)}", flush=True)
print(f"Articles added: {total_added}", flush=True)
print(f"Skipped (too short/error): {total_skipped}", flush=True)
print(f"Errors: {total_errors}", flush=True)
