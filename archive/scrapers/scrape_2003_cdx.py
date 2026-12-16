"""CDX-based scraper for 2003 Indian news articles - optimized version.

Phase 1: CDX queries with targeted patterns
Phase 2: Fetch content from Wayback Machine
Writes to shard 7.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import logging
import re
import json
import gc
from concurrent.futures import ThreadPoolExecutor, as_completed

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("scrape_2003_cdx.log", mode="w"),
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


def cdx_query(domain, url_suffix, from_date="20030101", to_date="20031231", limit=1000):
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
    try:
        resp = requests.get(CDX_BASE, params=params, timeout=90, headers=HEADERS)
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
        else:
            logger.debug(f"CDX {resp.status_code} for {domain}/{url_suffix}")
            return []
    except Exception as e:
        logger.debug(f"CDX error: {e}")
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
                # Try without id_ modifier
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


def main():
    from db_queue import enqueue_to_shard

    total_added = 0
    total_skipped = 0
    total_errors = 0
    seen = set()

    logger.info("=" * 60)
    logger.info("2003 CDX Scraper - Optimized")
    logger.info("=" * 60)

    # Phase 1: Collect URLs from CDX
    all_urls = []

    cdx_queries = [
        # Times of India
        ("timesofindia.indiatimes.com", "cms/*"),
        ("timesofindia.indiatimes.com", "articleshow/*"),
        ("timesofindia.indiatimes.com", "*articleshow*"),
        ("www1.timesofindia.indiatimes.com", "*"),

        # The Hindu - 2003 articles
        ("www.thehindu.com", "2003/*"),
        ("thehindu.com", "2003/*"),

        # Indian Express
        ("indianexpress.com", "*"),
        ("www.indianexpress.com", "*"),

        # Hindustan Times
        ("www.hindustantimes.com", "2003/*"),
        ("hindustantimes.com", "2003/*"),

        # NDTV
        ("ndtv.com", "*"),
        ("www.ndtv.com", "*"),

        # Rediff
        ("www.rediff.com", "news/2003/*"),
        ("www.rediff.com", "cricket/2003/*"),
        ("www.rediff.com", "money/2003/*"),
        ("rediff.com", "news/2003/*"),

        # Outlook India
        ("www.outlookindia.com", "*"),

        # India Today
        ("indiatoday.in", "*"),
        ("www.indiatoday.in", "*"),

        # Deccan Herald
        ("www.deccanherald.com", "*"),

        # Tribune India
        ("www.tribuneindia.com", "2003/*"),
    ]

    for domain, pattern in cdx_queries:
        logger.info(f"CDX: {domain}/{pattern}")
        results = cdx_query(domain, pattern, limit=1000)
        logger.info(f"  -> {len(results)} URLs")

        slug_map = {
            "timesofindia": "toi",
            "www1.timesofindia": "toi",
            "thehindu": "the_hindu",
            "www.thehindu": "the_hindu",
            "indianexpress": "indian_express",
            "www.indianexpress": "indian_express",
            "hindustantimes": "ht",
            "www.hindustantimes": "ht",
            "ndtv": "ndtv",
            "www.ndtv": "ndtv",
            "rediff": "rediff",
            "www.rediff": "rediff",
            "outlookindia": "outlook",
            "www.outlookindia": "outlook",
            "indiatoday": "india_today",
            "www.indiatoday": "india_today",
            "deccanherald": "deccan_herald",
            "www.deccanherald": "deccan_herald",
            "tribuneindia": "the_tribune",
            "www.tribuneindia": "the_tribune",
        }

        slug = slug_map.get(domain, domain.split(".")[-2])

        for url, ts in results:
            if url not in seen:
                seen.add(url)
                date = ts_to_date(ts)
                all_urls.append((url, ts, date, slug))

        time.sleep(2)

    logger.info(f"\nTotal unique URLs: {len(all_urls)}")

    # Phase 2: Fetch and process
    logger.info("\n[Phase 2] Fetching articles from Wayback Machine")

    for i, (url, ts, date, slug) in enumerate(all_urls):
        if total_added >= 2500:
            break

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
        if not str(pub_date).startswith("2003"):
            pub_date = date if date.startswith("2003") else "2003-01-01"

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

        enqueue_to_shard(article, 7)
        total_added += 1

        if total_added % 25 == 0:
            logger.info(f"  [{i+1}/{len(all_urls)}] Added: {total_added} | Skipped: {total_skipped} | Errors: {total_errors}")

        del html, data
        gc.collect()

    logger.info("\n" + "=" * 60)
    logger.info("COMPLETE")
    logger.info(f"Added: {total_added} | Skipped: {total_skipped} | Errors: {total_errors}")
    logger.info("=" * 60)

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to shard 7: {total}")
