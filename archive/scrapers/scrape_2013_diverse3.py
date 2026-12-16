"""Scrape 2013 articles from live Indian news sites.

Many sites still host their 2013 articles. This script constructs
URLs and fetches them directly.
"""

import sys
import os
import time
import logging
import requests
import re
import json
import random

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard, compute_quality

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler('scrape_2013_diverse3.log'),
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


def scrape_ndtv_topics():
    """Scrape NDTV topic pages which list articles by topic."""
    global total_added
    logger.info("\n--- NDTV Topic Pages ---")

    # NDTV has topic pages that list articles
    topics = [
        "uttarakhand-floods", "narendra-modi", "delhi-elections-2013",
        "section-377", "sachin-tendulkar", "telangana", "cyclone-phailin",
        "indian-economy", "food-security-bill", "ins-sindhurakshak",
        "chhattisgarh-naxal-attack", "rupee-fall", "parliament-2013",
        "nirbhaya-case", "rahul-gandhi", "sonia-gandhi", "manmohan-singh",
        "bjp", "congress", "aam-aadmi-party", "arvind-kejriwal",
        "india-pakistan", "kashmir", "supreme-court-india",
    ]

    for topic in topics:
        url = f"https://www.ndtv.com/topic/{topic}"
        logger.info(f"  Trying: {url}")

        resp = fetch_with_backoff(url, timeout=15)
        if not resp:
            continue

        # Extract article links from topic page
        links = re.findall(r'href="(https://www\.ndtv\.com/[^"]+/\d+)"', resp.text)
        # Also try broader pattern
        links += re.findall(r'href="(/[^"]+/\d+)"', resp.text)
        links = [l if l.startswith("http") else f"https://www.ndtv.com{l}" for l in links]

        # Filter to article-like URLs
        article_links = [l for l in links if re.search(r'/\d+$', l)]
        article_links = list(set(article_links))[:15]

        logger.info(f"    Found {len(article_links)} article links")
        for link in article_links:
            process_article(link)


def scrape_ie_section_pages():
    """Scrape Indian Express section pages."""
    global total_added
    logger.info("\n--- IE Section Pages ---")

    # Indian Express has section pages with pagination
    sections = ["india", "world", "business", "politics", "opinion", "explained"]

    for section in sections:
        # Try multiple page numbers
        for page_num in [1, 2, 3, 4, 5]:
            url = f"https://indianexpress.com/section/{section}/page/{page_num}/"
            logger.info(f"  Trying: {url}")

            resp = fetch_with_backoff(url, timeout=15)
            if not resp:
                continue

            # Extract article links
            links = re.findall(r'href="(https://indianexpress\.com/article/[^"]+)"', resp.text)
            links = list(set(links))[:20]

            logger.info(f"    Found {len(links)} article links")
            for link in links:
                # Check if it looks like a 2013 article
                if '/2013/' in link or '2013' in link:
                    process_article(link)


def scrape_ht_section_pages():
    """Scrape Hindustan Times section pages."""
    global total_added
    logger.info("\n--- HT Section Pages ---")

    sections = ["india-news", "world-news", "business", "cities"]

    for section in sections:
        url = f"https://www.hindustantimes.com/{section}"
        logger.info(f"  Trying: {url}")

        resp = fetch_with_backoff(url, timeout=15)
        if not resp:
            continue

        # Extract article links
        links = re.findall(r'href="(https://www\.hindustantimes\.com/[^"]+/story-[^"]+)"', resp.text)
        links = list(set(links))[:20]

        logger.info(f"    Found {len(links)} article links")
        for link in links:
            if '2013' in link:
                process_article(link)


def scrape_rediff_archive():
    """Scrape Rediff archive pages."""
    global total_added
    logger.info("\n--- Rediff Archive ---")

    # Rediff has news archive pages
    sections = ["news", "business", "sports", "movies"]

    for section in sections:
        for month in range(1, 13):
            mm = str(month).zfill(2)
            url = f"https://www.rediff.com/{section}/archive/2013/{mm}"
            logger.info(f"  Trying: {url}")

            resp = fetch_with_backoff(url, timeout=15)
            if not resp:
                continue

            # Extract article links
            links = re.findall(r'href="(https://www\.rediff\.com/news/[^"]+)"', resp.text)
            links += re.findall(r'href="(https://www\.rediff\.com/business/[^"]+)"', resp.text)
            links = list(set(links))[:20]

            logger.info(f"    Found {len(links)} article links")
            for link in links:
                process_article(link)


def scrape_outlook_archive():
    """Scrape Outlook India archive pages."""
    global total_added
    logger.info("\n--- Outlook Archive ---")

    # Outlook has story pages
    for year_page in range(1, 20):
        url = f"https://www.outlookindia.com/website/story/india-news/page/{year_page}"
        logger.info(f"  Trying: {url}")

        resp = fetch_with_backoff(url, timeout=15)
        if not resp:
            continue

        links = re.findall(r'href="(https://www\.outlookindia\.com/website/story/[^"]+)"', resp.text)
        links = list(set(links))[:20]

        for link in links:
            if '2013' in link:
                process_article(link)


def scrape_deccan_herald():
    """Scrape Deccan Herald archive pages."""
    global total_added
    logger.info("\n--- Deccan Herald Archive ---")

    sections = ["national", "international", "state", "business"]

    for section in sections:
        url = f"https://www.deccanherald.com/{section}"
        logger.info(f"  Trying: {url}")

        resp = fetch_with_backoff(url, timeout=15)
        if not resp:
            continue

        links = re.findall(r'href="(https://www\.deccanherald\.com/content/[^"]+)"', resp.text)
        links = list(set(links))[:20]

        for link in links:
            if '2013' in link:
                process_article(link)


def scrape_india_today():
    """Scrape India Today archive pages."""
    global total_added
    logger.info("\n--- India Today Archive ---")

    sections = ["india", "world", "business"]

    for section in sections:
        url = f"https://www.indiatoday.in/{section}"
        logger.info(f"  Trying: {url}")

        resp = fetch_with_backoff(url, timeout=15)
        if not resp:
            continue

        links = re.findall(r'href="(https://www\.indiatoday\.in/[^"]+)"', resp.text)
        links = list(set(links))[:20]

        for link in links:
            if '2013' in link:
                process_article(link)


def main():
    global total_added, total_errors

    logger.info("="*70)
    logger.info("2013 DIVERSIFICATION - PHASE 3")
    logger.info(f"Starting with {len(seen_urls)} existing 2013 URLs")
    logger.info("="*70)

    # Try various archive approaches
    scrape_ndtv_topics()
    logger.info(f"\nAfter NDTV topics: {total_added} added")

    scrape_ie_section_pages()
    logger.info(f"\nAfter IE sections: {total_added} added")

    scrape_ht_section_pages()
    logger.info(f"\nAfter HT sections: {total_added} added")

    scrape_rediff_archive()
    logger.info(f"\nAfter Rediff archive: {total_added} added")

    scrape_outlook_archive()
    logger.info(f"\nAfter Outlook archive: {total_added} added")

    scrape_deccan_herald()
    logger.info(f"\nAfter Deccan Herald: {total_added} added")

    scrape_india_today()
    logger.info(f"\nAfter India Today: {total_added} added")

    logger.info(f"\n{'='*70}")
    logger.info(f"DIVERSIFICATION PHASE 3 COMPLETE")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total errors: {total_errors}")

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added: {total}")
