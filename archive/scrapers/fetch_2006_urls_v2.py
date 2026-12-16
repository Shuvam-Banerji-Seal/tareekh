"""Fetch more 2006 CDX URLs from The Hindu and other domains."""

import requests
import json
import time
import re

session = requests.Session()
session.headers.update({"User-Agent": "IndianNewsResearch/1.0"})

CDX_URL = "http://web.archive.org/cdx/search/cdx"


def fetch_cdx(url_pattern, from_date, to_date, limit=200):
    params = {
        "url": url_pattern,
        "output": "json",
        "from": from_date,
        "to": to_date,
        "limit": limit,
        "fl": "timestamp,original,statuscode",
        "filter": "statuscode:200",
        "collapse": "urlkey",
    }
    try:
        resp = session.get(CDX_URL, params=params, timeout=90)
        if resp.status_code != 200:
            print(f"  HTTP {resp.status_code}")
            return []
        data = resp.json()
        return [(r[0], r[1]) for r in data[1:]] if len(data) > 1 else []
    except Exception as e:
        print(f"  Error: {e}")
        return []


def is_article_url(url):
    skip = ["/photo", "/gallery", "/video", "/slideshow", "/topic/",
            "/tag/", "/login", "/subscribe", "/rss", "/feed",
            ".css", ".js", ".jpg", ".png", ".gif", ".ico", ".xml",
            "/print/", "/email/", "/share/", "/archiv", "/sitemap",
            "/search", "/contact", "/index.", "/default.", "hdline.htm",
            "/inassoci", "/ads/", "/promo/"]
    url_l = url.lower()
    return not any(s in url_l for s in skip)


all_urls = set()

# The Hindu - different month ranges
print("=== The Hindu ===")
for month_start, month_end in [
    ("20060101", "20060228"),
    ("20060301", "20060430"),
    ("20060501", "20060630"),
    ("20060701", "20060831"),
    ("20060901", "20061031"),
    ("20061101", "20061231"),
]:
    print(f"  {month_start} to {month_end}...")
    urls = fetch_cdx("www.thehindu.com/2006/*/stories/*", month_start, month_end, 200)
    article_urls = [(ts, url) for ts, url in urls if is_article_url(url)]
    print(f"  Found {len(article_urls)} article URLs")
    all_urls.update(article_urls)
    time.sleep(2)

# Try other domains
print("\n=== Other domains ===")
other_patterns = {
    "www.rediff.com/news/*": "Rediff News",
    "www.rediff.com/*2006*": "Rediff 2006",
    "www.ndtv.com/news/*": "NDTV",
    "www.hindustantimes.com/news/*": "HT News",
    "www.outlookindia.com/*": "Outlook",
    "www.indianexpress.com/*": "Indian Express",
    "timesofindia.indiatimes.com/*": "TOI",
    "www.deccanherald.com/*": "Deccan Herald",
    "www.tribuneindia.com/*": "Tribune",
    "indiatoday.intoday.in/*": "India Today",
}

for pattern, name in other_patterns.items():
    print(f"  {name} ({pattern})...")
    urls = fetch_cdx(pattern, "20060101", "20061231", 150)
    article_urls = [(ts, url) for ts, url in urls if is_article_url(url)]
    print(f"  Found {len(article_urls)} article URLs")
    all_urls.update(article_urls)
    time.sleep(3)

# Event-based searches
print("\n=== Event-based searches ===")
event_queries = [
    "mumbai+bombings+2006",
    "mumbai+train+blast+2006",
    "india+nuclear+deal+2006",
    "rajiv+gandhi+verdict+2006",
    "india+elections+2006",
    "india+economy+2006",
    "manmohan+singh+2006",
    "sonia+gandhi+2006",
    "india+cricket+2006",
    "delhi+bombing+2006",
    "india+supreme+court+2006",
    "kashmir+2006",
    "india+pakistan+2006",
    "india+budget+2006",
    "gujarat+2006",
    "bihar+elections+2006",
    "up+elections+2006",
    "india+inflation+2006",
    "india+parliament+2006",
    "hyderabad+bombing+2006",
    "varanasi+bombing+2006",
    "india+tech+2006",
    "india+politics+2006",
    "mumbai+rains+2006",
]

for query in event_queries:
    print(f"  Searching: {query}...")
    # Search across Indian news domains
    for domain_filter in ["rediff.com", "ndtv.com", "hindustantimes.com", "outlookindia.com", "deccanherald.com"]:
        pattern = f"*{domain_filter}*{query}*"
        urls = fetch_cdx(pattern, "20060101", "20061231", 20)
        article_urls = [(ts, url) for ts, url in urls if is_article_url(url)]
        all_urls.update(article_urls)
    time.sleep(2)

print(f"\n{'='*60}")
print(f"TOTAL UNIQUE URLS: {len(all_urls)}")
print(f"{'='*60}")

# Save to file
url_list = sorted(list(all_urls))
with open("/home/shuvam/codes/indian_news/data/2006_cdx_urls_v2.json", "w") as f:
    json.dump(url_list, f, indent=2)

print(f"Saved to data/2006_cdx_urls_v2.json")

# Domain breakdown
from collections import Counter
from urllib.parse import urlparse
domain_counts = Counter()
for _, url in url_list:
    domain = urlparse(url).netloc.replace(":80", "")
    domain_counts[domain] += 1

print("\nDomain breakdown:")
for domain, count in domain_counts.most_common():
    print(f"  {domain}: {count}")
