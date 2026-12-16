"""CDX scraper for 2014 Indian news - targeted section paths per domain."""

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
        logging.FileHandler('scrape_2014_cdx_v2.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 18
RATE_LIMIT = 3
YEAR = 2014

CDX_QUERIES = [
    # Times of India
    ("timesofindia.indiatimes.com/india/*", "toi", 300),
    ("timesofindia.indiatimes.com/politics/*", "toi", 300),
    ("timesofindia.indiatimes.com/elections/*", "toi", 300),
    ("timesofindia.indiatimes.com/topic/*", "toi", 200),
    # The Hindu
    ("www.thehindu.com/news/*", "the_hindu", 300),
    ("www.thehindu.com/opinion/*", "the_hindu", 200),
    ("www.thehindu.com/business/*", "the_hindu", 200),
    # Indian Express
    ("indianexpress.com/article/*", "indian_express", 300),
    ("indianexpress.com/india/*", "indian_express", 300),
    # Hindustan Times
    ("www.hindustantimes.com/india-news/*", "hindustan_times", 300),
    ("www.hindustantimes.com/india/*", "hindustan_times", 300),
    ("www.hindustantimes.com/elections/*", "hindustan_times", 200),
    # NDTV
    ("www.ndtv.com/india-news/*", "ndtv", 300),
    ("www.ndtv.com/india/*", "ndtv", 300),
    ("www.ndtv.com/elections/*", "ndtv", 200),
    # Rediff
    ("www.rediff.com/news/*", "rediff", 300),
    ("www.rediff.com/news/report/*", "rediff", 300),
    # Outlook India
    ("www.outlookindia.com/national/*", "outlook", 300),
    ("www.outlookindia.com/story/*", "outlook", 300),
    ("www.outlookindia.com/website/story/*", "outlook", 300),
    # India Today
    ("indiatoday.in/india/*", "india_today", 300),
    ("indiatoday.in/elections/*", "india_today", 200),
    ("indiatoday.intoday.in/*", "india_today", 300),
    # Deccan Herald
    ("www.deccanherald.com/national/*", "deccan_herald", 300),
    ("www.deccanherald.com/content/*", "deccan_herald", 300),
    # Tribune India
    ("www.tribuneindia.com/news/*", "the_tribune", 300),
    ("www.tribuneindia.com/news/nation/*", "the_tribune", 300),
    # Economic Times
    ("economictimes.indiatimes.com/news/*", "economic_times", 300),
    ("economictimes.indiatimes.com/politics-nation/*", "economic_times", 300),
    # LiveMint
    ("www.livemint.com/*", "livemint", 300),
    # Moneycontrol
    ("www.moneycontrol.com/news/*", "moneycontrol", 300),
    # The Wire
    ("thewire.in/*", "the_wire", 300),
    # Scroll
    ("scroll.in/article/*", "scroll", 300),
    ("scroll.in/latest/*", "scroll", 200),
]

EVENT_QUERIES = [
    ("2014-indian-general-election", "indian_express"),
    ("lok-sabha-elections-2014", "the_hindu"),
    ("india-general-election-2014", "ndtv"),
    ("make-in-india", "toi"),
    ("swachh-bharat", "toi"),
    ("mangalyaan-mars-mission", "the_hindu"),
    ("modi-prime-minister", "ndtv"),
    ("telangana-new-state", "toi"),
    ("kashmir-floods-2014", "the_hindu"),
    ("union-budget-2014", "economic_times"),
    ("delhi-elections-2014", "toi"),
    ("arvind-kejriwal-2014", "ndtv"),
    ("narendra-modi-2014", "toi"),
    ("bjp-victory-2014", "toi"),
    ("black-money-sit-2014", "toi"),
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
            resp = session.get(url, timeout=60)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (503, 429):
                wait = 10 * (2 ** attempt)
                logger.warning(f"Rate limited ({resp.status_code}), waiting {wait}s")
                time.sleep(wait)
                continue
            return None
        except Exception as e:
            logger.debug(f"Fetch error (attempt {attempt+1}): {e}")
            if attempt < max_retries - 1:
                time.sleep(5 * (2 ** attempt))
    return None


def cdx_query(pattern, limit=300):
    """Query CDX API for a URL pattern."""
    cdx_url = (
        f"http://web.archive.org/cdx/search/cdx"
        f"?url={pattern}"
        f"&output=json"
        f"&from=20140101&to=20141231"
        f"&filter=statuscode:200"
        f"&filter=mimetype:text/html"
        f"&limit={limit}"
        f"&fl=original,timestamp"
        f"&collapse=urlkey"
    )
    try:
        resp = session.get(cdx_url, timeout=120)
        if resp.status_code != 200:
            logger.debug(f"CDX failed for {pattern}: {resp.status_code}")
            return []
        data = resp.json()
        if not data or len(data) <= 1:
            return []
        # data[0] is header: ["original", "timestamp"]
        return [(row[0], row[1]) for row in data[1:]]
    except Exception as e:
        logger.debug(f"CDX error for {pattern}: {e}")
        return []


def get_slug(url):
    """Get outlet slug from URL."""
    domain = urlparse(url).netloc.lower()
    slug_map = {
        "timesofindia.indiatimes.com": "toi",
        "www.thehindu.com": "the_hindu",
        "thehindu.com": "the_hindu",
        "indianexpress.com": "indian_express",
        "www.hindustantimes.com": "hindustan_times",
        "hindustantimes.com": "hindustan_times",
        "ndtv.com": "ndtv",
        "www.ndtv.com": "ndtv",
        "rediff.com": "rediff",
        "www.rediff.com": "rediff",
        "www.outlookindia.com": "outlook",
        "outlookindia.com": "outlook",
        "indiatoday.in": "india_today",
        "indiatoday.intoday.in": "india_today",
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
    if domain in slug_map:
        return slug_map[domain]
    for d, slug in slug_map.items():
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
        # Try to extract from URL
        import re as re2
        m = re2.search(r'/(\d{4})/(\d{2})/(\d{2})/', url)
        if m:
            y, mo, d = m.groups()
            if y == "2014":
                date = f"{y}-{mo}-{d}"
        if not date:
            m = re2.search(r'/(\d{4})/(\d{2})/', url)
            if m:
                y, mo = m.groups()
                if y == "2014":
                    date = f"{y}-{mo}-15"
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


def process_url(original_url, timestamp):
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
    logger.info("2014 CDX ALL DOMAINS V2 - TARGET 3000+")
    logger.info("=" * 60)

    # Phase 1: Section-based CDX queries
    logger.info("\nPhase 1: Section-based CDX queries")
    for pattern, expected_slug, limit in CDX_QUERIES:
        logger.info(f"\nCDX: {pattern} (limit={limit})")
        results = cdx_query(pattern, limit=limit)
        logger.info(f"  Found {len(results)} URLs")

        for url, ts in results:
            process_url(url, ts)

        logger.info(f"Running total: {stats['added']} added, {stats['errors']} err")

    # Phase 2: Event-based CDX searches
    logger.info("\n" + "=" * 60)
    logger.info("PHASE 2: EVENT-BASED CDX SEARCHES")
    logger.info("=" * 60)

    for query, _ in EVENT_QUERIES:
        logger.info(f"Event: {query}")
        results = cdx_query(f"*{query}*", limit=60)
        logger.info(f"  Found {len(results)} URLs")

        for url, ts in results:
            process_url(url, ts)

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
