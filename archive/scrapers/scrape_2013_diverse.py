"""Diversify 2013 articles - fetch from live news sites and DuckDuckGo search.

Target: Add articles from NDTV, TOI, Indian Express, HT, India Today, etc.
"""

import sys
import os
import time
import logging
import requests
import re
import json
from urllib.parse import quote_plus, urlparse

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard, compute_quality

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler('scrape_2013_diverse.log'),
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
total_skipped = 0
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

# Search queries for DuckDuckGo - covering major 2013 events and general coverage
SEARCH_QUERIES = [
    # NDTV 2013
    "site:ndtv.com 2013 india news",
    "site:ndtv.com uttarakhand floods 2013",
    "site:ndtv.com modi 2013 bjp",
    "site:ndtv.com delhi elections 2013 aap",
    "site:ndtv.com section 377 2013",
    "site:ndtv.com sachin tendulkar retirement 2013",
    "site:ndtv.com telangana 2013",
    "site:ndtv.com india economy 2013",
    "site:ndtv.com parliament 2013",
    "site:ndtv.com cyclone phailin 2013",
    "site:ndtv.com ins sindhurakshak 2013",
    "site:ndtv.com food security bill 2013",
    "site:ndtv.com chhattisgarh naxal 2013",
    "site:ndtv.com india 2013 supreme court",
    "site:ndtv.com rupee fall 2013",
    # TOI 2013
    "site:timesofindia.indiatimes.com 2013 india",
    "site:timesofindia.indiatimes.com uttarakhand 2013",
    "site:timesofindia.indiatimes.com modi 2013",
    "site:timesofindia.indiatimes.com delhi election 2013",
    "site:timesofindia.indiatimes.com section 377 2013",
    "site:timesofindia.indiatimes.com sachin 2013",
    "site:timesofindia.indiatimes.com telangana 2013",
    # Indian Express 2013
    "site:indianexpress.com 2013 india news",
    "site:indianexpress.com uttarakhand floods 2013",
    "site:indianexpress.com modi bjp 2013",
    "site:indianexpress.com delhi elections 2013",
    "site:indianexpress.com section 377 2013",
    "site:indianexpress.com sachin retirement 2013",
    # Hindustan Times 2013
    "site:hindustantimes.com 2013 india",
    "site:hindustantimes.com uttarakhand 2013",
    "site:hindustantimes.com modi 2013 bjp",
    "site:hindustantimes.com delhi elections 2013",
    "site:hindustantimes.com section 377 2013",
    # India Today 2013
    "site:indiatoday.in 2013 india",
    "site:indiatoday.in uttarakhand 2013",
    "site:indiatoday.in modi 2013",
    "site:indiatoday.in delhi elections 2013",
    # Firstpost 2013
    "site:firstpost.com 2013 india",
    "site:firstpost.com politics 2013",
    # Scroll 2013
    "site:scroll.in 2013 india politics",
    # Rediff 2013
    "site:rediff.com 2013 india",
    "site:rediff.com modi 2013",
    # Outlook 2013
    "site:outlookindia.com 2013 india",
    # Deccan Herald 2013
    "site:deccanherald.com 2013 india",
    # Economic Times 2013
    "site:economictimes.indiatimes.com 2013 india economy",
    # LiveMint 2013
    "site:livemint.com 2013 india economy",
    # DNA 2013
    "site:dnaindia.com 2013 india",
    # General 2013 India news
    "india news 2013 major events",
    "india politics 2013 bjp congress",
    "india 2013 top news stories",
]

OUTLET_SLUG_MAP = {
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


def get_outlet_slug(url):
    url_lower = url.lower()
    for domain, slug in OUTLET_SLUG_MAP.items():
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
    """Fetch and extract article content."""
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

    # Normalize date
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


def search_duckduckgo(query, max_results=15):
    """Search DuckDuckGo and extract result URLs."""
    encoded = quote_plus(query)
    ddg_url = f"https://html.duckduckgo.com/html/?q={encoded}"

    try:
        resp = session.get(ddg_url, timeout=20)
        if resp.status_code != 200:
            return []

        html = resp.text
        # Extract result URLs from DuckDuckGo HTML
        # Pattern: href="..." in result links
        urls = re.findall(r'class="result__a"[^>]*href="([^"]+)"', html)
        if not urls:
            urls = re.findall(r'href="(https?://[^"]+)"', html)

        # Filter to Indian news domains
        filtered = []
        for url in urls:
            if any(domain in url.lower() for domain in OUTLET_SLUG_MAP.keys()):
                if '/201' in url or 'article' in url.lower() or 'news' in url.lower():
                    filtered.append(url)

        return filtered[:max_results]
    except Exception as e:
        logger.debug(f"DDG search error: {e}")
        return []


def process_article(url):
    """Process a single article URL."""
    global total_added, total_skipped, total_errors

    if url in seen_urls:
        return False

    article = extract_article(url)
    if not article:
        total_errors += 1
        return False

    body = article.get("body_text", "")
    if len(body) < 200:
        total_skipped += 1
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
        logger.info(f"Progress: {total_added} added, {total_skipped} skipped, {total_errors} errors")

    return True


def scrape_ndtv_archive():
    """Scrape NDTV archive pages directly."""
    global total_added

    logger.info("\n--- NDTV Archive Pages ---")

    # NDTV has archive pages with year-month format
    ndtv_sections = [
        "india-news", "south", "north", "east", "west",
        "cities", "business", "world-news", "elections",
    ]

    for section in ndtv_sections:
        for month in range(1, 13):
            mm = str(month).zfill(2)
            url = f"https://www.ndtv.com/{section}/page-{mm}-2013"
            logger.info(f"  Trying: {url}")

            resp = fetch_with_backoff(url, timeout=15)
            if not resp:
                continue

            # Extract article links
            links = re.findall(r'href="(https://www\.ndtv\.com/[^"]+)"', resp.text)
            article_links = [l for l in links if '/article' in l.lower() or '/story' in l.lower()]

            for link in article_links[:20]:
                process_article(link)


def scrape_toi_archive():
    """Scrape Times of India archive pages."""
    global total_added

    logger.info("\n--- TOI Archive Pages ---")

    toi_sections = ["india", "world", "business", "sports"]
    cities = ["delhi", "mumbai", "bangalore", "chennai", "kolkata", "hyderabad"]

    for section in toi_sections:
        for month in range(1, 13):
            mm = str(month).zfill(2)
            url = f"https://timesofindia.indiatimes.com/{section}/year-2013/month-{mm}"
            logger.info(f"  Trying: {url}")

            resp = fetch_with_backoff(url, timeout=15)
            if not resp:
                continue

            links = re.findall(r'href="(https://timesofindia\.indiatimes\.com/[^"]+)"', resp.text)
            for link in links[:20]:
                if '/articleshow' in link:
                    process_article(link)


def scrape_ie_archive():
    """Scrape Indian Express archive pages."""
    global total_added

    logger.info("\n--- IE Archive Pages ---")

    ie_sections = ["india", "world", "business", "politics", "opinion"]

    for section in ie_sections:
        for month in range(1, 13):
            mm = str(month).zfill(2)
            url = f"https://indianexpress.com/section/{section}/page/{mm}/2013"
            logger.info(f"  Trying: {url}")

            resp = fetch_with_backoff(url, timeout=15)
            if not resp:
                continue

            links = re.findall(r'href="(https://indianexpress\.com/article/[^"]+)"', resp.text)
            for link in links[:20]:
                process_article(link)


def scrape_ht_archive():
    """Scrape Hindustan Times archive pages."""
    global total_added

    logger.info("\n--- HT Archive Pages ---")

    ht_sections = ["india-news", "world-news", "business"]

    for section in ht_sections:
        for month in range(1, 13):
            mm = str(month).zfill(2)
            url = f"https://www.hindustantimes.com/{section}/2013/{mm}"
            logger.info(f"  Trying: {url}")

            resp = fetch_with_backoff(url, timeout=15)
            if not resp:
                continue

            links = re.findall(r'href="(https://www\.hindustantimes\.com/[^"]+)"', resp.text)
            for link in links[:20]:
                if '/story' in link or '/article' in link:
                    process_article(link)


def main():
    global total_added, total_skipped, total_errors

    logger.info("="*70)
    logger.info("2013 OUTLET DIVERSIFICATION SCRAPER")
    logger.info(f"Starting with {len(seen_urls)} existing 2013 URLs")
    logger.info("="*70)

    # Phase 1: DuckDuckGo search
    logger.info("\n--- Phase 1: DuckDuckGo Search ---")
    for query in SEARCH_QUERIES:
        logger.info(f"  Search: {query}")
        urls = search_duckduckgo(query, max_results=10)
        logger.info(f"    Found {len(urls)} URLs")

        for url in urls:
            process_article(url)

        if total_added >= 300:
            logger.info("Reached 300 from DDG, moving on")
            break

    logger.info(f"\nAfter DDG search: {total_added} added")

    # Phase 2: Direct archive page scraping
    scrape_ndtv_archive()
    logger.info(f"\nAfter NDTV archives: {total_added} added")

    scrape_toi_archive()
    logger.info(f"\nAfter TOI archives: {total_added} added")

    scrape_ie_archive()
    logger.info(f"\nAfter IE archives: {total_added} added")

    scrape_ht_archive()
    logger.info(f"\nAfter HT archives: {total_added} added")

    logger.info(f"\n{'='*70}")
    logger.info(f"DIVERSIFICATION COMPLETE")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped: {total_skipped}")
    logger.info(f"Total errors: {total_errors}")

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added: {total}")
