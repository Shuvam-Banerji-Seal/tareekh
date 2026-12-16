"""Gap filler for Indian news articles from 2005/2006 via Wayback Machine CDX API.

Handles intermittent CDX API availability with retries and small batches.
Shard 9 = 2005, Shard 10 = 2006.
"""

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
        logging.FileHandler('curate_gap_2005_2006.log', mode='w'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

YEAR = int(sys.argv[1]) if len(sys.argv) > 1 else 2005
SHARD_ID = 9 if YEAR == 2005 else 10
RATE_LIMIT = 4
MAX_RETRIES = 5

session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
})

total_added = 0
total_skipped = 0
total_errors = 0

SKIP_PATTERNS = [
    "/photo", "/gallery", "/video", "/slideshow", "/topic", "/topic/",
    "/tag", "/author", "/login", "/subscribe", "/rss", "/feed",
    ".css", ".js", ".jpg", ".png", ".gif", ".ico", ".xml",
    "/print/", "/email/", "/share/", "/comment",
    "/archiv", "/sitemap", "/search", "/contact",
    "/weather", "/horoscope", "/astrology",
    "hdline.htm", "01hdline", "02hdline", "03hdline",
]

DOMAIN_SLUG_MAP = {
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
}

# CDX queries - each is (url_pattern, limit)
CDX_QUERIES = [
    # The Hindu article patterns
    (f"thehindu.com/{YEAR}/[0-9]*/[0-9]*/stories/*", 300),
    (f"thehindu.com/{YEAR}/*", 200),
    # TOI patterns
    (f"timesofindia.indiatimes.com/{YEAR}/*", 200),
    (f"timesofindia.indiatimes.com/articleshow/*", 200),
    # NDTV patterns
    (f"ndtv.com/*", 200),
    # Indian Express
    (f"indianexpress.com/*", 200),
    # Hindustan Times
    (f"hindustantimes.com/{YEAR}/*", 200),
    # Rediff
    (f"rediff.com/news/{YEAR}/*", 200),
    (f"rediff.com/money/{YEAR}/*", 100),
    # Outlook India
    (f"outlookindia.com/*", 200),
    # Deccan Herald
    (f"deccanherald.com/{YEAR}/*", 200),
    # Telegraph India
    (f"telegraphindia.com/*", 150),
    # Tribune India
    (f"tribuneindia.com/*", 150),
    # DNA India
    (f"dnaindia.com/*", 150),
    # Sify
    (f"sify.com/*", 150),
    # Frontline
    (f"frontline.in/*", 100),
    # India Today
    (f"indiatoday.in/*", 150),
    # New Indian Express
    (f"newindianexpress.com/*", 100),
    # Business Standard
    (f"business-standard.com/*", 100),
]


def cdx_query_with_retry(url_pattern, limit=100):
    """Query CDX API with retries for flaky service."""
    from_date = f"{YEAR}0101"
    to_date = f"{YEAR}1231"
    
    for attempt in range(MAX_RETRIES):
        try:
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
            
            resp = session.get(cdx_url, params=params, timeout=120)
            
            if resp.status_code == 503 or resp.status_code == 504:
                wait = 10 * (2 ** attempt)
                logger.warning(f"CDX API {resp.status_code} for {url_pattern}, waiting {wait}s (attempt {attempt+1})")
                time.sleep(wait)
                continue
            
            if resp.status_code == 429:
                wait = 30 * (2 ** attempt)
                logger.warning(f"CDX rate limited, waiting {wait}s")
                time.sleep(wait)
                continue
                
            if resp.status_code != 200:
                logger.debug(f"CDX query failed for {url_pattern}: {resp.status_code}")
                return []
            
            try:
                data = resp.json()
            except json.JSONDecodeError:
                wait = 10 * (2 ** attempt)
                logger.warning(f"CDX invalid JSON for {url_pattern}, retrying in {wait}s")
                time.sleep(wait)
                continue
            
            if len(data) <= 1:
                return []
            
            urls = []
            for row in data[1:]:
                timestamp = row[0]
                original = row[1]
                urls.append((timestamp, original))
            
            return urls
            
        except requests.exceptions.Timeout:
            wait = 10 * (2 ** attempt)
            logger.warning(f"CDX timeout for {url_pattern}, waiting {wait}s (attempt {attempt+1})")
            time.sleep(wait)
        except Exception as e:
            logger.debug(f"CDX error for {url_pattern}: {e}")
            time.sleep(5)
    
    logger.warning(f"CDX failed after {MAX_RETRIES} retries for {url_pattern}")
    return []


def fetch_with_backoff(url, max_retries=2):
    for attempt in range(max_retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=45)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (503, 429):
                time.sleep(10 * (2 ** attempt))
                continue
            return None
        except requests.exceptions.Timeout:
            if attempt < max_retries - 1:
                time.sleep(5)
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            if attempt < max_retries - 1:
                time.sleep(3)
    return None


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

        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        date = meta.date if meta and meta.date else f"{YEAR}-01-01"

        if isinstance(date, str) and len(date) >= 4:
            if not date.startswith(str(YEAR)):
                url_date = re.search(rf'/{YEAR}[-/](\d{{2}})[-/](\d{{2}})', url)
                if url_date:
                    date = f"{YEAR}-{url_date.group(1)}-{url_date.group(2)}"
                else:
                    date = f"{YEAR}-01-01"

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
    url_lower = url.lower()
    for domain, slug in DOMAIN_SLUG_MAP.items():
        if domain in url_lower:
            return slug
    return "unknown"


def is_article_url(url):
    url_lower = url.lower()
    if any(skip in url_lower for skip in SKIP_PATTERNS):
        return False
    path = url_lower.split(".com")[-1] if ".com" in url_lower else url_lower
    if len(path) < 5:
        return False
    return True


def process_url(timestamp, original_url):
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
        "published_date": article_data.get("published_date", f"{YEAR}-01-01"),
        "outlet_slug": outlet_slug,
        "source_type": "wayback",
        "author": article_data.get("author", ""),
    }

    enqueue_to_shard(article, SHARD_ID)
    total_added += 1

    if total_added % 10 == 0:
        logger.info(f"[{YEAR}] Progress: {total_added} added, {total_skipped} skipped, {total_errors} errors")

    return True


def main():
    global total_added, total_skipped, total_errors

    logger.info(f"Starting {YEAR} gap filler agent")
    logger.info(f"Shard ID: {SHARD_ID}, Rate limit: {RATE_LIMIT}s")

    seen_urls = set()

    for url_pattern, limit in CDX_QUERIES:
        logger.info(f"Querying CDX: {url_pattern} (limit={limit})")
        
        urls = cdx_query_with_retry(url_pattern, limit=limit)
        logger.info(f"  Found {len(urls)} URLs")
        
        new_count = 0
        for timestamp, original_url in urls:
            if original_url in seen_urls:
                continue
            seen_urls.add(original_url)
            
            if not is_article_url(original_url):
                continue
            
            process_url(timestamp, original_url)
            new_count += 1
        
        logger.info(f"  Processed {new_count} new URLs. Running total: {total_added} added")
        
        # Brief pause between CDX queries to avoid rate limiting
        time.sleep(3)

    logger.info(f"\n{'='*60}")
    logger.info(f"GAP FILLER COMPLETE FOR {YEAR}")
    logger.info(f"{'='*60}")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped (short body): {total_skipped}")
    logger.info(f"Total errors: {total_errors}")
    logger.info(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to queue for {YEAR}: {total}")
