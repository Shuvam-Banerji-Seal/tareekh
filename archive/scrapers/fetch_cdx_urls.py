"""Efficient article fetcher from saved CDX URLs."""
import json, time, re, sys, os
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

YEAR = int(sys.argv[1]) if len(sys.argv) > 1 else 2005
SHARD_ID = 9 if YEAR == 2005 else 10
URL_FILE = f"cdx_urls_{YEAR}.jsonl"
RATE_LIMIT = 2

session = requests.Session()
session.headers.update({'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36'})

DOMAIN_SLUG_MAP = {
    "timesofindia": "toi", "thehindu": "the_hindu", "indianexpress": "indian_express",
    "hindustantimes": "hindustan_times", "ndtv": "ndtv", "indiatoday": "india_today",
    "outlookindia": "outlook", "frontline": "frontline", "telegraphindia": "the_telegraph",
    "deccanherald": "deccan_herald", "tribuneindia": "the_tribune", "dnaindia": "dna",
    "sify": "sify", "rediff": "rediff", "newindianexpress": "new_indian_express",
    "dailypioneer": "daily_pioneer", "business-standard": "business_standard",
    "livemint": "livemint", "moneycontrol": "moneycontrol",
}

def get_slug(url):
    url_lower = url.lower()
    for d, s in DOMAIN_SLUG_MAP.items():
        if d in url_lower:
            return s
    return "unknown"

total_added = 0
total_skipped = 0
total_errors = 0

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

print(f"Processing {len(urls)} URLs for {YEAR}", flush=True)

for i, original_url in enumerate(urls):
    wayback_url = f"https://web.archive.org/web/{YEAR}/{original_url}"
    
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(wayback_url, timeout=30)
        if resp.status_code != 200:
            total_errors += 1
            continue
        
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                    include_links=False, url=original_url)
        
        if not body or len(body) < 100:
            total_skipped += 1
            continue
        
        meta = extract_metadata(resp.text, default_url=original_url)
        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        date = meta.date if meta and meta.date else f"{YEAR}-01-01"
        
        if isinstance(date, str) and len(date) >= 4:
            if not date.startswith(str(YEAR)):
                url_date = re.search(rf'/{YEAR}[-/](\d{{2}})[-/](\d{{2}})', original_url)
                if url_date:
                    date = f"{YEAR}-{url_date.group(1)}-{url_date.group(2)}"
                else:
                    date = f"{YEAR}-01-01"
        
        article = {
            "canonical_url": original_url,
            "title": title,
            "body_text": body,
            "published_date": date,
            "outlet_slug": get_slug(original_url),
            "source_type": "wayback",
            "author": author,
        }
        
        enqueue_to_shard(article, SHARD_ID)
        total_added += 1
        
        if total_added % 10 == 0:
            print(f"[{i+1}/{len(urls)}] {total_added} added, {total_skipped} skipped, {total_errors} errors", flush=True)
    
    except requests.exceptions.Timeout:
        total_errors += 1
    except Exception as e:
        total_errors += 1

print(f"\nDone for {YEAR}: {total_added} added, {total_skipped} skipped, {total_errors} errors", flush=True)
