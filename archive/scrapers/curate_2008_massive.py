"""Massive 2008 scraper - CDX for all 14 domains with section deep-dives."""

import sys
import time
import logging
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from urllib.parse import urlparse

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler('curate_2008_massive.log', mode='w'),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 12
RATE_LIMIT = 3

DOMAINS = [
    "timesofindia.indiatimes.com",
    "www.thehindu.com",
    "indianexpress.com",
    "www.hindustantimes.com",
    "ndtv.com",
    "rediff.com",
    "www.outlookindia.com",
    "indiatoday.in",
    "www.deccanherald.com",
    "www.tribuneindia.com",
    "economictimes.indiatimes.com",
    "www.livemint.com",
    "www.moneycontrol.com",
    "www.firstpost.com",
]

# Section paths to deep-dive per domain
SECTION_PATHS = {
    "timesofindia.indiatimes.com": [
        "/india", "/world", "/business", "/sports", "/city",
        "/elections", "/politics", "/environment",
    ],
    "www.thehindu.com": [
        "/news", "/news/national", "/news/international",
        "/business", "/sport", "/opinion", "/sci-tech",
        "/features", "/society",
    ],
    "indianexpress.com": [
        "/article", "/news", "/opinion", "/business",
        "/sports", "/india", "/world",
    ],
    "www.hindustantimes.com": [
        "/india-news", "/world-news", "/business",
        "/cricket", "/sports", "/cities",
    ],
    "ndtv.com": [
        "/india-news", "/world-news", "/business",
        "/sports", "/cities", "/south",
    ],
    "rediff.com": [
        "/news", "/news/report", "/business",
        "/cricket", "/sports", "/movies",
    ],
    "www.outlookindia.com": [
        "/national", "/world", "/business",
        "/sports", "/magazine",
    ],
    "indiatoday.in": [
        "/india", "/world", "/business",
        "/sports", "/headlines",
    ],
    "www.deccanherald.com": [
        "/content", "/news", "/national",
        "/international", "/business", "/sports",
    ],
    "www.tribuneindia.com": [
        "/news", "/national", "/international",
        "/business", "/sports", "/punjab",
    ],
    "economictimes.indiatimes.com": [
        "/markets", "/news", "/industry",
        "/wealth", "/tech", "/politics",
    ],
    "www.livemint.com": [
        "/money", "/markets", "/industry",
        "/politics", "/companies",
    ],
    "www.moneycontrol.com": [
        "/news", "/news/business", "/news/economy",
        "/news/politics", "/news/india",
    ],
    "www.firstpost.com": [
        "/news", "/politics", "/business",
        "/sports", "/world", "/india",
    ],
}

SKIP_PATTERNS = [
    "/photo", "/gallery", "/video", "/slideshow", "/topic", "/topic/",
    "/tag", "/author", "/login", "/subscribe", "/rss", "/feed",
    ".css", ".js", ".jpg", ".png", ".gif", ".ico", ".xml",
    "/print/", "/amp/", "/amp",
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


def cdx_query(url_pattern, from_date="20080101", to_date="20081231", limit=300):
    cdx_url = "https://web.archive.org/cdx/search/cdx"
    params = {
        "url": url_pattern,
        "output": "json",
        "from": from_date,
        "to": to_date,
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
        logger.debug(f"CDX error for {url_pattern}: {e}")
        return []


def get_outlet_slug(url):
    url_lower = url.lower()
    slug_map = {
        "timesofindia": "toi",
        "thehindu": "the_hindu",
        "indianexpress": "indian_express",
        "hindustantimes": "hindustan_times",
        "ndtv": "ndtv",
        "indiatoday": "india_today",
        "outlookindia": "outlook",
        "deccanherald": "deccan_herald",
        "tribuneindia": "the_tribune",
        "rediff": "rediff",
        "livemint": "livemint",
        "moneycontrol": "moneycontrol",
        "economictimes": "economic_times",
        "firstpost": "firstpost",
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
        logger.info(f"Progress: +{total_added} added, {total_skipped} skip, {total_errors} err | {len(seen_urls)} seen")
    return True


def main():
    global total_added, total_skipped, total_errors

    logger.info("=== 2008 MASSIVE SCRAPER ===")
    logger.info(f"Domains: {len(DOMAINS)}, Shard: {SHARD_ID}")

    # Phase 1: Domain-wide CDX (300 per domain)
    for domain in DOMAINS:
        logger.info(f"[DOMAIN] {domain}")
        urls = cdx_query(f"{domain}/*", limit=300)
        logger.info(f"  Found {len(urls)} URLs")
        for ts, orig in urls:
            process_url(ts, orig)
        logger.info(f"  Done. Total: {total_added}")

    # Phase 2: Section-based CDX (200 per section)
    for domain, sections in SECTION_PATHS.items():
        for section in sections:
            pattern = f"{domain}{section}/*"
            logger.info(f"[SECTION] {pattern}")
            urls = cdx_query(pattern, limit=200)
            if urls:
                logger.info(f"  Found {len(urls)} URLs")
            for ts, orig in urls:
                process_url(ts, orig)

    # Phase 3: Event-based CDX queries targeting Indian news domains
    event_queries = [
        "mumbai+attacks+26/11",
        "tata+nano+singur",
        "india+us+nuclear+deal",
        "financial+crisis+india+2008",
        "IPL+cricket+2008",
        "delhi+serial+blasts+2008",
        "ahmedabad+bombings+2008",
        "jaipur+blasts+2008",
        "chandrayaan+moon+mission",
        "aarushi+talwar+murder",
        "kashmir+elections+2008",
        "nandigram+west+bengal",
        "manmohan+singh+trust+vote",
        "raj+thackeray+mns",
        "kosi+river+flood+bihar",
        "assam+bomb+blasts+2008",
        "varun+gandhi+hate+speech",
        "stock+market+crash+india+2008",
        "cyclone+nisha+tamil+ndu",
        "bangalore+serial+blasts",
        "dantewada+naxal+attack",
    ]
    for query in event_queries:
        for domain in ["ndtv.com", "timesofindia.indiatimes.com", "www.thehindu.com",
                       "indianexpress.com", "www.hindustantimes.com"]:
            pattern = f"{domain}/*{query}*"
            logger.info(f"[EVENT] {pattern}")
            urls = cdx_query(pattern, limit=50)
            for ts, orig in urls:
                process_url(ts, orig)

    logger.info(f"=== COMPLETE ===")
    logger.info(f"Added: {total_added}, Skipped: {total_skipped}, Errors: {total_errors}")
    logger.info(f"Unique URLs seen: {len(seen_urls)}")
    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles enqueued: {total}")
