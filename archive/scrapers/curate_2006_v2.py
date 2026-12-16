"""Enhanced research agent for Indian news articles from 2006 via Wayback Machine CDX API.

Strategy:
- More domains including regional/business outlets
- Section-specific CDX queries
- Monthly queries for temporal spread
- Event-based searches covering key 2006 stories
"""

import sys
import time
import logging
import requests
from datetime import datetime
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler('curate_2006_v2.log', mode='w'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 10
RATE_LIMIT = 3
YEAR = 2006

INDIAN_NEWS_DOMAINS = [
    "timesofindia.indiatimes.com",
    "thehindu.com",
    "indianexpress.com",
    "hindustantimes.com",
    "ndtv.com",
    "rediff.com",
    "outlookindia.com",
    "frontline.in",
    "indiatoday.in",
    "deccanherald.com",
    "telegraphindia.com",
    "tribuneindia.com",
    "dnaindia.com",
    "sify.com",
    "newindianexpress.com",
    "dailypioneer.com",
    "business-standard.com",
    "livemint.com",
    "moneycontrol.com",
    "thehansindia.com",
    "navhindtimes.com",
    "thestatesman.com",
    "assamtribune.com",
]

SECTION_PATHS = [
    "/news/",
    "/politics/",
    "/india/",
    "/world/",
    "/business/",
    "/economy/",
    "/elections/",
]

EVENT_SEARCH_TERMS = [
    "mumbai train bombings july 2006",
    "mumbai serial blasts 7/11 2006",
    "india us nuclear deal 2006",
    "india nuclear agreement hyde act 2006",
    "manmohan singh bush nuclear 2006",
    "india economy growth 2006",
    "india cricket 2006",
    "india pakistan relations 2006",
    "kashmir 2006",
    "naxal maoist india 2006",
    "india budget 2006 chidambaram",
    "sonia gandhi congress 2006",
    "supreme court india 2006",
    "reservation OBC quota 2006",
    "AIIMS doctors strike 2006",
    "india china border 2006",
    "SAARC summit 2006",
    "UP elections 2007 preparation 2006",
    "gujarat modi 2006",
    "tamil nadu karunanidhi 2006",
    "punjab elections 2007 2006",
    "uttarakhand formation 2006",
    "special economic zones SEZ 2006",
    "narmada dam 2006",
    "india US relations 2006",
    "india japan relations 2006",
    "FDI india 2006",
    "outsourcing india 2006",
    "IT sector india 2006",
    "real estate boom india 2006",
    "stock market india sensex 2006",
    "commonwealth games delhi 2006",
    "india afghanistan 2006",
    "iran nuclear india 2006",
    "UN security council india 2006",
    "right to education india 2006",
    "mid day meal scheme 2006",
    "national rural health mission 2006",
    "india satellite launch 2006",
    "ISRO india 2006",
]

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
            resp = session.get(url, timeout=45)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (503, 429):
                wait = 5 * (2 ** attempt)
                logger.warning(f"Rate limited ({resp.status_code}), waiting {wait}s")
                time.sleep(wait)
                continue
            return None
        except requests.exceptions.Timeout:
            logger.debug(f"Timeout attempt {attempt+1} for {url[:80]}")
            if attempt < max_retries - 1:
                time.sleep(5 * (2 ** attempt))
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            if attempt < max_retries - 1:
                time.sleep(5 * (2 ** attempt))
    return None


def cdx_query(url_pattern, from_date="20060101", to_date="20061231", limit=200):
    """Query Wayback Machine CDX API for URLs matching a pattern in 2006."""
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
        resp = session.get(cdx_url, params=params, timeout=120)
        if resp.status_code != 200:
            logger.debug(f"CDX query failed for {url_pattern}: {resp.status_code}")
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
    except requests.exceptions.Timeout:
        logger.warning(f"CDX timeout for {url_pattern}")
        return []
    except Exception as e:
        logger.debug(f"CDX error for {url_pattern}: {e}")
        return []


def extract_article_content(url, wayback_url=None):
    """Fetch and extract article content from Wayback Machine."""
    fetch_url = wayback_url or f"https://web.archive.org/web/2006/{url}"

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
        date = meta.date if meta and meta.date else "2006-01-01"

        if isinstance(date, str) and len(date) >= 4:
            if not date.startswith("2006"):
                import re
                url_date = re.search(r'/2006[-/](\d{2})[-/](\d{2})', url)
                if url_date:
                    date = f"2006-{url_date.group(1)}-{url_date.group(2)}"
                else:
                    date = "2006-01-01"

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
        "dnaindia": "dna",
        "sify": "sify",
        "rediff": "rediff",
        "newindianexpress": "new_indian_express",
        "dailypioneer": "daily_pioneer",
        "business-standard": "business_standard",
        "livemint": "livemint",
        "moneycontrol": "moneycontrol",
        "thehansindia": "the_hans_india",
        "navhindtimes": "navhind_times",
        "thestatesman": "the_statesman",
        "assamtribune": "assam_tribune",
    }
    for domain, slug in slug_map.items():
        if domain in url_lower:
            return slug
    return "unknown"


SKIP_PATTERNS = [
    "/photo", "/gallery", "/video", "/slideshow", "/topic", "/topic/",
    "/tag", "/author", "/login", "/subscribe", "/rss", "/feed",
    ".css", ".js", ".jpg", ".png", ".gif", ".ico", ".xml",
    "/print/", "/email/", "/share/", "/comment",
    "/archiv", "/sitemap", "/search", "/contact",
    "/weather", "/horoscope", "/astrology",
]


def is_article_url(url):
    """Check if URL looks like an article."""
    url_lower = url.lower()
    if any(skip in url_lower for skip in SKIP_PATTERNS):
        return False
    path = url_lower.split(".com")[-1] if ".com" in url_lower else url_lower
    if len(path) < 5:
        return False
    return True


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
        "published_date": article_data.get("published_date", "2006-01-01"),
        "outlet_slug": outlet_slug,
        "source_type": "wayback",
        "author": article_data.get("author", ""),
    }

    enqueue_to_shard(article, SHARD_ID)
    total_added += 1

    if total_added % 10 == 0:
        logger.info(f"Progress: {total_added} added, {total_skipped} skipped, {total_errors} errors")

    return True


def main():
    global total_added, total_skipped, total_errors

    logger.info(f"Starting enhanced 2006 Indian news research agent (v2)")
    logger.info(f"Shard ID: {SHARD_ID}, Rate limit: {RATE_LIMIT}s")

    # Phase 1: Domain-based CDX queries
    logger.info(f"\n{'='*60}")
    logger.info(f"PHASE 1: Domain-based CDX queries")
    logger.info(f"{'='*60}")

    for domain in INDIAN_NEWS_DOMAINS:
        logger.info(f"Processing domain: {domain}")
        urls = cdx_query(f"{domain}/*", from_date="20060101", to_date="20061231", limit=200)
        logger.info(f"  Found {len(urls)} URLs for {domain}")

        for timestamp, original_url in urls:
            if not is_article_url(original_url):
                continue
            process_url(timestamp, original_url)

        logger.info(f"  Domain {domain} complete. Running total: {total_added} added")

    # Phase 2: Section-specific queries for major domains
    logger.info(f"\n{'='*60}")
    logger.info(f"PHASE 2: Section-specific queries")
    logger.info(f"{'='*60}")

    major_domains = [
        "timesofindia.indiatimes.com",
        "thehindu.com",
        "indianexpress.com",
        "hindustantimes.com",
        "ndtv.com",
    ]

    for domain in major_domains:
        for section in SECTION_PATHS:
            pattern = f"{domain}{section}*"
            logger.info(f"Querying: {pattern}")
            urls = cdx_query(pattern, from_date="20060101", to_date="20061231", limit=80)
            if urls:
                logger.info(f"  Found {len(urls)} URLs")
                for timestamp, original_url in urls:
                    if not is_article_url(original_url):
                        continue
                    process_url(timestamp, original_url)
            logger.info(f"  Running total: {total_added} added")

    # Phase 3: Monthly queries for temporal spread
    logger.info(f"\n{'='*60}")
    logger.info(f"PHASE 3: Monthly queries")
    logger.info(f"{'='*60}")

    months = [
        ("20060101", "20060131"), ("20060201", "20060228"),
        ("20060301", "20060331"), ("20060401", "20060430"),
        ("20060501", "20060531"), ("20060601", "20060630"),
        ("20060701", "20060731"), ("20060801", "20060831"),
        ("20060901", "20060930"), ("20061001", "20061031"),
        ("20061101", "20061130"), ("20061201", "20061231"),
    ]

    for from_date, to_date in months:
        month_name = datetime.strptime(from_date, "%Y%m%d").strftime("%B %Y")
        logger.info(f"Querying month: {month_name}")

        for domain in ["thehindu.com", "ndtv.com", "rediff.com"]:
            urls = cdx_query(f"{domain}/*", from_date=from_date, to_date=to_date, limit=40)
            if urls:
                for timestamp, original_url in urls:
                    if not is_article_url(original_url):
                        continue
                    process_url(timestamp, original_url)

        logger.info(f"  Month {month_name} complete. Running total: {total_added} added")

    # Phase 4: Event-based searches
    logger.info(f"\n{'='*60}")
    logger.info(f"PHASE 4: Event-based searches")
    logger.info(f"{'='*60}")

    for event_query in EVENT_SEARCH_TERMS:
        logger.info(f"Searching: {event_query}")

        cdx_url = "https://web.archive.org/cdx/search/cdx"
        params = {
            "url": f"*{event_query.replace(' ', '+')}*",
            "output": "json",
            "from": "20060101",
            "to": "20061231",
            "limit": 25,
            "fl": "timestamp,original,statuscode",
            "filter": "statuscode:200",
            "collapse": "urlkey",
        }

        try:
            resp = session.get(cdx_url, params=params, timeout=120)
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

                if not is_article_url(original):
                    continue

                process_url(timestamp, original)

        except requests.exceptions.Timeout:
            logger.warning(f"Event search timeout: {event_query}")
        except Exception as e:
            logger.debug(f"Event search error: {e}")
            continue

    # Phase 5: URL pattern searches for article IDs
    logger.info(f"\n{'='*60}")
    logger.info(f"PHASE 5: URL pattern searches")
    logger.info(f"{'='*60}")

    for domain in ["timesofindia.indiatimes.com"]:
        pattern = f"{domain}/articleshow*"
        logger.info(f"Querying pattern: {pattern}")
        urls = cdx_query(pattern, from_date="20060101", to_date="20061231", limit=200)
        if urls:
            logger.info(f"  Found {len(urls)} URLs")
            for timestamp, original_url in urls:
                if not is_article_url(original_url):
                    continue
                process_url(timestamp, original_url)

    for domain in ["thehindu.com"]:
        for pattern in [f"{domain}/2006/*", f"{domain}/news/*", f"{domain}/pol/*"]:
            logger.info(f"Querying pattern: {pattern}")
            urls = cdx_query(pattern, from_date="20060101", to_date="20061231", limit=150)
            if urls:
                logger.info(f"  Found {len(urls)} URLs")
                for timestamp, original_url in urls:
                    if not is_article_url(original_url):
                        continue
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
