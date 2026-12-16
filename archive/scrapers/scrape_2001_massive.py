"""Massive 2001 scraper: CDX collection + Wayback fetching in one pass."""
import requests, time, json, re, sys, os
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

SESSION = requests.Session()
SESSION.headers['User-Agent'] = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'

SHARD_ID = 5
articles_added = 0
CDX_TIMEOUT = 180
WB_TIMEOUT = 60

def cdx_query(pattern, limit=500):
    """Query CDX API for 2001 URLs."""
    api = "http://web.archive.org/cdx/search/cdx"
    params = {
        "url": pattern, "from": "20010101", "to": "20011231",
        "output": "text", "limit": limit,
        "fl": "original,timestamp",
        "filter": "statuscode:200",
    }
    for attempt in range(2):
        try:
            resp = SESSION.get(api, params=params, timeout=CDX_TIMEOUT)
            if resp.status_code == 200 and resp.text.strip() and not resp.text.startswith('<'):
                results = []
                for line in resp.text.strip().split('\n'):
                    parts = line.split(' ', 1)
                    if len(parts) == 2:
                        results.append((parts[0], parts[1]))
                return results
            elif resp.status_code == 429:
                print(f"    Rate limited, sleep 60s...", flush=True)
                time.sleep(60)
        except requests.exceptions.Timeout:
            print(f"    CDX timeout (attempt {attempt+1}/2)", flush=True)
            time.sleep(10)
        except Exception as e:
            print(f"    CDX error (attempt {attempt+1}/2): {e}", flush=True)
            time.sleep(10)
    return []


def is_article_url(url, domain=""):
    """Check if URL is likely an article page."""
    url_lower = url.lower()
    # Skip static files
    if re.search(r'\.(css|js|jpg|jpeg|png|gif|ico|xml|rss|pdf|mp3|mp4|avi|swf|bmp|svg|woff|ttf)$', url_lower):
        return False
    # Skip obvious non-article pages
    if any(p in url_lower for p in ['/index.', '/home.', '/default.', '/main.', '/sitemap', '/login', '/register', '/subscribe']):
        return False
    if any(p in url_lower for p in ['/tag/', '/tags/', '/category/', '/author/', '/page/', '/search', '/rss', '/feed']):
        return False
    # Homepage check
    path = urlparse(url).path
    if path in ('', '/', '/index.html', '/index.htm', '/default.htm'):
        return False
    # Must have some content - path depth or query params
    if '?' in url:
        # URLs with query params (like TOI articleshow.asp?art_id=XXX) are valid
        return True
    if path.count('/') >= 2:
        return True
    return False


def get_outlet_slug(url):
    """Determine outlet slug from URL."""
    domain = urlparse(url).netloc.lower().split(':')[0]
    SLUG_MAP = {
        "timesofindia.indiatimes.com": "toi",
        "www.thehindu.com": "the_hindu",
        "thehindu.com": "the_hindu",
        "indianexpress.com": "indian_express",
        "www.indianexpress.com": "indian_express",
        "www.expressindia.com": "indian_express",
        "expressindia.com": "indian_express",
        "www.hindustantimes.com": "hindustan_times",
        "hindustantimes.com": "hindustan_times",
        "ndtv.com": "ndtv",
        "www.ndtv.com": "ndtv",
        "rediff.com": "rediff",
        "www.rediff.com": "rediff",
        "www.outlookindia.com": "outlook",
        "outlookindia.com": "outlook",
        "indiatoday.in": "india_today",
        "www.indiatoday.in": "india_today",
        "www.deccanherald.com": "deccan_herald",
        "deccanherald.com": "deccan_herald",
        "www.tribuneindia.com": "the_tribune",
        "tribuneindia.com": "the_tribune",
        "economictimes.indiatimes.com": "economic_times",
        "www.economictimes.indiatimes.com": "economic_times",
        "www.livemint.com": "livemint",
        "www.moneycontrol.com": "moneycontrol",
        "www.thestatesman.net": "the_statesman",
        "thestatesman.net": "the_statesman",
        "telegraphindia.com": "the_telegraph",
        "www.telegraphindia.com": "the_telegraph",
        "www.firstpost.com": "firstpost",
        "sify.com": "sify",
        "www.sify.com": "sify",
        "frontline.in": "frontline",
        "www.frontline.in": "frontline",
        "www.tehelka.com": "tehelka",
        "tehelka.com": "tehelka",
        "www.business-standard.com": "business_standard",
        "business-standard.com": "business_standard",
        "www.newindianexpress.com": "new_indian_express",
        "www.dnaindia.com": "dna_india",
        "dnaindia.com": "dna_india",
    }
    return SLUG_MAP.get(domain, domain.replace('www.', '').replace('.', '_'))


def extract_article(html, url):
    """Extract article from HTML using trafilatura, fallback to bs4."""
    # Try trafilatura first
    try:
        from trafilatura import extract as te
        body = te(html, include_comments=False, include_tables=True, url=url)
        if body and len(body) >= 100:
            from trafilatura.metadata import extract_metadata
            meta = extract_metadata(html, default_url=url)
            title = meta.title if meta and meta.title else ""
            author = meta.author if meta and meta.author else ""
            date = meta.date if meta and meta.date else ""
            return {"title": title, "body": body, "author": author, "date": date}
    except:
        pass

    # Fallback: BeautifulSoup
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "nav", "header", "footer", "aside", "noscript"]):
            tag.decompose()

        title = ""
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"]
        elif soup.title:
            title = soup.title.string or ""

        author = ""
        date = ""
        for m in soup.find_all("meta"):
            if m.get("name") == "author" and m.get("content"):
                author = m["content"]
            if m.get("property") == "article:published_time" and m.get("content"):
                date = m["content"][:10]
            if m.get("name") == "date" and m.get("content") and not date:
                date = m["content"][:10]

        art = soup.find("article") or soup.find("div", class_=re.compile(r"content|story|article|body|text|main", re.I))
        body = art.get_text(separator="\n", strip=True) if art else soup.get_text(separator="\n", strip=True)

        if len(body) >= 100:
            return {"title": title, "body": body, "author": author, "date": date}
    except:
        pass
    return None


def fetch_wayback(url):
    """Fetch URL from Wayback Machine."""
    for attempt in range(2):
        try:
            wb_url = f"https://web.archive.org/web/2001/{url}"
            resp = SESSION.get(wb_url, timeout=WB_TIMEOUT, allow_redirects=True)
            if resp.status_code == 200:
                return resp.text
            elif resp.status_code == 429:
                time.sleep(30)
        except:
            pass
        time.sleep(2)
    return None


def enqueue_article(url, title, body, date, slug):
    """Enqueue to shard."""
    global articles_added
    if not body or len(body) < 100:
        return False
    if not date or len(date) < 8:
        m = re.search(r'(\d{4})[/-](\d{2})[/-](\d{2})', url)
        if m:
            date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        else:
            date = "2001-06-15"
    if len(date) > 10:
        date = date[:10]

    article = {
        "canonical_url": url,
        "title": title or "",
        "body_text": body,
        "published_date": date,
        "outlet_slug": slug,
        "source_type": "wayback",
    }
    try:
        enqueue_to_shard(article, SHARD_ID)
        articles_added += 1
        return True
    except:
        return False


def deduplicate_urls(results):
    """Deduplicate CDX results by URL, keeping latest timestamp."""
    seen = {}
    for url, ts in results:
        if url not in seen or ts > seen[url]:
            seen[url] = ts
    return [(url, ts) for url, ts in seen.items()]


# Each entry: (cdx_pattern, limit, outlet_slug_override)
# slug_override=None means derive from URL
DOMAIN_QUERIES = [
    # Times of India
    ("timesofindia.indiatimes.com/articleshow*", 500, None),
    # The Hindu - try various patterns
    ("www.thehindu.com/2001/*/stories/*", 500, None),
    ("www.thehindu.com/2001/*", 500, None),
    ("thehindu.com/2001/*", 500, None),
    # Indian Express / Express India
    ("www.expressindia.com/*", 500, None),
    ("indianexpress.com/*", 500, None),
    # Hindustan Times
    ("www.hindustantimes.com/news/*", 500, None),
    ("www.hindustantimes.com/*", 500, None),
    # NDTV
    ("ndtv.com/news/*", 500, None),
    ("www.ndtv.com/news/*", 500, None),
    # Rediff
    ("www.rediff.com/news/2001/*", 500, None),
    ("www.rediff.com/news/*", 500, None),
    # Outlook
    ("www.outlookindia.com/*", 500, None),
    # India Today
    ("indiatoday.in/*", 500, None),
    ("www.indiatoday.in/*", 500, None),
    # Deccan Herald
    ("www.deccanherald.com/*", 500, None),
    # Tribune India
    ("www.tribuneindia.com/*", 500, None),
    # Economic Times
    ("economictimes.indiatimes.com/*", 500, None),
    # Moneycontrol
    ("www.moneycontrol.com/*", 500, None),
    # The Statesman
    ("www.thestatesman.net/*", 500, None),
    # Telegraph India
    ("telegraphindia.com/*", 500, None),
    ("www.telegraphindia.com/*", 500, None),
    # Sify
    ("sify.com/*", 500, None),
    # Frontline
    ("frontline.in/*", 500, None),
    # Business Standard
    ("www.business-standard.com/*", 500, None),
    # New Indian Express
    ("www.newindianexpress.com/*", 500, None),
    # DNA
    ("www.dnaindia.com/*", 500, None),
]


def main():
    global articles_added

    print("=" * 70, flush=True)
    print("MASSIVE 2001 INDIAN NEWS SCRAPER", flush=True)
    print("=" * 70, flush=True)

    seen_urls = set()
    all_work = []  # (url, ts, slug)

    # Phase 1: Collect URLs from CDX
    print(f"\n--- Phase 1: CDX Collection ({len(DOMAIN_QUERIES)} queries) ---\n", flush=True)

    for i, (pattern, limit, slug_override) in enumerate(DOMAIN_QUERIES):
        print(f"[{i+1}/{len(DOMAIN_QUERIES)}] {pattern}", end="", flush=True)
        time.sleep(3)

        results = cdx_query(pattern, limit=limit)
        results = deduplicate_urls(results)

        new_count = 0
        for url, ts in results:
            if url in seen_urls:
                continue
            if not is_article_url(url):
                continue
            seen_urls.add(url)
            slug = slug_override or get_outlet_slug(url)
            all_work.append((url, ts, slug))
            new_count += 1

        print(f" -> {len(results)} raw, {new_count} new ({len(seen_urls)} total)", flush=True)

    print(f"\n--- Total unique article URLs: {len(all_work)} ---\n", flush=True)

    # Save URL list
    with open("cdx_urls_2001.jsonl", "w") as f:
        for url, ts, slug in all_work:
            f.write(json.dumps({"url": url, "ts": ts, "slug": slug}) + "\n")

    # Phase 2: Fetch and extract
    print(f"--- Phase 2: Fetching {len(all_work)} articles ---\n", flush=True)

    for i, (url, ts, slug) in enumerate(all_work):
        if i % 50 == 0 and i > 0:
            print(f"\n=== Progress: {i}/{len(all_work)} processed, {articles_added} added ===\n", flush=True)

        print(f"[{i+1}] [{slug}] {url[:70]}", end="", flush=True)
        time.sleep(3)

        html = fetch_wayback(url)
        if not html:
            print(" -> FETCH FAIL", flush=True)
            continue

        data = extract_article(html, url)
        if not data:
            print(" -> EXTRACT FAIL", flush=True)
            continue

        date = data.get("date", "")
        if not date and ts:
            date = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"

        if enqueue_article(url, data["title"], data["body"], date, slug):
            print(f" -> OK [{len(data['body'])}ch] ({articles_added} total)", flush=True)
        else:
            print(" -> ENQUEUE FAIL", flush=True)

    print(f"\n{'='*70}", flush=True)
    print(f"DONE! TOTAL ARTICLES ADDED: {articles_added}", flush=True)
    print(f"{'='*70}", flush=True)


if __name__ == "__main__":
    main()
