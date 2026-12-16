"""CDX-based scraper for 2004 Indian news articles - expanded patterns.

Phase 1: CDX queries with expanded domain-specific patterns
Phase 2: Fetch content from Wayback Machine
Writes to shard 8.
Target: 2500+ articles.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import logging
import re
import json
import gc
from urllib.parse import urlparse

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("scrape_2004_cdx_all.log", mode="a"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

RATE_LIMIT = 3
CDX_BASE = "http://web.archive.org/cdx/search/cdx"
WB_BASE = "https://web.archive.org/web"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

SKIP_PATTERNS = [
    '.css', '.js', '.gif', '.jpg', '.jpeg', '.png', '.ico', '.svg',
    'logo', 'spacer', 'banner', 'advert', '/img/', '/images/',
    '.xml', '.txt', '.pdf', 'robots.txt', 'favicon', 'stylesheet',
    '/print/', '/printer/', 'printable', '/rss/', '/feed/',
]


def cdx_query(domain, url_suffix, from_date="20040101", to_date="20041231", limit=300):
    """Query CDX API. Returns list of (original_url, wayback_timestamp)."""
    params = [
        ("url", f"{domain}/{url_suffix}"),
        ("output", "json"),
        ("from", from_date),
        ("to", to_date),
        ("filter", "statuscode:200"),
        ("filter", "mimetype:text/html"),
        ("limit", limit),
        ("fl", "timestamp,original"),
        ("collapse", "urlkey"),
    ]
    for attempt in range(3):
        try:
            resp = requests.get(CDX_BASE, params=params, timeout=180, headers=HEADERS)
            if resp.status_code == 200:
                try:
                    data = resp.json()
                except:
                    return []
                if not data or len(data) <= 1:
                    return []
                results = []
                for row in data[1:]:
                    ts, url = row[0], row[1]
                    if any(skip in url.lower() for skip in SKIP_PATTERNS):
                        continue
                    results.append((url, ts))
                return results
            elif resp.status_code == 429:
                logger.warning(f"  Rate limited, sleep 60s...")
                time.sleep(60)
            else:
                logger.debug(f"CDX {resp.status_code} for {domain}/{url_suffix}")
                return []
        except requests.exceptions.Timeout:
            logger.warning(f"  Timeout (attempt {attempt+1}/3)")
            time.sleep(10)
        except Exception as e:
            logger.debug(f"  CDX error (attempt {attempt+1}/3): {e}")
            time.sleep(10)
    return []


def fetch_wayback(url, timestamp):
    """Fetch from Wayback Machine. Returns HTML or None."""
    wb_url = f"{WB_BASE}/{timestamp}id_/{url}"
    for attempt in range(3):
        try:
            resp = requests.get(wb_url, timeout=30, headers=HEADERS, allow_redirects=True)
            if resp.status_code == 200:
                return resp.text
            elif resp.status_code in (429, 503):
                time.sleep(2 ** (attempt + 2))
            elif resp.status_code == 404:
                wb_url2 = f"{WB_BASE}/{timestamp}/{url}"
                resp2 = requests.get(wb_url2, timeout=30, headers=HEADERS, allow_redirects=True)
                if resp2.status_code == 200:
                    return resp2.text
                return None
            else:
                return None
        except:
            time.sleep(2 ** attempt)
    return None


def extract_article(html, url):
    """Extract article from HTML using trafilatura."""
    try:
        from trafilatura import extract as te
        body = te(html, include_comments=False, include_tables=True, include_links=False, url=url)
        if not body or len(body) < 200:
            return None

        title = author = date = None
        try:
            from trafilatura.metadata import extract_metadata
            meta = extract_metadata(html, default_url=url)
            if meta:
                title, author, date = meta.title, meta.author, meta.date
        except:
            pass

        if not title:
            m = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', html, re.I)
            if m:
                title = m.group(1).strip()
            else:
                m = re.search(r'<title[^>]*>(.*?)</title>', html, re.I | re.S)
                if m:
                    title = re.sub(r'\s+', ' ', m.group(1)).strip()

        return {"title": title or "", "author": author or "", "published_date": date, "body_text": body}
    except:
        return None


def ts_to_date(ts):
    """CDX timestamp to YYYY-MM-DD."""
    if len(ts) >= 8:
        return f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
    return ""


SLUG_MAP = {
    "timesofindia.indiatimes.com": "toi",
    "www.thehindu.com": "the_hindu",
    "thehindu.com": "the_hindu",
    "indianexpress.com": "indian_express",
    "www.indianexpress.com": "indian_express",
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
    "www.livemint.com": "livemint",
    "livemint.com": "livemint",
}


def get_slug(domain):
    if domain in SLUG_MAP:
        return SLUG_MAP[domain]
    for key, val in SLUG_MAP.items():
        if key in domain:
            return val
    return domain.split(".")[-2]


def load_existing_urls(filepath):
    """Load already-processed URLs from JSONL file."""
    seen = set()
    try:
        with open(filepath) as f:
            for line in f:
                try:
                    d = json.loads(line.strip())
                    seen.add(d.get("url", ""))
                except:
                    pass
    except:
        pass
    return seen


def main():
    from db_queue import enqueue_to_shard

    total_added = 0
    total_skipped = 0
    total_errors = 0
    seen = set()
    all_urls = []

    # Load already-discovered URLs
    existing_file = "/home/shuvam/codes/indian_news/cdx_urls_2004.jsonl"
    existing_urls = load_existing_urls(existing_file)
    logger.info(f"Loaded {len(existing_urls)} existing CDX URLs")

    logger.info("=" * 60)
    logger.info("2004 CDX Scraper - Expanded Patterns (Round 2)")
    logger.info("=" * 60)

    # Expanded CDX queries - domain-specific patterns
    cdx_queries = [
        # Times of India - multiple URL patterns
        ("timesofindia.indiatimes.com", "articleshow/*"),
        ("timesofindia.indiatimes.com", "cms*"),
        ("timesofindia.indiatimes.com", "news/*"),
        ("timesofindia.indiatimes.com", "elections/*"),
        ("timesofindia.indiatimes.com", "india/*"),
        ("www1.timesofindia.indiatimes.com", "*"),
        ("timesofindia.indiatimes.com", "*"),

        # The Hindu - month-by-month with different path structures
        ("www.thehindu.com", "2004/01/*"),
        ("www.thehindu.com", "2004/02/*"),
        ("www.thehindu.com", "2004/03/*"),
        ("www.thehindu.com", "2004/04/*"),
        ("www.thehindu.com", "2004/05/*"),
        ("www.thehindu.com", "2004/06/*"),
        ("www.thehindu.com", "2004/07/*"),
        ("www.thehindu.com", "2004/08/*"),
        ("www.thehindu.com", "2004/09/*"),
        ("www.thehindu.com", "2004/10/*"),
        ("www.thehindu.com", "2004/11/*"),
        ("www.thehindu.com", "2004/12/*"),
        ("thehindu.com", "2004/*"),

        # Indian Express - multiple patterns
        ("indianexpress.com", "article/*"),
        ("indianexpress.com", "*election*"),
        ("indianexpress.com", "*news*"),
        ("indianexpress.com", "*politics*"),
        ("indianexpress.com", "*india*"),
        ("indianexpress.com", "*tsunami*"),
        ("www.indianexpress.com", "*"),

        # Hindustan Times
        ("www.hindustantimes.com", "news/*"),
        ("www.hindustantimes.com", "election*"),
        ("www.hindustantimes.com", "india/*"),
        ("www.hindustantimes.com", "*"),
        ("hindustantimes.com", "*"),

        # NDTV
        ("ndtv.com", "news/*"),
        ("ndtv.com", "elections/*"),
        ("ndtv.com", "india/*"),
        ("www.ndtv.com", "news/*"),
        ("ndtv.com", "*"),

        # Rediff - news sections
        ("www.rediff.com", "news/*"),
        ("www.rediff.com", "election/*"),
        ("www.rediff.com", "news/2004/*"),
        ("www.rediff.com", "*"),
        ("rediff.com", "*"),

        # Outlook India
        ("www.outlookindia.com", "news/*"),
        ("www.outlookindia.com", "election*"),
        ("www.outlookindia.com", "*"),
        ("outlookindia.com", "*"),

        # India Today
        ("indiatoday.in", "news/*"),
        ("indiatoday.in", "election*"),
        ("indiatoday.in", "*"),
        ("www.indiatoday.in", "*"),

        # Deccan Herald
        ("www.deccanherald.com", "news/*"),
        ("www.deccanherald.com", "*"),
        ("deccanherald.com", "*"),

        # Tribune India
        ("www.tribuneindia.com", "2004/*"),
        ("www.tribuneindia.com", "news/*"),
        ("www.tribuneindia.com", "*"),
        ("tribuneindia.com", "*"),

        # Economic Times
        ("economictimes.indiatimes.com", "news/*"),
        ("economictimes.indiatimes.com", "elections/*"),
        ("economictimes.indiatimes.com", "*"),
        ("economictimes.indiatimes.com", "articleshow/*"),

        # LiveMint
        ("www.livemint.com", "*"),
        ("livemint.com", "*"),
    ]

    for domain, pattern in cdx_queries:
        logger.info(f"CDX: {domain}/{pattern}")
        results = cdx_query(domain, pattern, limit=300)
        logger.info(f"  -> {len(results)} URLs")

        slug = get_slug(domain)

        new_count = 0
        for url, ts in results:
            if url in seen or url in existing_urls:
                continue
            seen.add(url)
            date = ts_to_date(ts)
            all_urls.append((url, ts, date, slug))
            new_count += 1

        logger.info(f"    {new_count} new unique URLs")
        time.sleep(RATE_LIMIT)

    # Save discovered URLs to JSONL
    with open(existing_file, "a") as f:
        for url, ts, date, slug in all_urls:
            f.write(json.dumps({"url": url, "ts": ts, "date": date, "slug": slug}) + "\n")

    logger.info(f"\nTotal new unique URLs to fetch: {len(all_urls)}")

    # Phase 2: Fetch and process
    logger.info("\n[Phase 2] Fetching articles from Wayback Machine")

    for i, (url, ts, date, slug) in enumerate(all_urls):
        time.sleep(RATE_LIMIT)

        html = fetch_wayback(url, ts)
        if not html:
            total_errors += 1
            continue

        data = extract_article(html, url)
        if not data:
            total_skipped += 1
            del html
            gc.collect()
            continue

        pub_date = data.get("published_date", "") or date
        if not str(pub_date).startswith("2004"):
            pub_date = date if date.startswith("2004") else "2004-06-15"

        article = {
            'canonical_url': url,
            'title': data.get("title", "") or "",
            'body_text': data.get("body_text", ""),
            'published_date': str(pub_date)[:10],
            'outlet_slug': slug,
            'source_type': 'wayback',
            'author': data.get("author", "") or "",
        }

        if len(article['body_text']) < 200:
            total_skipped += 1
            del html, data
            gc.collect()
            continue

        enqueue_to_shard(article, 8)
        total_added += 1

        if total_added % 25 == 0:
            logger.info(f"  [{i+1}/{len(all_urls)}] Added: {total_added} | Skipped: {total_skipped} | Errors: {total_errors}")

        del html, data
        gc.collect()

    logger.info("\n" + "=" * 60)
    logger.info("COMPLETE (Round 2)")
    logger.info(f"Added: {total_added} | Skipped: {total_skipped} | Errors: {total_errors}")
    logger.info("=" * 60)

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to shard 8: {total}")
