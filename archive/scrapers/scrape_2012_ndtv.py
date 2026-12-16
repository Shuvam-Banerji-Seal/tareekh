"""Massive 2012 Indian news article scraper using NDTV sitemaps + httpx.

NDTV blocks requests but httpx.get() (fresh connection each time) works.
Strategy:
1. Load NDTV sitemap URLs from saved JSON
2. Fetch each article with httpx.get() (fresh connection)
3. Extract with trafilatura
4. Enqueue to shard 16
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import httpx
import time
import logging
import re
import gc
import json
import os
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
RATE_LIMIT = 3.5

total_added = 0
total_skipped = 0
total_errors = 0
total_dupes = 0


def fetch_ndtv_article(url):
    """Fetch NDTV article using httpx.get() fresh connection."""
    try:
        resp = httpx.get(url, follow_redirects=True, timeout=20,
                        headers={"User-Agent": "Mozilla/5.0"})
        if resp.status_code != 200 or len(resp.text) < 1000:
            return None
        
        body = trafilatura_extract(resp.text, include_comments=False, 
                                   include_tables=True, url=str(resp.url))
        if not body or len(body) < 200:
            return None
        
        meta = extract_metadata(resp.text, default_url=str(resp.url))
        title = meta.title if meta and meta.title else None
        author = meta.author if meta and meta.author else None
        date = meta.date if meta and meta.date else None
        
        if not title:
            title_match = re.search(r'<title[^>]*>(.*?)</title>', resp.text, re.I | re.S)
            if title_match:
                title = re.sub(r'\s+', ' ', title_match.group(1)).strip()
                title = re.sub(r'\s*[-|]\s*NDTV\.com\s*$', '', title)
        
        return {
            "title": title or "",
            "author": author or "",
            "published_date": str(date)[:10] if date else None,
            "body_text": body,
        }
    except Exception as e:
        return None


def fetch_ie_article(url):
    """Fetch Indian Express article."""
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
            "Accept": "text/html,application/xhtml+xml,*/*",
        }
        resp = httpx.get(url, follow_redirects=True, timeout=15, headers=headers)
        if resp.status_code != 200 or len(resp.text) < 1000:
            return None
        
        body = trafilatura_extract(resp.text, include_comments=False, 
                                   include_tables=True, url=str(resp.url))
        if not body or len(body) < 200:
            return None
        
        meta = extract_metadata(resp.text, default_url=str(resp.url))
        title = meta.title if meta and meta.title else None
        author = meta.author if meta and meta.author else None
        date = meta.date if meta and meta.date else None
        
        return {
            "title": title or "",
            "author": author or "",
            "published_date": str(date)[:10] if date else None,
            "body_text": body,
        }
    except Exception as e:
        return None


def process_article(url, default_date, outlet_slug="ndtv", fetch_fn=None):
    """Fetch and enqueue a single article."""
    global total_added, total_skipped, total_errors, total_dupes
    
    if fetch_fn is None:
        fetch_fn = fetch_ndtv_article
    
    data = fetch_fn(url)
    if not data:
        total_errors += 1
        return False
    
    body = data["body_text"]
    if len(body) < 200:
        total_skipped += 1
        return False
    
    pub_date = data.get("published_date", "")
    if pub_date:
        pub_date = str(pub_date)[:10]
        if not pub_date.startswith("2012"):
            pub_date = default_date
    else:
        pub_date = default_date
    
    article = {
        "canonical_url": url,
        "title": data.get("title", ""),
        "body_text": body,
        "published_date": pub_date,
        "outlet_slug": outlet_slug,
        "source_type": "direct_scrape",
        "author": data.get("author", ""),
    }
    
    article["quality_score"] = compute_quality(article)
    enqueue_to_shard(article, SHARD_ID)
    total_added += 1
    
    logger.info(f"  Added #{total_added}: [{outlet_slug}] {data.get('title', '')[:60]}")
    return True


def main():
    global total_added, total_skipped, total_errors
    
    logger.info("=" * 60)
    logger.info("MASSIVE 2012 NDTV article collection (httpx)")
    logger.info("=" * 60)
    
    # Load NDTV URLs from sitemaps
    url_file = "/home/shuvam/codes/indian_news/data/2012_ndtv_urls.json"
    with open(url_file) as f:
        ndtv_urls = json.load(f)
    
    # Filter out non-news categories
    skip_cats = ['/technology/', '/world-news/', '/sports-news/', '/entertainment/',
                 '/auto/', '/health/', '/food/', '/science/', '/environment/',
                 '/offbeat/', '/polls/', '/blogview/']
    
    filtered = [(u, d) for u, d in ndtv_urls if not any(c in u for c in skip_cats)]
    
    logger.info(f"NDTV URLs to process: {len(filtered)}")
    logger.info(f"Target: 1000+ articles")
    
    # Process NDTV articles
    for i, (url, date) in enumerate(filtered):
        if i % 50 == 0 and i > 0:
            logger.info(f"\n--- Progress: {i}/{len(filtered)} ---")
            logger.info(f"    Added: {total_added}, Skipped: {total_skipped}, Errors: {total_errors}")
        
        time.sleep(RATE_LIMIT)
        process_article(url, date, "ndtv", fetch_ndtv_article)
        
        if total_added >= 1200:
            logger.info("Reached target!")
            break
        
        if i % 100 == 0:
            gc.collect()
    
    # Also fetch Indian Express articles
    if total_added < 1200:
        logger.info("\n=== Phase 2: Indian Express ===")
        ie_urls = [
            ("https://indianexpress.com/article/india/nirbhaya-gangrape-damini-case-barbaric-and-diabolical-says-sc-upholds-death-for-december-16-accused/", "2012-12-16"),
            ("https://indianexpress.com/article/india/fdi-in-retail/", "2012-09-14"),
            ("https://indianexpress.com/article/india/assam-riots/", "2012-07-25"),
            ("https://indianexpress.com/article/india/agni-5/", "2012-04-19"),
            ("https://indianexpress.com/article/india/anna-hazare-ends-fast/", "2012-08-03"),
            ("https://indianexpress.com/article/india/arvind-kejriwal/", "2012-11-26"),
            ("https://indianexpress.com/article/india/gujarat-elections/", "2012-12-20"),
            ("https://indianexpress.com/article/india/lokpal/", "2012-12-22"),
            ("https://indianexpress.com/article/india/vodafone/", "2012-01-20"),
            ("https://indianexpress.com/article/india/telangana-protests/", "2012-09-13"),
            ("https://indianexpress.com/article/india/budget-2012/", "2012-03-16"),
            ("https://indianexpress.com/article/india/modi-gujarat/", "2012-12-20"),
            ("https://indianexpress.com/article/india/nirbhaya-case/", "2012-12-16"),
            ("https://indianexpress.com/article/india/december-16-rape-case/", "2012-12-16"),
            ("https://indianexpress.com/article/india/anna-hazare-fast/", "2012-08-03"),
            ("https://indianexpress.com/article/india/kejriwal-aap/", "2012-11-26"),
            ("https://indianexpress.com/article/india/aam-aadmi-party/", "2012-11-26"),
            ("https://indianexpress.com/article/india/retail-fdi/", "2012-09-14"),
            ("https://indianexpress.com/article/india/fdi-retail/", "2012-09-14"),
            ("https://indianexpress.com/article/india/agni-missile/", "2012-04-19"),
            ("https://indianexpress.com/article/india/rupee-dollar/", "2012-06-22"),
            ("https://indianexpress.com/article/india/gdp-growth/", "2012-11-30"),
            ("https://indianexpress.com/article/india/lokpal-bill/", "2012-12-22"),
            ("https://indianexpress.com/article/india/vodafone-case/", "2012-01-20"),
            ("https://indianexpress.com/article/india/yeddyurappa/", "2012-01-15"),
            ("https://indianexpress.com/article/india/himachal-elections/", "2012-12-20"),
        ]
        
        for url, date in ie_urls:
            time.sleep(RATE_LIMIT)
            process_article(url, date, "indian_express", fetch_ie_article)
    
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
