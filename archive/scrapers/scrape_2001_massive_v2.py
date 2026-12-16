"""Massive 2001 scraper - Phase 1: Collect ALL CDX URLs, Phase 2: Fetch & enqueue."""
import requests, time, json, re, sys, os
from urllib.parse import urlparse

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard, article_exists, compute_quality
import sqlite3

SESSION = requests.Session()
SESSION.headers['User-Agent'] = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'

SHARD_ID = 5
CDX_FILE = "/home/shuvam/codes/indian_news/cdx_urls_2001_v2.jsonl"
DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
articles_added = 0
existing_urls = set()

def load_existing_urls():
    """Load URLs already in DB for 2001."""
    global existing_urls
    conn = sqlite3.connect(DB_PATH, timeout=30)
    rows = conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2001%'").fetchall()
    for r in rows:
        if r[0]:
            existing_urls.add(r[0])
    conn.close()
    print(f"Loaded {len(existing_urls)} existing 2001 URLs from DB", flush=True)

def cdx_query(pattern, limit=1000):
    """Query CDX API."""
    api = "http://web.archive.org/cdx/search/cdx"
    params = {
        "url": pattern, "from": "20010101", "to": "20011231",
        "output": "text", "limit": limit,
        "fl": "original,timestamp",
        "filter": "statuscode:200",
        "collapse": "urlkey",
    }
    for attempt in range(3):
        try:
            resp = SESSION.get(api, params=params, timeout=180)
            if resp.status_code == 200 and resp.text.strip() and not resp.text.startswith('<'):
                results = []
                for line in resp.text.strip().split('\n'):
                    parts = line.split(' ', 1)
                    if len(parts) == 2:
                        results.append((parts[0], parts[1]))
                return results
            elif resp.status_code == 429:
                print(f"  Rate limited, sleep 120s...", flush=True)
                time.sleep(120)
        except requests.exceptions.Timeout:
            print(f"  Timeout (attempt {attempt+1}/3)", flush=True)
            time.sleep(15)
        except Exception as e:
            print(f"  Error (attempt {attempt+1}/3): {e}", flush=True)
            time.sleep(15)
    return []

def is_article_url(url):
    """Filter non-article URLs."""
    url_lower = url.lower()
    if re.search(r'\.(css|js|jpg|jpeg|png|gif|ico|xml|rss|pdf|mp3|mp4|avi|swf|bmp|svg|woff|ttf|eot)$', url_lower):
        return False
    if any(p in url_lower for p in ['/index.', '/home.', '/default.', '/main.', '/sitemap', '/login', '/register']):
        return False
    if any(p in url_lower for p in ['/tag/', '/tags/', '/category/', '/author/', '/page/', '/search', '/rss', '/feed']):
        return False
    if any(p in url_lower for p in ['/gallery/', '/video/', '/photo/', '/podcast/', '/slideshow']):
        return False
    path = urlparse(url).path
    if path in ('', '/', '/index.html', '/index.htm', '/default.htm', '/default.aspx'):
        return False
    if '?' in url:
        return True
    if path.count('/') >= 2:
        return True
    return False

def get_outlet_slug(url):
    """Derive outlet slug from URL."""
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
        "www.deccanherald.com": "deccan_herald", "deccanherald.com": "deccan_herald",
        "www.tribuneindia.com": "the_tribune", "tribuneindia.com": "the_tribune",
        "economictimes.indiatimes.com": "economic_times",
        "www.livemint.com": "livemint",
        "www.moneycontrol.com": "moneycontrol",
        "www.thestatesman.net": "the_statesman", "thestatesman.net": "the_statesman",
        "telegraphindia.com": "the_telegraph", "www.telegraphindia.com": "the_telegraph",
        "www.firstpost.com": "firstpost",
        "www.dnaindia.com": "dna_india", "dnaindia.com": "dna_india",
        "www.dailypioneer.com": "daily_pioneer", "dailypioneer.com": "daily_pioneer",
        "sify.com": "sify", "www.sify.com": "sify",
        "frontline.in": "frontline", "www.frontline.in": "frontline",
        "www.tehelka.com": "tehelka", "tehelka.com": "tehelka",
        "www.business-standard.com": "business_standard",
        "www.newindianexpress.com": "new_indian_express",
        "www.asianage.com": "asian_age",
        "www.deccanchronicle.com": "deccan_chronicle",
    }
    return MAP.get(domain, domain.replace('www.', '').replace('.', '_'))

def extract_article(html, url):
    """Extract article from HTML."""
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

def fetch_wayback(url, timestamp="2001"):
    """Fetch from Wayback Machine."""
    for attempt in range(2):
        try:
            wb_url = f"https://web.archive.org/web/{timestamp}id_/{url}"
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
    """Enqueue article."""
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
        "canonical_url": url,
        "title": title or "",
        "body_text": body,
        "published_date": date,
        "outlet_slug": slug,
        "source_type": "wayback",
    }
    try:
        enqueue_to_shard(article, SHARD_ID)
        existing_urls.add(url)
        articles_added += 1
        return True
    except:
        return False

# ============================================================
# CDX QUERY PATTERNS - Exhaustive coverage
# ============================================================

CDX_QUERIES = [
    # ---- TIMES OF INDIA ----
    ("timesofindia.indiatimes.com/articleshow*", 1000, None),
    ("timesofindia.indiatimes.com/news/*", 500, None),
    ("timesofindia.indiatimes.com/india/*", 300, None),
    ("timesofindia.indiatimes.com/world/*", 300, None),
    ("timesofindia.indiatimes.com/politics/*", 200, None),

    # ---- THE HINDU - month by month ----
    ("www.thehindu.com/2001/01/*", 500, None),
    ("www.thehindu.com/2001/02/*", 500, None),
    ("www.thehindu.com/2001/03/*", 500, None),
    ("www.thehindu.com/2001/04/*", 500, None),
    ("www.thehindu.com/2001/05/*", 500, None),
    ("www.thehindu.com/2001/06/*", 500, None),
    ("www.thehindu.com/2001/07/*", 500, None),
    ("www.thehindu.com/2001/08/*", 500, None),
    ("www.thehindu.com/2001/09/*", 500, None),
    ("www.thehindu.com/2001/10/*", 500, None),
    ("www.thehindu.com/2001/11/*", 500, None),
    ("www.thehindu.com/2001/12/*", 500, None),
    ("www.thehindu.com/2001/*/stories/*", 500, None),
    ("thehindu.com/2001/*", 300, None),

    # ---- INDIAN EXPRESS / EXPRESS INDIA ----
    ("www.expressindia.com/*", 500, None),
    ("expressindia.com/*", 500, None),
    ("indianexpress.com/*", 500, None),
    ("www.indianexpress.com/*", 500, None),

    # ---- HINDUSTAN TIMES ----
    ("www.hindustantimes.com/news/*", 500, None),
    ("www.hindustantimes.com/india/*", 300, None),
    ("www.hindustantimes.com/world/*", 200, None),
    ("www.hindustantimes.com/*", 500, None),

    # ---- NDTV ----
    ("ndtv.com/news/*", 500, None),
    ("www.ndtv.com/news/*", 500, None),
    ("ndtv.com/*", 300, None),
    ("www.ndtv.com/*", 300, None),

    # ---- REDIFF ----
    ("www.rediff.com/news/2001/jan/*", 200, None),
    ("www.rediff.com/news/2001/feb/*", 200, None),
    ("www.rediff.com/news/2001/mar/*", 200, None),
    ("www.rediff.com/news/2001/apr/*", 200, None),
    ("www.rediff.com/news/2001/may/*", 200, None),
    ("www.rediff.com/news/2001/jun/*", 200, None),
    ("www.rediff.com/news/2001/jul/*", 200, None),
    ("www.rediff.com/news/2001/aug/*", 200, None),
    ("www.rediff.com/news/2001/sep/*", 200, None),
    ("www.rediff.com/news/2001/oct/*", 200, None),
    ("www.rediff.com/news/2001/nov/*", 200, None),
    ("www.rediff.com/news/2001/dec/*", 200, None),
    ("www.rediff.com/news/*", 500, None),
    ("www.rediff.com/*", 300, None),

    # ---- OUTLOOK INDIA ----
    ("www.outlookindia.com/*", 500, None),
    ("outlookindia.com/*", 300, None),

    # ---- INDIA TODAY ----
    ("indiatoday.in/*", 500, None),
    ("www.indiatoday.in/*", 500, None),

    # ---- DECCAN HERALD ----
    ("www.deccanherald.com/*", 500, None),
    ("deccanherald.com/*", 300, None),

    # ---- TRIBUNE INDIA ----
    ("www.tribuneindia.com/*", 500, None),
    ("tribuneindia.com/*", 300, None),

    # ---- ECONOMIC TIMES ----
    ("economictimes.indiatimes.com/*", 500, None),

    # ---- LIVEMINT ----
    ("www.livemint.com/*", 300, None),

    # ---- MONEYCONTROL ----
    ("www.moneycontrol.com/*", 500, None),

    # ---- THE STATESMAN ----
    ("www.thestatesman.net/*", 500, None),

    # ---- TELEGRAPH INDIA ----
    ("telegraphindia.com/*", 500, None),
    ("www.telegraphindia.com/*", 500, None),

    # ---- DNA INDIA ----
    ("www.dnaindia.com/*", 500, None),

    # ---- DAILY PIONEER ----
    ("www.dailypioneer.com/*", 300, None),

    # ---- SIFY ----
    ("sify.com/news/*", 500, None),
    ("www.sify.com/*", 300, None),

    # ---- FRONTLINE ----
    ("frontline.in/*", 500, None),
    ("www.frontline.in/*", 300, None),

    # ---- BUSINESS STANDARD ----
    ("www.business-standard.com/*", 500, None),

    # ---- TEHELKA ----
    ("www.tehelka.com/*", 300, None),

    # ---- NEW INDIAN EXPRESS ----
    ("www.newindianexpress.com/*", 300, None),

    # ---- ASIAN AGE ----
    ("www.asianage.com/*", 300, None),

    # ---- DECCAN CHRONICLE ----
    ("www.deccanchronicle.com/*", 200, None),

    # ---- PTI / UNI wire stories ----
    ("www.ptinews.com/*", 200, None),
    ("www.uniindia.com/*", 200, None),

    # ---- SECTION-BASED for major outlets ----
    ("timesofindia.indiatimes.com/articleshow*art_id*", 500, None),
    ("www.thehindu.com/thehindu/*", 300, None),
    ("www.hindustantimes.com/chtml/*", 200, None),
    ("www.rediff.com/news/*htm", 500, None),
    ("www.outlookindia.com/full.asp*", 300, None),
    ("www.deccanherald.com/deccanherald/*", 300, None),
    ("www.tribuneindia.com/2001/*", 300, None),
]

# EVENT-SPECIFIC queries
EVENT_QUERIES = [
    # Gujarat earthquake Jan 26
    ("www.rediff.com/news/2001/jan/*", 300, None),
    ("www.thehindu.com/2001/01/*", 300, None),
    ("timesofindia.indiatimes.com/articleshow*quake*", 100, None),
    # Parliament attack Dec 13
    ("www.rediff.com/news/2001/dec/*", 300, None),
    ("www.thehindu.com/2001/12/*", 300, None),
    # 9/11 coverage
    ("www.rediff.com/news/2001/sep/*", 300, None),
    ("www.thehindu.com/2001/09/*", 300, None),
    # Agra Summit July
    ("www.rediff.com/news/2001/jul/*", 300, None),
    ("www.thehindu.com/2001/07/*", 300, None),
]


def phase1_collect_urls():
    """Phase 1: Collect all CDX URLs, deduplicate, save to file."""
    seen_urls = set()
    all_work = []  # (url, ts, slug)

    # Load previously collected URLs
    if os.path.exists(CDX_FILE):
        with open(CDX_FILE) as f:
            for line in f:
                d = json.loads(line.strip())
                seen_urls.add(d["url"])
                all_work.append((d["url"], d["ts"], d["slug"]))
        print(f"Loaded {len(seen_urls)} previously collected URLs", flush=True)

    queries = CDX_QUERIES + EVENT_QUERIES
    print(f"\n--- Phase 1: CDX Collection ({len(queries)} queries) ---\n", flush=True)

    for i, (pattern, limit, slug_override) in enumerate(queries):
        # Skip if we already have enough URLs
        if len(all_work) >= 5000:
            print(f"Reached 5000 URLs, stopping collection", flush=True)
            break

        print(f"[{i+1}/{len(queries)}] {pattern}", end="", flush=True)
        sys.stdout.flush()

        time.sleep(3)  # Rate limit
        results = cdx_query(pattern, limit=limit)

        new_count = 0
        batch = []
        for url, ts in results:
            if url in seen_urls:
                continue
            if not is_article_url(url):
                continue
            seen_urls.add(url)
            slug = slug_override or get_outlet_slug(url)
            batch.append({"url": url, "ts": ts, "slug": slug})
            new_count += 1

        # Append to file
        with open(CDX_FILE, "a") as f:
            for item in batch:
                f.write(json.dumps(item) + "\n")
        all_work.extend([(d["url"], d["ts"], d["slug"]) for d in batch])

        print(f" -> {len(results)} raw, {new_count} new ({len(all_work)} total)", flush=True)
        sys.stdout.flush()

    print(f"\n--- Total unique article URLs: {len(all_work)} ---\n", flush=True)
    return all_work


def phase2_fetch_and_enqueue(all_work):
    """Phase 2: Fetch articles from Wayback and enqueue."""
    global articles_added
    total = len(all_work)
    fetch_fail = 0
    extract_fail = 0

    print(f"--- Phase 2: Fetching {total} articles (3s rate limit) ---\n", flush=True)

    for i, (url, ts, slug) in enumerate(all_work):
        if articles_added >= 2000:
            print(f"\nReached 2000 target! Stopping.", flush=True)
            break

        # Skip if already in DB
        if url in existing_urls:
            continue

        if i % 100 == 0 and i > 0:
            print(f"\n=== Progress: {i}/{total}, fetched fails: {fetch_fail}, extract fails: {extract_fail}, added: {articles_added} ===\n", flush=True)

        print(f"[{i+1}] [{slug}] {url[:65]}", end="", flush=True)
        sys.stdout.flush()

        time.sleep(3)

        html = fetch_wayback(url, ts)
        if not html:
            fetch_fail += 1
            print(" -> FETCH FAIL", flush=True)
            continue

        data = extract_article(html, url)
        if not data:
            extract_fail += 1
            print(" -> EXTRACT FAIL", flush=True)
            continue

        date = data.get("date", "")
        if not date and ts:
            date = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"

        if enqueue_article(url, data["title"], data["body"], date, slug):
            print(f" -> OK [{len(data['body'])}ch] ({articles_added} total)", flush=True)
        else:
            print(" -> SKIP (dup/short)", flush=True)

    return articles_added


def main():
    global articles_added

    print("=" * 70, flush=True)
    print("MASSIVE 2001 SCRAPER v2", flush=True)
    print("=" * 70, flush=True)

    load_existing_urls()

    # Phase 1: Collect URLs
    all_work = phase1_collect_urls()

    # Phase 2: Fetch and enqueue
    articles_added = phase2_fetch_and_enqueue(all_work)

    print(f"\n{'='*70}", flush=True)
    print(f"DONE! TOTAL ARTICLES ADDED: {articles_added}", flush=True)
    print(f"{'='*70}", flush=True)


if __name__ == "__main__":
    main()
