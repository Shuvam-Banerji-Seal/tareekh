"""Research agent for Indian news articles from 2008 via Wayback Machine CDX API."""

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
        logging.FileHandler('curate_2008.log', mode='w'),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 12
RATE_LIMIT = 3

INDIAN_NEWS_DOMAINS = [
    "timesofindia.indiatimes.com",
    "thehindu.com",
    "indianexpress.com",
    "hindustantimes.com",
    "ndtv.com",
    "outlookindia.com",
    "frontline.in",
    "indiatoday.in",
    "deccanherald.com",
    "telegraphindia.com",
    "tribuneindia.com",
    "dnaindia.com",
    "livemint.com",
    "moneycontrol.com",
    "business-standard.com",
    "newindianexpress.com",
    "dailypioneer.com",
    "rediff.com",
    "sify.com",
]

EVENT_SEARCH_TERMS = [
    "mumbai attacks 26/11 taj hotel Oberoi",
    "singur tata nano west bengal",
    "india us nuclear deal 123 agreement",
    "financial crisis india stock market crash 2008",
    "IPL cricket inaugural season 2008",
    "delhi serial blasts september 2008",
    "ahmedabad bombings july 2008",
    "jaipur blasts may 2008",
    "assam bomb blasts october 2008",
    "kosi river flood bihar 2008",
    "chandrayaan moon mission india 2008",
    "arushi talwar murder case noida 2008",
    "kashmir elections november 2008",
    "nandigram west bengal 2008",
    "manmohan singh trust vote july 2008",
    "gujarat narendra modi elections 2007",
    "raj thackeray mns maharashtra north indians",
    "india inflation rising prices 2008",
    "varun gandhi hate speech pilibhit 2008",
    "cyclone nisha tamil nadu 2008",
    "bangalore serial blasts july 2008",
    "uttarakhand floods 2008",
    "dantewada naxal attack chhattisgarh 2008",
]

session = requests.Session()
session.headers.update({
    "User-Agent": "IndianNewsResearch/1.0 (Academic Research on Indian Politics)"
})

total_added = 0
total_skipped = 0
total_errors = 0


def fetch_with_backoff(url, max_retries=2):
    for attempt in range(max_retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (503, 429):
                time.sleep(5 * (2 ** attempt))
                continue
            return None
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            if attempt < max_retries - 1:
                time.sleep(3)
    return None


def cdx_query(domain, from_date="20080101", to_date="20081231", limit=100):
    """Query Wayback Machine CDX API for URLs from a domain in 2008."""
    cdx_url = "https://web.archive.org/cdx/search/cdx"
    params = {
        "url": f"{domain}/*",
        "output": "json",
        "from": from_date,
        "to": to_date,
        "limit": limit,
        "fl": "timestamp,original,statuscode,mimetype",
        "filter": ["statuscode:200", "mimetype:text/html"],
        "collapse": "urlkey",
    }

    try:
        resp = session.get(cdx_url, params=params, timeout=60)
        if resp.status_code != 200:
            logger.debug(f"CDX query failed for {domain}: {resp.status_code}")
            return []

        data = resp.json()
        if len(data) <= 1:
            return []

        urls = []
        for row in data[1:]:
            timestamp = row[0]
            original = row[1]
            urls.append((timestamp, original))

        return urls
    except Exception as e:
        logger.debug(f"CDX error for {domain}: {e}")
        return []


def extract_article_content(url, wayback_url=None):
    """Fetch and extract article content from Wayback Machine."""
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
        date = meta.date if meta and meta.date else "2008-01-01"

        if isinstance(date, str) and len(date) >= 4:
            if not date.startswith("2008"):
                date = f"2008-{date[5:]}" if len(date) > 5 else "2008-01-01"

        return {
            "title": title,
            "author": author,
            "published_date": date,
            "body_text": body,
        }
    except Exception as e:
        logger.debug(f"Extract error for {url}: {e}")
        return None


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
        "livemint": "livemint",
        "moneycontrol": "moneycontrol",
        "business-standard": "business_standard",
        "newindianexpress": "new_indian_express",
        "thehansindia": "the_hans_india",
        "dailypioneer": "daily_pioneer",
    }
    for domain, slug in slug_map.items():
        if domain in url_lower:
            return slug
    return "unknown"


SKIP_PATTERNS = [
    "/photo", "/gallery", "/video", "/slideshow", "/topic", "/topic/",
    "/tag", "/author", "/login", "/subscribe", "/rss", "/feed",
    ".css", ".js", ".jpg", ".png", ".gif", ".ico",
]


def process_url(timestamp, original_url):
    """Process a single URL from CDX results."""
    global total_added, total_skipped, total_errors

    wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"

    article_data = extract_article_content(original_url, wayback_url)
    if not article_data:
        total_errors += 1
        return False

    body = article_data.get("body_text", "")
    if len(body) < 100:
        total_skipped += 1
        return False

    outlet_slug = get_outlet_slug(original_url)

    article = {
        "canonical_url": original_url,
        "title": article_data.get("title", ""),
        "body_text": body,
        "published_date": article_data.get("published_date", "2008-01-01"),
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

    logger.info(f"Starting 2008 Indian news research agent")
    logger.info(f"Shard ID: {SHARD_ID}, Rate limit: {RATE_LIMIT}s")

    # Phase 1: Domain-based crawling
    for domain in INDIAN_NEWS_DOMAINS:
        logger.info(f"Processing domain: {domain}")

        urls = cdx_query(domain, from_date="20080101", to_date="20081231", limit=100)
        logger.info(f"  Found {len(urls)} URLs for {domain}")

        for timestamp, original_url in urls:
            if any(skip in original_url.lower() for skip in SKIP_PATTERNS):
                continue
            process_url(timestamp, original_url)

        logger.info(f"  Domain {domain} complete. Running total: {total_added} added")

    # Phase 2: Event-based searches
    logger.info("Processing event-based searches")

    for event_query in EVENT_SEARCH_TERMS:
        logger.info(f"Searching: {event_query}")

        cdx_url = "https://web.archive.org/cdx/search/cdx"
        params = {
            "url": f"*{event_query.replace(' ', '+')}*",
            "output": "json",
            "from": "20080101",
            "to": "20081231",
            "limit": 30,
            "fl": "timestamp,original,statuscode",
            "filter": "statuscode:200",
            "collapse": "urlkey",
        }

        try:
            resp = session.get(cdx_url, params=params, timeout=60)
            if resp.status_code != 200:
                continue

            data = resp.json()
            if len(data) <= 1:
                continue

            for row in data[1:]:
                timestamp = row[0]
                original = row[1]

                if not any(domain in original for domain in INDIAN_NEWS_DOMAINS):
                    continue

                process_url(timestamp, original)

        except Exception as e:
            logger.debug(f"Event search error: {e}")
            continue

    logger.info(f"RESEARCH COMPLETE")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped (short body): {total_skipped}")
    logger.info(f"Total errors: {total_errors}")
    logger.info(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to queue: {total}")
