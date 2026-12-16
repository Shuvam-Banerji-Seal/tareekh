"""Research agent for Indian news articles from 2007 via Wayback Machine CDX API."""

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
        logging.FileHandler('curate_2007.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 11
RATE_LIMIT = 3
YEAR = 2007

session = requests.Session()
session.headers.update({
    "User-Agent": "IndianNewsResearch/1.0 (Academic Research on Indian Politics)"
})

total_added = 0
total_skipped = 0
total_errors = 0


def fetch_with_backoff(url, max_retries=3):
    for attempt in range(max_retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (503, 429):
                wait = 5 * (2 ** attempt)
                logger.warning(f"Rate limited ({resp.status_code}), waiting {wait}s")
                time.sleep(wait)
                continue
            return None
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            if attempt < max_retries - 1:
                time.sleep(5 * (2 ** attempt))
    return None


def cdx_query_prefix(url_prefix, from_date="20070101", to_date="20071231", limit=500):
    """Query Wayback Machine CDX API using matchType=prefix."""
    cdx_url = "https://web.archive.org/cdx/search/cdx"
    params = {
        "url": url_prefix,
        "matchType": "prefix",
        "output": "json",
        "from": from_date,
        "to": to_date,
        "limit": limit,
        "fl": "timestamp,original,statuscode",
        "collapse": "urlkey",
    }

    try:
        resp = session.get(cdx_url, params=params, timeout=120)
        if resp.status_code != 200:
            logger.debug(f"CDX query failed for {url_prefix}: {resp.status_code}")
            return []

        data = resp.json()
        if len(data) <= 1:
            return []

        urls = []
        for row in data[1:]:
            timestamp = row[0]
            original = row[1]
            status = row[2] if len(row) > 2 else ""
            if status == "200":
                urls.append((timestamp, original))

        return urls
    except Exception as e:
        logger.debug(f"CDX error for {url_prefix}: {e}")
        return []


def extract_article_content(url, wayback_url):
    """Fetch and extract article content from Wayback Machine."""
    try:
        resp = fetch_with_backoff(wayback_url)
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

        title = meta.title if meta and meta.title else None
        author = meta.author if meta and meta.author else None
        date = meta.date if meta and meta.date else None

        if not date:
            date = "2007-01-01"
        elif isinstance(date, str) and len(date) >= 4:
            if not date.startswith("2007"):
                date = f"2007-{date[5:]}" if len(date) > 5 else "2007-01-01"

        return {
            "title": title,
            "author": author,
            "published_date": date,
            "body_text": body,
        }
    except Exception as e:
        logger.debug(f"Extract error for {url}: {e}")
        return None


def is_article_url(url):
    """Filter out non-article URLs."""
    skip_patterns = [
        "/photo", "/gallery", "/video", "/slideshow", "/topic", "/topic/",
        "/tag", "/author", "/login", "/subscribe", "/rss", "/feed",
        ".css", ".js", ".jpg", ".png", ".gif", ".ico", ".xml",
        "/print/", "/email", "/share", "/comments",
    ]
    url_lower = url.lower()
    return not any(skip in url_lower for skip in skip_patterns)


def get_outlet_slug(url):
    """Derive outlet slug from URL."""
    url_lower = url.lower()
    slug_map = {
        "timesofindia": "toi",
        "thehindu": "the_hindu",
        "indianexpress": "indian_express",
        "hindustantimes": "hindustan_times",
        "ndtv": "ndtv",
        "indiatoday": "india_today",
        "outlookindia": "outlook",
        "frontline": "frontline",
        "telegraphindia": "the_telegraph",
        "deccanherald": "deccan_herald",
        "tribuneindia": "the_tribune",
        "dnaindia": "dna_india",
        "sify": "sify",
        "rediff": "rediff",
        "tehelka": "tehelka",
        "livemint": "livemint",
        "business-standard": "business_standard",
        "financialexpress": "financial_express",
        "economictimes": "economic_times",
    }
    for domain, slug in slug_map.items():
        if domain in url_lower:
            return slug
    return "unknown"


def process_url(timestamp, original_url):
    """Process a single URL from CDX results."""
    global total_added, total_skipped, total_errors

    if not is_article_url(original_url):
        return False

    wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"

    article_data = extract_article_content(original_url, wayback_url)
    if not article_data:
        total_errors += 1
        return False

    body = article_data.get("body_text", "")
    if len(body) < 100:
        logger.debug(f"Body too short ({len(body)} chars): {original_url}")
        total_skipped += 1
        return False

    outlet_slug = get_outlet_slug(original_url)

    article = {
        "canonical_url": original_url,
        "title": article_data.get("title", ""),
        "body_text": body,
        "published_date": article_data.get("published_date", "2007-01-01"),
        "outlet_slug": outlet_slug,
        "source_type": "wayback",
        "author": article_data.get("author", ""),
    }

    enqueue_to_shard(article, SHARD_ID)
    total_added += 1

    if total_added % 10 == 0:
        logger.info(f"Progress: {total_added} articles added, {total_skipped} skipped, {total_errors} errors")

    return True


def main():
    global total_added, total_skipped, total_errors

    logger.info(f"Starting 2007 Indian news research agent (v2)")
    logger.info(f"Shard ID: {SHARD_ID}")
    logger.info(f"Rate limit: {RATE_LIMIT}s")

    # The Hindu - URL pattern: www.thehindu.com/2007/MM/DD/stories/...
    # Process month by month for better coverage
    hindu_months = [
        ("www.thehindu.com/2007/01", "20070101", "20070131"),
        ("www.thehindu.com/2007/02", "20070201", "20070228"),
        ("www.thehindu.com/2007/03", "20070301", "20070331"),
        ("www.thehindu.com/2007/04", "20070401", "20070430"),
        ("www.thehindu.com/2007/05", "20070501", "20070531"),
        ("www.thehindu.com/2007/06", "20070601", "20070630"),
        ("www.thehindu.com/2007/07", "20070701", "20070731"),
        ("www.thehindu.com/2007/08", "20070801", "20070831"),
        ("www.thehindu.com/2007/09", "20070901", "20070930"),
        ("www.thehindu.com/2007/10", "20071001", "20071031"),
        ("www.thehindu.com/2007/11", "20071101", "20071130"),
        ("www.thehindu.com/2007/12", "20071201", "20071231"),
    ]

    logger.info(f"\n{'='*50}")
    logger.info(f"Processing: The Hindu (www.thehindu.com/2007)")
    logger.info(f"{'='*50}")

    for prefix, from_dt, to_dt in hindu_months:
        logger.info(f"  Fetching {prefix}...")
        urls = cdx_query_prefix(prefix, from_date=from_dt, to_date=to_dt, limit=500)
        logger.info(f"  Found {len(urls)} URLs for {prefix}")

        for timestamp, original_url in urls:
            process_url(timestamp, original_url)

        logger.info(f"  {prefix} complete. Running total: {total_added} added")

    # Try Indian Express with different URL patterns
    ie_patterns = [
        ("www.indianexpress.com/2007", "20070101", "20070630"),
        ("www.indianexpress.com/2007", "20070701", "20071231"),
        ("indianexpress.com/2007", "20070101", "20070630"),
        ("indianexpress.com/2007", "20070701", "20071231"),
    ]

    logger.info(f"\n{'='*50}")
    logger.info(f"Processing: Indian Express")
    logger.info(f"{'='*50}")

    for prefix, from_dt, to_dt in ie_patterns:
        logger.info(f"  Fetching {prefix}...")
        urls = cdx_query_prefix(prefix, from_date=from_dt, to_date=to_dt, limit=500)
        logger.info(f"  Found {len(urls)} URLs for {prefix}")

        for timestamp, original_url in urls:
            process_url(timestamp, original_url)

    # Try Hindustan Times
    ht_patterns = [
        ("www.hindustantimes.com/2007", "20070101", "20070630"),
        ("www.hindustantimes.com/2007", "20070701", "20071231"),
        ("hindustantimes.com/2007", "20070101", "20070630"),
    ]

    logger.info(f"\n{'='*50}")
    logger.info(f"Processing: Hindustan Times")
    logger.info(f"{'='*50}")

    for prefix, from_dt, to_dt in ht_patterns:
        logger.info(f"  Fetching {prefix}...")
        urls = cdx_query_prefix(prefix, from_date=from_dt, to_date=to_dt, limit=500)
        logger.info(f"  Found {len(urls)} URLs for {prefix}")

        for timestamp, original_url in urls:
            process_url(timestamp, original_url)

    # Try NDTV
    ndtv_patterns = [
        ("ndtv.com/news/india", "20070101", "20071231"),
        ("www.ndtv.com/news/india", "20070101", "20071231"),
        ("ndtv.com/news", "20070101", "20071231"),
    ]

    logger.info(f"\n{'='*50}")
    logger.info(f"Processing: NDTV")
    logger.info(f"{'='*50}")

    for prefix, from_dt, to_dt in ndtv_patterns:
        logger.info(f"  Fetching {prefix}...")
        urls = cdx_query_prefix(prefix, from_date=from_dt, to_date=to_dt, limit=500)
        logger.info(f"  Found {len(urls)} URLs for {prefix}")

        for timestamp, original_url in urls:
            process_url(timestamp, original_url)

    # Try Outlook India
    outlook_patterns = [
        ("www.outlookindia.com/2007", "20070101", "20071231"),
        ("outlookindia.com/2007", "20070101", "20071231"),
        ("www.outlookindia.com/article", "20070101", "20071231"),
    ]

    logger.info(f"\n{'='*50}")
    logger.info(f"Processing: Outlook India")
    logger.info(f"{'='*50}")

    for prefix, from_dt, to_dt in outlook_patterns:
        logger.info(f"  Fetching {prefix}...")
        urls = cdx_query_prefix(prefix, from_date=from_dt, to_date=to_dt, limit=500)
        logger.info(f"  Found {len(urls)} URLs for {prefix}")

        for timestamp, original_url in urls:
            process_url(timestamp, original_url)

    # Try India Today
    it_patterns = [
        ("www.indiatoday.in/2007", "20070101", "20071231"),
        ("indiatoday.in/2007", "20070101", "20071231"),
    ]

    logger.info(f"\n{'='*50}")
    logger.info(f"Processing: India Today")
    logger.info(f"{'='*50}")

    for prefix, from_dt, to_dt in it_patterns:
        logger.info(f"  Fetching {prefix}...")
        urls = cdx_query_prefix(prefix, from_date=from_dt, to_date=to_dt, limit=500)
        logger.info(f"  Found {len(urls)} URLs for {prefix}")

        for timestamp, original_url in urls:
            process_url(timestamp, original_url)

    # Try Times of India
    toi_patterns = [
        ("timesofindia.indiatimes.com/2007", "20070101", "20070630"),
        ("timesofindia.indiatimes.com/2007", "20070701", "20071231"),
        ("www.timesofindia.indiatimes.com/2007", "20070101", "20070630"),
    ]

    logger.info(f"\n{'='*50}")
    logger.info(f"Processing: Times of India")
    logger.info(f"{'='*50}")

    for prefix, from_dt, to_dt in toi_patterns:
        logger.info(f"  Fetching {prefix}...")
        urls = cdx_query_prefix(prefix, from_date=from_dt, to_date=to_dt, limit=500)
        logger.info(f"  Found {len(urls)} URLs for {prefix}")

        for timestamp, original_url in urls:
            process_url(timestamp, original_url)

    # Try Rediff
    rediff_patterns = [
        ("www.rediff.com/news/2007", "20070101", "20071231"),
        ("rediff.com/news/2007", "20070101", "20071231"),
    ]

    logger.info(f"\n{'='*50}")
    logger.info(f"Processing: Rediff")
    logger.info(f"{'='*50}")

    for prefix, from_dt, to_dt in rediff_patterns:
        logger.info(f"  Fetching {prefix}...")
        urls = cdx_query_prefix(prefix, from_date=from_dt, to_date=to_dt, limit=500)
        logger.info(f"  Found {len(urls)} URLs for {prefix}")

        for timestamp, original_url in urls:
            process_url(timestamp, original_url)

    # Try Frontline
    fl_patterns = [
        ("www.frontline.in/2007", "20070101", "20071231"),
        ("frontline.in/2007", "20070101", "20071231"),
    ]

    logger.info(f"\n{'='*50}")
    logger.info(f"Processing: Frontline")
    logger.info(f"{'='*50}")

    for prefix, from_dt, to_dt in fl_patterns:
        logger.info(f"  Fetching {prefix}...")
        urls = cdx_query_prefix(prefix, from_date=from_dt, to_date=to_dt, limit=500)
        logger.info(f"  Found {len(urls)} URLs for {prefix}")

        for timestamp, original_url in urls:
            process_url(timestamp, original_url)

    # Try Tribune India
    tribune_patterns = [
        ("www.tribuneindia.com/2007", "20070101", "20071231"),
        ("tribuneindia.com/2007", "20070101", "20071231"),
    ]

    logger.info(f"\n{'='*50}")
    logger.info(f"Processing: Tribune India")
    logger.info(f"{'='*50}")

    for prefix, from_dt, to_dt in tribune_patterns:
        logger.info(f"  Fetching {prefix}...")
        urls = cdx_query_prefix(prefix, from_date=from_dt, to_date=to_dt, limit=500)
        logger.info(f"  Found {len(urls)} URLs for {prefix}")

        for timestamp, original_url in urls:
            process_url(timestamp, original_url)

    logger.info(f"\n{'='*60}")
    logger.info(f"RESEARCH COMPLETE")
    logger.info(f"{'='*60}")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped (short body): {total_skipped}")
    logger.info(f"Total errors: {total_errors}")
    logger.info(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to queue: {total}")
