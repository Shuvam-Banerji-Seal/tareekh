"""2008 pass 2 - targeted CDX for missing domains with alt URL patterns."""

import sys
import time
import logging
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler('curate_2008_pass2.log', mode='w'),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 12
RATE_LIMIT = 3

# Domains that returned 0 or very few - use alternative patterns
ALT_QUERIES = [
    # indianexpress - try without www, try old URL structure
    ("indianexpress.com/*", 300),
    ("www.indianexpress.com/*", 300),
    ("expressindia.com/*", 300),  # old domain

    # hindustantimes
    ("hindustantimes.com/*", 300),
    ("www.hindustantimes.com/*", 300),
    ("hindustantimes.com/Story/*", 200),

    # ndtv - old domain was ndtv.com
    ("ndtv.com/*", 300),
    ("www.ndtv.com/*", 300),
    ("ndtv.com/news/*", 200),
    ("ndtv.com/india-news/*", 200),
    ("ndtv.com/profit/*", 200),
    ("ndtvprofit.com/*", 200),

    # outlookindia
    ("outlookindia.com/*", 300),
    ("www.outlookindia.com/*", 300),
    ("outlookindia.com/new/*", 200),
    ("outlookindia.com/article/*", 200),

    # indiatoday
    ("indiatoday.in/*", 300),
    ("www.indiatoday.in/*", 300),
    ("indiatoday.intoday.in/*", 300),  # old subdomain

    # firstpost - launched 2011, may not exist in 2008
    ("firstpost.com/*", 100),
    ("www.firstpost.com/*", 100),

    # moneycontrol - boost existing
    ("moneycontrol.com/*", 300),
    ("www.moneycontrol.com/*", 300),
    ("moneycontrol.com/news/*", 200),

    # Additional deep dives for existing domains
    ("timesofindia.indiatimes.com/articleshow/*", 300),
    ("timesofindia.indiatimes.com/*2008*", 300),
    ("www.thehindu.com/*2008*", 300),
    ("economictimes.indiatimes.com/articleshow/*", 300),
    ("www.deccanherald.com/content/*", 300),
    ("www.tribuneindia.com/news/*", 200),
    ("www.tribuneindia.com/2008/*", 200),
    ("livemint.com/*2008*", 200),
    ("www.livemint.com/*2008*", 200),
    ("rediff.com/news/*", 200),
    ("rediff.com/news/report/*", 200),
    ("rediff.com/business/*", 200),

    # DNA India
    ("dnaindia.com/*", 300),
    ("www.dnaindia.com/*", 300),

    # More sections for high-return domains
    ("timesofindia.indiatimes.com/city/*", 200),
    ("timesofindia.indiatimes.com/sports/*", 200),
    ("www.thehindu.com/sport/*", 200),
    ("www.thehindu.com/business/*", 200),
    ("www.thehindu.com/opinion/*", 200),
    ("www.hindustantimes.com/delhi/*", 200),
    ("www.hindustantimes.com/mumbai/*", 200),
]

SKIP_PATTERNS = [
    "/photo", "/gallery", "/video", "/slideshow", "/topic",
    "/tag", "/author", "/login", "/subscribe", "/rss", "/feed",
    ".css", ".js", ".jpg", ".png", ".gif", ".ico", ".xml",
    "/print/", "/amp/", "/ads/", "/Ads/",
]

session = requests.Session()
session.headers.update({
    "User-Agent": "IndianNewsResearch/1.0 (Academic Research)"
})

total_added = 0
total_skipped = 0
total_errors = 0
seen_urls = set()


def fetch_with_backoff(url, max_retries=2):
    for attempt in range(max_retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (503, 429):
                time.sleep(8 * (2 ** attempt))
                continue
            return None
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            if attempt < max_retries - 1:
                time.sleep(3)
    return None


def cdx_query(url_pattern, limit=300):
    cdx_url = "https://web.archive.org/cdx/search/cdx"
    params = {
        "url": url_pattern,
        "output": "json",
        "from": "20080101",
        "to": "20081231",
        "limit": limit,
        "fl": "timestamp,original,statuscode,mimetype",
        "filter": ["statuscode:200", "mimetype:text/html"],
        "collapse": "urlkey",
    }
    try:
        resp = session.get(cdx_url, params=params, timeout=90)
        if resp.status_code != 200:
            return []
        data = resp.json()
        if len(data) <= 1:
            return []
        return [(row[0], row[1]) for row in data[1:]]
    except Exception as e:
        logger.debug(f"CDX error: {e}")
        return []


def get_outlet_slug(url):
    url_lower = url.lower()
    slug_map = {
        "timesofindia": "toi",
        "thehindu": "the_hindu",
        "indianexpress": "indian_express",
        "expressindia": "indian_express",
        "hindustantimes": "hindustan_times",
        "ndtv": "ndtv",
        "ndtvprofit": "ndtv",
        "indiatoday": "india_today",
        "outlookindia": "outlook",
        "deccanherald": "deccan_herald",
        "tribuneindia": "the_tribune",
        "rediff": "rediff",
        "livemint": "livemint",
        "moneycontrol": "moneycontrol",
        "economictimes": "economic_times",
        "firstpost": "firstpost",
        "dnaindia": "dna_india",
    }
    for domain, slug in slug_map.items():
        if domain in url_lower:
            return slug
    return "unknown"


def extract_article(url, wayback_url=None):
    fetch_url = wayback_url or f"https://web.archive.org/web/2008/{url}"
    try:
        resp = fetch_with_backoff(fetch_url)
        if not resp:
            return None
        html = resp.text
        body = trafilatura_extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )
        if not body or len(body) < 100:
            return None
        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        date = meta.date if meta and meta.date else ""
        if date and len(str(date)) >= 4:
            ds = str(date)
            if not ds.startswith("2008"):
                date = f"2008-{ds[5:]}" if len(ds) > 5 else "2008-01-01"
        elif not date:
            date = "2008-01-01"
        return {"title": title, "author": author, "published_date": str(date), "body_text": body}
    except Exception as e:
        logger.debug(f"Extract error: {e}")
        return None


def process_url(timestamp, original_url):
    global total_added, total_skipped, total_errors
    if original_url in seen_urls:
        return False
    seen_urls.add(original_url)
    if any(skip in original_url.lower() for skip in SKIP_PATTERNS):
        return False
    wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
    article = extract_article(original_url, wayback_url)
    if not article:
        total_errors += 1
        return False
    body = article.get("body_text", "")
    if len(body) < 100:
        total_skipped += 1
        return False
    outlet_slug = get_outlet_slug(original_url)
    entry = {
        "canonical_url": original_url,
        "title": article.get("title", ""),
        "body_text": body,
        "published_date": article.get("published_date", "2008-01-01"),
        "outlet_slug": outlet_slug,
        "source_type": "wayback",
        "author": article.get("author", ""),
    }
    enqueue_to_shard(entry, SHARD_ID)
    total_added += 1
    if total_added % 25 == 0:
        logger.info(f"Progress: +{total_added} added, {total_skipped} skip, {total_errors} err")
    return True


def main():
    global total_added, total_skipped, total_errors
    logger.info("=== 2008 PASS 2 ===")

    for pattern, limit in ALT_QUERIES:
        logger.info(f"[CDX] {pattern} (limit={limit})")
        urls = cdx_query(pattern, limit=limit)
        if not urls:
            logger.info(f"  0 results")
            continue
        logger.info(f"  Found {len(urls)} URLs")
        for ts, orig in urls:
            process_url(ts, orig)
        logger.info(f"  Done. Total: {total_added}")

    logger.info(f"=== PASS 2 COMPLETE ===")
    logger.info(f"Added: {total_added}, Skipped: {total_skipped}, Errors: {total_errors}")
    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles enqueued: {total}")
