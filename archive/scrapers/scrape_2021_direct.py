"""Scrape 2021 articles directly from news site archives and sitemaps."""
import json, time, re, sys, os, gzip
import requests
from datetime import datetime
from xml.etree import ElementTree as ET
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

YEAR = 2021
SHARD_ID = 25
RATE_LIMIT = 2

session = requests.Session()
session.headers.update({
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
})

# Map domains to slugs
DOMAIN_SLUG = {
    "thehindu.com": "the_hindu",
    "indianexpress.com": "indian_express",
    "hindustantimes.com": "hindustan_times",
    "ndtv.com": "ndtv",
    "outlookindia.com": "outlook",
    "deccanherald.com": "deccan_herald",
    "tribuneindia.com": "the_tribune",
    "livemint.com": "livemint",
    "theprint.in": "the_print",
    "thequint.com": "the_quint",
    "altnews.in": "alt_news",
    "firstpost.com": "firstpost",
    "scroll.in": "scroll",
    "thewire.in": "the_wire",
    "timesofindia.indiatimes.com": "toi",
    "economictimes.indiatimes.com": "economic_times",
    "moneycontrol.com": "moneycontrol",
    "indiatoday.in": "india_today",
    "rediff.com": "rediff",
    "countercurrents.org": "countercurrents",
}

def get_slug(url):
    for domain, slug in DOMAIN_SLUG.items():
        if domain in url.lower():
            return slug
    return "unknown"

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

def fetch_and_enqueue(url, slug=None):
    """Fetch a URL and enqueue if valid."""
    try:
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            return False
        
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < 100:
            return False
        
        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        date = meta.date if meta and meta.date else ""
        
        if isinstance(date, str) and len(date) >= 4:
            if not date.startswith(str(YEAR)):
                date = extract_date_from_url(url)
        else:
            date = extract_date_from_url(url)
        
        if not slug:
            slug = get_slug(url)
        
        article = {
            "canonical_url": url,
            "title": title,
            "body_text": body,
            "published_date": date,
            "outlet_slug": slug,
            "source_type": "direct_scrape",
            "author": author,
        }
        enqueue_to_shard(article, SHARD_ID)
        return True
    except:
        return False

def get_sitemap_urls(sitemap_url, max_urls=200):
    """Parse sitemap XML and extract article URLs."""
    try:
        resp = session.get(sitemap_url, timeout=30)
        if resp.status_code != 200:
            return []
        
        content = resp.text
        # Handle gzipped content
        if sitemap_url.endswith('.gz'):
            content = gzip.decompress(resp.content).decode('utf-8')
        
        # Extract URLs using regex (faster than XML parsing for large sitemaps)
        urls = re.findall(r'<loc>(.*?)</loc>', content)
        
        # Filter for 2021 URLs
        urls_2021 = [u for u in urls if f'/{YEAR}/' in u or f'/{YEAR}-' in u]
        return urls_2021[:max_urls]
    except Exception as e:
        return []

def scrape_google_news_rss(query, max_articles=50):
    """Scrape from Google News RSS."""
    rss_url = f"https://news.google.com/rss/search?q={query}+after:2021-01-01+before:2021-12-31&hl=en-IN&gl=IN&ceid=IN:en"
    try:
        resp = session.get(rss_url, timeout=30)
        if resp.status_code != 200:
            return []
        
        # Parse RSS
        urls = re.findall(r'<link>(.*?)</link>', resp.text)
        return urls[1:max_articles+1]  # Skip first link (feed URL)
    except:
        return []

# ========== STRATEGY 1: NDTV Sitemaps ==========
def scrape_ndtv_sitemaps():
    """Scrape NDTV 2021 articles from sitemaps."""
    print("\n=== NDTV Sitemaps ===", flush=True)
    added = 0
    
    # Try year-specific sitemaps
    sitemap_urls = [
        f"https://www.ndtv.com/sitemap-news-{YEAR}.xml",
        f"https://www.ndtv.com/sitemap-{YEAR}.xml",
        f"https://www.ndtv.com/sitemap/sitemap-{YEAR}.xml",
    ]
    
    for sitemap_url in sitemap_urls:
        urls = get_sitemap_urls(sitemap_url)
        if urls:
            print(f"  Found {len(urls)} URLs from {sitemap_url}", flush=True)
            for url in urls:
                if fetch_and_enqueue(url, "ndtv"):
                    added += 1
                    if added % 10 == 0:
                        print(f"    NDTV: {added} added", flush=True)
                time.sleep(RATE_LIMIT)
    
    # Try section sitemaps
    sections = ["india", "world", "business", "sports", "science", "cities"]
    for section in sections:
        sitemap_url = f"https://www.ndtv.com/{section}/sitemap-{YEAR}.xml"
        urls = get_sitemap_urls(sitemap_url)
        if urls:
            print(f"  Found {len(urls)} URLs from {section} sitemap", flush=True)
            for url in urls:
                if fetch_and_enqueue(url, "ndtv"):
                    added += 1
                time.sleep(RATE_LIMIT)
    
    print(f"  NDTV total: {added}", flush=True)
    return added

# ========== STRATEGY 2: The Hindu Archives ==========
def scrape_the_hindu_archives():
    """Scrape The Hindu 2021 articles."""
    print("\n=== The Hindu Archives ===", flush=True)
    added = 0
    
    # The Hindu has good archive pages
    sections = [
        f"https://www.thehindu.com/news/national/?page=1",
        f"https://www.thehindu.com/news/international/?page=1",
        f"https://www.thehindu.com/business/?page=1",
        f"https://www.thehindu.com/sport/?page=1",
        f"https://www.thehindu.com/opinion/?page=1",
    ]
    
    # Try sitemap first
    sitemap_urls = [
        "https://www.thehindu.com/sitemap-2021-01.xml",
        "https://www.thehindu.com/sitemap-2021-02.xml",
        "https://www.thehindu.com/sitemap-2021-03.xml",
        "https://www.thehindu.com/sitemap-2021-04.xml",
        "https://www.thehindu.com/sitemap-2021-05.xml",
        "https://www.thehindu.com/sitemap-2021-06.xml",
        "https://www.thehindu.com/sitemap-2021-07.xml",
        "https://www.thehindu.com/sitemap-2021-08.xml",
        "https://www.thehindu.com/sitemap-2021-09.xml",
        "https://www.thehindu.com/sitemap-2021-10.xml",
        "https://www.thehindu.com/sitemap-2021-11.xml",
        "https://www.thehindu.com/sitemap-2021-12.xml",
    ]
    
    for sitemap_url in sitemap_urls:
        urls = get_sitemap_urls(sitemap_url)
        if urls:
            print(f"  Found {len(urls)} URLs", flush=True)
            for url in urls[:30]:  # Limit per month
                if fetch_and_enqueue(url, "the_hindu"):
                    added += 1
                    if added % 10 == 0:
                        print(f"    The Hindu: {added} added", flush=True)
                time.sleep(RATE_LIMIT)
    
    print(f"  The Hindu total: {added}", flush=True)
    return added

# ========== STRATEGY 3: Indian Express Archives ==========
def scrape_indian_express():
    """Scrape Indian Express 2021 articles."""
    print("\n=== Indian Express Archives ===", flush=True)
    added = 0
    
    months = range(1, 13)
    for month in months:
        month_str = f"{month:02d}"
        sitemap_urls = [
            f"https://indianexpress.com/sitemap/{YEAR}/{month_str}/sitemap.xml",
            f"https://indianexpress.com/sitemap-{YEAR}-{month_str}.xml",
        ]
        for sitemap_url in sitemap_urls:
            urls = get_sitemap_urls(sitemap_url)
            if urls:
                print(f"  Found {len(urls)} URLs for month {month}", flush=True)
                for url in urls[:25]:
                    if fetch_and_enqueue(url, "indian_express"):
                        added += 1
                    time.sleep(RATE_LIMIT)
    
    print(f"  Indian Express total: {added}", flush=True)
    return added

# ========== STRATEGY 4: Hindustan Times Archives ==========
def scrape_ht_archives():
    """Scrape HT 2021 articles."""
    print("\n=== HT Archives ===", flush=True)
    added = 0
    
    # HT sitemaps
    for month in range(1, 13):
        month_str = f"{month:02d}"
        sitemap_url = f"https://www.hindustantimes.com/sitemap/{YEAR}/{month_str}/sitemap.xml"
        urls = get_sitemap_urls(sitemap_url)
        if urls:
            print(f"  Found {len(urls)} URLs for month {month}", flush=True)
            for url in urls[:25]:
                if fetch_and_enqueue(url, "hindustan_times"):
                    added += 1
                time.sleep(RATE_LIMIT)
    
    print(f"  HT total: {added}", flush=True)
    return added

# ========== STRATEGY 5: The Quint ==========
def scrape_quint():
    """Scrape The Quint 2021 articles."""
    print("\n=== The Quint ===", flush=True)
    added = 0
    
    # The Quint daily sitemaps
    for month in range(1, 13):
        for day in range(1, 32):
            try:
                date_str = f"{YEAR}{month:02d}{day:02d}"
                sitemap_url = f"https://www.thequint.com/sitemap-news-{date_str}.xml"
                urls = get_sitemap_urls(sitemap_url)
                if urls:
                    for url in urls[:5]:  # Limit per day
                        if fetch_and_enqueue(url, "the_quint"):
                            added += 1
                        time.sleep(RATE_LIMIT)
            except:
                pass
        if added > 0 and added % 20 == 0:
            print(f"    The Quint: {added} added", flush=True)
    
    print(f"  The Quint total: {added}", flush=True)
    return added

# ========== STRATEGY 6: Scroll.in ==========
def scrape_scroll():
    """Scrape Scroll.in 2021 articles."""
    print("\n=== Scroll.in ===", flush=True)
    added = 0
    
    # Scroll sitemaps
    for month in range(1, 13):
        month_str = f"{month:02d}"
        sitemap_url = f"https://scroll.in/sitemap-{YEAR}-{month_str}.xml"
        urls = get_sitemap_urls(sitemap_url)
        if urls:
            print(f"  Found {len(urls)} URLs for month {month}", flush=True)
            for url in urls[:20]:
                if fetch_and_enqueue(url, "scroll"):
                    added += 1
                time.sleep(RATE_LIMIT)
    
    print(f"  Scroll total: {added}", flush=True)
    return added

# ========== STRATEGY 7: The Wire ==========
def scrape_wire():
    """Scrape The Wire 2021 articles."""
    print("\n=== The Wire ===", flush=True)
    added = 0
    
    for month in range(1, 13):
        month_str = f"{month:02d}"
        sitemap_url = f"https://thewire.in/sitemap-{YEAR}-{month_str}.xml"
        urls = get_sitemap_urls(sitemap_url)
        if urls:
            print(f"  Found {len(urls)} URLs for month {month}", flush=True)
            for url in urls[:20]:
                if fetch_and_enqueue(url, "the_wire"):
                    added += 1
                time.sleep(RATE_LIMIT)
    
    print(f"  The Wire total: {added}", flush=True)
    return added

# ========== STRATEGY 8: The Print ==========
def scrape_theprint():
    """Scrape The Print 2021 articles."""
    print("\n=== The Print ===", flush=True)
    added = 0
    
    for month in range(1, 13):
        month_str = f"{month:02d}"
        sitemap_url = f"https://theprint.in/sitemap-{YEAR}-{month_str}.xml"
        urls = get_sitemap_urls(sitemap_url)
        if urls:
            print(f"  Found {len(urls)} URLs for month {month}", flush=True)
            for url in urls[:20]:
                if fetch_and_enqueue(url, "the_print"):
                    added += 1
                time.sleep(RATE_LIMIT)
    
    print(f"  The Print total: {added}", flush=True)
    return added

# ========== STRATEGY 9: Alt News ==========
def scrape_altnews():
    """Scrape Alt News 2021 articles."""
    print("\n=== Alt News ===", flush=True)
    added = 0
    
    sitemap_url = "https://www.altnews.in/sitemap.xml"
    urls = get_sitemap_urls(sitemap_url)
    if urls:
        urls_2021 = [u for u in urls if f'/{YEAR}/' in u]
        print(f"  Found {len(urls_2021)} URLs for {YEAR}", flush=True)
        for url in urls_2021[:30]:
            if fetch_and_enqueue(url, "alt_news"):
                added += 1
            time.sleep(RATE_LIMIT)
    
    print(f"  Alt News total: {added}", flush=True)
    return added

# ========== STRATEGY 10: Firstpost ==========
def scrape_firstpost():
    """Scrape Firstpost 2021 articles."""
    print("\n=== Firstpost ===", flush=True)
    added = 0
    
    for month in range(1, 13):
        month_str = f"{month:02d}"
        sitemap_url = f"https://www.firstpost.com/sitemap-{YEAR}-{month_str}.xml"
        urls = get_sitemap_urls(sitemap_url)
        if urls:
            print(f"  Found {len(urls)} URLs for month {month}", flush=True)
            for url in urls[:20]:
                if fetch_and_enqueue(url, "firstpost"):
                    added += 1
                time.sleep(RATE_LIMIT)
    
    print(f"  Firstpost total: {added}", flush=True)
    return added

# ========== STRATEGY 11: Google News RSS for key events ==========
def scrape_google_news_events():
    """Scrape key 2021 events from Google News RSS."""
    print("\n=== Google News RSS (Key Events) ===", flush=True)
    added = 0
    
    queries = [
        "india+covid+second+wave+2021",
        "india+farmers+protest+2021",
        "bengal+election+2021",
        "pegasus+spyware+india+2021",
        "india+covid+vaccination+2021",
        "delhi+riots+2021",
        "india+economy+2021",
        "india+china+border+2021",
        "india+Olympics+2021",
        "modi+government+2021",
    ]
    
    for query in queries:
        urls = scrape_google_news_rss(query, max_articles=15)
        if urls:
            print(f"  Found {len(urls)} URLs for: {query}", flush=True)
            for url in urls:
                if fetch_and_enqueue(url):
                    added += 1
                time.sleep(RATE_LIMIT)
    
    print(f"  Google News total: {added}", flush=True)
    return added

# ========== STRATEGY 12: Countercurrents (direct) ==========
def scrape_countercurrents():
    """Scrape Countercurrents 2021 articles."""
    print("\n=== Countercurrents ===", flush=True)
    added = 0
    
    # Try pagination on archive page
    for page in range(1, 10):
        url = f"https://www.countercurrents.org/{YEAR}/{page}"
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code != 200:
                break
            
            # Extract article links
            links = re.findall(r'href="(https://www\.countercurrents\.org/\d{4}/\d{2}/[^"]+)"', resp.text)
            links_2021 = [l for l in links if f'/{YEAR}/' in l]
            
            if not links_2021:
                break
            
            print(f"  Page {page}: Found {len(links_2021)} links", flush=True)
            for link in links_2021[:10]:
                if fetch_and_enqueue(link, "countercurrents"):
                    added += 1
                time.sleep(RATE_LIMIT)
        except:
            break
    
    print(f"  Countercurrents total: {added}", flush=True)
    return added

# ========== STRATEGY 13: Deccan Herald ==========
def scrape_deccan_herald():
    """Scrape Deccan Herald 2021 articles."""
    print("\n=== Deccan Herald ===", flush=True)
    added = 0
    
    for month in range(1, 13):
        month_str = f"{month:02d}"
        sitemap_url = f"https://www.deccanherald.com/sitemap-{YEAR}-{month_str}.xml"
        urls = get_sitemap_urls(sitemap_url)
        if urls:
            print(f"  Found {len(urls)} URLs for month {month}", flush=True)
            for url in urls[:20]:
                if fetch_and_enqueue(url, "deccan_herald"):
                    added += 1
                time.sleep(RATE_LIMIT)
    
    print(f"  Deccan Herald total: {added}", flush=True)
    return added

# ========== STRATEGY 14: Tribune India ==========
def scrape_tribune():
    """Scrape Tribune India 2021 articles."""
    print("\n=== Tribune India ===", flush=True)
    added = 0
    
    for month in range(1, 13):
        month_str = f"{month:02d}"
        sitemap_url = f"https://www.tribuneindia.com/sitemap-{YEAR}-{month_str}.xml"
        urls = get_sitemap_urls(sitemap_url)
        if urls:
            print(f"  Found {len(urls)} URLs for month {month}", flush=True)
            for url in urls[:20]:
                if fetch_and_enqueue(url, "the_tribune"):
                    added += 1
                time.sleep(RATE_LIMIT)
    
    print(f"  Tribune total: {added}", flush=True)
    return added

# ========== STRATEGY 15: Outlook India ==========
def scrape_outlook():
    """Scrape Outlook India 2021 articles."""
    print("\n=== Outlook India ===", flush=True)
    added = 0
    
    for month in range(1, 13):
        month_str = f"{month:02d}"
        sitemap_url = f"https://www.outlookindia.com/sitemap-{YEAR}-{month_str}.xml"
        urls = get_sitemap_urls(sitemap_url)
        if urls:
            print(f"  Found {len(urls)} URLs for month {month}", flush=True)
            for url in urls[:15]:
                if fetch_and_enqueue(url, "outlook"):
                    added += 1
                time.sleep(RATE_LIMIT)
    
    print(f"  Outlook total: {added}", flush=True)
    return added

# ========== STRATEGY 16: India Today ==========
def scrape_india_today():
    """Scrape India Today 2021 articles."""
    print("\n=== India Today ===", flush=True)
    added = 0
    
    for month in range(1, 13):
        month_str = f"{month:02d}"
        sitemap_url = f"https://www.indiatoday.in/sitemap-{YEAR}-{month_str}.xml"
        urls = get_sitemap_urls(sitemap_url)
        if urls:
            print(f"  Found {len(urls)} URLs for month {month}", flush=True)
            for url in urls[:15]:
                if fetch_and_enqueue(url, "india_today"):
                    added += 1
                time.sleep(RATE_LIMIT)
    
    print(f"  India Today total: {added}", flush=True)
    return added

# ========== STRATEGY 17: Livemint ==========
def scrape_livemint():
    """Scrape Livemint 2021 articles."""
    print("\n=== Livemint ===", flush=True)
    added = 0
    
    for month in range(1, 13):
        month_str = f"{month:02d}"
        sitemap_url = f"https://www.livemint.com/sitemap-{YEAR}-{month_str}.xml"
        urls = get_sitemap_urls(sitemap_url)
        if urls:
            print(f"  Found {len(urls)} URLs for month {month}", flush=True)
            for url in urls[:15]:
                if fetch_and_enqueue(url, "livemint"):
                    added += 1
                time.sleep(RATE_LIMIT)
    
    print(f"  Livemint total: {added}", flush=True)
    return added

# ========== STRATEGY 18: Moneycontrol ==========
def scrape_moneycontrol():
    """Scrape Moneycontrol 2021 articles."""
    print("\n=== Moneycontrol ===", flush=True)
    added = 0
    
    for month in range(1, 13):
        month_str = f"{month:02d}"
        sitemap_url = f"https://www.moneycontrol.com/sitemap-{YEAR}-{month_str}.xml"
        urls = get_sitemap_urls(sitemap_url)
        if urls:
            print(f"  Found {len(urls)} URLs for month {month}", flush=True)
            for url in urls[:15]:
                if fetch_and_enqueue(url, "moneycontrol"):
                    added += 1
                time.sleep(RATE_LIMIT)
    
    print(f"  Moneycontrol total: {added}", flush=True)
    return added

# ========== MAIN ==========
if __name__ == "__main__":
    print(f"=== Scraping 2021 Articles ===", flush=True)
    print(f"Target: 1326+ more articles (current: 1174, goal: 2500+)", flush=True)
    
    total_added = 0
    
    # Run all strategies
    strategies = [
        ("NDTV Sitemaps", scrape_ndtv_sitemaps),
        ("The Hindu", scrape_the_hindu_archives),
        ("Indian Express", scrape_indian_express),
        ("Hindustan Times", scrape_ht_archives),
        ("The Quint", scrape_quint),
        ("Scroll.in", scrape_scroll),
        ("The Wire", scrape_wire),
        ("The Print", scrape_theprint),
        ("Alt News", scrape_altnews),
        ("Firstpost", scrape_firstpost),
        ("Google News Events", scrape_google_news_events),
        ("Countercurrents", scrape_countercurrents),
        ("Deccan Herald", scrape_deccan_herald),
        ("Tribune India", scrape_tribune),
        ("Outlook India", scrape_outlook),
        ("India Today", scrape_india_today),
        ("Livemint", scrape_livemint),
        ("Moneycontrol", scrape_moneycontrol),
    ]
    
    for name, func in strategies:
        try:
            added = func()
            total_added += added
            print(f"\n>>> {name}: {added} articles added (Running total: {total_added})", flush=True)
        except Exception as e:
            print(f"\n>>> {name}: ERROR - {e}", flush=True)
    
    print(f"\n{'='*50}", flush=True)
    print(f"=== FINAL RESULT ===", flush=True)
    print(f"Total articles added: {total_added}", flush=True)
    print(f"Expected new total: ~{1174 + total_added}", flush=True)
