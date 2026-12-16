"""Resilient CDX harvester + article fetcher for 2005/2006.

Phase 1: Harvest URLs from CDX API (one day at a time, with retries)
Phase 2: Fetch and extract articles from Wayback Machine
"""

import sys
import os
import time
import json
import re
import logging
import requests
from datetime import datetime, timedelta
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

YEAR = int(sys.argv[1]) if len(sys.argv) > 1 else 2005
SHARD_ID = 9 if YEAR == 2005 else 10
URL_FILE = f"cdx_urls_{YEAR}.jsonl"
RATE_LIMIT = 4
MAX_RETRIES = 4

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(f'curate_gap_{YEAR}.log', mode='w'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
})

total_added = 0
total_skipped = 0
total_errors = 0

SKIP_PATTERNS = [
    "/photo", "/gallery", "/video", "/slideshow", "/topic/", "/tag/",
    "/author", "/login", "/subscribe", "/rss", "/feed",
    ".css", ".js", ".jpg", ".png", ".gif", ".ico", ".xml",
    "/print/", "/email/", "/share/", "/comment",
    "hdline.htm", "01hdline", "02hdline", "03hdline",
    "/sitemap", "/search", "/contact",
    "/weather", "/horoscope", "/astrology",
    "default.asp", "morestories.asp",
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


def cdx_query_day(domain_path, date_str):
    """Query CDX for a specific day. Returns list of (timestamp, url) tuples."""
    from_date = date_str.replace("-", "")
    to_date = from_date
    url_pattern = f"{domain_path}*"
    
    for attempt in range(MAX_RETRIES):
        try:
            params = {
                "url": url_pattern,
                "output": "json",
                "from": from_date,
                "to": to_date,
                "limit": 200,
                "fl": "timestamp,original,statuscode,mimetype",
                "filter": ["statuscode:200", "mimetype:text/html"],
                "collapse": "urlkey",
            }
            resp = session.get("https://web.archive.org/cdx/search/cdx", params=params, timeout=60)
            
            if resp.status_code in (503, 504, 429):
                wait = 15 * (2 ** attempt)
                time.sleep(wait)
                continue
            
            if resp.status_code != 200:
                return []
            
            try:
                data = resp.json()
            except:
                time.sleep(5)
                continue
            
            if len(data) <= 1:
                return []
            
            return [(row[0], row[1]) for row in data[1:]]
            
        except requests.exceptions.Timeout:
            time.sleep(10 * (2 ** attempt))
        except Exception as e:
            time.sleep(5)
    
    return []


def is_article_url(url):
    url_lower = url.lower()
    if any(skip in url_lower for skip in SKIP_PATTERNS):
        return False
    path = url_lower.split(".com")[-1] if ".com" in url_lower else ""
    if len(path) < 5:
        return False
    return True


def get_outlet_slug(url):
    url_lower = url.lower()
    for domain, slug in DOMAIN_SLUG_MAP.items():
        if domain in url_lower:
            return slug
    return "unknown"


def fetch_article(wayback_url, original_url):
    """Fetch and extract article from Wayback Machine."""
    for attempt in range(2):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(wayback_url, timeout=45)
            if resp.status_code != 200:
                return None
            
            html = resp.text
            body = trafilatura_extract(
                html, include_comments=False, include_tables=True,
                include_links=False, url=original_url
            )
            
            if not body or len(body) < 100:
                return None
            
            meta = extract_metadata(html, default_url=original_url)
            title = meta.title if meta and meta.title else ""
            author = meta.author if meta and meta.author else ""
            date = meta.date if meta and meta.date else f"{YEAR}-01-01"
            
            if isinstance(date, str) and len(date) >= 4:
                if not date.startswith(str(YEAR)):
                    url_date = re.search(rf'/{YEAR}[-/](\d{{2}})[-/](\d{{2}})', original_url)
                    if url_date:
                        date = f"{YEAR}-{url_date.group(1)}-{url_date.group(2)}"
                    else:
                        date = f"{YEAR}-01-01"
            
            return {"title": title, "author": author, "published_date": date, "body_text": body}
            
        except requests.exceptions.Timeout:
            time.sleep(5)
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            time.sleep(3)
    
    return None


def load_existing_urls():
    """Load already-harvested URLs from file."""
    urls = set()
    if os.path.exists(URL_FILE):
        with open(URL_FILE) as f:
            for line in f:
                try:
                    d = json.loads(line.strip())
                    urls.add(d["url"])
                except:
                    pass
    return urls


def save_url(url):
    """Append URL to file."""
    with open(URL_FILE, "a") as f:
        f.write(json.dumps({"url": url, "year": YEAR}) + "\n")


def phase1_harvest_urls():
    """Phase 1: Harvest URLs from CDX API."""
    logger.info(f"Phase 1: Harvesting URLs for {YEAR}")
    
    existing = load_existing_urls()
    logger.info(f"Already have {len(existing)} URLs in {URL_FILE}")
    
    # Domain path patterns to query
    domain_paths = [
        f"thehindu.com/{YEAR}/*/stories/",
        f"thehindu.com/{YEAR}/[0-9]*/[0-9]*/stories/",
        f"timesofindia.indiatimes.com/",
        f"ndtv.com/news/",
        f"indianexpress.com/",
        f"hindustantimes.com/",
        f"rediff.com/news/{YEAR}/",
        f"outlookindia.com/",
        f"deccanherald.com/{YEAR}/",
        f"telegraphindia.com/",
        f"tribuneindia.com/",
        f"dnaindia.com/",
        f"sify.com/",
        f"frontline.in/",
        f"indiatoday.in/",
        f"newindianexpress.com/",
        f"business-standard.com/",
    ]
    
    new_total = 0
    
    # Generate date range
    start = datetime(YEAR, 1, 1)
    end = datetime(YEAR, 12, 31)
    dates = []
    current = start
    while current <= end:
        dates.append(current.strftime("%Y-%m-%d"))
        current += timedelta(days=1)
    
    # Query each domain for each month (not each day - too many queries)
    months = []
    for m in range(1, 13):
        month_start = datetime(YEAR, m, 1)
        month_end = datetime(YEAR, m, 28) if m == 2 else datetime(YEAR, m, 30)
        if m == 12:
            month_end = datetime(YEAR, 12, 31)
        months.append((month_start.strftime("%Y%m%d"), month_end.strftime("%Y%m%d")))
    
    for domain_path in domain_paths:
        for from_date, to_date in months:
            # Check if we already have enough
            if len(existing) + new_total > 2000:
                logger.info(f"Have enough URLs, stopping harvest")
                break
            
            try:
                params = {
                    "url": f"{domain_path}*",
                    "output": "json",
                    "from": from_date,
                    "to": to_date,
                    "limit": 100,
                    "fl": "timestamp,original,statuscode,mimetype",
                    "filter": ["statuscode:200", "mimetype:text/html"],
                    "collapse": "urlkey",
                }
                resp = session.get("https://web.archive.org/cdx/search/cdx", params=params, timeout=60)
                
                if resp.status_code in (503, 504, 429):
                    time.sleep(15)
                    continue
                
                if resp.status_code != 200:
                    continue
                
                try:
                    data = resp.json()
                except:
                    time.sleep(3)
                    continue
                
                if len(data) <= 1:
                    time.sleep(2)
                    continue
                
                new_count = 0
                for row in data[1:]:
                    url = row[1]
                    if url not in existing and is_article_url(url):
                        existing.add(url)
                        save_url(url)
                        new_count += 1
                        new_total += 1
                
                if new_count > 0:
                    logger.info(f"+{new_count} URLs from {domain_path} ({from_date}-{to_date}), total new: {new_total}")
                
                time.sleep(3)
                
            except requests.exceptions.Timeout:
                time.sleep(10)
            except Exception as e:
                logger.debug(f"CDX error: {e}")
                time.sleep(5)
    
    logger.info(f"Phase 1 complete. New URLs harvested: {new_total}")
    return new_total


def phase2_fetch_articles():
    """Phase 2: Fetch articles from harvested URLs."""
    logger.info(f"Phase 2: Fetching articles for {YEAR}")
    
    if not os.path.exists(URL_FILE):
        logger.info("No URL file found")
        return 0
    
    urls = []
    with open(URL_FILE) as f:
        for line in f:
            try:
                d = json.loads(line.strip())
                urls.append(d["url"])
            except:
                pass
    
    logger.info(f"Processing {len(urls)} URLs")
    
    for i, original_url in enumerate(urls):
        wayback_url = f"https://web.archive.org/web/{YEAR}/{original_url}"
        
        article = fetch_article(wayback_url, original_url)
        if not article:
            total_errors += 1
            continue
        
        body = article.get("body_text", "")
        if len(body) < 100:
            total_skipped += 1
            continue
        
        outlet_slug = get_outlet_slug(original_url)
        
        article_data = {
            "canonical_url": original_url,
            "title": article.get("title", ""),
            "body_text": body,
            "published_date": article.get("published_date", f"{YEAR}-01-01"),
            "outlet_slug": outlet_slug,
            "source_type": "wayback",
            "author": article.get("author", ""),
        }
        
        enqueue_to_shard(article_data, SHARD_ID)
        total_added += 1
        
        if total_added % 10 == 0:
            logger.info(f"[{i+1}/{len(urls)}] {total_added} added, {total_skipped} skipped, {total_errors} errors")
    
    return total_added


def main():
    logger.info(f"Starting gap filler for {YEAR}, shard {SHARD_ID}")
    
    # Phase 1: Harvest URLs
    phase1_harvest_urls()
    
    # Phase 2: Fetch articles
    global total_added
    total_added = phase2_fetch_articles()
    
    logger.info(f"\n{'='*60}")
    logger.info(f"COMPLETE for {YEAR}")
    logger.info(f"Articles added: {total_added}")
    logger.info(f"Skipped: {total_skipped}")
    logger.info(f"Errors: {total_errors}")
    
    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles for {YEAR}: {total}")
