"""Collect CDX URLs for 2021 from all major Indian news domains."""
import json, time, requests, sys

CDX_API = "http://web.archive.org/cdx/search/cdx"
YEAR = "2021"
OUTPUT = f"cdx_urls_{YEAR}.jsonl"

# All target domains
DOMAINS = [
    "timesofindia.indiatimes.com",
    "www.thehindu.com",
    "indianexpress.com",
    "www.hindustantimes.com",
    "ndtv.com",
    "rediff.com",
    "www.outlookindia.com",
    "indiatoday.in",
    "www.deccanherald.com",
    "www.tribuneindia.com",
    "economictimes.indiatimes.com",
    "www.livemint.com",
    "www.moneycontrol.com",
    "theprint.in",
    "www.thequint.com",
    "www.altnews.in",
    "www.firstpost.com",
    "scroll.in",
    "theWire.in",
    "www.countercurrents.org",
]

# URL patterns to prioritize (article-like paths)
ARTICLE_PATTERNS = [
    "/news/", "/article/", "/story/", "/india/", "/world/", "/politics/",
    "/business/", "/economy/", "/sports/", "/cricket/", "/opinion/",
    "/editorial/", "/column/", "/blog/", "/features/", "/interview/",
    "/analysis/", "/exposed/", "/investigation/", "/report/",
    "/covid", "/coronavirus", "/farmers", "/pegasus", "/election",
    "/bengal", "/west-bengal", "/delhi", "/mumbai",
    "/technology/", "/science/", "/health/", "/environment/",
    "/society/", "/culture/", "/education/", "/legal/",
    "/market", "/stock", "/finance",
]

session = requests.Session()
session.headers.update({'User-Agent': 'Mozilla/5.0 (compatible; research-bot)'})

seen_urls = set()
total_urls = 0

def is_article_url(url):
    """Check if URL looks like an article (not index/tag page)."""
    url_lower = url.lower()
    # Skip obvious non-article URLs
    skip_patterns = [
        "/tag/", "/category/", "/author/", "/page/", "/sitemap",
        "/feed", "/rss", "/wp-json", "/wp-admin", "/wp-content",
        "/cdn-cgi", "/login", "/signup", "/subscribe", "/newsletter",
        "/trending", "/latest", "/videos/", "/photos/", "/gallery/",
        "/live-tv", "/tv/", "/radio/", "/podcast/",
        ".css", ".js", ".png", ".jpg", ".gif", ".svg", ".ico",
        "/amp/", "/amp?", "?amp", "?page=", "?p=",
    ]
    for p in skip_patterns:
        if p in url_lower:
            return False
    # Must have some path depth (not just domain)
    parts = url.split("/")
    if len(parts) < 5:
        return False
    return True

def query_cdx(domain, limit=500):
    """Query CDX API for a domain."""
    params = {
        "url": f"{domain}/*",
        "output": "json",
        "from": f"{YEAR}0101",
        "to": f"{YEAR}1231",
        "filter": "statuscode:200",
        "limit": limit,
        "collapse": "urlkey",
    }
    try:
        resp = session.get(CDX_API, params=params, timeout=60)
        if resp.status_code != 200:
            print(f"  CDX error for {domain}: HTTP {resp.status_code}", flush=True)
            return []
        data = resp.json()
        if not data or len(data) < 2:
            return []
        # First row is header: ["urlkey", "timestamp", "original", "mimetype", "statuscode", "digest", "length"]
        urls = []
        for row in data[1:]:
            if len(row) >= 3:
                original = row[2]
                if is_article_url(original):
                    urls.append(original)
        return urls
    except Exception as e:
        print(f"  CDX error for {domain}: {e}", flush=True)
        return []

print(f"Collecting CDX URLs for {YEAR}...", flush=True)

all_urls = []
for domain in DOMAINS:
    print(f"  Querying {domain}...", flush=True)
    urls = query_cdx(domain, limit=500)
    new_count = 0
    for url in urls:
        if url not in seen_urls:
            seen_urls.add(url)
            all_urls.append({"url": url, "domain": domain})
            new_count += 1
    print(f"    Found {len(urls)} URLs, {new_count} new", flush=True)
    time.sleep(1)

# Save to file
with open(OUTPUT, "w") as f:
    for item in all_urls:
        f.write(json.dumps(item) + "\n")

print(f"\nTotal unique URLs saved: {len(all_urls)}", flush=True)
print(f"Saved to {OUTPUT}", flush=True)

# Stats by domain
from collections import Counter
domain_counts = Counter(item["domain"] for item in all_urls)
print("\nBy domain:", flush=True)
for domain, count in domain_counts.most_common():
    print(f"  {domain}: {count}", flush=True)
