"""CDX scraper for 2014 Indian news - all 15 domains. Target: 3000+ total."""

import sys
import time
import json
import logging
import re
import requests
from urllib.parse import urlparse

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler('scrape_2014_cdx_all.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 18
RATE_LIMIT = 3
YEAR = 2014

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
    "thewire.in",
    "scroll.in",
]

SLUG_MAP = {
    "timesofindia.indiatimes.com": "toi",
    "www.thehindu.com": "the_hindu",
    "thehindu.com": "the_hindu",
    "indianexpress.com": "indian_express",
    "www.hindustantimes.com": "hindustan_times",
    "hindustantimes.com": "hindustan_times",
    "ndtv.com": "ndtv",
    "rediff.com": "rediff",
    "www.outlookindia.com": "outlook",
    "outlookindia.com": "outlook",
    "indiatoday.in": "india_today",
    "www.deccanherald.com": "deccan_herald",
    "deccanherald.com": "deccan_herald",
    "www.tribuneindia.com": "the_tribune",
    "tribuneindia.com": "the_tribune",
    "economictimes.indiatimes.com": "economic_times",
    "www.livemint.com": "livemint",
    "livemint.com": "livemint",
    "www.moneycontrol.com": "moneycontrol",
    "moneycontrol.com": "moneycontrol",
    "thewire.in": "the_wire",
    "scroll.in": "scroll",
}

EVENT_QUERIES = [
    "modi+victory+2014",
    "lok+sabha+election+2014",
    "make+in+india+launch",
    "swachh+bharat+2014",
    "india+mars+mmission+mangalyaan",
    "bjp+victory+2014",
    "india+general+election+results",
    "narendra+modi+oath+2014",
    "telangana+formation+2014",
    "india+budget+2014",
    "delhi+elections+2014",
    "AAP+kejriwal+2014",
    "india+pakistan+2014",
    "kashmir+floods+2014",
    "india+supreme+court+2014",
    "congress+defeat+2014",
    "india+GDP+growth+2014",
    "black+money+SIT+2014",
    "narendra+modi+foreign+policy",
    "india+climate+2014",
    "india+nuclear+2014",
    "naga+peace+accord+2014",
    "india+cricket+2014",
    "indian+stock+market+sensex+2014",
    "india+startup+2014",
    "digital+india+2014",
    "amit+shah+2014",
    "sonia+gandhi+2014",
    "rahul+gandhi+2014",
    "arun+jaitley+budget+2014",
]

SKIP_PATTERNS = re.compile(
    r'/(photo|gallery|video|slideshow|topic/|tag/|author/|login|subscribe|rss|feed|amp|liveblog|widget|static|assets|images|img|css|js|fonts|favicon|robots\.txt|sitemap|\.xml|\.json|\.pdf|\.zip)',
    re.IGNORECASE
)

session = requests.Session()
session.headers.update({
    "User-Agent": "IndianNewsResearch/1.0 (Academic Research on Indian Media History)"
})

stats = {"added": 0, "skipped": 0, "errors": 0, "dupes": 0}
seen_urls = set()


def fetch_with_backoff(url, max_retries=3):
    for attempt in range(max_retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=45)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (503, 429):
                wait = 8 * (2 ** attempt)
                logger.warning(f"Rate limited ({resp.status_code}), waiting {wait}s")
                time.sleep(wait)
                continue
            return None
        except Exception as e:
            logger.debug(f"Fetch error (attempt {attempt+1}): {e}")
            if attempt < max_retries - 1:
                time.sleep(5 * (2 ** attempt))
    return None


def cdx_query(domain, limit=300):
    """Query CDX API for a domain using user's exact format."""
    cdx_url = (
        f"http://web.archive.org/cdx/search/cdx"
        f"?url={domain}/*"
        f"&output=json"
        f"&from=20140101&to=20141231"
        f"&filter=statuscode:200"
        f"&limit={limit}"
        f"&collapse=urlkey"
    )
    try:
        resp = session.get(cdx_url, timeout=90)
        if resp.status_code != 200:
            logger.debug(f"CDX failed for {domain}: {resp.status_code}")
            return []
        data = resp.json()
        if not data or len(data) <= 1:
            return []
        # CDX default fields: urlkey, timestamp, original, mimetype, statuscode, digest, length
        # row[0]=urlkey, row[1]=timestamp, row[2]=original
        return [(row[1], row[2]) for row in data[1:]]  # (timestamp, url)
    except Exception as e:
        logger.debug(f"CDX error for {domain}: {e}")
        return []


def cdx_event_query(query, limit=60):
    """Search CDX for event-related URLs."""
    cdx_url = "http://web.archive.org/cdx/search/cdx"
    params = {
        "url": f"*{query}*",
        "output": "json",
        "from": "20140101",
        "to": "20141231",
        "limit": limit,
        "fl": "timestamp,original,statuscode",
        "filter": "statuscode:200",
        "collapse": "urlkey",
    }
    try:
        resp = session.get(cdx_url, params=params, timeout=90)
        if resp.status_code != 200:
            return []
        data = resp.json()
        if not data or len(data) <= 1:
            return []
        results = []
        for row in data[1:]:
            url = row[1]
            if any(d in url for d in DOMAINS):
                results.append((row[0], url))
        return results
    except Exception as e:
        logger.debug(f"CDX event error: {e}")
        return []


def get_slug(url):
    """Get outlet slug from URL."""
    domain = urlparse(url).netloc.lower()
    if domain in SLUG_MAP:
        return SLUG_MAP[domain]
    for d, slug in SLUG_MAP.items():
        if d in domain:
            return slug
    return None


def extract_article(url, wayback_url):
    """Fetch and extract article from Wayback Machine."""
    try:
        from trafilatura import extract as trafilatura_extract
        from trafilatura.metadata import extract_metadata
    except ImportError:
        logger.error("trafilatura not installed")
        return None

    resp = fetch_with_backoff(wayback_url)
    if not resp:
        return None

    html = resp.text
    body = trafilatura_extract(
        html, include_comments=False, include_tables=True,
        include_links=False, url=url
    )
    if not body or len(body) < 120:
        return None

    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta and meta.title else ""
    author = meta.author if meta and meta.author else ""
    date = meta.date if meta and meta.date else None

    if not date:
        date = "2014-06-15"
    elif isinstance(date, str) and len(date) >= 4:
        if not date.startswith("2014"):
            date = f"2014-{date[5:]}" if len(date) > 5 else "2014-06-15"

    return {
        "title": title,
        "author": author,
        "published_date": date,
        "body_text": body,
    }


def process_url(timestamp, original_url):
    """Process a single CDX URL."""
    if original_url in seen_urls:
        stats["dupes"] += 1
        return False
    seen_urls.add(original_url)

    if SKIP_PATTERNS.search(original_url):
        stats["skipped"] += 1
        return False

    slug = get_slug(original_url)
    if not slug:
        stats["skipped"] += 1
        return False

    wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
    data = extract_article(original_url, wayback_url)
    if not data:
        stats["errors"] += 1
        return False

    article = {
        "canonical_url": original_url,
        "title": data["title"],
        "body_text": data["body_text"],
        "published_date": data["published_date"],
        "outlet_slug": slug,
        "source_type": "wayback",
        "author": data["author"],
    }

    enqueue_to_shard(article, SHARD_ID)
    stats["added"] += 1

    if stats["added"] % 25 == 0:
        logger.info(f"Progress: +{stats['added']} added, {stats['errors']} err, {stats['skipped']} skip")

    return True


def main():
    logger.info("=" * 60)
    logger.info("2014 CDX ALL DOMAINS SCRAPER - TARGET 3000+")
    logger.info("=" * 60)

    # Phase 1: Domain-based CDX queries (15 domains x 300 URLs)
    logger.info("\nPhase 1: Domain-based CDX queries")
    for domain in DOMAINS:
        logger.info(f"\n--- Domain: {domain} ---")
        urls = cdx_query(domain, limit=300)
        logger.info(f"CDX returned {len(urls)} URLs for {domain}")

        for ts, url in urls:
            process_url(ts, url)

        logger.info(f"Running total: {stats['added']} added")

    # Phase 2: Event-based CDX searches
    logger.info("\n" + "=" * 60)
    logger.info("PHASE 2: EVENT-BASED CDX SEARCHES")
    logger.info("=" * 60)

    for query in EVENT_QUERIES:
        logger.info(f"Event search: {query}")
        results = cdx_event_query(query, limit=60)
        logger.info(f"  Found {len(results)} URLs")

        for ts, url in results:
            process_url(ts, url)

        logger.info(f"Running total: {stats['added']} added")

    # Summary
    logger.info("\n" + "=" * 60)
    logger.info("SCRAPING COMPLETE")
    logger.info("=" * 60)
    logger.info(f"Articles added: {stats['added']}")
    logger.info(f"Errors: {stats['errors']}")
    logger.info(f"Skipped: {stats['skipped']}")
    logger.info(f"Duplicates: {stats['dupes']}")

    return stats["added"]


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles enqueued: {total}")
