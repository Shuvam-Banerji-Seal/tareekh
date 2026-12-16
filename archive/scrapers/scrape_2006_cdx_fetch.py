"""Fetch and process 2006 articles from already-discovered CDX URLs.
Processes:
1. 330 unprocessed URLs from cdx_urls_2006.jsonl
2. 384 new TOI URLs from /tmp/cdx_2006_extra.jsonl  
3. Then retries CDX queries for missing domains with proper backoff.
Writes to shard 10.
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
        logging.FileHandler("scrape_2006_cdx_fetch.log", mode="a"),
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
    '/print/', '/printer/', 'printable', '/rss', '/feed',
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
    "frontline.in": "frontline",
    "www.frontline.in": "frontline",
    "asianage.com": "asian_age",
    "www.asianage.com": "asian_age",
    "www.deccanchronicle.com": "deccan_chronicle",
    "deccanchronicle.com": "deccan_chronicle",
    "www1.timesofindia.indiatimes.com": "toi",
}


def get_slug(domain):
    if domain in SLUG_MAP:
        return SLUG_MAP[domain]
    for key, val in SLUG_MAP.items():
        if key in domain:
            return val
    return domain.split(".")[-2]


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
                            " - Deccan Chronicle", " - rediff.com", " | Rediff"]:
                if suffix in title:
                    title = title.replace(suffix, "").strip()

        return {"title": title or "", "author": author or "", "published_date": date, "body_text": body}
    except:
        return None


def ts_to_date(ts):
    if len(ts) >= 8:
        return f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
    return ""


def is_article_url(url):
    """Check if URL looks like an article page."""
    path = urlparse(url).path.lower()
    if path.count("/") < 1:
        return False
    if any(skip in url.lower() for skip in SKIP_PATTERNS):
        return False
    if any(path.endswith(ext) for ext in [".jpg", ".jpeg", ".png", ".gif", ".pdf", ".css", ".js", ".xml", ".json"]):
        return False
    return True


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
                return []
        except requests.exceptions.Timeout:
            logger.warning(f"  Timeout (attempt {attempt+1}/3)")
            time.sleep(15)
        except Exception as e:
            if "Connection refused" in str(e) or "Max retries" in str(e):
                logger.warning(f"  Connection refused, sleep 30s (attempt {attempt+1}/3)")
                time.sleep(30)
            else:
                logger.debug(f"  CDX error (attempt {attempt+1}/3): {e}")
                time.sleep(15)
    return []


def main():
    from db_queue import enqueue_to_shard

    total_added = 0
    total_skipped = 0
    total_errors = 0

    # Load URLs already in DB
    conn = sqlite3.connect('/home/shuvam/codes/indian_news/data/news.db', timeout=30)
    db_urls = set()
    for row in conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2006%'"):
        if row[0]:
            db_urls.add(row[0].lower().rstrip("/"))
    conn.close()
    logger.info(f"Loaded {len(db_urls)} URLs already in DB for 2006")

    # Collect all URLs to process
    all_urls = []  # (url, ts, date, slug)

    # 1. Load unprocessed URLs from existing CDX file
    seen = set()
    try:
        with open("/home/shuvam/codes/indian_news/cdx_urls_2006.jsonl") as f:
            for line in f:
                try:
                    d = json.loads(line.strip())
                    url = d.get("url", "")
                    ts = d.get("ts", "")
                    slug = d.get("slug", "")
                    url_key = url.lower().rstrip("/")
                    if url_key not in db_urls and url_key not in seen:
                        if not slug:
                            domain = urlparse(url).netloc
                            slug = get_slug(domain)
                        date = ts_to_date(ts) if ts else ""
                        all_urls.append((url, ts, date, slug))
                        seen.add(url_key)
                except:
                    pass
    except:
        pass
    logger.info(f"Loaded {len(all_urls)} unprocessed URLs from CDX file")

    # 2. Load extra URLs from /tmp if they exist
    try:
        with open("/tmp/cdx_2006_extra.jsonl") as f:
            for line in f:
                try:
                    d = json.loads(line.strip())
                    url = d.get("url", "")
                    ts = d.get("ts", "")
                    url_key = url.lower().rstrip("/")
                    if url_key not in db_urls and url_key not in seen:
                        if not is_article_url(url):
                            continue
                        domain = urlparse(url).netloc
                        slug = get_slug(domain)
                        date = ts_to_date(ts) if ts else ""
                        all_urls.append((url, ts, date, slug))
                        seen.add(url_key)
                except:
                    pass
    except:
        pass
    logger.info(f"Total URLs after extra: {len(all_urls)}")

    # 3. Additional CDX queries for missing domains (with longer delays)
    missing_domains = [
        ("www.outlookindia.com", "news/*"),
        ("www.outlookindia.com", "archive/*"),
        ("outlookindia.com", "2006/*"),
        ("indiatoday.in", "news/*"),
        ("indiatoday.in", "story/*"),
        ("www.indiatoday.in", "2006/*"),
        ("www.livemint.com", "2006/*"),
        ("livemint.com", "News/*"),
        ("www.moneycontrol.com", "news/*"),
        ("www.moneycontrol.com", "mc/*"),
        ("telegraphindia.com", "2006/*"),
        ("www.dnaindia.com", "report/*"),
        ("dnaindia.com", "2006/*"),
        ("www.firstpost.com", "news/*"),
        ("www.thestatesman.com", "*"),
        ("www.thestatesman.net", "*"),
        ("www.deccanherald.com", "2006/*"),
        ("www.tribuneindia.com", "2006/*"),
        ("economictimes.indiatimes.com", "articleshow/*"),
        ("sify.com", "news/*"),
        ("sify.com", "2006/*"),
        ("news18.com", "*"),
        ("www.news18.com", "news/*"),
        ("oneindia.com", "news/*"),
        ("oneindia.com", "*"),
        ("frontline.in", "2006/*"),
        ("www.frontline.in", "*"),
        ("www.asianage.com", "2006/*"),
        ("asianage.com", "*"),
        ("www.mid-day.com", "*"),
        # More TOI patterns
        ("timesofindia.indiatimes.com", "articleshow/*"),
        ("timesofindia.indiatimes.com", "articleshow.asp*"),
        # More The Hindu patterns
        ("www.thehindu.com", "2006/01/*"),
        ("www.thehindu.com", "2006/02/*"),
        ("www.thehindu.com", "2006/03/*"),
        ("www.thehindu.com", "2006/04/*"),
        ("www.thehindu.com", "2006/05/*"),
        ("www.thehindu.com", "2006/06/*"),
        ("www.thehindu.com", "2006/07/*"),
        ("www.thehindu.com", "2006/08/*"),
        ("www.thehindu.com", "2006/09/*"),
        ("www.thehindu.com", "2006/10/*"),
        ("www.thehindu.com", "2006/11/*"),
        ("www.thehindu.com", "2006/12/*"),
        ("thehindu.com", "2006/*"),
        # More IE patterns
        ("indianexpress.com", "article/*"),
        ("www.indianexpress.com", "*"),
        ("expressindia.com", "*"),
        # More NDTV
        ("ndtv.com", "news/*"),
        ("www.ndtv.com", "*"),
        # More Rediff
        ("www.rediff.com", "news/*"),
        ("www.rediff.com", "news/2006/*"),
        ("www.rediff.com", "money/*"),
        ("www.rediff.com", "sports/*"),
        ("rediff.com", "*"),
        # More HT
        ("www.hindustantimes.com", "story*"),
        ("www.hindustantimes.com", "news/*"),
        ("hindustantimes.com", "*"),
    ]

    logger.info(f"Running {len(missing_domains)} additional CDX queries...")
    for domain, pattern in missing_domains:
        logger.info(f"CDX: {domain}/{pattern}")
        results = cdx_query(domain, pattern, limit=300)
        logger.info(f"  -> {len(results)} URLs")

        slug = get_slug(domain)
        new_count = 0
        for url, ts in results:
            url_key = url.lower().rstrip("/")
            if url_key in seen or url_key in db_urls:
                continue
            if not is_article_url(url):
                continue
            seen.add(url_key)
            date = ts_to_date(ts)
            all_urls.append((url, ts, date, slug))
            new_count += 1

        logger.info(f"    {new_count} new unique URLs")
        time.sleep(5)  # Longer delay to avoid rate limiting

    logger.info(f"\nTotal URLs to fetch: {len(all_urls)}")

    # Save all discovered URLs
    with open("/home/shuvam/codes/indian_news/cdx_urls_2006.jsonl", "a") as f:
        for url, ts, date, slug in all_urls:
            f.write(json.dumps({"url": url, "ts": ts, "date": date, "slug": slug}) + "\n")

    # Phase 2: Fetch and process
    logger.info("\n[Phase 2] Fetching articles from Wayback Machine")

    for i, (url, ts, date, slug) in enumerate(all_urls):
        if not ts:
            continue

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
            pub_date = date if date and date.startswith("2006") else "2006-06-15"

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
