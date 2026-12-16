"""Efficient 2021 scraper - fetches from TOI/ET sitemaps + other outlets."""
import json, time, re, sys, os
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

YEAR = 2021
SHARD_ID = 25
RATE_LIMIT = 2
TARGET_ARTICLES = 1500

session = requests.Session()
session.headers.update({
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
})

# Key event keywords for prioritization
KEYWORDS = [
    'covid', 'corona', 'pandemic', 'vaccine', 'lockdown', 'wave',
    'farmer', 'protest', 'kisan', 'tractor', 'singhu', 'tikri',
    'bengal', 'west-bengal', 'election', 'tmc', 'mamata', 'bjp',
    'pegasus', 'spyware', 'surveillance', 'snoop',
    'delhi', 'mumbai', 'modi', 'rahul', 'shah',
    'economy', 'gdp', 'inflation', 'market', 'stock',
    'china', 'border', 'ladakh', 'galwan',
    'olympics', 'tokyo', 'neeraj', 'chopra',
    'oxygen', 'hospital', 'death', 'cases',
    'farm-laws', 'msp', 'agriculture',
    'uttarakhand', 'flood', 'disaster',
    'afghanistan', 'taliban',
]

def get_slug(url):
    url_lower = url.lower()
    if 'timesofindia' in url_lower or 'indiatimes.com' in url_lower:
        return 'toi'
    if 'economictimes' in url_lower:
        return 'economic_times'
    if 'thehindu' in url_lower:
        return 'the_hindu'
    if 'indianexpress' in url_lower:
        return 'indian_express'
    if 'hindustantimes' in url_lower:
        return 'hindustan_times'
    if 'ndtv' in url_lower:
        return 'ndtv'
    if 'outlook' in url_lower:
        return 'outlook'
    if 'indiatoday' in url_lower:
        return 'india_today'
    if 'deccanherald' in url_lower:
        return 'deccan_herald'
    if 'tribuneindia' in url_lower:
        return 'the_tribune'
    if 'livemint' in url_lower:
        return 'livemint'
    if 'moneycontrol' in url_lower:
        return 'moneycontrol'
    if 'theprint' in url_lower:
        return 'the_print'
    if 'thequint' in url_lower:
        return 'the_quint'
    if 'altnews' in url_lower:
        return 'alt_news'
    if 'firstpost' in url_lower:
        return 'firstpost'
    if 'scroll' in url_lower:
        return 'scroll'
    if 'thewire' in url_lower:
        return 'the_wire'
    if 'countercurrents' in url_lower:
        return 'countercurrents'
    if 'rediff' in url_lower:
        return 'rediff'
    return 'unknown'

def extract_date_from_url(url):
    patterns = [
        rf'/{YEAR}[-/](\d{{2}})[-/](\d{{2}})',
        rf'/{YEAR}[-/](\d{{2}})',
    ]
    for pat in patterns:
        m = re.search(pat, url)
        if m:
            groups = m.groups()
            if len(groups) == 2:
                return f"{YEAR}-{groups[0]}-{groups[1]}"
            elif len(groups) == 1:
                return f"{YEAR}-{groups[0]}-01"
    return f"{YEAR}-01-01"

def url_score(url):
    """Score URL by relevance to key 2021 events."""
    url_lower = url.lower()
    score = 0
    for kw in KEYWORDS:
        if kw in url_lower:
            score += 10
    # Boost news sections
    for section in ['/india/', '/world/', '/politics/', '/business/', '/elections/']:
        if section in url_lower:
            score += 5
    # Penalize entertainment/TV
    for skip in ['/tv/', '/entertainment/', '/bollywood/', '/movies/']:
        if skip in url_lower:
            score -= 5
    return score

def fetch_sitemap_urls(url, max_urls=500):
    try:
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            return []
        urls = re.findall(r'<loc>(.*?)</loc>', resp.text)
        return urls[:max_urls]
    except:
        return []

def fetch_article(url, slug=None):
    try:
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < 100:
            return None
        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        date = meta.date if meta and meta.date else ""
        if isinstance(date, str) and len(date) >= 4 and date.startswith(str(YEAR)):
            pass
        else:
            date = extract_date_from_url(url)
        if not slug:
            slug = get_slug(url)
        return {
            "canonical_url": url,
            "title": title,
            "body_text": body[:50000],
            "published_date": date,
            "outlet_slug": slug,
            "source_type": "direct_scrape",
            "author": author,
        }
    except:
        return None

def collect_toi_urls():
    """Get URLs from TOI sitemaps - 1st of each month."""
    print("Collecting TOI URLs...", flush=True)
    all_urls = []
    months = ['January','February','March','April','May','June','July','August','September','October','November','December']
    for month in months:
        url = f"https://timesofindia.indiatimes.com/staticsitemap/toi/news/{YEAR}-{month}-1.xml"
        urls = fetch_sitemap_urls(url, max_urls=10000)
        if urls:
            all_urls.extend(urls)
            print(f"  {month}: {len(urls)} URLs", flush=True)
        time.sleep(1)
    # Sort by relevance
    all_urls.sort(key=url_score, reverse=True)
    print(f"  TOI total: {len(all_urls)} URLs", flush=True)
    return all_urls

def collect_et_urls():
    """Get URLs from ET sitemaps."""
    print("Collecting ET URLs...", flush=True)
    all_urls = []
    months = ['January','February','March','April','May','June','July','August','September','October','November','December']
    for month in months:
        url = f"https://economictimes.indiatimes.com/etstatic/sitemaps/et/news/{YEAR}-{month}-1.xml"
        urls = fetch_sitemap_urls(url, max_urls=5000)
        if urls:
            all_urls.extend(urls)
            print(f"  {month}: {len(urls)} URLs", flush=True)
        time.sleep(1)
    all_urls.sort(key=url_score, reverse=True)
    print(f"  ET total: {len(all_urls)} URLs", flush=True)
    return all_urls

def collect_ndtv_urls():
    """Get URLs from NDTV sitemaps."""
    print("Collecting NDTV URLs...", flush=True)
    all_urls = []
    for month in range(1, 13):
        url = f"https://www.ndtv.com/sitemap.xml?yyyy={YEAR}&mm={month}&sitename=ndtv-news&category="
        urls = fetch_sitemap_urls(url, max_urls=500)
        clean = [u.replace('<![CDATA[','').replace(']]>','').strip() for u in urls]
        all_urls.extend(clean)
        print(f"  Month {month}: {len(clean)} URLs", flush=True)
        time.sleep(1)
    print(f"  NDTV total: {len(all_urls)} URLs", flush=True)
    return all_urls

def collect_other_urls():
    """Get URLs from other outlets."""
    print("Collecting other outlet URLs...", flush=True)
    all_urls = []
    
    other_sitemaps = [
        ("the_hindu", "https://www.thehindu.com/sitemap/googlenews/all/all.xml"),
        ("the_hindu", "https://www.thehindu.com/sitemap/update/all.xml"),
        ("indian_express", "https://indianexpress.com/news-sitemap.xml"),
        ("hindustan_times", "https://www.hindustantimes.com/sitemap/news.xml"),
        ("scroll", "https://scroll.in/sitemap/sitemap.xml"),
        ("scroll", "https://scroll.in/sitemap/news-sitemap.xml"),
        ("the_print", "https://theprint.in/googlenews.xml"),
        ("alt_news", "https://www.altnews.in/sitemap_index.xml"),
        ("firstpost", "https://www.firstpost.com/commonfeeds/v1/mfp/sitemap/google-news.xml"),
        ("deccan_herald", "https://www.deccanherald.com/news_sitemap.xml"),
        ("the_tribune", "https://www.tribuneindia.com/sitemap.xml"),
        ("outlook", "https://www.outlookindia.com/oisitemap-news.xml"),
        ("india_today", "https://www.indiatoday.in/news-it-sitemap.xml"),
        ("livemint", "https://www.livemint.com/lm-section/sitemap.xml"),
        ("moneycontrol", "https://www.moneycontrol.com/news/news-sitemap.xml"),
        ("the_quint", "https://www.thequint.com/sitemap/sitemap.xml"),
        ("rediff", "https://www.rediff.com/newssitemap.xml"),
    ]
    
    for slug, url in other_sitemaps:
        urls = fetch_sitemap_urls(url, max_urls=300)
        urls_2021 = [u for u in urls if f'/{YEAR}/' in u or str(YEAR) in u]
        for u in urls_2021:
            all_urls.append((slug, u))
        print(f"  {slug}: {len(urls_2021)} URLs", flush=True)
        time.sleep(1)
    
    print(f"  Other total: {len(all_urls)} URLs", flush=True)
    return all_urls

# ==================== MAIN ====================
if __name__ == "__main__":
    print(f"=== 2021 Targeted Scraper ===", flush=True)
    print(f"Target: {TARGET_ARTICLES} articles", flush=True)
    
    total_added = 0
    
    # Phase 1: TOI (highest volume)
    toi_urls = collect_toi_urls()
    print(f"\n--- Processing TOI (top {min(500, len(toi_urls))} by relevance) ---", flush=True)
    for url in toi_urls[:500]:
        if total_added >= TARGET_ARTICLES:
            break
        article = fetch_article(url, "toi")
        if article:
            enqueue_to_shard(article, SHARD_ID)
            total_added += 1
            if total_added % 25 == 0:
                print(f"  Progress: {total_added}/{TARGET_ARTICLES}", flush=True)
        time.sleep(RATE_LIMIT)
    print(f"  TOI added: {total_added}", flush=True)
    
    # Phase 2: ET (business focus)
    if total_added < TARGET_ARTICLES:
        et_urls = collect_et_urls()
        print(f"\n--- Processing ET (top {min(200, len(et_urls))}) ---", flush=True)
        et_added = 0
        for url in et_urls[:200]:
            if total_added >= TARGET_ARTICLES:
                break
            article = fetch_article(url, "economic_times")
            if article:
                enqueue_to_shard(article, SHARD_ID)
                total_added += 1
                et_added += 1
                if total_added % 25 == 0:
                    print(f"  Progress: {total_added}/{TARGET_ARTICLES}", flush=True)
            time.sleep(RATE_LIMIT)
        print(f"  ET added: {et_added}", flush=True)
    
    # Phase 3: NDTV
    if total_added < TARGET_ARTICLES:
        ndtv_urls = collect_ndtv_urls()
        print(f"\n--- Processing NDTV ---", flush=True)
        ndtv_added = 0
        for url in ndtv_urls:
            if total_added >= TARGET_ARTICLES:
                break
            article = fetch_article(url, "ndtv")
            if article:
                enqueue_to_shard(article, SHARD_ID)
                total_added += 1
                ndtv_added += 1
                if total_added % 25 == 0:
                    print(f"  Progress: {total_added}/{TARGET_ARTICLES}", flush=True)
            time.sleep(RATE_LIMIT)
        print(f"  NDTV added: {ndtv_added}", flush=True)
    
    # Phase 4: Other outlets
    if total_added < TARGET_ARTICLES:
        other_urls = collect_other_urls()
        print(f"\n--- Processing other outlets ---", flush=True)
        other_added = 0
        for slug, url in other_urls:
            if total_added >= TARGET_ARTICLES:
                break
            article = fetch_article(url, slug)
            if article:
                enqueue_to_shard(article, SHARD_ID)
                total_added += 1
                other_added += 1
                if total_added % 25 == 0:
                    print(f"  Progress: {total_added}/{TARGET_ARTICLES}", flush=True)
            time.sleep(RATE_LIMIT)
        print(f"  Other added: {other_added}", flush=True)
    
    print(f"\n{'='*50}", flush=True)
    print(f"=== FINAL: {total_added} articles enqueued ===", flush=True)
