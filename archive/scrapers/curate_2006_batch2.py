"""Process remaining 2006 CDX URLs and fetch more from The Hindu."""

import sys
import time
import logging
import json
import re
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler('curate_2006.log', mode='a'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 10
RATE_LIMIT = 3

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
            logger.debug(f"Timeout attempt {attempt+1}")
            if attempt < max_retries - 1:
                time.sleep(5 * (2 ** attempt))
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            if attempt < max_retries - 1:
                time.sleep(5 * (2 ** attempt))
    return None


def extract_article_content(url, wayback_url):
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
            url_date = re.search(r'/2006/(\d{2})/(\d{2})/', url)
            if url_date:
                date = f"2006-{url_date.group(1)}-{url_date.group(2)}"
            else:
                date = "2006-01-01"
        elif isinstance(date, str) and len(date) >= 4:
            if not date.startswith("2006"):
                url_date = re.search(r'/2006/(\d{2})/(\d{2})/', url)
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
        logger.debug(f"Extract error: {e}")
        return None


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
        "frontline": "frontline",
        "telegraphindia": "the_telegraph",
        "deccanherald": "deccan_herald",
        "tribuneindia": "the_tribune",
        "dnaindia": "dna",
        "sify": "sify",
        "rediff": "rediff",
    }
    for domain, slug in slug_map.items():
        if domain in url_lower:
            return slug
    return "unknown"


def is_article_url(url):
    skip_patterns = ["/photo", "/gallery", "/video", "/slideshow", "/topic/",
                     "/tag/", "/login", "/subscribe", "/rss", "/feed",
                     ".css", ".js", ".jpg", ".png", ".gif", ".ico", ".xml",
                     "/print/", "/email/", "/share/", "/archiv", "/sitemap",
                     "/search", "/contact", "/index.", "/default.", "hdline.htm"]
    url_l = url.lower()
    return not any(s in url_l for s in skip_patterns)


def process_url(timestamp, original_url):
    global total_added, total_skipped, total_errors

    clean_url = original_url.replace(":80/", "/").replace(":443/", "/")
    wayback_url = f"https://web.archive.org/web/{timestamp}/{clean_url}"

    article_data = extract_article_content(clean_url, wayback_url)
    if not article_data:
        total_errors += 1
        return False

    body = article_data.get("body_text", "")
    if len(body) < 100:
        total_skipped += 1
        return False

    outlet_slug = get_outlet_slug(clean_url)

    article = {
        "canonical_url": clean_url,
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


def fetch_hindu_urls(from_date, to_date, limit=200):
    """Fetch The Hindu article URLs from CDX API."""
    cdx_url = "http://web.archive.org/cdx/search/cdx"
    params = {
        "url": "www.thehindu.com/2006/*/stories/*",
        "output": "json",
        "from": from_date,
        "to": to_date,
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
        if len(data) <= 1:
            return []
        return [(r[0], r[1]) for r in data[1:]]
    except Exception as e:
        logger.debug(f"CDX error: {e}")
        return []


def main():
    global total_added, total_skipped, total_errors

    logger.info("Starting 2006 article processing - batch 2")

    # Load already processed URLs
    try:
        with open("/home/shuvam/codes/indian_news/data/2006_cdx_urls.json") as f:
            existing_urls = set(url for _, url in json.load(f))
    except:
        existing_urls = set()

    logger.info(f"Already have {len(existing_urls)} URLs in first batch")

    # Fetch more URLs from different months
    new_urls = []
    month_ranges = [
        ("20060101", "20060131"),
        ("20060201", "20060228"),
        ("20060301", "20060331"),
        ("20060401", "20060430"),
        ("20060501", "20060531"),
        ("20060601", "20060630"),
        ("20060701", "20060731"),
        ("20060801", "20060831"),
        ("20060901", "20060930"),
        ("20061001", "20061031"),
        ("20061101", "20061130"),
        ("20061201", "20061231"),
    ]

    for from_date, to_date in month_ranges:
        logger.info(f"Fetching The Hindu URLs: {from_date} to {to_date}")
        urls = fetch_hindu_urls(from_date, to_date, 200)
        for ts, url in urls:
            if is_article_url(url) and url not in existing_urls:
                new_urls.append((ts, url))
                existing_urls.add(url)
        logger.info(f"  Found {len(urls)} URLs, {len(new_urls)} new total")
        time.sleep(2)

    logger.info(f"Total new URLs to process: {len(new_urls)}")

    # Process new URLs
    for i, (timestamp, original_url) in enumerate(new_urls):
        if i > 0 and i % 50 == 0:
            logger.info(f"Batch {i}/{len(new_urls)}")

        process_url(timestamp, original_url)

    # Save all URLs
    all_url_data = [(ts, url) for ts, url in new_urls]
    with open("/home/shuvam/codes/indian_news/data/2006_cdx_urls_v2.json", "w") as f:
        json.dump(all_url_data, f, indent=2)

    logger.info(f"\n{'='*60}")
    logger.info(f"BATCH 2 COMPLETE")
    logger.info(f"{'='*60}")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped: {total_skipped}")
    logger.info(f"Total errors: {total_errors}")

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added: {total}")
