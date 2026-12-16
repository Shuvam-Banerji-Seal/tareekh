"""CDX-based scraper for 2006 Indian news articles - comprehensive coverage.

Phase 1: CDX queries across all major Indian news domains with section patterns
Phase 2: Fetch content from Wayback Machine and enqueue to shard 10
Target: 772+ new articles to reach 2500+ total for 2006.
Key events: Mumbai train bombings (Jul 11), India-US nuclear deal,
Rajiv Gandhi assassination verdict, Bihar elections.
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
        logging.FileHandler("scrape_2006_cdx_v2.log", mode="a"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

RATE_LIMIT = 3
CDX_BASE = "http://web.archive.org/cdx/search/cdx"
WB_BASE = "https://web.archive.org/web"
SHARD_ID = 10
MIN_BODY = 300

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

SKIP_PATTERNS = [
    '.css', '.js', '.gif', '.jpg', '.jpeg', '.png', '.ico', '.svg',
    'logo', 'spacer', 'banner', 'advert', '/img/', '/images/',
    '.xml', '.txt', '.pdf', 'robots.txt', 'favicon', 'stylesheet',
    '/print/', '/printer/', 'printable', '/rss/', '/feed/',
    '/tag/', '/category/', '/author/', '/page/', '/search', '/login',
    '/register', '/subscribe', '/about', '/contact', '/privacy',
    '/terms', '/wp-admin', '/wp-content', '/wp-includes',
    '/static/', '/css/', '/js/', '/gallery/', '/video/', '/slideshow/',
    '/podcast/', '/sitemap', '/archives', '/newsletter',
    '/advertise', '/careers', '/jobs', '/help/', '/faq/',
]

SLUG_MAP = {
    "timesofindia.indiatimes.com": "toi",
    "www.thehindu.com": "the_hindu",
    "thehindu.com": "the_hindu",
    "indianexpress.com": "indian_express",
    "www.indianexpress.com": "indian_express",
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
    "www.livemint.com": "livemint",
    "livemint.com": "livemint",
    "www.moneycontrol.com": "moneycontrol",
    "moneycontrol.com": "moneycontrol",
    "www.thestatesman.net": "the_statesman",
    "thestatesman.net": "the_statesman",
    "www.thestatesman.com": "the_statesman",
    "thestatesman.com": "the_statesman",
    "telegraphindia.com": "the_telegraph",
    "www.telegraphindia.com": "the_telegraph",
    "www.dnaindia.com": "dna_india",
    "dnaindia.com": "dna_india",
    "www.firstpost.com": "firstpost",
    "firstpost.com": "firstpost",
    "sify.com": "sify",
    "www.sify.com": "sify",
    "news18.com": "news18",
    "www.news18.com": "news18",
    "ibnlive.in.com": "cnn_ibn",
    "www.ibnlive.in.com": "cnn_ibn",
    "oneindia.com": "oneindia",
    "www.oneindia.com": "oneindia",
    "mid-day.com": "mid_day",
    "www.mid-day.com": "mid_day",
    "zeenews.india.com": "zee_news",
    "www.zeenews.india.com": "zee_news",
    "frontline.in": "frontline",
    "www.frontline.in": "frontline",
    "asianage.com": "asian_age",
    "www.asianage.com": "asian_age",
    "www.deccanchronicle.com": "deccan_chronicle",
    "deccanchronicle.com": "deccan_chronicle",
}


def get_slug(domain):
    if domain in SLUG_MAP:
        return SLUG_MAP[domain]
    for key, val in SLUG_MAP.items():
        if key in domain:
            return val
    return domain.split(".")[-2]


def cdx_query(domain, url_suffix, from_date="20060101", to_date="20061231", limit=300):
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
    for attempt in range(2):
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
        if not body or len(body) < MIN_BODY:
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

        # Clean title
        if title:
            for suffix in [" - The Times of India", " - Times of India", " | The Hindu",
                            " - The Hindu", " - Indian Express", " - Hindustan Times",
                            " - NDTV.com", " - Rediff.com", " - Outlook India",
                            " - India Today", " - Deccan Herald", " - Tribune India",
                            " - Economic Times", " - Livemint", " - Moneycontrol",
                            " - News18", " - Zee News", " - Sify.com", " - DNA India",
                            " - The Telegraph", " - Firstpost", " - Oneindia",
                            " - Mid-Day", " - The Statesman", " - Frontline",
                            " - IBNLive", " - New Indian Express", " - Asian Age",
                            " - Deccan Chronicle"]:
                if suffix in title:
                    title = title.replace(suffix, "").strip()

        return {"title": title or "", "author": author or "", "published_date": date, "body_text": body}
    except:
        return None


def ts_to_date(ts):
    if len(ts) >= 8:
        return f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
    return ""


def main():
    from db_queue import enqueue_to_shard

    total_added = 0
    total_skipped = 0
    total_errors = 0
    seen = set()

    # Load existing CDX URLs to avoid re-discovering
    existing_urls = set()
    try:
        with open("/home/shuvam/codes/indian_news/cdx_urls_2006.jsonl") as f:
            for line in f:
                try:
                    d = json.loads(line.strip())
                    existing_urls.add(d.get("url", ""))
                except:
                    pass
    except:
        pass
    logger.info(f"Loaded {len(existing_urls)} existing CDX URLs")

    # Also load URLs already in DB
    import sqlite3
    conn = sqlite3.connect('/home/shuvam/codes/indian_news/data/news.db', timeout=30)
    db_urls = set()
    for row in conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2006%'"):
        if row[0]:
            db_urls.add(row[0].lower().rstrip("/"))
    conn.close()
    logger.info(f"Loaded {len(db_urls)} URLs already in DB for 2006")

    # Comprehensive CDX queries - domains x sections
    cdx_queries = []

    # Core domains with section-based patterns
    core_domains = [
        "timesofindia.indiatimes.com",
        "www.thehindu.com",
        "indianexpress.com",
        "www.hindustantimes.com",
        "ndtv.com",
        "www.rediff.com",
        "www.outlookindia.com",
        "indiatoday.in",
        "www.deccanherald.com",
        "www.tribuneindia.com",
        "economictimes.indiatimes.com",
        "www.livemint.com",
        "www.moneycontrol.com",
        "www.thestatesman.net",
        "telegraphindia.com",
        "www.dnaindia.com",
        "www.firstpost.com",
    ]

    sections = ["news/*", "india/*", "politics/*", "world/*", "business/*",
                 "elections/*", "opinion/*", "editorial/*", "national/*",
                 "international/*", "economy/*", "markets/*", "companies/*",
                 "interview/*", "special/*", "lead/*", "frontpage/*",
                 "top-stories/*", "latest-news/*", "city/*", "mumbai/*",
                 "delhi/*", "bangalore/*", "chennai/*", "kolkata/*",
                 "hyderabad/*", "pune/*", "court/*", "parliament/*",
                 "budget/*", "science/*", "technology/*", "sports/*",
                 "entertainment/*", "lifestyle/*", "education/*", "health/*"]

    # For each core domain, add wildcard + key sections
    for domain in core_domains:
        cdx_queries.append((domain, "*"))
        # Add 5 most productive section patterns
        for section in sections[:5]:
            cdx_queries.append((domain, section))

    # Domain-specific extra patterns
    extra_queries = [
        # TOI article URL pattern
        ("timesofindia.indiatimes.com", "articleshow/*"),
        ("timesofindia.indiatimes.com", "cms*"),
        # The Hindu date-based URLs
        ("www.thehindu.com", "2006/01/*"), ("www.thehindu.com", "2006/02/*"),
        ("www.thehindu.com", "2006/03/*"), ("www.thehindu.com", "2006/04/*"),
        ("www.thehindu.com", "2006/05/*"), ("www.thehindu.com", "2006/06/*"),
        ("www.thehindu.com", "2006/07/*"), ("www.thehindu.com", "2006/08/*"),
        ("www.thehindu.com", "2006/09/*"), ("www.thehindu.com", "2006/10/*"),
        ("www.thehindu.com", "2006/11/*"), ("www.thehindu.com", "2006/12/*"),
        ("thehindu.com", "2006/*"),
        # Rediff specific sections
        ("www.rediff.com", "news/*"),
        ("www.rediff.com", "news/2006/*"),
        ("www.rediff.com", "election/*"),
        ("www.rediff.com", "money/*"),
        ("www.rediff.com", "sports/*"),
        ("rediff.com", "*"),
        # Tribune date-based
        ("www.tribuneindia.com", "2006/*"),
        # HT extra
        ("www.hindustantimes.com", "story*"),
        ("hindustantimes.com", "*"),
        # Express India (old domain)
        ("expressindia.com", "*"),
        # Economic Times article pattern
        ("economictimes.indiatimes.com", "articleshow/*"),
        # NDTV extras
        ("www.ndtv.com", "*"),
        # Outlook extras
        ("outlookindia.com", "*"),
        # India Today extras
        ("www.indiatoday.in", "*"),
        # Deccan Herald extras
        ("deccanherald.com", "*"),
        # Tribune extras
        ("tribuneindia.com", "*"),
        # DNA extras
        ("dnaindia.com", "*"),
        # Firstpost extras
        ("firstpost.com", "*"),
        # Statesman extras
        ("thestatesman.net", "*"),
        ("thestatesman.com", "*"),
        # Telegraph extras
        ("www.telegraphindia.com", "*"),
        # Sify
        ("sify.com", "*"),
        # News18
        ("news18.com", "*"),
        ("www.news18.com", "*"),
        # IBNLive
        ("ibnlive.in.com", "*"),
        # Oneindia
        ("oneindia.com", "*"),
        # Mid-Day
        ("mid-day.com", "*"),
        # Zee News
        ("zeenews.india.com", "*"),
        # Frontline
        ("frontline.in", "*"),
        # Asian Age
        ("asianage.com", "*"),
        ("www.asianage.com", "*"),
        # Deccan Chronicle
        ("www.deccanchronicle.com", "*"),
        # Moneycontrol sections
        ("www.moneycontrol.com", "news/*"),
        ("www.moneycontrol.com", "stocks/*"),
        ("www.moneycontrol.com", "business/*"),
        # LiveMint sections
        ("www.livemint.com", "news/*"),
        ("www.livemint.com", "companies/*"),
        ("www.livemint.com", "money/*"),
        ("livemint.com", "*"),
        # Mumbai train bombing specific coverage
        ("timesofindia.indiatimes.com", "*mumbai*bomb*"),
        ("www.thehindu.com", "*mumbai*bomb*"),
        ("ndtv.com", "*mumbai*"),
        ("www.rediff.com", "*mumbai*"),
        # India-US nuclear deal
        ("www.thehindu.com", "*nuclear*"),
        ("indianexpress.com", "*nuclear*"),
        # Bihar elections
        ("timesofindia.indiatimes.com", "*bihar*"),
        ("www.rediff.com", "*bihar*"),
    ]

    cdx_queries.extend(extra_queries)

    logger.info("=" * 60)
    logger.info("2006 CDX Scraper - Comprehensive Coverage")
    logger.info(f"Total CDX queries planned: {len(cdx_queries)}")
    logger.info("=" * 60)

    all_urls = []
    queries_done = 0

    for domain, pattern in cdx_queries:
        queries_done += 1
        logger.info(f"[{queries_done}/{len(cdx_queries)}] CDX: {domain}/{pattern}")
        results = cdx_query(domain, pattern, limit=300)
        logger.info(f"  -> {len(results)} URLs")

        slug = get_slug(domain)
        new_count = 0
        for url, ts in results:
            url_key = url.lower().rstrip("/")
            if url_key in seen or url_key in existing_urls or url_key in db_urls:
                continue
            seen.add(url_key)
            date = ts_to_date(ts)
            all_urls.append((url, ts, date, slug))
            new_count += 1

        logger.info(f"    {new_count} new unique URLs")
        time.sleep(RATE_LIMIT)

    # Save discovered URLs
    with open("/home/shuvam/codes/indian_news/cdx_urls_2006.jsonl", "a") as f:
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
        if not str(pub_date).startswith("2006"):
            pub_date = date if date.startswith("2006") else "2006-06-15"

        article = {
            'canonical_url': url,
            'title': data.get("title", "") or "",
            'body_text': data.get("body_text", ""),
            'published_date': str(pub_date)[:10],
            'outlet_slug': slug,
            'source_type': 'wayback',
            'author': data.get("author", "") or "",
        }

        if len(article['body_text']) < MIN_BODY:
            total_skipped += 1
            del html, data
            gc.collect()
            continue

        enqueue_to_shard(article, SHARD_ID)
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
    print(f"\nTotal articles added to shard {SHARD_ID}: {total}")
