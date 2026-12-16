"""Collect 2001 CDX URLs from all domains - save to file for Phase 2."""
import requests, time, json, sys, os

SESSION = requests.Session()
SESSION.headers['User-Agent'] = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'

OUTPUT = "/home/shuvam/codes/indian_news/cdx_urls_2001_v3.jsonl"

def cdx_query(pattern, limit=1000, retries=3):
    """Query CDX API with retries."""
    api = "http://web.archive.org/cdx/search/cdx"
    params = {
        "url": pattern,
        "from": "20010101", "to": "20011231",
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
                    print(f"  HTML response (504?), retry {attempt+1}", flush=True)
                    time.sleep(15)
                    continue
                results = []
                for line in resp.text.strip().split('\n'):
                    parts = line.split(' ', 1)
                    if len(parts) == 2:
                        results.append((parts[0].strip(), parts[1].strip()))
                return results
            elif resp.status_code == 429:
                wait = 60 * (attempt + 1)
                print(f"  429 rate limited, wait {wait}s", flush=True)
                time.sleep(wait)
            else:
                print(f"  HTTP {resp.status_code}, retry {attempt+1}", flush=True)
                time.sleep(10)
        except requests.exceptions.Timeout:
            print(f"  Timeout (attempt {attempt+1}/{retries})", flush=True)
            time.sleep(20)
        except Exception as e:
            print(f"  Error (attempt {attempt+1}): {e}", flush=True)
            time.sleep(10)
    return []

def is_article_url(url):
    """Filter for article URLs."""
    import re
    from urllib.parse import urlparse
    url_lower = url.lower()
    if re.search(r'\.(css|js|jpg|jpeg|png|gif|ico|xml|rss|pdf|mp3|mp4|avi|swf|bmp|svg|woff|ttf|eot|css\?.*|js\?.*)$', url_lower):
        return False
    skip = ['/index.', '/home.', '/default.', '/main.', '/sitemap', '/login', '/register',
            '/tag/', '/tags/', '/category/', '/author/', '/page/', '/search', '/rss', '/feed',
            '/gallery/', '/video/', '/photo/', '/podcast/', '/slideshow', '/print.',
            '/printer.', '/printerfriendly']
    for p in skip:
        if p in url_lower:
            return False
    path = urlparse(url).path
    if path in ('', '/', '/index.html', '/index.htm', '/default.htm', '/default.aspx'):
        return False
    # Must have real content path
    if '?' in url and ('art_id' in url_lower or 'art_ID' in url_lower or 'storyid' in url_lower or 'newsid' in url_lower):
        return True
    if path.count('/') >= 2:
        return True
    return False

# All CDX queries - (pattern, limit, description)
QUERIES = [
    # === TIMES OF INDIA ===
    ("timesofindia.indiatimes.com/articleshow*", 2000, "TOI articleshow"),
    ("timesofindia.indiatimes.com/news/*", 500, "TOI /news/"),
    ("timesofindia.indiatimes.com/india/*", 500, "TOI /india/"),
    ("timesofindia.indiatimes.com/world/*", 500, "TOI /world/"),

    # === THE HINDU - various URL patterns ===
    ("www.thehindu.com/2001/*", 1000, "Hindu 2001"),
    ("www.thehindu.com/thehindu/*", 500, "Hindu thehindu/"),
    ("thehindu.com/2001/*", 500, "Hindu bare 2001"),

    # === INDIAN EXPRESS / EXPRESS INDIA ===
    ("www.expressindia.com/*", 2000, "ExpressIndia"),
    ("www.expressindia.com/ie/*", 1000, "ExpressIndia /ie/"),
    ("www.expressindia.com/news/*", 500, "ExpressIndia /news/"),
    ("indianexpress.com/*", 1000, "IndianExpress"),
    ("www.indianexpress.com/*", 500, "IndianExpress www"),

    # === HINDUSTAN TIMES ===
    ("www.hindustantimes.com/*", 1000, "HT all"),
    ("www.hindustantimes.com/news/*", 500, "HT /news/"),
    ("www.hindustantimes.com/chtml/*", 500, "HT /chtml/"),

    # === NDTV ===
    ("ndtv.com/*", 500, "NDTV bare"),
    ("www.ndtv.com/*", 500, "NDTV www"),

    # === REDIFF ===
    ("www.rediff.com/news/2001/*", 2000, "Rediff news 2001"),
    ("www.rediff.com/news/*", 2000, "Rediff /news/"),
    ("www.rediff.com/*", 1000, "Rediff all"),

    # === OUTLOOK INDIA ===
    ("www.outlookindia.com/*", 2000, "Outlook all"),
    ("www.outlookindia.com/full*", 1000, "Outlook /full"),
    ("www.outlookindia.com/netarchive/*", 500, "Outlook archive"),

    # === INDIA TODAY ===
    ("indiatoday.in/*", 1000, "IndiaToday bare"),
    ("www.indiatoday.in/*", 1000, "IndiaToday www"),

    # === DECCAN HERALD ===
    ("www.deccanherald.com/*", 1000, "DeccanHerald"),
    ("www.deccanherald.com/deccanherald/*", 500, "DH /deccanherald/"),

    # === TRIBUNE INDIA ===
    ("www.tribuneindia.com/*", 1000, "Tribune all"),
    ("www.tribuneindia.com/2001/*", 500, "Tribune 2001"),

    # === ECONOMIC TIMES ===
    ("economictimes.indiatimes.com/*", 1000, "ET all"),
    ("economictimes.indiatimes.com/articleshow*", 500, "ET articleshow"),

    # === LIVEMINT ===
    ("www.livemint.com/*", 500, "Livemint"),

    # === MONEYCONTROL ===
    ("www.moneycontrol.com/*", 1000, "Moneycontrol"),

    # === THE STATESMAN ===
    ("www.thestatesman.net/*", 2000, "Statesman all"),

    # === TELEGRAPH INDIA ===
    ("telegraphindia.com/*", 1000, "Telegraph bare"),
    ("www.telegraphindia.com/*", 1000, "Telegraph www"),

    # === DNA INDIA ===
    ("www.dnaindia.com/*", 1000, "DNA India"),

    # === DAILY PIONEER ===
    ("www.dailypioneer.com/*", 500, "Daily Pioneer"),

    # === SIFY ===
    ("sify.com/*", 1000, "Sify bare"),
    ("www.sify.com/*", 500, "Sify www"),
    ("www.sify.com/news/*", 500, "Sify /news/"),

    # === FRONTLINE ===
    ("frontline.in/*", 1000, "Frontline bare"),
    ("www.frontline.in/*", 500, "Frontline www"),

    # === BUSINESS STANDARD ===
    ("www.business-standard.com/*", 1000, "BusinessStandard"),

    # === TEHELKA ===
    ("www.tehelka.com/*", 500, "Tehelka"),

    # === NEW INDIAN EXPRESS ===
    ("www.newindianexpress.com/*", 500, "NewIndianExpress"),

    # === ASIAN AGE ===
    ("www.asianage.com/*", 500, "AsianAge"),

    # === DECCAN CHRONICLE ===
    ("www.deccanchronicle.com/*", 500, "DeccanChronicle"),

    # === PTI ===
    ("www.ptinews.com/*", 300, "PTI"),

    # === ADDITIONAL PATTERNS ===
    # TOI old format
    ("timesofindia.indiatimes.com/articleshow.asp*", 1000, "TOI .asp"),
    # Rediff month pages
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
    # Outlook sub-sections
    ("www.outlookindia.com/article*", 500, "Outlook /article"),
    ("www.outlookindia.com/newsitem*", 300, "Outlook newsitem"),
    # Hindu stories
    ("www.thehindu.com/2001/*/stories/*", 1000, "Hindu stories"),
    # Express India sections
    ("www.expressindia.com/expressindia/*", 500, "EI /expressindia/"),
    ("www.expressindia.com/full*", 500, "EI /full"),
    # HT sections
    ("www.hindustantimes.com/chtml/*", 500, "HT chtml"),
    ("www.hindustantimes.com/htcity/*", 300, "HT city"),
    # Statesman sections
    ("www.thestatesman.net/news/*", 500, "Statesman news"),
    ("www.thestatesman.net/story*", 500, "Statesman story"),
    # Tribune sections
    ("www.tribuneindia.com/2001/*", 1000, "Tribune 2001 dated"),
    # Deccan Herald sections
    ("www.deccanherald.com/deccanherald/*", 500, "DH dated"),
    # Telegraph sections
    ("telegraphindia.com/2001/*", 500, "Telegraph 2001"),
    ("www.telegraphindia.com/2001/*", 500, "Telegraph www 2001"),
    # Moneycontrol sections
    ("www.moneycontrol.com/news/*", 500, "MC news"),
    ("www.moneycontrol.com/india/*", 300, "MC india"),
    # ET sections
    ("economictimes.indiatimes.com/news/*", 500, "ET news"),
    ("economictimes.indiatimes.com/articleshow*", 1000, "ET articleshow"),
]

def main():
    seen = set()
    # Load existing
    if os.path.exists(OUTPUT):
        with open(OUTPUT) as f:
            for line in f:
                try:
                    d = json.loads(line.strip())
                    seen.add(d["url"])
                except:
                    pass
        print(f"Loaded {len(seen)} existing URLs from {OUTPUT}", flush=True)

    start = int(sys.argv[1]) if len(sys.argv) > 1 else 0

    for i in range(start, len(QUERIES)):
        pattern, limit, desc = QUERIES[i]
        print(f"[{i+1}/{len(QUERIES)}] {desc}: {pattern} (limit={limit})", end="", flush=True)
        sys.stdout.flush()

        time.sleep(5)  # 5s between queries to avoid rate limits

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

        with open(OUTPUT, "a") as f:
            for item in batch:
                f.write(json.dumps(item) + "\n")

        print(f" -> {len(results)} raw, {new_count} new, {len(seen)} total", flush=True)
        sys.stdout.flush()

    print(f"\nDone! Total unique URLs: {len(seen)}", flush=True)

if __name__ == "__main__":
    main()
