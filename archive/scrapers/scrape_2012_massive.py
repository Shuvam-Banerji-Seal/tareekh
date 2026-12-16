"""Massive 2012 Indian news article scraper.

Strategy:
1. Fetch NDTV sitemaps for all 12 months of 2012
2. Also scrape Indian Express, India Today, Hindustan Times
3. Use multiple fetch strategies (direct, Google cache, etc.)
4. Write to shard 16

Target: 1000+ articles for 2012
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import logging
import re
import gc
import json
import os
from urllib.parse import urlparse, quote
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from db_queue import enqueue_to_shard, compute_quality

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2012.log", mode="a"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 16
RATE_LIMIT = 3
CACHE_DIR = "/home/shuvam/codes/indian_news/data/2012_sitemaps"
os.makedirs(CACHE_DIR, exist_ok=True)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}

session = requests.Session()
session.headers.update(HEADERS)

total_added = 0
total_skipped = 0
total_errors = 0


def extract_urls_from_sitemap(xml_text):
    """Extract URLs and dates from NDTV sitemap XML."""
    entries = []
    # Pattern for NDTV sitemap format
    blocks = re.findall(
        r'<url>\s*<loc><!\[CDATA\[(.*?)\]\]></loc>\s*<lastmod><!\[CDATA\[(.*?)\]\]></loc>',
        xml_text, re.DOTALL
    )
    for url, date_str in blocks:
        # Parse date
        date_match = re.match(r'(\d{4}-\d{2}-\d{2})', date_str)
        if date_match:
            entries.append((url, date_match.group(1)))
    return entries


def fetch_article_content(url, timeout=20):
    """Fetch and extract article content. Tries multiple strategies."""
    html = None
    
    # Strategy 1: Direct fetch
    try:
        resp = session.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code == 200 and len(resp.text) > 1000:
            html = resp.text
    except:
        pass
    
    # Strategy 2: Google cache
    if not html:
        try:
            cache_url = f"https://webcache.googleusercontent.com/search?q=cache:{url}"
            resp = session.get(cache_url, timeout=timeout, allow_redirects=True)
            if resp.status_code == 200 and len(resp.text) > 1000:
                html = resp.text
        except:
            pass
    
    if not html:
        return None
    
    # Extract body
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < 200:
        return None
    
    # Extract metadata
    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta and meta.title else None
    author = meta.author if meta and meta.author else None
    date = meta.date if meta and meta.date else None
    
    # Fallback title from HTML
    if not title:
        title_match = re.search(r'<title[^>]*>(.*?)</title>', html, re.I | re.S)
        if title_match:
            title = re.sub(r'\s+', ' ', title_match.group(1)).strip()
            # Clean NDTV title suffix
            title = re.sub(r'\s*[-|]\s*NDTV\.com\s*$', '', title)
            title = re.sub(r'\s*[-|]\s*NDTV\s*$', '', title)
    
    return {
        "title": title or "",
        "author": author or "",
        "published_date": str(date) if date else None,
        "body_text": body,
    }


def fetch_with_retry(url, max_retries=2):
    """Fetch with retries."""
    for attempt in range(max_retries):
        result = fetch_article_content(url)
        if result:
            return result
        if attempt < max_retries - 1:
            time.sleep(2)
    return None


def get_outlet_slug(url):
    """Determine outlet slug from URL."""
    domain = urlparse(url).netloc.lower()
    if 'ndtv.com' in domain:
        return 'ndtv'
    elif 'indianexpress.com' in domain:
        return 'indian_express'
    elif 'indiatoday.in' in domain:
        return 'india_today'
    elif 'hindustantimes.com' in domain:
        return 'hindustan_times'
    elif 'timesofindia' in domain or 'indiatimes.com' in domain:
        return 'toi'
    elif 'thehindu.com' in domain:
        return 'the_hindu'
    elif 'scroll.in' in domain:
        return 'scroll'
    elif 'thewire.in' in domain:
        return 'the_wire'
    elif 'firstpost.com' in domain:
        return 'firstpost'
    elif 'deccanherald.com' in domain:
        return 'deccan_herald'
    elif 'tribuneindia.com' in domain:
        return 'tribune'
    elif 'telegraphindia.com' in domain:
        return 'telegraph'
    elif 'outlookindia.com' in domain:
        return 'outlook'
    elif 'news18.com' in domain:
        return 'news18'
    else:
        return domain.replace("www.", "").split(".")[0]


def process_url(url, default_date, outlet=None):
    """Fetch and enqueue a single article."""
    global total_added, total_skipped, total_errors
    
    data = fetch_with_retry(url)
    if not data:
        total_errors += 1
        return False
    
    body = data["body_text"]
    if len(body) < 200:
        total_skipped += 1
        return False
    
    # Determine date
    pub_date = data.get("published_date", "")
    if pub_date:
        pub_date = str(pub_date)[:10]  # YYYY-MM-DD
        if not pub_date.startswith("2012"):
            pub_date = default_date
    else:
        pub_date = default_date
    
    slug = outlet or get_outlet_slug(url)
    
    article = {
        "canonical_url": url,
        "title": data.get("title", ""),
        "body_text": body,
        "published_date": pub_date,
        "outlet_slug": slug,
        "source_type": "direct_scrape",
        "author": data.get("author", ""),
    }
    
    article["quality_score"] = compute_quality(article)
    enqueue_to_shard(article, SHARD_ID)
    total_added += 1
    
    logger.info(f"  Added #{total_added}: [{slug}] {data.get('title', '')[:60]}")
    return True


def collect_ndtv_sitemap_urls():
    """Collect all NDTV article URLs from sitemaps for 2012."""
    all_entries = []
    
    for month in range(1, 13):
        cache_file = os.path.join(CACHE_DIR, f"ndtv_2012_{month:02d}.json")
        
        # Check cache
        if os.path.exists(cache_file):
            with open(cache_file) as f:
                entries = json.load(f)
            logger.info(f"NDTV month {month}: {len(entries)} cached URLs")
            all_entries.extend(entries)
            continue
        
        # Fetch sitemap
        sitemap_url = f"https://www.ndtv.com/sitemap.xml?yyyy=2012&mm={month:02d}"
        try:
            resp = session.get(sitemap_url, timeout=30)
            if resp.status_code == 200:
                entries = extract_urls_from_sitemap(resp.text)
                logger.info(f"NDTV month {month}: {len(entries)} URLs")
                
                # Cache
                with open(cache_file, "w") as f:
                    json.dump(entries, f)
                
                all_entries.extend(entries)
            else:
                logger.warning(f"NDTV month {month}: HTTP {resp.status_code}")
        except Exception as e:
            logger.error(f"NDTV month {month}: Error {e}")
        
        time.sleep(2)
    
    return all_entries


def collect_ie_urls():
    """Collect Indian Express article URLs for 2012."""
    entries = []
    
    # IE has articles accessible by category pages
    categories = [
        "india", "politics", "cities", "express-network",
        "sports/cricket", "business", "technology",
    ]
    
    for cat in categories:
        for page in range(1, 5):  # First 4 pages per category
            url = f"https://indianexpress.com/section/{cat}/page/{page}/?year=2012"
            try:
                resp = session.get(url, timeout=15)
                if resp.status_code == 200:
                    links = re.findall(
                        r'href="(https://indianexpress\.com/article/[^"]+)"',
                        resp.text
                    )
                    for link in links:
                        if '/2012/' in link or '2012' in link:
                            entries.append((link, "2012-01-01"))  # Date will be extracted later
                    logger.info(f"IE {cat} page {page}: {len(links)} links")
                time.sleep(2)
            except Exception as e:
                logger.debug(f"IE {cat} page {page}: {e}")
    
    return entries


def generate_ndtv_article_urls():
    """Generate NDTV article URLs from known 2012 patterns."""
    # Based on the sitemap data, NDTV article IDs in 2012 range roughly from 460000 to 575000
    # We'll sample from different ranges to get diverse articles
    entries = []
    
    # Generate URLs from known ID ranges for different months
    id_ranges = [
        (460000, 470000, "2012-02"),  # Feb 2012
        (470000, 480000, "2012-03"),  # Mar 2012
        (480000, 490000, "2012-04"),  # Apr 2012
        (490000, 500000, "2012-05"),  # May 2012
        (500000, 510000, "2012-06"),  # Jun 2012
        (510000, 520000, "2012-07"),  # Jul 2012
        (520000, 530000, "2012-08"),  # Aug 2012
        (530000, 540000, "2012-09"),  # Sep 2012
        (540000, 550000, "2012-10"),  # Oct 2012
        (550000, 560000, "2012-11"),  # Nov 2012
        (560000, 575000, "2012-12"),  # Dec 2012
    ]
    
    sections = ["india-news", "delhi-news", "mumbai-news", "bangalore-news", 
                "chennai-news", "hyderabad-news", "assembly", "business"]
    
    for start, end, date in id_ranges:
        # Sample ~30 IDs per month range
        import random
        ids = sorted(random.sample(range(start, end), min(30, end - start)))
        for article_id in ids:
            section = random.choice(sections)
            url = f"https://www.ndtv.com/{section}/article-{article_id}"
            entries.append((url, date))
    
    return entries


def main():
    global total_added, total_skipped, total_errors
    
    logger.info("=" * 60)
    logger.info("MASSIVE 2012 Indian news article collection")
    logger.info("=" * 60)
    
    all_entries = []
    
    # Phase 1: NDTV sitemaps
    logger.info("\nPhase 1: Collecting NDTV sitemap URLs...")
    ndtv_entries = collect_ndtv_sitemap_urls()
    all_entries.extend(ndtv_entries)
    logger.info(f"Total NDTV URLs: {len(ndtv_entries)}")
    
    # Phase 2: Indian Express
    logger.info("\nPhase 2: Collecting Indian Express URLs...")
    ie_entries = collect_ie_urls()
    all_entries.extend(ie_entries)
    logger.info(f"Total IE URLs: {len(ie_entries)}")
    
    logger.info(f"\nTotal URLs to process: {len(all_entries)}")
    logger.info(f"Target: 1000+ articles")
    logger.info("=" * 60)
    
    # Process all entries
    for i, (url, date) in enumerate(all_entries):
        time.sleep(RATE_LIMIT)
        
        if i % 50 == 0 and i > 0:
            logger.info(f"\n--- Progress: {i}/{len(all_entries)} processed ---")
            logger.info(f"    Added: {total_added}, Skipped: {total_skipped}, Errors: {total_errors}")
        
        # Filter out non-India-related URLs
        skip_patterns = ['/technology/', '/world-news/', '/sports/', '/entertainment/', 
                        '/auto/', '/health/', '/food/', '/education/', '/science/']
        if any(p in url for p in skip_patterns):
            continue
        
        process_url(url, date)
        
        if total_added >= 1200:
            logger.info("Reached target of 1200 articles!")
            break
        
        gc.collect()
    
    logger.info("\n" + "=" * 60)
    logger.info("COLLECTION COMPLETE")
    logger.info("=" * 60)
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped: {total_skipped}")
    logger.info(f"Total errors: {total_errors}")
    logger.info("=" * 60)
    
    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to shard {SHARD_ID}: {total}")
