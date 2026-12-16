"""Massive 2010 Indian news scraper - CDX API + NDTV sitemaps + event searches.

Target: 2000+ articles from 403 current.
Domains: 14 major Indian news outlets.
Key events: CWG Delhi, Ayodhya verdict, 2G scam, Kashmir unrest, IPL 3, Obama visit, Sachin double century.
"""

import sys
import os
import time
import logging
import re
import json
import xml.etree.ElementTree as ET
from datetime import datetime

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler('scrape_2010_massive.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 14
RATE_LIMIT = 3

session = requests.Session()
session.headers.update({
    "User-Agent": "IndianNewsResearch/1.0 (Academic Research on Indian Media History)"
})

stats = {"urls_found": 0, "fetched": 0, "enqueued": 0, "skipped": 0, "errors": 0}

DOMAINS = [
    "timesofindia.indiatimes.com",
    "www.thehindu.com",
    "indianexpress.com",
    "www.hindustantimes.com",
    "ndtv.com",
    "rediff.com",
    "www.outlookindia.com",
    "indiatoday.in",
    "www.deccanherald.com",
    "www.tribuneindia.com",
    "www.firstpost.com",
    "economictimes.indiatimes.com",
    "www.livemint.com",
    "www.moneycontrol.com",
]

SLUG_MAP = {
    "timesofindia": "toi",
    "thehindu": "the_hindu",
    "indianexpress": "indian_express",
    "hindustantimes": "hindustan_times",
    "ndtv": "ndtv",
    "indiatoday": "india_today",
    "outlookindia": "outlook",
    "deccanherald": "deccan_herald",
    "tribuneindia": "the_tribune",
    "rediff": "rediff",
    "firstpost": "firstpost",
    "economictimes": "economic_times",
    "livemint": "livemint",
    "moneycontrol": "moneycontrol",
    "frontline": "frontline",
    "telegraphindia": "the_telegraph",
    "dnaindia": "dna",
    "sify": "sify",
}

SECTION_PATHS = [
    "/news/", "/india/", "/politics/", "/world/", "/business/",
    "/sports/", "/cricket/", "/opinion/", "/editorial/",
    "/entertainment/", "/technology/", "/science/",
    "/elections/", "/budget/", "/economy/",
]

EVENT_QUERIES = [
    "commonwealth+games+delhi",
    "ayodhya+verdict",
    "2g+spectrum+scam",
    "kashmir+unrest+2010",
    "kashmir+stone+pelting",
    "ipl+2010",
    "ipl+season+3",
    "obama+visit+india",
    "sachin+tendulkar+200",
    "sachin+double+century",
    "rahul+gandhi+2010",
    "naxal+attack+2010",
    "anna+hazare",
    "lokpal+bill",
    "aadhaar+uid",
    "manmohan+singh+2010",
    "india+budget+2010",
    "india+corruption",
    "chidambaram+2g",
    "a+raja+2g",
    "mumbai+attacks+trial",
    "delhi+commonwealth+games",
    "india+pakistan+2010",
    "upa+government+2010",
    "bjp+congress+2010",
    "india+economy+2010",
    "india+nuclear+deal",
    "p+chidambaram",
    "sonia+gandhi+2010",
    "india+supreme+court+2010",
]


def get_outlet_slug(url):
    url_lower = url.lower()
    for domain, slug in SLUG_MAP.items():
        if domain in url_lower:
            return slug
    return "unknown"


def fetch_with_backoff(url, max_retries=2):
    for attempt in range(max_retries):
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (503, 429):
                wait = 8 * (2 ** attempt)
                logger.warning(f"Rate limited ({resp.status_code}), waiting {wait}s")
                time.sleep(wait)
                continue
            return None
        except Exception as e:
            if attempt < max_retries - 1:
                time.sleep(5)
    return None


def cdx_query(query_url, from_date="20100101", to_date="20101231", limit=300):
    cdx_url = "https://web.archive.org/cdx/search/cdx"
    params = {
        "url": query_url,
        "output": "json",
        "from": from_date,
        "to": to_date,
        "limit": limit,
        "fl": "timestamp,original,statuscode,mimetype",
        "filter": ["statuscode:200", "mimetype:text/html"],
        "collapse": "urlkey",
    }
    try:
        time.sleep(1)
        resp = session.get(cdx_url, params=params, timeout=90)
        if resp.status_code != 200:
            return []
        data = resp.json()
        if len(data) <= 1:
            return []
        return [(row[0], row[1]) for row in data[1:]]
    except Exception as e:
        logger.debug(f"CDX error: {e}")
        return []


def should_skip_url(url):
    skip_patterns = [
        "/photo", "/gallery", "/video", "/slideshow", "/topic", "/topic/",
        "/tag/", "/author/", "/login", "/subscribe", "/rss", "/feed",
        ".css", ".js", ".jpg", ".png", ".gif", ".ico", ".xml",
        "/sitemap", "/search", "/print/", "/amp/", "/amp?",
        "/liveblog", "/live-tv", "/podcast", "/web-stories",
    ]
    url_lower = url.lower()
    return any(p in url_lower for p in skip_patterns)


def is_article_url(url):
    path = url.split("//", 1)[-1].split("/", 1)[-1] if "/" in url.split("//", 1)[-1] else ""
    if len(path) < 10:
        return False
    if re.search(r'/\d{4}/\d{2}/\d{2}/', url):
        return True
    if re.search(r'/article\d+', url):
        return True
    if re.search(r'/news/', url) and len(path) > 20:
        return True
    if re.search(r'/\d{4}-\d{2}-\d{2}', url):
        return True
    return len(path) > 30


def extract_article(url, wayback_url=None):
    fetch_url = wayback_url or f"https://web.archive.org/web/2010/{url}"
    time.sleep(RATE_LIMIT)

    try:
        resp = fetch_with_backoff(fetch_url)
        if not resp:
            return None

        html = resp.text
        if not html or len(html) < 500:
            return None

        body = trafilatura_extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )
        if not body or len(body) < 150:
            return None

        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        date = meta.date if meta and meta.date else None

        published_date = "2010-01-01"
        if date and isinstance(date, str):
            if date.startswith("2010"):
                published_date = date
            elif len(date) >= 10:
                published_date = "2010-" + date[5:]

        return {
            "canonical_url": url,
            "title": title,
            "body_text": body,
            "published_date": published_date,
            "outlet_slug": get_outlet_slug(url),
            "source_type": "wayback",
            "author": author,
        }
    except Exception as e:
        logger.debug(f"Extract error: {e}")
        return None


def process_urls(url_list, label=""):
    count = 0
    for i, (timestamp, original_url) in enumerate(url_list):
        if should_skip_url(original_url):
            continue
        if not is_article_url(original_url):
            continue

        wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
        article = extract_article(original_url, wayback_url)

        if article:
            enqueue_to_shard(article, SHARD_ID)
            stats["enqueued"] += 1
            count += 1
        else:
            stats["errors"] += 1

        stats["fetched"] += 1
        if stats["fetched"] % 25 == 0:
            logger.info(
                f"[{label}] {stats['fetched']} fetched, "
                f"{stats['enqueued']} enqueued, {stats['errors']} errors"
            )
    return count


def collect_cdx_urls():
    all_urls = []
    seen = set()

    # Phase 1: Domain-wide CDX queries
    logger.info("=" * 60)
    logger.info("PHASE 1: Domain-wide CDX queries (limit=300 each)")
    logger.info("=" * 60)

    for domain in DOMAINS:
        logger.info(f"CDX query: {domain}")
        urls = cdx_query(f"{domain}/*", limit=300)
        new = 0
        for ts, orig in urls:
            if orig not in seen:
                seen.add(orig)
                all_urls.append((ts, orig))
                new += 1
        logger.info(f"  {domain}: {len(urls)} total, {new} new")

    # Phase 2: Section-based CDX queries for top domains
    logger.info("=" * 60)
    logger.info("PHASE 2: Section-based CDX queries")
    logger.info("=" * 60)

    top_domains = [
        "timesofindia.indiatimes.com",
        "www.thehindu.com",
        "indianexpress.com",
        "www.hindustantimes.com",
        "ndtv.com",
    ]

    for domain in top_domains:
        for section in SECTION_PATHS:
            query = f"{domain}{section}*"
            logger.info(f"Section CDX: {domain}{section}")
            urls = cdx_query(query, limit=100)
            new = 0
            for ts, orig in urls:
                if orig not in seen:
                    seen.add(orig)
                    all_urls.append((ts, orig))
                    new += 1
            if new > 0:
                logger.info(f"  {domain}{section}: {new} new URLs")

    # Phase 3: Event-based CDX searches
    logger.info("=" * 60)
    logger.info("PHASE 3: Event-based CDX searches")
    logger.info("=" * 60)

    for event in EVENT_QUERIES:
        logger.info(f"Event search: {event}")
        cdx_url = "https://web.archive.org/cdx/search/cdx"
        params = {
            "url": f"*{event}*",
            "output": "json",
            "from": "20100101",
            "to": "20101231",
            "limit": 80,
            "fl": "timestamp,original,statuscode",
            "filter": "statuscode:200",
            "collapse": "urlkey",
        }
        try:
            time.sleep(1)
            resp = session.get(cdx_url, params=params, timeout=90)
            if resp.status_code == 200:
                data = resp.json()
                if len(data) > 1:
                    new = 0
                    for row in data[1:]:
                        ts, orig = row[0], row[1]
                        if orig not in seen and any(d in orig for d in [
                            "timesofindia", "thehindu", "indianexpress", "hindustantimes",
                            "ndtv", "rediff", "outlookindia", "indiatoday", "deccanherald",
                            "tribuneindia", "firstpost", "economictimes", "livemint", "moneycontrol",
                        ]):
                            seen.add(orig)
                            all_urls.append((ts, orig))
                            new += 1
                    if new > 0:
                        logger.info(f"  {event}: {new} new URLs")
        except Exception as e:
            logger.debug(f"  Event error: {e}")

    stats["urls_found"] = len(all_urls)
    logger.info(f"\nTotal unique URLs collected: {len(all_urls)}")
    return all_urls


def collect_ndtv_sitemap_urls():
    """Collect URLs from NDTV sitemaps for 2010."""
    urls = []
    for month in range(1, 13):
        sitemap_url = f"https://www.ndtv.com/sitemap.xml?yyyy=2010&mm={month:02d}"
        logger.info(f"NDTV sitemap: {sitemap_url}")
        try:
            time.sleep(1)
            resp = session.get(sitemap_url, timeout=30)
            if resp.status_code == 200 and resp.text:
                root = ET.fromstring(resp.text)
                ns = {'s': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
                month_urls = []
                for url_elem in root.findall('.//s:url', ns):
                    loc = url_elem.find('s:loc', ns)
                    lastmod = url_elem.find('s:lastmod', ns)
                    if loc is not None and loc.text:
                        url = loc.text.strip()
                        date = ""
                        if lastmod is not None and lastmod.text:
                            m = re.match(r'(\d{4}-\d{2}-\d{2})', lastmod.text)
                            if m:
                                date = m.group(1)
                        path = url.replace("https://www.ndtv.com", "")
                        if len(path) > 10 and not any(skip in path for skip in [
                            "/topic/", "/search", "/videos/", "/photos/",
                            "/topic?", "/sitemap", "/rss", "/live-tv",
                        ]):
                            month_urls.append((url, date))
                urls.extend(month_urls)
                logger.info(f"  Month {month:02d}: {len(month_urls)} article URLs")
            else:
                logger.warning(f"  Month {month:02d}: status {resp.status_code}")
        except Exception as e:
            logger.debug(f"  Error: {e}")
    return urls


def process_ndtv_sitemap_urls(url_date_pairs):
    """Process NDTV sitemap URLs (these are live URLs, not wayback)."""
    count = 0
    for url, date_hint in url_date_pairs:
        if should_skip_url(url):
            continue

        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=20)
            if resp.status_code != 200:
                stats["errors"] += 1
                continue

            html = resp.text
            if not html or len(html) < 500:
                stats["skipped"] += 1
                continue

            body = trafilatura_extract(
                html, include_comments=False, include_tables=True,
                include_links=False, url=url
            )
            if not body or len(body) < 150:
                stats["skipped"] += 1
                continue

            meta = extract_metadata(html, default_url=url)
            title = meta.title if meta and meta.title else ""
            author = meta.author if meta and meta.author else ""
            date = meta.date if meta and meta.date else None

            published_date = date_hint or "2010-01-01"
            if date and isinstance(date, str) and date.startswith("2010"):
                published_date = date

            article = {
                "canonical_url": url,
                "title": title,
                "body_text": body,
                "published_date": published_date,
                "outlet_slug": "ndtv",
                "source_type": "direct_scrape",
                "author": author,
            }
            enqueue_to_shard(article, SHARD_ID)
            stats["enqueued"] += 1
            count += 1
            stats["fetched"] += 1

        except Exception as e:
            stats["errors"] += 1

        if stats["fetched"] % 25 == 0:
            logger.info(
                f"[NDTV-sitemap] {stats['fetched']} fetched, "
                f"{stats['enqueued']} enqueued, {stats['errors']} errors"
            )
    return count


def main():
    start_time = time.time()

    logger.info("=" * 60)
    logger.info("MASSIVE 2010 INDIAN NEWS SCRAPER")
    logger.info("=" * 60)
    logger.info(f"Shard ID: {SHARD_ID}")
    logger.info(f"Rate limit: {RATE_LIMIT}s")
    logger.info(f"Domains: {len(DOMAINS)}")

    # Phase 1-3: Collect CDX URLs
    cdx_urls = collect_cdx_urls()

    # Phase 4: NDTV sitemaps
    logger.info("=" * 60)
    logger.info("PHASE 4: NDTV Sitemaps")
    logger.info("=" * 60)
    ndtv_sitemap_urls = collect_ndtv_sitemap_urls()
    logger.info(f"NDTV sitemap URLs: {len(ndtv_sitemap_urls)}")

    # Process CDX URLs
    logger.info("=" * 60)
    logger.info(f"PROCESSING {len(cdx_urls)} CDX URLs")
    logger.info("=" * 60)

    import random
    random.shuffle(cdx_urls)
    process_urls(cdx_urls, "CDX")

    # Process NDTV sitemap URLs
    logger.info("=" * 60)
    logger.info(f"PROCESSING {len(ndtv_sitemap_urls)} NDTV SITEMAP URLs")
    logger.info("=" * 60)

    random.shuffle(ndtv_sitemap_urls)
    process_ndtv_sitemap_urls(ndtv_sitemap_urls)

    elapsed = time.time() - start_time

    logger.info("=" * 60)
    logger.info("SCRAPING COMPLETE")
    logger.info("=" * 60)
    logger.info(f"Time: {elapsed/60:.1f} min")
    logger.info(f"URLs found: {stats['urls_found']}")
    logger.info(f"Fetched: {stats['fetched']}")
    logger.info(f"Enqueued: {stats['enqueued']}")
    logger.info(f"Skipped: {stats['skipped']}")
    logger.info(f"Errors: {stats['errors']}")
    logger.info(f"Shard: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")

    return stats["enqueued"]


if __name__ == "__main__":
    total = main()
    print(f"\nTotal enqueued: {total}")
