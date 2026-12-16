"""Research agent for Indian news articles from 2013 via Wayback Machine CDX API."""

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
        logging.FileHandler('curate_2013.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 17
RATE_LIMIT = 3
YEAR = 2013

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
    "firstpost.com",
    "livemint.com",
    "scroll.in",
    "thequint.com",
    "moneycontrol.com",
    "economictimes.indiatimes.com",
]

# Key events of 2013 India
EVENT_SEARCH_TERMS = [
    "uttarakhand floods 2013",
    "narendra modi bjp pm candidate 2013",
    "mumbai gang rape 2013",
    "food security bill india 2013",
    "india elections 2013",
    "india economy 2013",
    "india supreme court 2013",
    "india parliament 2013",
    "bjp congress 2013",
    "delhi elections 2013",
    "aam aadmi party 2013",
    "arvind kejriwal 2013",
    "india corruption 2013",
    "telangana 2013",
    "kashmir india 2013",
    "india pakistan 2013",
    "sonia gandhi 2013",
    "rahul gandhi 2013",
    "manmohan singh 2013",
    "india budget 2013",
    "chhattisgarh naxal attack 2013",
    "sachin tendulkar retirement 2013",
    "nirbhaya case 2013",
    "section 377 india 2013",
    "india rupee crisis 2013",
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


def cdx_query(domain, from_date="20130101", to_date="20131231", limit=200):
    """Query Wayback Machine CDX API for URLs from a domain in 2013."""
    cdx_url = f"https://web.archive.org/cdx/search/cdx"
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
    if wayback_url:
        fetch_url = wayback_url
    else:
        fetch_url = f"https://web.archive.org/web/2013/{url}"
    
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
            date = "2013-01-01"
        elif isinstance(date, str) and len(date) >= 4:
            if not date.startswith("2013"):
                date = f"2013-{date[5:]}" if len(date) > 5 else "2013-01-01"
        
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
        "rediff": "rediff",
        "firstpost": "firstpost",
        "livemint": "livemint",
        "scroll": "scroll",
        "thequint": "the_quint",
        "moneycontrol": "moneycontrol",
        "economictimes": "economic_times",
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
        "published_date": article_data.get("published_date", "2013-01-01"),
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
    
    logger.info(f"Starting 2013 Indian news research agent")
    logger.info(f"Shard ID: {SHARD_ID}")
    logger.info(f"Rate limit: {RATE_LIMIT}s")
    
    for domain in INDIAN_NEWS_DOMAINS:
        logger.info(f"\n{'='*50}")
        logger.info(f"Processing domain: {domain}")
        logger.info(f"{'='*50}")
        
        urls = cdx_query(domain, from_date="20130101", to_date="20131231", limit=150)
        logger.info(f"Found {len(urls)} URLs for {domain}")
        
        for timestamp, original_url in urls:
            if any(skip in original_url.lower() for skip in [
                "/photo", "/gallery", "/video", "/slideshow", "/topic", "/topic/",
                "/tag", "/author", "/login", "/subscribe", "/rss", "/feed",
                ".css", ".js", ".jpg", ".png", ".gif", ".ico",
            ]):
                continue
            
            process_url(timestamp, original_url)
        
        logger.info(f"Domain {domain} complete. Running total: {total_added} added")
    
    logger.info(f"\n{'='*50}")
    logger.info(f"Processing event-based searches")
    logger.info(f"{'='*50}")
    
    for event_query in EVENT_SEARCH_TERMS:
        logger.info(f"\nSearching for: {event_query}")
        
        cdx_url = "https://web.archive.org/cdx/search/cdx"
        params = {
            "url": f"*{event_query.replace(' ', '+')}*",
            "output": "json",
            "from": "20130101",
            "to": "20131231",
            "limit": 50,
            "fl": "timestamp,original,statuscode",
            "filter": "statuscode:200",
            "collapse": "urlkey",
        }
        
        try:
            resp = session.get(cdx_url, params=params, timeout=60)
            if resp.status_code != 200:
                logger.debug(f"Event search failed: {resp.status_code}")
                continue
            
            data = resp.json()
            if len(data) <= 1:
                logger.info(f"  No results for: {event_query}")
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
