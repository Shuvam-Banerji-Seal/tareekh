"""Research agent for Indian news articles from 2015 - Phase 3 (event-based searches)."""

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
        logging.FileHandler('curate_2015.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 19
RATE_LIMIT = 4

INDIAN_DOMAINS = [
    "thehindu.com",
    "indianexpress.com",
    "hindustantimes.com",
    "ndtv.com",
    "timesofindia.indiatimes.com",
    "scroll.in",
    "thewire.in",
    "firstpost.com",
    "indiatoday.in",
    "deccanherald.com",
    "outlookindia.com",
    "telegraphindia.com",
    "rediff.com",
    "livemint.com",
    "thequint.com",
    "news18.com",
]

EVENT_SEARCH_TERMS = [
    "bihar elections 2015 nitish",
    "dadri lynching akhlaq",
    "award wapsi writers",
    "chennai floods december",
    "land acquisition bill india",
    "make in india modi",
    "nepal earthquake india relief",
    "delhi elections AAP kejriwal",
    "intolerance india debate",
    "one rank one pension veterans",
    "yakub memon hanging",
    "india gst bill parliament",
    "india union budget 2015",
    "beef ban maharashtra",
    "swachh bharat abhiyan",
    "india pakistan ufa modi sharif",
    "jnu kanhaiya kumar",
    "india climate paris cop21",
    "india cricket world cup 2015",
    "juvenile justice nirbhaya delhi",
    "india aadhaar supreme court",
    "india fdi modi reforms",
    "chennai rain flooding november",
    "india drought 2015",
    "india mangalyaan mars",
]

session = requests.Session()
session.headers.update({
    "User-Agent": "IndianNewsResearch/1.0 (Academic Research on Indian Media)"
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
                wait = 10 * (2 ** attempt)
                logger.warning(f"Rate limited ({resp.status_code}), waiting {wait}s")
                time.sleep(wait)
                continue
            return None
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            if attempt < max_retries - 1:
                time.sleep(5 * (2 ** attempt))
    return None


def extract_article_content(url, wayback_url=None):
    """Fetch and extract article content from Wayback Machine."""
    if wayback_url:
        fetch_url = wayback_url
    else:
        fetch_url = f"https://web.archive.org/web/2015/{url}"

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

        title = meta.title if meta and meta.title else None
        author = meta.author if meta and meta.author else None
        date = meta.date if meta and meta.date else None

        if not date:
            date = "2015-06-15"
        elif isinstance(date, str) and len(date) >= 4:
            if not date.startswith("2015"):
                date = f"2015-{date[5:]}" if len(date) > 5 else "2015-06-15"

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
        "scroll.in": "scroll",
        "thewire.in": "the_wire",
        "thequint": "the_quint",
        "firstpost": "firstpost",
        "livemint": "livemint",
        "economictimes": "economic_times",
        "moneycontrol": "moneycontrol",
        "news18": "news18",
        "businesstoday": "business_today",
        "asianage": "asian_age",
        "thestatesman": "the_statesman",
    }
    for domain, slug in slug_map.items():
        if domain in url_lower:
            return slug
    return "unknown"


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
        logger.debug(f"Body too short ({len(body)} chars): {original_url}")
        total_skipped += 1
        return False

    outlet_slug = get_outlet_slug(original_url)

    article = {
        "canonical_url": original_url,
        "title": article_data.get("title", ""),
        "body_text": body,
        "published_date": article_data.get("published_date", "2015-06-15"),
        "outlet_slug": outlet_slug,
        "source_type": "wayback",
        "author": article_data.get("author", ""),
    }

    enqueue_to_shard(article, SHARD_ID)
    total_added += 1

    if total_added % 10 == 0:
        logger.info(f"Progress: {total_added} articles added, {total_skipped} skipped, {total_errors} errors")

    return True


def is_article_url(url):
    """Check if URL looks like an article."""
    skip_patterns = [
        "/photo", "/gallery", "/video", "/slideshow", "/topic", "/topic/",
        "/tag", "/author", "/login", "/subscribe", "/rss", "/feed",
        ".css", ".js", ".jpg", ".png", ".gif", ".ico", ".xml",
        "/archivelist", "/latest-news", "/trending", "/most-popular",
    ]
    url_lower = url.lower()
    return not any(skip in url_lower for skip in skip_patterns)


def main():
    global total_added, total_skipped, total_errors

    logger.info(f"Starting 2015 Indian news research agent Phase 3 (events)")
    logger.info(f"Shard ID: {SHARD_ID}")

    for event_query in EVENT_SEARCH_TERMS:
        logger.info(f"\nSearching for: {event_query}")

        cdx_url = "https://web.archive.org/cdx/search/cdx"
        params = {
            "url": f"*{event_query.replace(' ', '+')}*",
            "output": "json",
            "from": "20150101",
            "to": "20151231",
            "limit": 30,
            "fl": "timestamp,original,statuscode",
            "filter": "statuscode:200",
            "collapse": "urlkey",
        }

        try:
            time.sleep(5)
            resp = session.get(cdx_url, params=params, timeout=60)
            if resp.status_code != 200:
                logger.debug(f"Event search failed: {resp.status_code}")
                continue

            data = resp.json()
            if len(data) <= 1:
                logger.info(f"  No results for: {event_query}")
                continue

            count = 0
            for row in data[1:]:
                timestamp = row[0]
                original = row[1]

                if not any(domain in original for domain in INDIAN_DOMAINS):
                    continue

                if not is_article_url(original):
                    continue

                process_url(timestamp, original)
                count += 1

            logger.info(f"  Found {count} articles for: {event_query}")

        except Exception as e:
            logger.debug(f"Event search error: {e}")
            continue

    logger.info(f"\n{'='*60}")
    logger.info(f"PHASE 3 COMPLETE")
    logger.info(f"{'='*60}")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped: {total_skipped}")
    logger.info(f"Total errors: {total_errors}")

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to queue: {total}")
