"""Scrape 2021 articles using actual sitemap patterns discovered."""
import json, time, re, sys, os, gzip
import requests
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
})

DOMAIN_SLUG = {
    "timesofindia.indiatimes.com": "toi",
    "economictimes.indiatimes.com": "economic_times",
    "www.thehindu.com": "the_hindu",
    "indianexpress.com": "indian_express",
    "www.hindustantimes.com": "hindustan_times",
    "ndtv.com": "ndtv",
    "www.outlookindia.com": "outlook",
    "indiatoday.in": "india_today",
    "www.deccanherald.com": "deccan_herald",
    "www.tribuneindia.com": "the_tribune",
    "www.livemint.com": "livemint",
    "www.moneycontrol.com": "moneycontrol",
    "theprint.in": "the_print",
    "www.thequint.com": "the_quint",
    "www.altnews.in": "alt_news",
    "www.firstpost.com": "firstpost",
    "scroll.in": "scroll",
    "thewire.in": "the_wire",
    "www.countercurrents.org": "countercurrents",
    "rediff.com": "rediff",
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
        rf'/(\d{{2}})[-/](\d{{2}})[-/]{YEAR}',
        rf'{YEAR}-(\w+)-(\d{{1,2}})',
    ]
    for pat in patterns:
        m = re.search(pat, url)
        if m:
            groups = m.groups()
            if len(groups) == 2:
                if groups[0].isdigit() and groups[1].isdigit():
                    return f"{YEAR}-{groups[0]}-{groups[1]}"
    return f"{YEAR}-01-01"

def month_name_to_num(name):
    months = {'January':'01','February':'02','March':'03','April':'04','May':'05','June':'06',
              'July':'07','August':'08','September':'09','October':'10','November':'11','December':'12'}
    return months.get(name, '01')

def fetch_sitemap_urls(url, max_urls=300):
    """Get URLs from a sitemap."""
    try:
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            return []
        content = resp.text
        if url.endswith('.gz'):
            content = gzip.decompress(resp.content).decode('utf-8', errors='ignore')
        urls = re.findall(r'<loc>(.*?)</loc>', content)
        return urls[:max_urls]
    except:
        return []

def fetch_and_enqueue(url, slug=None, max_body=50000):
    """Fetch article and enqueue."""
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
            "body_text": body[:max_body],
            "published_date": date,
            "outlet_slug": slug,
            "source_type": "direct_scrape",
            "author": author,
        }
        enqueue_to_shard(article, SHARD_ID)
        return True
    except:
        return False

# ==================== OUTLET-SPECIFIC SCRAPERS ====================

def scrape_toi():
    """Times of India - has year-specific sitemaps."""
    print("\n=== Times of India ===", flush=True)
    added = 0
    months = ['January','February','March','April','May','June','July','August','September','October','November','December']
    for month in months:
        for day in range(1, 32):
            url = f"https://timesofindia.indiatimes.com/staticsitemap/toi/news/{YEAR}-{month}-{day}.xml"
            urls = fetch_sitemap_urls(url, max_urls=50)
            if urls:
                for u in urls[:15]:
                    if fetch_and_enqueue(u, "toi"):
                        added += 1
                        if added % 20 == 0:
                            print(f"  TOI: {added} added", flush=True)
                    time.sleep(RATE_LIMIT)
    print(f"  TOI total: {added}", flush=True)
    return added

def scrape_et():
    """Economic Times - has year-specific sitemaps."""
    print("\n=== Economic Times ===", flush=True)
    added = 0
    months = ['January','February','March','April','May','June','July','August','September','October','November','December']
    for month in months:
        for day in range(1, 32):
            url = f"https://economictimes.indiatimes.com/etstatic/sitemaps/et/news/{YEAR}-{month}-{day}.xml"
            urls = fetch_sitemap_urls(url, max_urls=50)
            if urls:
                for u in urls[:10]:
                    if fetch_and_enqueue(u, "economic_times"):
                        added += 1
                    time.sleep(RATE_LIMIT)
    print(f"  ET total: {added}", flush=True)
    return added

def scrape_ndtv():
    """NDTV - year/month parameterized sitemaps."""
    print("\n=== NDTV ===", flush=True)
    added = 0
    for month in range(1, 13):
        url = f"https://www.ndtv.com/sitemap.xml?yyyy={YEAR}&mm={month}&sitename=ndtv-news&category="
        urls = fetch_sitemap_urls(url, max_urls=100)
        if urls:
            # Clean CDATA wrappers
            clean_urls = [u.replace('<![CDATA[','').replace(']]>','').strip() for u in urls]
            for u in clean_urls[:30]:
                if fetch_and_enqueue(u, "ndtv"):
                    added += 1
                    if added % 15 == 0:
                        print(f"  NDTV: {added} added", flush=True)
                time.sleep(RATE_LIMIT)
    print(f"  NDTV total: {added}", flush=True)
    return added

def scrape_the_hindu():
    """The Hindu - check for year-indexed sitemaps."""
    print("\n=== The Hindu ===", flush=True)
    added = 0
    # Try the sitemap index
    index_url = "https://www.thehindu.com/sitemap/update/all.xml"
    urls = fetch_sitemap_urls(index_url, max_urls=200)
    # Filter for 2021 URLs
    urls_2021 = [u for u in urls if f'/{YEAR}/' in u or f'{YEAR}' in u.split('/')[-1]]
    for u in urls_2021[:50]:
        if fetch_and_enqueue(u, "the_hindu"):
            added += 1
        time.sleep(RATE_LIMIT)
    
    # Also try the main sitemap for year links
    main_url = "https://www.thehindu.com/sitemap/googlenews/all/all.xml"
    urls = fetch_sitemap_urls(main_url, max_urls=200)
    urls_2021 = [u for u in urls if f'/{YEAR}/' in u]
    for u in urls_2021[:50]:
        if fetch_and_enqueue(u, "the_hindu"):
            added += 1
        time.sleep(RATE_LIMIT)
    
    print(f"  The Hindu total: {added}", flush=True)
    return added

def scrape_indian_express():
    """Indian Express."""
    print("\n=== Indian Express ===", flush=True)
    added = 0
    # Main news sitemap
    url = "https://indianexpress.com/news-sitemap.xml"
    urls = fetch_sitemap_urls(url, max_urls=300)
    urls_2021 = [u for u in urls if f'/{YEAR}/' in u or str(YEAR) in u]
    for u in urls_2021[:50]:
        if fetch_and_enqueue(u, "indian_express"):
            added += 1
        time.sleep(RATE_LIMIT)
    print(f"  IE total: {added}", flush=True)
    return added

def scrape_ht():
    """Hindustan Times."""
    print("\n=== Hindustan Times ===", flush=True)
    added = 0
    url = "https://www.hindustantimes.com/sitemap/news.xml"
    urls = fetch_sitemap_urls(url, max_urls=300)
    urls_2021 = [u for u in urls if f'/{YEAR}/' in u]
    for u in urls_2021[:50]:
        if fetch_and_enqueue(u, "hindustan_times"):
            added += 1
        time.sleep(RATE_LIMIT)
    print(f"  HT total: {added}", flush=True)
    return added

def scrape_scroll():
    """Scroll.in."""
    print("\n=== Scroll.in ===", flush=True)
    added = 0
    url = "https://scroll.in/sitemap/sitemap.xml"
    urls = fetch_sitemap_urls(url, max_urls=300)
    urls_2021 = [u for u in urls if f'/{YEAR}/' in u]
    for u in urls_2021[:50]:
        if fetch_and_enqueue(u, "scroll"):
            added += 1
        time.sleep(RATE_LIMIT)
    
    # Also try news sitemap
    url2 = "https://scroll.in/sitemap/news-sitemap.xml"
    urls2 = fetch_sitemap_urls(url2, max_urls=300)
    urls2_2021 = [u for u in urls2 if f'/{YEAR}/' in u]
    for u in urls2_2021[:50]:
        if fetch_and_enqueue(u, "scroll"):
            added += 1
        time.sleep(RATE_LIMIT)
    
    print(f"  Scroll total: {added}", flush=True)
    return added

def scrape_theprint():
    """The Print."""
    print("\n=== The Print ===", flush=True)
    added = 0
    # Try post-sitemap files
    for i in range(1, 20):
        url = f"https://theprint.in/post-sitemap{i}.xml" if i > 1 else "https://theprint.in/post-sitemap.xml"
        urls = fetch_sitemap_urls(url, max_urls=200)
        urls_2021 = [u for u in urls if f'/{YEAR}/' in u]
        if urls_2021:
            for u in urls_2021[:20]:
                if fetch_and_enqueue(u, "the_print"):
                    added += 1
                time.sleep(RATE_LIMIT)
        else:
            break  # No more sitemaps
    print(f"  The Print total: {added}", flush=True)
    return added

def scrape_altnews():
    """Alt News."""
    print("\n=== Alt News ===", flush=True)
    added = 0
    for i in range(1, 10):
        url = f"https://www.altnews.in/post-sitemap{i}.xml" if i > 1 else "https://www.altnews.in/post-sitemap.xml"
        urls = fetch_sitemap_urls(url, max_urls=200)
        urls_2021 = [u for u in urls if f'/{YEAR}/' in u]
        if urls_2021:
            for u in urls_2021[:20]:
                if fetch_and_enqueue(u, "alt_news"):
                    added += 1
                time.sleep(RATE_LIMIT)
        else:
            break
    print(f"  Alt News total: {added}", flush=True)
    return added

def scrape_firstpost():
    """Firstpost."""
    print("\n=== Firstpost ===", flush=True)
    added = 0
    # Try Google News sitemap
    url = "https://www.firstpost.com/commonfeeds/v1/mfp/sitemap/google-news.xml"
    urls = fetch_sitemap_urls(url, max_urls=300)
    urls_2021 = [u for u in urls if f'/{YEAR}/' in u]
    for u in urls_2021[:30]:
        if fetch_and_enqueue(u, "firstpost"):
            added += 1
        time.sleep(RATE_LIMIT)
    print(f"  Firstpost total: {added}", flush=True)
    return added

def scrape_deccan_herald():
    """Deccan Herald."""
    print("\n=== Deccan Herald ===", flush=True)
    added = 0
    # Try news sitemap
    url = "https://www.deccanherald.com/news_sitemap.xml"
    urls = fetch_sitemap_urls(url, max_urls=300)
    urls_2021 = [u for u in urls if f'/{YEAR}/' in u]
    for u in urls_2021[:30]:
        if fetch_and_enqueue(u, "deccan_herald"):
            added += 1
        time.sleep(RATE_LIMIT)
    
    # Try daily sitemaps
    for month in range(1, 13):
        for day in range(1, 32):
            try:
                from datetime import date
                d = date(YEAR, month, day)
                url = f"https://www.deccanherald.com/sitemap/sitemap-daily-{d.isoformat()}.xml"
                urls = fetch_sitemap_urls(url, max_urls=30)
                for u in urls[:5]:
                    if fetch_and_enqueue(u, "deccan_herald"):
                        added += 1
                    time.sleep(RATE_LIMIT)
            except:
                pass
    
    print(f"  Deccan Herald total: {added}", flush=True)
    return added

def scrape_tribune():
    """Tribune India."""
    print("\n=== Tribune India ===", flush=True)
    added = 0
    # Try category sitemaps
    index_url = "https://www.tribuneindia.com/sitemap.xml"
    urls = fetch_sitemap_urls(index_url, max_urls=50)
    for cat_url in urls[:10]:
        sub_urls = fetch_sitemap_urls(cat_url, max_urls=100)
        urls_2021 = [u for u in sub_urls if f'/{YEAR}/' in u]
        for u in urls_2021[:10]:
            if fetch_and_enqueue(u, "the_tribune"):
                added += 1
            time.sleep(RATE_LIMIT)
    print(f"  Tribune total: {added}", flush=True)
    return added

def scrape_outlook():
    """Outlook India."""
    print("\n=== Outlook India ===", flush=True)
    added = 0
    url = "https://www.outlookindia.com/oisitemap-news.xml"
    urls = fetch_sitemap_urls(url, max_urls=300)
    urls_2021 = [u for u in urls if f'/{YEAR}/' in u or str(YEAR) in u]
    for u in urls_2021[:30]:
        if fetch_and_enqueue(u, "outlook"):
            added += 1
        time.sleep(RATE_LIMIT)
    print(f"  Outlook total: {added}", flush=True)
    return added

def scrape_india_today():
    """India Today."""
    print("\n=== India Today ===", flush=True)
    added = 0
    url = "https://www.indiatoday.in/news-it-sitemap.xml"
    urls = fetch_sitemap_urls(url, max_urls=300)
    urls_2021 = [u for u in urls if f'/{YEAR}/' in u or str(YEAR) in u]
    for u in urls_2021[:30]:
        if fetch_and_enqueue(u, "india_today"):
            added += 1
        time.sleep(RATE_LIMIT)
    print(f"  India Today total: {added}", flush=True)
    return added

def scrape_livemint():
    """Livemint."""
    print("\n=== Livemint ===", flush=True)
    added = 0
    # Section sitemap
    url = "https://www.livemint.com/lm-section/sitemap.xml"
    urls = fetch_sitemap_urls(url, max_urls=300)
    urls_2021 = [u for u in urls if f'/{YEAR}/' in u]
    for u in urls_2021[:30]:
        if fetch_and_enqueue(u, "livemint"):
            added += 1
        time.sleep(RATE_LIMIT)
    print(f"  Livemint total: {added}", flush=True)
    return added

def scrape_moneycontrol():
    """Moneycontrol."""
    print("\n=== Moneycontrol ===", flush=True)
    added = 0
    url = "https://www.moneycontrol.com/news/news-sitemap.xml"
    urls = fetch_sitemap_urls(url, max_urls=300)
    urls_2021 = [u for u in urls if f'/{YEAR}/' in u]
    for u in urls_2021[:30]:
        if fetch_and_enqueue(u, "moneycontrol"):
            added += 1
        time.sleep(RATE_LIMIT)
    print(f"  Moneycontrol total: {added}", flush=True)
    return added

def scrape_thequint():
    """The Quint."""
    print("\n=== The Quint ===", flush=True)
    added = 0
    # Try sitemap index
    url = "https://www.thequint.com/sitemap/sitemap.xml"
    urls = fetch_sitemap_urls(url, max_urls=300)
    urls_2021 = [u for u in urls if f'/{YEAR}/' in u]
    for u in urls_2021[:30]:
        if fetch_and_enqueue(u, "the_quint"):
            added += 1
        time.sleep(RATE_LIMIT)
    print(f"  The Quint total: {added}", flush=True)
    return added

def scrape_rediff():
    """Rediff."""
    print("\n=== Rediff ===", flush=True)
    added = 0
    url = "https://www.rediff.com/newssitemap.xml"
    urls = fetch_sitemap_urls(url, max_urls=300)
    urls_2021 = [u for u in urls if f'/{YEAR}/' in u]
    for u in urls_2021[:30]:
        if fetch_and_enqueue(u, "rediff"):
            added += 1
        time.sleep(RATE_LIMIT)
    print(f"  Rediff total: {added}", flush=True)
    return added

def scrape_countercurrents():
    """Countercurrents."""
    print("\n=== Countercurrents ===", flush=True)
    added = 0
    # Sitemap index
    url = "https://countercurrents.org/sitemap_index.xml"
    urls = fetch_sitemap_urls(url, max_urls=100)
    # Find post sitemaps
    post_sitemaps = [u for u in urls if 'post-sitemap' in u]
    for sitemap_url in post_sitemaps[:10]:
        sub_urls = fetch_sitemap_urls(sitemap_url, max_urls=200)
        urls_2021 = [u for u in sub_urls if f'/{YEAR}/' in u]
        for u in urls_2021[:15]:
            if fetch_and_enqueue(u, "countercurrents"):
                added += 1
            time.sleep(RATE_LIMIT)
    print(f"  Countercurrents total: {added}", flush=True)
    return added

# ==================== MAIN ====================
if __name__ == "__main__":
    print(f"=== Scraping 2021 Articles (Sitemap-Based) ===", flush=True)
    print(f"Target: 1326+ more articles", flush=True)
    
    total_added = 0
    
    strategies = [
        ("TOI", scrape_toi),
        ("Economic Times", scrape_et),
        ("NDTV", scrape_ndtv),
        ("The Hindu", scrape_the_hindu),
        ("Indian Express", scrape_indian_express),
        ("HT", scrape_ht),
        ("Scroll", scrape_scroll),
        ("The Print", scrape_theprint),
        ("Alt News", scrape_altnews),
        ("Firstpost", scrape_firstpost),
        ("Deccan Herald", scrape_deccan_herald),
        ("Tribune", scrape_tribune),
        ("Outlook", scrape_outlook),
        ("India Today", scrape_india_today),
        ("Livemint", scrape_livemint),
        ("Moneycontrol", scrape_moneycontrol),
        ("The Quint", scrape_thequint),
        ("Rediff", scrape_rediff),
        ("Countercurrents", scrape_countercurrents),
    ]
    
    for name, func in strategies:
        try:
            added = func()
            total_added += added
            print(f"\n>>> {name}: +{added} (Running total: {total_added})", flush=True)
        except Exception as e:
            print(f"\n>>> {name}: ERROR - {e}", flush=True)
    
    print(f"\n{'='*50}", flush=True)
    print(f"=== FINAL RESULT ===", flush=True)
    print(f"Total articles added: {total_added}", flush=True)
