"""Second pass - fill gaps in 2021 coverage. Focus on NDTV, The Hindu, IE, HT."""
import json, time, re, sys, os
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

YEAR = 2021
SHARD_ID = 25
RATE_LIMIT = 2
TARGET = 600

session = requests.Session()
session.headers.update({
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
})

def get_slug(url):
    url_lower = url.lower()
    if 'ndtv' in url_lower: return 'ndtv'
    if 'thehindu' in url_lower: return 'the_hindu'
    if 'indianexpress' in url_lower: return 'indian_express'
    if 'hindustantimes' in url_lower: return 'hindustan_times'
    if 'scroll' in url_lower: return 'scroll'
    if 'thewire' in url_lower: return 'the_wire'
    if 'thequint' in url_lower: return 'the_quint'
    if 'theprint' in url_lower: return 'the_print'
    if 'firstpost' in url_lower: return 'firstpost'
    if 'deccanherald' in url_lower: return 'deccan_herald'
    if 'tribuneindia' in url_lower: return 'the_tribune'
    if 'outlook' in url_lower: return 'outlook'
    if 'indiatoday' in url_lower: return 'india_today'
    if 'livemint' in url_lower: return 'livemint'
    if 'moneycontrol' in url_lower: return 'moneycontrol'
    if 'altnews' in url_lower: return 'alt_news'
    if 'rediff' in url_lower: return 'rediff'
    if 'timesofindia' in url_lower: return 'toi'
    if 'economictimes' in url_lower: return 'economic_times'
    if 'countercurrents' in url_lower: return 'countercurrents'
    return 'unknown'

def extract_date(url):
    for pat in [rf'/{YEAR}[-/](\d{{2}})[-/](\d{{2}})', rf'/{YEAR}[-/](\d{{2}})']:
        m = re.search(pat, url)
        if m:
            g = m.groups()
            if len(g) == 2: return f"{YEAR}-{g[0]}-{g[1]}"
            return f"{YEAR}-{g[0]}-01"
    return f"{YEAR}-01-01"

def fetch_sitemap(url, max_urls=500):
    try:
        resp = session.get(url, timeout=30)
        if resp.status_code != 200: return []
        return re.findall(r'<loc>(.*?)</loc>', resp.text)[:max_urls]
    except:
        return []

def fetch_article(url, slug=None):
    try:
        resp = session.get(url, timeout=30)
        if resp.status_code != 200: return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < 100: return None
        meta = extract_metadata(resp.text, default_url=url)
        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        date = meta.date if meta and meta.date and str(YEAR) in str(meta.date) else extract_date(url)
        if not slug: slug = get_slug(url)
        return {
            "canonical_url": url, "title": title, "body_text": body[:50000],
            "published_date": date, "outlet_slug": slug, "source_type": "direct_scrape", "author": author,
        }
    except:
        return None

total_added = 0

# NDTV - try more month/category combos
print("=== NDTV ===", flush=True)
ndtv_categories = ["india", "world", "business", "cities", "sports", "science", "south"]
for cat in ndtv_categories:
    for month in range(1, 13):
        url = f"https://www.ndtv.com/sitemap.xml?yyyy={YEAR}&mm={month}&sitename=ndtv-news&category={cat}"
        urls = fetch_sitemap(url, max_urls=200)
        clean = [u.replace('<![CDATA[','').replace(']]>','').strip() for u in urls]
        for u in clean[:15]:
            if total_added >= TARGET: break
            article = fetch_article(u, "ndtv")
            if article:
                enqueue_to_shard(article, SHARD_ID)
                total_added += 1
                if total_added % 25 == 0:
                    print(f"  Progress: {total_added}", flush=True)
            time.sleep(RATE_LIMIT)
    if total_added >= TARGET: break
print(f"  NDTV done: {total_added}", flush=True)

# The Hindu - try different section sitemaps
if total_added < TARGET:
    print("\n=== The Hindu ===", flush=True)
    hindu_sections = ["news/national", "news/international", "business", "sport", "opinion", "sci-tech"]
    for section in hindu_sections:
        for month in range(1, 13):
            url = f"https://www.thehindu.com/sitemap/{YEAR}/{month:02d}/{section.replace('/', '-')}.xml"
            urls = fetch_sitemap(url, max_urls=100)
            for u in urls[:10]:
                if total_added >= TARGET: break
                article = fetch_article(u, "the_hindu")
                if article:
                    enqueue_to_shard(article, SHARD_ID)
                    total_added += 1
                time.sleep(RATE_LIMIT)
        if total_added >= TARGET: break
    print(f"  Hindu done: {total_added}", flush=True)

# Indian Express - try category sitemaps
if total_added < TARGET:
    print("\n=== Indian Express ===", flush=True)
    ie_sections = ["article/india", "article/politics", "article/business", "article/explained"]
    for section in ie_sections:
        for month in range(1, 13):
            url = f"https://indianexpress.com/sitemap/{YEAR}/{month:02d}/sitemap.xml"
            urls = fetch_sitemap(url, max_urls=100)
            for u in urls[:10]:
                if total_added >= TARGET: break
                article = fetch_article(u, "indian_express")
                if article:
                    enqueue_to_shard(article, SHARD_ID)
                    total_added += 1
                time.sleep(RATE_LIMIT)
        if total_added >= TARGET: break
    print(f"  IE done: {total_added}", flush=True)

# HT
if total_added < TARGET:
    print("\n=== HT ===", flush=True)
    for month in range(1, 13):
        url = f"https://www.hindustantimes.com/sitemap/{YEAR}/{month:02d}/sitemap.xml"
        urls = fetch_sitemap(url, max_urls=100)
        for u in urls[:10]:
            if total_added >= TARGET: break
            article = fetch_article(u, "hindustan_times")
            if article:
                enqueue_to_shard(article, SHARD_ID)
                total_added += 1
            time.sleep(RATE_LIMIT)
    print(f"  HT done: {total_added}", flush=True)

# Scroll
if total_added < TARGET:
    print("\n=== Scroll ===", flush=True)
    for month in range(1, 13):
        url = f"https://scroll.in/sitemap/{YEAR}/{month:02d}/sitemap.xml"
        urls = fetch_sitemap(url, max_urls=100)
        for u in urls[:10]:
            if total_added >= TARGET: break
            article = fetch_article(u, "scroll")
            if article:
                enqueue_to_shard(article, SHARD_ID)
                total_added += 1
            time.sleep(RATE_LIMIT)
    print(f"  Scroll done: {total_added}", flush=True)

# The Wire
if total_added < TARGET:
    print("\n=== The Wire ===", flush=True)
    for month in range(1, 13):
        url = f"https://thewire.in/sitemap/{YEAR}/{month:02d}/sitemap.xml"
        urls = fetch_sitemap(url, max_urls=100)
        for u in urls[:10]:
            if total_added >= TARGET: break
            article = fetch_article(u, "the_wire")
            if article:
                enqueue_to_shard(article, SHARD_ID)
                total_added += 1
            time.sleep(RATE_LIMIT)
    print(f"  Wire done: {total_added}", flush=True)

# Countercurrents - direct pagination
if total_added < TARGET:
    print("\n=== Countercurrents ===", flush=True)
    for page in range(1, 30):
        url = f"https://countercurrents.org/{YEAR}/{page}"
        try:
            resp = session.get(url, timeout=20)
            if resp.status_code != 200: break
            links = re.findall(r'href="(https://countercurrents\.org/\d{4}/\d{2}/[^"]+)"', resp.text)
            links = list(set([l for l in links if f'/{YEAR}/' in l]))
            for l in links[:5]:
                if total_added >= TARGET: break
                article = fetch_article(l, "countercurrents")
                if article:
                    enqueue_to_shard(article, SHARD_ID)
                    total_added += 1
                time.sleep(RATE_LIMIT)
        except: pass
        if total_added >= TARGET: break
    print(f"  CC done: {total_added}", flush=True)

print(f"\n=== FINAL: {total_added} articles enqueued ===", flush=True)
