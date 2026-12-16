"""CDX-based scraper for 2004 Indian news articles - focused approach.
Streams CDX -> fetch -> enqueue immediately. No intermediate storage.
Writes to shard 8.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import logging
import re
import json
import gc
import sqlite3
from urllib.parse import urlparse

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("scrape_2004_cdx_focused.log", mode="w"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

RATE_LIMIT = 3
CDX_BASE = "http://web.archive.org/cdx/search/cdx"
WB_BASE = "https://web.archive.org/web"
SHARD_ID = 8

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
}

SKIP_PATTERNS = [
    '.css', '.js', '.gif', '.jpg', '.jpeg', '.png', '.ico', '.svg',
    'logo', 'spacer', 'banner', 'advert', '/img/', '/images/',
    '.xml', '.txt', '.pdf', 'robots.txt', 'favicon', 'stylesheet',
    '/print/', '/printer/', 'printable', '/rss/', '/feed/',
    '/index.', '/home.', '/default.', '/main.', '/sitemap',
    '/tag/', '/category/', '/author/', '/page/', '/search',
]


def cdx_query(pattern, limit=300, timeout=90):
    params = [
        ("url", pattern),
        ("output", "json"),
        ("from", "20040101"),
        ("to", "20041231"),
        ("filter", "statuscode:200"),
        ("limit", limit),
        ("fl", "timestamp,original"),
        ("collapse", "urlkey"),
    ]
    for attempt in range(2):
        try:
            resp = requests.get(CDX_BASE, params=params, timeout=timeout, headers=HEADERS)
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
                    # Must have a real path
                    path = urlparse(url).path
                    if path.count('/') < 2:
                        continue
                    results.append((url, ts))
                return results
            elif resp.status_code == 429:
                time.sleep(30)
            return []
        except requests.exceptions.Timeout:
            time.sleep(5)
        except Exception:
            time.sleep(5)
    return []


def fetch_wayback(url, timestamp):
    wb_url = f"{WB_BASE}/{timestamp}id_/{url}"
    try:
        resp = requests.get(wb_url, timeout=25, headers=HEADERS, allow_redirects=True)
        if resp.status_code == 200:
            return resp.text
        if resp.status_code == 404:
            wb_url2 = f"{WB_BASE}/{timestamp}/{url}"
            resp2 = requests.get(wb_url2, timeout=25, headers=HEADERS, allow_redirects=True)
            if resp2.status_code == 200:
                return resp2.text
    except:
        pass
    return None


def extract_article(html, url):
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
    if len(ts) >= 8:
        return f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
    return ""


SLUG_MAP = {
    "timesofindia.indiatimes.com": "toi",
    "www1.timesofindia.indiatimes.com": "toi",
    "www.thehindu.com": "the_hindu",
    "thehindu.com": "the_hindu",
    "indianexpress.com": "indian_express",
    "www.indianexpress.com": "indian_express",
    "expressindia.com": "indian_express",
    "www.expressindia.com": "indian_express",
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
    "sify.com": "sify",
    "www.sify.com": "sify",
    "www.tehelka.com": "tehelka",
    "telegraphindia.com": "the_telegraph",
    "www.telegraphindia.com": "the_telegraph",
    "www.business-standard.com": "business_standard",
    "www.dnaindia.com": "dna",
    "www.newindianexpress.com": "new_indian_express",
    "frontline.in": "frontline",
    "www.frontline.in": "frontline",
    "www.moneycontrol.com": "moneycontrol",
    "www.thestatesman.net": "the_statesman",
}


def get_slug(domain):
    if domain in SLUG_MAP:
        return SLUG_MAP[domain]
    for key, val in SLUG_MAP.items():
        if key in domain:
            return val
    return domain.split(".")[-2]


def main():
    from db_queue import enqueue_to_shard

    total_added = 0
    total_skipped = 0
    total_errors = 0
    total_cdx_urls = 0
    seen_urls = set()

    # Get existing URLs from DB
    conn = sqlite3.connect("data/news.db")
    existing = set()
    for row in conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2004%'"):
        if row[0]:
            existing.add(row[0])
    conn.close()
    logger.info(f"Loaded {len(existing)} existing URLs from DB")

    logger.info("=" * 60)
    logger.info("2004 CDX Focused Scraper - Stream Mode")
    logger.info("=" * 60)

    # CDX queries - all domains, stream each result
    cdx_queries = [
        # The Hindu - month-by-month
        ("www.thehindu.com/2004/01/*", "the_hindu"),
        ("www.thehindu.com/2004/02/*", "the_hindu"),
        ("www.thehindu.com/2004/03/*", "the_hindu"),
        ("www.thehindu.com/2004/04/*", "the_hindu"),
        ("www.thehindu.com/2004/05/*", "the_hindu"),
        ("www.thehindu.com/2004/06/*", "the_hindu"),
        ("www.thehindu.com/2004/07/*", "the_hindu"),
        ("www.thehindu.com/2004/08/*", "the_hindu"),
        ("www.thehindu.com/2004/09/*", "the_hindu"),
        ("www.thehindu.com/2004/10/*", "the_hindu"),
        ("www.thehindu.com/2004/11/*", "the_hindu"),
        ("www.thehindu.com/2004/12/*", "the_hindu"),

        # Times of India
        ("timesofindia.indiatimes.com/cms*", "toi"),
        ("timesofindia.indiatimes.com/articleshow*", "toi"),
        ("timesofindia.indiatimes.com/*", "toi"),
        ("www1.timesofindia.indiatimes.com/*", "toi"),

        # Tribune India
        ("www.tribuneindia.com/2004/*", "the_tribune"),
        ("www.tribuneindia.com/*", "the_tribune"),

        # Hindustan Times
        ("www.hindustantimes.com/*", "hindustan_times"),
        ("hindustantimes.com/*", "hindustan_times"),

        # Rediff
        ("www.rediff.com/news/*", "rediff"),
        ("www.rediff.com/*", "rediff"),

        # Indian Express + ExpressIndia
        ("indianexpress.com/*", "indian_express"),
        ("www.expressindia.com/*", "indian_express"),
        ("expressindia.com/*", "indian_express"),

        # NDTV
        ("ndtv.com/*", "ndtv"),
        ("www.ndtv.com/*", "ndtv"),

        # Outlook India
        ("www.outlookindia.com/*", "outlook"),
        ("outlookindia.com/*", "outlook"),

        # India Today
        ("indiatoday.in/*", "india_today"),
        ("www.indiatoday.in/*", "india_today"),

        # Deccan Herald
        ("www.deccanherald.com/*", "deccan_herald"),
        ("deccanherald.com/*", "deccan_herald"),

        # Economic Times
        ("economictimes.indiatimes.com/*", "economic_times"),
        ("economictimes.indiatimes.com/articleshow*", "economic_times"),

        # Sify
        ("www.sify.com/*", "sify"),
        ("sify.com/*", "sify"),

        # Tehelka
        ("www.tehelka.com/*", "tehelka"),

        # Telegraph India
        ("www.telegraphindia.com/*", "the_telegraph"),
        ("telegraphindia.com/*", "the_telegraph"),

        # Business Standard
        ("www.business-standard.com/*", "business_standard"),

        # DNA
        ("www.dnaindia.com/*", "dna"),

        # Frontline
        ("frontline.in/*", "frontline"),
        ("www.frontline.in/*", "frontline"),

        # LiveMint
        ("www.livemint.com/*", "livemint"),
        ("livemint.com/*", "livemint"),

        # New Indian Express
        ("www.newindianexpress.com/*", "new_indian_express"),

        # The Statesman
        ("www.thestatesman.net/*", "the_statesman"),

        # Moneycontrol
        ("www.moneycontrol.com/*", "moneycontrol"),
    ]

    # Collect all CDX URLs first, then fetch
    all_cdx = []  # (url, ts, slug)

    for pattern, slug in cdx_queries:
        logger.info(f"CDX: {pattern} [{slug}]")
        results = cdx_query(pattern, limit=300, timeout=90)
        logger.info(f"  -> {len(results)} URLs")

        for url, ts in results:
            if url in seen_urls or url in existing:
                continue
            seen_urls.add(url)
            all_cdx.append((url, ts, slug))

        time.sleep(2)

    total_cdx_urls = len(all_cdx)
    logger.info(f"\nTotal unique article URLs: {total_cdx_urls}")
    logger.info(f"Starting fetch (target: 1200+ articles)...\n")

    # Fetch and process
    for i, (url, ts, slug) in enumerate(all_cdx):
        if total_added >= 1300:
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

        date = ts_to_date(ts)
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

        enqueue_to_shard(article, SHARD_ID)
        total_added += 1

        if total_added % 25 == 0:
            logger.info(f"  [{i+1}/{total_cdx_urls}] Added: {total_added} | Errors: {total_errors} | Skipped: {total_skipped}")

        del html, data
        gc.collect()

    logger.info("\n" + "=" * 60)
    logger.info("COMPLETE")
    logger.info(f"CDX URLs: {total_cdx_urls}")
    logger.info(f"Added: {total_added} | Errors: {total_errors} | Skipped: {total_skipped}")
    logger.info("=" * 60)

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to shard {SHARD_ID}: {total}")
