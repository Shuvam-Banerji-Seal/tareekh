"""Collect 2001 CDX URLs with 180s timeout per query."""
import requests, time, json, re, sys, os
from urllib.parse import urlparse

SESSION = requests.Session()
SESSION.headers['User-Agent'] = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36'

OUTPUT_FILE = "/home/shuvam/codes/indian_news/cdx_urls_2001.jsonl"
TIMEOUT = 180

def cdx_query(pattern, limit=300):
    api = "http://web.archive.org/cdx/search/cdx"
    params = {
        "url": pattern, "from": "20010101", "to": "20011231",
        "output": "text", "limit": limit,
        "fl": "original,timestamp",
        "filter": "statuscode:200", "collapse": "urlkey",
    }
    for attempt in range(3):
        try:
            resp = SESSION.get(api, params=params, timeout=TIMEOUT)
            if resp.status_code == 200 and resp.text.strip():
                results = []
                for line in resp.text.strip().split('\n'):
                    parts = line.split(' ', 1)
                    if len(parts) == 2:
                        results.append((parts[0], parts[1]))
                return results
            elif resp.status_code == 429:
                print(f"  Rate limited, sleep 60s...", flush=True)
                time.sleep(60)
        except requests.exceptions.Timeout:
            print(f"  Timeout (attempt {attempt+1}/3)", flush=True)
            time.sleep(10)
        except Exception as e:
            print(f"  Error (attempt {attempt+1}/3): {e}", flush=True)
            time.sleep(10)
    return []

def is_article_url(url):
    url_lower = url.lower()
    if re.search(r'\.(css|js|jpg|jpeg|png|gif|ico|xml|rss|pdf|mp3|mp4|avi|swf|bmp|svg)$', url_lower):
        return False
    if re.match(r'^https?://[^/]+/?$', url_lower):
        return False
    if any(p in url_lower for p in ['/index.', '/home.', '/default.', '/main.', '/sitemap']):
        return False
    if any(p in url_lower for p in ['/tag/', '/category/', '/author/', '/page/', '/search', '/rss']):
        return False
    path = urlparse(url).path
    if path.count('/') < 2:
        return False
    return True

PATTERNS = [
    ("timesofindia.indiatimes.com/articleshow*", 300),
    ("www.thehindu.com/2001/01/*", 300),
    ("www.thehindu.com/2001/02/*", 300),
    ("www.thehindu.com/2001/03/*", 300),
    ("www.thehindu.com/2001/04/*", 300),
    ("www.thehindu.com/2001/05/*", 300),
    ("www.thehindu.com/2001/06/*", 300),
    ("www.thehindu.com/2001/07/*", 300),
    ("www.thehindu.com/2001/08/*", 300),
    ("www.thehindu.com/2001/09/*", 300),
    ("www.thehindu.com/2001/10/*", 300),
    ("www.thehindu.com/2001/11/*", 300),
    ("www.thehindu.com/2001/12/*", 300),
    ("www.expressindia.com/*", 300),
    ("indianexpress.com/*", 300),
    ("www.hindustantimes.com/news/*", 300),
    ("ndtv.com/news/*", 300),
    ("www.ndtv.com/news/*", 300),
    ("www.rediff.com/news/2001/*", 300),
    ("www.rediff.com/news/*", 300),
    ("www.outlookindia.com/*", 300),
    ("indiatoday.in/*", 300),
    ("www.indiatoday.in/*", 300),
    ("www.deccanherald.com/*", 300),
    ("www.tribuneindia.com/*", 300),
    ("economictimes.indiatimes.com/*", 300),
    ("www.moneycontrol.com/*", 300),
    ("www.thestatesman.net/*", 300),
    ("telegraphindia.com/*", 300),
    ("www.telegraphindia.com/*", 300),
    ("sify.com/news/*", 300),
    ("frontline.in/*", 300),
    ("www.tehelka.com/*", 300),
    ("www.business-standard.com/*", 300),
    ("www.newindianexpress.com/*", 300),
    ("www.dnaindia.com/*", 300),
]

def main():
    seen = set()
    try:
        with open(OUTPUT_FILE) as f:
            for line in f:
                d = json.loads(line.strip())
                seen.add(d["url"])
        print(f"Loaded {len(seen)} existing URLs", flush=True)
    except:
        pass

    start_idx = int(sys.argv[1]) if len(sys.argv) > 1 else 0

    for i in range(start_idx, len(PATTERNS)):
        pattern, limit = PATTERNS[i]
        print(f"[{i+1}/{len(PATTERNS)}] CDX: {pattern}", end="", flush=True)

        results = cdx_query(pattern, limit=limit)
        new_count = 0
        batch = []
        for url, ts in results:
            if url in seen:
                continue
            if not is_article_url(url):
                continue
            seen.add(url)
            batch.append({"url": url, "ts": ts})
            new_count += 1

        with open(OUTPUT_FILE, "a") as f:
            for item in batch:
                f.write(json.dumps(item) + "\n")

        print(f" -> {len(results)} raw, {new_count} new ({len(seen)} total)", flush=True)
        sys.stdout.flush()

    print(f"\nDone! Total unique URLs: {len(seen)}", flush=True)

if __name__ == "__main__":
    main()
