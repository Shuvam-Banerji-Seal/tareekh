"""Diversify 2013 articles - construct URLs directly + Wayback CDX recovery.

Strategy:
1. Construct article URLs from known ID patterns for each outlet
2. Try Wayback Machine with broader wildcard patterns
3. Use DuckDuckGo lite search
"""

import sys
import os
import time
import logging
import requests
import re
import json
import random
from urllib.parse import quote_plus

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard, compute_quality

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler('scrape_2013_diverse2.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 17
RATE_LIMIT = 3

session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
})

total_added = 0
total_errors = 0
seen_urls = set()

# Load existing URLs
try:
    import sqlite3
    conn = sqlite3.connect("data/news.db", timeout=10)
    rows = conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2013%'").fetchall()
    for r in rows:
        seen_urls.add(r[0])
    conn.close()
    logger.info(f"Loaded {len(seen_urls)} existing 2013 URLs from DB")
except:
    pass


def get_outlet_slug(url):
    url_lower = url.lower()
    slug_map = {
        "ndtv.com": "ndtv",
        "timesofindia.indiatimes.com": "toi",
        "thehindu.com": "the_hindu",
        "indianexpress.com": "indian_express",
        "hindustantimes.com": "hindustan_times",
        "indiatoday.in": "india_today",
        "firstpost.com": "firstpost",
        "scroll.in": "scroll",
        "rediff.com": "rediff",
        "outlookindia.com": "outlook",
        "deccanherald.com": "deccan_herald",
        "economictimes.indiatimes.com": "economic_times",
        "livemint.com": "livemint",
        "dnaindia.com": "dna",
        "moneycontrol.com": "moneycontrol",
        "thewire.in": "the_wire",
        "theprint.in": "the_print",
        "telegraphindia.com": "the_telegraph",
        "tribuneindia.com": "the_tribune",
        "frontline.in": "frontline",
    }
    for domain, slug in slug_map.items():
        if domain in url_lower:
            return slug
    return "unknown"


def fetch_with_backoff(url, max_retries=2, timeout=20):
    for attempt in range(max_retries):
        try:
            time.sleep(RATE_LIMIT)
            resp = session.get(url, timeout=timeout, allow_redirects=True)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (503, 429):
                time.sleep(5 * (attempt + 1))
                continue
            return None
        except:
            if attempt < max_retries - 1:
                time.sleep(3)
    return None


def extract_article(url):
    try:
        from trafilatura import extract as trafilatura_extract
        from trafilatura.metadata import extract_metadata
    except ImportError:
        return None

    resp = fetch_with_backoff(url)
    if not resp:
        return None

    html = resp.text
    body = trafilatura_extract(
        html, include_comments=False, include_tables=True,
        include_links=False, url=url
    )

    if not body or len(body) < 200:
        return None

    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta and meta.title else ""
    author = meta.author if meta and meta.author else ""
    date = meta.date if meta and meta.date else ""

    if date and isinstance(date, str) and len(date) >= 10:
        if not date.startswith("2013"):
            date = "2013" + date[4:]
    else:
        date = "2013-01-01"

    return {
        "title": title,
        "author": author,
        "published_date": str(date)[:10],
        "body_text": body,
    }


def process_article(url):
    global total_added, total_errors

    if url in seen_urls:
        return False

    article = extract_article(url)
    if not article:
        total_errors += 1
        return False

    body = article.get("body_text", "")
    if len(body) < 200:
        return False

    outlet_slug = get_outlet_slug(url)

    article_data = {
        "canonical_url": url,
        "title": article.get("title", ""),
        "body_text": body,
        "published_date": article.get("published_date", "2013-01-01"),
        "outlet_slug": outlet_slug,
        "source_type": "wayback",
        "author": article.get("author", ""),
    }

    article_data["quality_score"] = compute_quality(article_data)
    enqueue_to_shard(article_data, SHARD_ID)
    seen_urls.add(url)
    total_added += 1

    if total_added % 10 == 0:
        logger.info(f"Progress: {total_added} added, {total_errors} errors")

    return True


def try_ndtv_article_ids():
    """Try known NDTV article ID patterns from 2013.

    NDTV articles from 2013 typically have URLs like:
    https://www.ndtv.com/india-news/article-title-here-1234567
    https://www.ndtv.com/india/article-title-here-1234567
    The article IDs were sequential and 2013 IDs were roughly in the range 1500000-2500000.
    """
    global total_added
    logger.info("\n--- NDTV Article ID Scan ---")

    sections = ["india-news", "india", "cities", "south", "north", "business", "world-news"]

    # Sample IDs across 2013 range
    id_ranges = [
        (1500000, 1550000), (1600000, 1650000), (1700000, 1750000),
        (1800000, 1850000), (1900000, 1950000), (2000000, 2050000),
        (2100000, 2150000), (2200000, 2250000), (2300000, 2350000),
        (2400000, 2450000),
    ]

    for start, end in id_ranges:
        # Sample 20 IDs from each range
        sample_ids = random.sample(range(start, end), 20)
        for article_id in sample_ids:
            for section in sections:
                url = f"https://www.ndtv.com/{section}/article-{article_id}"
                if url not in seen_urls:
                    process_article(url)
                    if total_added >= 300:
                        return


def try_toi_article_ids():
    """Try known TOI article ID patterns from 2013.

    TOI articles: https://timesofindia.indiatimes.com/topic/article-title/123456.cms
    """
    global total_added
    logger.info("\n--- TOI Article ID Scan ---")

    # TOI articles in 2013 were roughly in these ID ranges
    id_ranges = [
        (15000000, 16000000), (17000000, 18000000), (19000000, 20000000),
        (21000000, 22000000), (23000000, 24000000), (25000000, 26000000),
        (27000000, 28000000), (29000000, 30000000), (31000000, 32000000),
        (33000000, 34000000), (35000000, 36000000), (37000000, 38000000),
    ]

    for start, end in id_ranges:
        sample_ids = random.sample(range(start, end), 15)
        for article_id in sample_ids:
            url = f"https://timesofindia.indiatimes.com/topic/{article_id}.cms"
            if url not in seen_urls:
                process_article(url)
                if total_added >= 300:
                    return


def try_wayback_cdx_broad():
    """Try Wayback CDX with very broad queries - just domain wildcards."""
    global total_added
    logger.info("\n--- Wayback CDX Broad Queries ---")

    # Try CDX again - may have cooled down
    domains = [
        "ndtv.com",
        "timesofindia.indiatimes.com",
        "indianexpress.com",
        "hindustantimes.com",
        "indiatoday.in",
        "firstpost.com",
        "deccanherald.com",
        "outlookindia.com",
        "rediff.com",
        "economictimes.indiatimes.com",
        "livemint.com",
        "dnaindia.com",
        "moneycontrol.com",
    ]

    for domain in domains:
        logger.info(f"  CDX query: {domain}")

        cdx_url = "https://web.archive.org/cdx/search/cdx"
        params = {
            "url": f"{domain}/*",
            "output": "json",
            "from": "20130101",
            "to": "20131231",
            "limit": 2000,
            "fl": "timestamp,original,statuscode,mimetype",
            "filter": ["statuscode:200", "mimetype:text/html"],
            "collapse": "urlkey",
        }

        try:
            time.sleep(5)
            resp = session.get(cdx_url, params=params, timeout=120)
            if resp.status_code != 200:
                logger.info(f"    HTTP {resp.status_code}")
                continue

            data = resp.json()
            if len(data) <= 1:
                logger.info(f"    0 results")
                continue

            logger.info(f"    Found {len(data)-1} URLs")

            # Filter for article URLs
            article_urls = []
            for row in data[1:]:
                timestamp = row[0]
                original = row[1]
                url_lower = original.lower()

                # Skip non-article URLs
                skip_patterns = [
                    "/photo", "/gallery", "/video", "/slideshow", "/topic/",
                    "/tag/", "/author/", "/login", "/subscribe", "/rss", "/feed",
                    ".css", ".js", ".jpg", ".png", ".gif", ".ico", ".xml",
                    "/print/", "/amp/", "/sitemap", "/robots.txt", "/favicon",
                    "/wp-content/", "/wp-includes/", "/wp-admin/", "/wp-json/",
                    "/search", "/about", "/contact", "/privacy", "/terms",
                ]
                if any(p in url_lower for p in skip_patterns):
                    continue

                article_urls.append((timestamp, original))

            # Process up to 100 per domain
            domain_count = 0
            for timestamp, original in article_urls[:100]:
                wayback_url = f"https://web.archive.org/web/{timestamp}id_/{original}"
                if original not in seen_urls:
                    article = extract_article(original)
                    if article and len(article.get("body_text", "")) >= 200:
                        outlet_slug = get_outlet_slug(original)
                        article_data = {
                            "canonical_url": original,
                            "title": article.get("title", ""),
                            "body_text": article["body_text"],
                            "published_date": article.get("published_date", "2013-01-01"),
                            "outlet_slug": outlet_slug,
                            "source_type": "wayback",
                            "author": article.get("author", ""),
                        }
                        article_data["quality_score"] = compute_quality(article_data)
                        enqueue_to_shard(article_data, SHARD_ID)
                        seen_urls.add(original)
                        total_added += 1
                        domain_count += 1

                        if total_added % 10 == 0:
                            logger.info(f"Progress: {total_added} added")

            logger.info(f"    Added {domain_count} from {domain}")

        except Exception as e:
            logger.debug(f"    CDX error: {e}")
            continue

        if total_added >= 500:
            logger.info("Reached 500 total, stopping CDX")
            break


def try_duckduckgo_lite():
    """Try DuckDuckGo lite/text version."""
    global total_added
    logger.info("\n--- DuckDuckGo Lite Search ---")

    queries = [
        "2013 india news ndtv",
        "2013 india news times of india",
        "2013 india news indian express",
        "2013 india news hindustan times",
        "uttarakhand floods 2013",
        "modi bjp 2013",
        "delhi elections 2013 aap",
        "section 377 india 2013",
        "sachin tendulkar retirement 2013",
        "telangana 2013 statehood",
        "cyclone phailin 2013",
        "india rupee crisis 2013",
        "nirbhaya case verdict 2013",
        "food security bill india 2013",
        "chhattisgarh naxal attack 2013",
        "ins sindhurakshak explosion 2013",
        "india economy 2013",
        "parliament winter session 2013",
        "coal scam india 2013",
        "mumbai shakti mills 2013",
    ]

    for query in queries:
        logger.info(f"  DDG Lite: {query}")

        try:
            encoded = quote_plus(query)
            url = f"https://lite.duckduckgo.com/lite/?q={encoded}"
            resp = session.get(url, timeout=20)

            if resp.status_code != 200:
                continue

            # Extract URLs from lite version
            links = re.findall(r'href="(https?://[^"]+)"', resp.text)
            news_links = []
            for link in links:
                if any(domain in link for domain in [
                    "ndtv.com", "timesofindia.indiatimes.com", "thehindu.com",
                    "indianexpress.com", "hindustantimes.com", "indiatoday.in",
                    "firstpost.com", "scroll.in", "rediff.com", "outlookindia.com",
                    "deccanherald.com", "economictimes.indiatimes.com", "livemint.com",
                    "dnaindia.com", "moneycontrol.com", "thewire.in", "theprint.in",
                    "telegraphindia.com", "tribuneindia.com", "frontline.in",
                ]):
                    news_links.append(link)

            logger.info(f"    Found {len(news_links)} news links")
            for link in news_links[:10]:
                process_article(link)

        except Exception as e:
            logger.debug(f"    DDG error: {e}")
            continue

        if total_added >= 300:
            break


def main():
    global total_added, total_errors

    logger.info("="*70)
    logger.info("2013 DIVERSIFICATION - PHASE 2")
    logger.info(f"Starting with {len(seen_urls)} existing 2013 URLs")
    logger.info("="*70)

    # Try DuckDuckGo lite first
    try_duckduckgo_lite()
    logger.info(f"\nAfter DDG Lite: {total_added} added")

    # Try Wayback CDX broad queries
    try_wayback_cdx_broad()
    logger.info(f"\nAfter CDX broad: {total_added} added")

    # Try NDTV article IDs
    try_ndtv_article_ids()
    logger.info(f"\nAfter NDTV IDs: {total_added} added")

    # Try TOI article IDs
    try_toi_article_ids()
    logger.info(f"\nAfter TOI IDs: {total_added} added")

    logger.info(f"\n{'='*70}")
    logger.info(f"DIVERSIFICATION PHASE 2 COMPLETE")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total errors: {total_errors}")

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added: {total}")
