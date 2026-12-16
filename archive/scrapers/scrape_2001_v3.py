"""2001 CDX collector + fetcher - robust approach with incremental saving."""
import requests, time, json, re, sys, os, sqlite3
from urllib.parse import urlparse

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

SESSION = requests.Session()
SESSION.headers['User-Agent'] = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'

CDX_FILE = "/home/shuvam/codes/indian_news/cdx_urls_2001_v3.jsonl"
DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
SHARD_ID = 5
articles_added = 0
existing_urls = set()

def load_existing_urls():
    global existing_urls
    conn = sqlite3.connect(DB_PATH, timeout=30)
    rows = conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2001%'").fetchall()
    for r in rows:
        if r[0]:
            existing_urls.add(r[0])
    conn.close()
    print(f"Loaded {len(existing_urls)} existing 2001 URLs", flush=True)

def cdx_query(pattern, limit=2000, retries=2):
    api = "http://web.archive.org/cdx/search/cdx"
    params = {
        "url": pattern, "from": "20010101", "to": "20011231",
        "output": "text", "limit": limit,
        "fl": "original,timestamp",
        "filter": "statuscode:200",
        "collapse": "urlkey",
    }
    for attempt in range(retries):
        try:
            resp = SESSION.get(api, params=params, timeout=240)
            if resp.status_code == 200 and resp.text.strip():
                if resp.text.startswith('<'):
                    time.sleep(15)
                    continue
                results = []
                for line in resp.text.strip().split('\n'):
                    parts = line.split(' ', 1)
                    if len(parts) == 2:
                        results.append((parts[0].strip(), parts[1].strip()))
                return results
            elif resp.status_code == 429:
                time.sleep(90)
        except requests.exceptions.Timeout:
            time.sleep(20)
        except Exception as e:
            time.sleep(10)
    return []

def is_article_url(url):
    url_lower = url.lower()
    if re.search(r'\.(css|js|jpg|jpeg|png|gif|ico|xml|rss|pdf|mp3|mp4|avi|swf|bmp|svg|woff|ttf|eot)$', url_lower):
        return False
    for p in ['/index.', '/home.', '/default.', '/main.', '/sitemap', '/login', '/register',
              '/tag/', '/tags/', '/category/', '/author/', '/page/', '/search', '/rss', '/feed',
              '/gallery/', '/video/', '/photo/', '/podcast/', '/slideshow', '/print.', '/printer']:
        if p in url_lower:
            return False
    path = urlparse(url).path
    if path in ('', '/', '/index.html', '/index.htm', '/default.htm'):
        return False
    if '?' in url:
        return True
    if path.count('/') >= 2:
        return True
    return False

def get_outlet_slug(url):
    domain = urlparse(url).netloc.lower().split(':')[0]
    MAP = {
        "timesofindia.indiatimes.com": "toi",
        "www.thehindu.com": "the_hindu", "thehindu.com": "the_hindu",
        "indianexpress.com": "indian_express", "www.indianexpress.com": "indian_express",
        "www.expressindia.com": "indian_express", "expressindia.com": "indian_express",
        "www.hindustantimes.com": "hindustan_times", "hindustantimes.com": "hindustan_times",
        "ndtv.com": "ndtv", "www.ndtv.com": "ndtv",
        "www.rediff.com": "rediff", "rediff.com": "rediff",
        "www.outlookindia.com": "outlook", "outlookindia.com": "outlook",
        "indiatoday.in": "india_today", "www.indiatoday.in": "india_today",
        "www.deccanherald.com": "deccan_herald",
        "www.tribuneindia.com": "the_tribune",
        "economictimes.indiatimes.com": "economic_times",
        "www.livemint.com": "livemint",
        "www.moneycontrol.com": "moneycontrol",
        "www.thestatesman.net": "the_statesman",
        "telegraphindia.com": "the_telegraph", "www.telegraphindia.com": "the_telegraph",
        "www.firstpost.com": "firstpost",
        "www.dnaindia.com": "dna_india",
        "www.dailypioneer.com": "daily_pioneer",
        "sify.com": "sify", "www.sify.com": "sify",
        "frontline.in": "frontline",
        "www.business-standard.com": "business_standard",
        "www.tehelka.com": "tehelka",
        "www.newindianexpress.com": "new_indian_express",
    }
    return MAP.get(domain, domain.replace('www.', '').replace('.', '_'))

def extract_article(html, url):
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

def fetch_wayback(url, ts="2001"):
    for attempt in range(2):
        try:
            wb_url = f"https://web.archive.org/web/{ts}id_/{url}"
            resp = SESSION.get(wb_url, timeout=60, allow_redirects=True)
            if resp.status_code == 200:
                return resp.text
            elif resp.status_code == 429:
                time.sleep(30)
        except:
            pass
        time.sleep(2)
    return None

def enqueue_article(url, title, body, date, slug):
    global articles_added
    if url in existing_urls:
        return False
    if not body or len(body) < 100:
        return False
    if not date or len(date) < 8:
        m = re.search(r'(\d{4})[/-](\d{2})[/-](\d{2})', url)
        if m and m.group(1) == '2001':
            date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        else:
            date = "2001-06-15"
    if len(date) > 10:
        date = date[:10]
    if not date.startswith('2001'):
        date = "2001-06-15"
    article = {
        "canonical_url": url, "title": title or "",
        "body_text": body, "published_date": date,
        "outlet_slug": slug, "source_type": "wayback",
    }
    try:
        enqueue_to_shard(article, SHARD_ID)
        existing_urls.add(url)
        articles_added += 1
        return True
    except:
        return False

# CDX queries - focused on domains we know work
CDX_QUERIES = [
    ("timesofindia.indiatimes.com/articleshow*", 2000, "TOI articleshow"),
    ("www.rediff.com/news/2001/*", 2000, "Rediff news 2001"),
    ("www.expressindia.com/*", 2000, "ExpressIndia"),
    ("www.outlookindia.com/*", 2000, "Outlook"),
    ("www.thestatesman.net/*", 2000, "Statesman"),
    ("www.rediff.com/news/*", 2000, "Rediff news all"),
    ("www.rediff.com/*", 1000, "Rediff all"),
    ("economictimes.indiatimes.com/*", 1000, "ET"),
    ("economictimes.indiatimes.com/articleshow*", 1000, "ET articleshow"),
    ("www.hindustantimes.com/*", 1000, "HT"),
    ("www.deccanherald.com/*", 1000, "Deccan Herald"),
    ("www.tribuneindia.com/*", 1000, "Tribune"),
    ("telegraphindia.com/*", 1000, "Telegraph"),
    ("www.telegraphindia.com/*", 1000, "Telegraph www"),
    ("www.dnaindia.com/*", 1000, "DNA India"),
    ("www.moneycontrol.com/*", 1000, "Moneycontrol"),
    ("www.dailypioneer.com/*", 500, "Daily Pioneer"),
    ("sify.com/*", 1000, "Sify"),
    ("frontline.in/*", 1000, "Frontline"),
    ("www.business-standard.com/*", 1000, "Business Standard"),
    ("www.tehelka.com/*", 500, "Tehelka"),
    ("www.newindianexpress.com/*", 500, "New Indian Express"),
    ("www.asianage.com/*", 500, "Asian Age"),
    ("indiatoday.in/*", 500, "India Today"),
    ("www.indiatoday.in/*", 500, "India Today www"),
    ("ndtv.com/*", 500, "NDTV"),
    ("www.ndtv.com/*", 500, "NDTV www"),
    ("www.thehindu.com/2001/*", 1000, "Hindu 2001"),
    ("thehindu.com/*", 500, "Hindu bare"),
    ("indianexpress.com/*", 500, "IE bare"),
    ("www.indianexpress.com/*", 500, "IE www"),
    # Additional section-based
    ("www.rediff.com/news/2001/jan/*", 300, "Rediff Jan"),
    ("www.rediff.com/news/2001/feb/*", 300, "Rediff Feb"),
    ("www.rediff.com/news/2001/mar/*", 300, "Rediff Mar"),
    ("www.rediff.com/news/2001/apr/*", 300, "Rediff Apr"),
    ("www.rediff.com/news/2001/may/*", 300, "Rediff May"),
    ("www.rediff.com/news/2001/jun/*", 300, "Rediff Jun"),
    ("www.rediff.com/news/2001/jul/*", 300, "Rediff Jul"),
    ("www.rediff.com/news/2001/aug/*", 300, "Rediff Aug"),
    ("www.rediff.com/news/2001/sep/*", 300, "Rediff Sep"),
    ("www.rediff.com/news/2001/oct/*", 300, "Rediff Oct"),
    ("www.rediff.com/news/2001/nov/*", 300, "Rediff Nov"),
    ("www.rediff.com/news/2001/dec/*", 300, "Rediff Dec"),
]


def main():
    global articles_added

    print("=" * 70, flush=True)
    print("2001 MASSIVE SCRAPER v3", flush=True)
    print("=" * 70, flush=True)

    load_existing_urls()

    # Load existing CDX URLs
    seen = set()
    all_work = []
    if os.path.exists(CDX_FILE):
        with open(CDX_FILE) as f:
            for line in f:
                try:
                    d = json.loads(line.strip())
                    seen.add(d["url"])
                    all_work.append((d["url"], d["ts"]))
                except:
                    pass
    print(f"Loaded {len(all_work)} existing CDX URLs", flush=True)

    # Phase 1: CDX Collection
    print(f"\n--- Phase 1: CDX Collection ({len(CDX_QUERIES)} queries) ---\n", flush=True)
    for i, (pattern, limit, desc) in enumerate(CDX_QUERIES):
        if len(all_work) >= 8000:
            print(f"Reached 8000 URLs, stopping", flush=True)
            break
        print(f"[{i+1}/{len(CDX_QUERIES)}] {desc}: {pattern}", end="", flush=True)
        sys.stdout.flush()

        time.sleep(5)
        results = cdx_query(pattern, limit=limit)

        batch = []
        new_count = 0
        for url, ts in results:
            if url in seen:
                continue
            if not is_article_url(url):
                continue
            seen.add(url)
            batch.append({"url": url, "ts": ts})
            new_count += 1

        with open(CDX_FILE, "a") as f:
            for item in batch:
                f.write(json.dumps(item) + "\n")
        all_work.extend([(d["url"], d["ts"]) for d in batch])

        print(f" -> {len(results)} raw, {new_count} new, {len(all_work)} total", flush=True)
        sys.stdout.flush()

    print(f"\n--- Phase 1 done: {len(all_work)} URLs ---\n", flush=True)

    # Phase 2: Fetch & enqueue
    print(f"--- Phase 2: Fetching {len(all_work)} articles ---\n", flush=True)

    for i, (url, ts) in enumerate(all_work):
        if articles_added >= 2500:
            print(f"\nReached 2500 target!", flush=True)
            break
        if url in existing_urls:
            continue
        slug = get_outlet_slug(url)

        if i % 100 == 0 and i > 0:
            print(f"\n=== Progress: {i}/{len(all_work)}, added: {articles_added} ===\n", flush=True)

        print(f"[{i+1}] [{slug}] {url[:60]}", end="", flush=True)
        sys.stdout.flush()

        time.sleep(3)
        html = fetch_wayback(url, ts)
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
            print(f" -> OK [{len(data['body'])}ch] ({articles_added})", flush=True)
        else:
            print(" -> SKIP", flush=True)

    print(f"\n{'='*70}", flush=True)
    print(f"DONE! ARTICLES ADDED: {articles_added}", flush=True)
    print(f"{'='*70}", flush=True)


if __name__ == "__main__":
    main()
