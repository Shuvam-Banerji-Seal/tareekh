"""Deep 2010 scraper using NDTV sitemaps + Indian Express archives + other direct sources.

Strategy:
1. NDTV sitemaps: 12 months × ~200+ articles each = 2000+ URLs
2. Indian Express archive pages: /archive/2010/MM/DD/
3. The Hindu archive pages
4. Direct article fetching with trafilatura extraction
"""

import sys
import os
import time
import logging
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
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
        logging.FileHandler('curate_2010_deep.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 14
FETCH_RATE = 1.2
MAX_WORKERS = 6

session = requests.Session()
session.headers.update({
    "User-Agent": "IndianNewsResearch/1.0 (Academic Research on Indian Media History)"
})

stats = {
    "urls_found": 0,
    "fetch_ok": 0,
    "fetch_fail": 0,
    "body_short": 0,
    "enqueued": 0,
}


def parse_ndtv_sitemap(xml_text):
    """Parse NDTV sitemap XML to extract article URLs and dates."""
    articles = []
    try:
        root = ET.fromstring(xml_text)
        ns = {'s': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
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
                articles.append((url, date))
    except ET.ParseError as e:
        logger.debug(f"XML parse error: {e}")
    return articles


def fetch_ndtv_sitemaps():
    """Fetch all 12 months of NDTV 2010 sitemaps."""
    all_urls = []
    for month in range(1, 13):
        url = f"https://www.ndtv.com/sitemap.xml?yyyy=2010&mm={month:02d}"
        logger.info(f"Fetching NDTV sitemap: {url}")
        try:
            time.sleep(1)
            resp = session.get(url, timeout=30)
            if resp.status_code == 200 and resp.text:
                articles = parse_ndtv_sitemap(resp.text)
                # Filter to actual article URLs (not homepage, not /topic/, etc.)
                filtered = []
                for u, d in articles:
                    path = u.replace("https://www.ndtv.com", "")
                    if len(path) > 10 and not any(skip in path for skip in [
                        "/topic/", "/search", "/videos/", "/photos/",
                        "/topic?", "/sitemap", "/rss",
                    ]):
                        filtered.append((u, d, "ndtv"))
                all_urls.extend(filtered)
                logger.info(f"  Month {month:02d}: {len(filtered)} article URLs")
            else:
                logger.warning(f"  Month {month:02d}: status {resp.status_code}")
        except Exception as e:
            logger.debug(f"  Error: {e}")
    return all_urls


def fetch_ie_archive_page(month, day=None):
    """Fetch Indian Express archive page and extract article links."""
    articles = []
    if day:
        url = f"https://indianexpress.com/archive/2010/{month:02d}/{day:02d}/"
    else:
        url = f"https://indianexpress.com/archive/2010/{month:02d}/"
    
    try:
        time.sleep(1)
        resp = session.get(url, timeout=20)
        if resp.status_code != 200:
            return articles
        
        html = resp.text
        # Extract article links from archive page
        # Pattern: <a href="https://indianexpress.com/article/...">
        links = re.findall(r'href="(https://indianexpress\.com/article/[^"]+)"', html)
        for link in links:
            if '/2010/' in link or any(m in link for m in ['/jan/', '/feb/', '/mar/', '/apr/', '/may/', '/jun/', '/jul/', '/aug/', '/sep/', '/oct/', '/nov/', '/dec/']):
                articles.append((link, "", "indian_express"))
        
        # Also look for relative links
        rel_links = re.findall(r'href="(/article/[^"]+)"', html)
        for link in rel_links:
            full = f"https://indianexpress.com{link}"
            articles.append((full, "", "indian_express"))
    except Exception as e:
        logger.debug(f"IE archive error {url}: {e}")
    
    return articles


def fetch_ie_archive_urls():
    """Fetch Indian Express archive URLs for all months of 2010."""
    all_urls = []
    for month in range(1, 13):
        logger.info(f"Fetching IE archive: month {month:02d}")
        # Try month-level page first
        urls = fetch_ie_archive_page(month)
        all_urls.extend(urls)
        logger.info(f"  Month {month:02d}: {len(urls)} URLs from month page")
        
        # Try a few day-level pages for more coverage
        for day in [1, 8, 15, 22]:
            try:
                day_urls = fetch_ie_archive_page(month, day)
                all_urls.extend(day_urls)
            except:
                pass
    return all_urls


def fetch_hindu_archive_urls():
    """Try to get URLs from The Hindu archive."""
    all_urls = []
    # The Hindu has archives at various paths
    base_patterns = [
        "https://www.thehindu.com/archive/print/2010/{month:02d}/{day:02d}/",
        "https://www.thehindu.com/archive/web/2010/{month:02d}/{day:02d}/",
    ]
    
    for month in range(1, 13):
        for day in [1, 8, 15, 22]:
            for pattern in base_patterns:
                url = pattern.format(month=month, day=day)
                try:
                    time.sleep(1)
                    resp = session.get(url, timeout=15)
                    if resp.status_code == 200 and resp.text:
                        links = re.findall(r'href="(https://www\.thehindu\.com/[^"]*\d{4}[^"]*)"', resp.text)
                        for link in links:
                            if '/news/' in link or '/opinion/' in link or '/sport/' in link or '/business/' in link:
                                all_urls.append((link, f"2010-{month:02d}-{day:02d}", "the_hindu"))
                except:
                    pass
    
    return all_urls


def fetch_article_content(args):
    """Fetch and extract a single article."""
    url, date_hint, outlet_slug = args
    time.sleep(FETCH_RATE)
    
    try:
        resp = session.get(url, timeout=20)
        if resp.status_code != 200:
            return None
        
        html = resp.text
        if not html or len(html) < 500:
            return None
        
        body = trafilatura_extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )
        
        if not body or len(body) < 200:
            return None
        
        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        date = meta.date if meta and meta.date else None
        
        # Use date from metadata if available and from 2010
        published_date = date_hint or "2010-01-01"
        if date and isinstance(date, str) and date.startswith("2010"):
            published_date = date
        
        return {
            "canonical_url": url,
            "title": title or "",
            "body_text": body,
            "published_date": published_date,
            "outlet_slug": outlet_slug,
            "source_type": "direct_scrape",
            "author": author or "",
            "section": "",
        }
    except Exception as e:
        return None


def main():
    logger.info("=" * 60)
    logger.info("DEEP 2010 SCRAPER - Multi-source")
    logger.info("=" * 60)
    
    start_time = time.time()
    all_urls = []
    
    # Strategy 1: NDTV Sitemaps (highest volume)
    logger.info("\n--- NDTV SITEMAPS ---")
    ndtv_urls = fetch_ndtv_sitemaps()
    all_urls.extend(ndtv_urls)
    logger.info(f"NDTV total: {len(ndtv_urls)} URLs")
    
    # Strategy 2: Indian Express Archives
    logger.info("\n--- INDIAN EXPRESS ARCHIVES ---")
    ie_urls = fetch_ie_archive_urls()
    # Deduplicate
    seen = set()
    ie_unique = []
    for u, d, s in ie_urls:
        if u not in seen:
            seen.add(u)
            ie_unique.append((u, d, s))
    all_urls.extend(ie_unique)
    logger.info(f"Indian Express total: {len(ie_unique)} unique URLs")
    
    # Strategy 3: The Hindu Archives
    logger.info("\n--- THE HINDU ARCHIVES ---")
    hindu_urls = fetch_hindu_archive_urls()
    hindu_unique = []
    seen2 = set()
    for u, d, s in hindu_urls:
        if u not in seen2:
            seen2.add(u)
            hindu_unique.append((u, d, s))
    all_urls.extend(hindu_unique)
    logger.info(f"The Hindu total: {len(hindu_unique)} unique URLs")
    
    # Deduplicate all
    seen_all = set()
    deduped = []
    for u, d, s in all_urls:
        if u not in seen_all:
            seen_all.add(u)
            deduped.append((u, d, s))
    
    stats["urls_found"] = len(deduped)
    logger.info(f"\nTotal unique URLs to fetch: {len(deduped)}")
    
    if not deduped:
        logger.error("No URLs found!")
        return 0
    
    # Shuffle for even distribution
    import random
    random.shuffle(deduped)
    
    # Extract articles with concurrent workers
    logger.info(f"\nExtracting with {MAX_WORKERS} workers...")
    
    batch_size = 500
    for batch_start in range(0, len(deduped), batch_size):
        if stats["enqueued"] >= 1500:
            break
        
        batch = deduped[batch_start:batch_start + batch_size]
        logger.info(f"Batch {batch_start//batch_size + 1}: processing {len(batch)} URLs")
        
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {executor.submit(fetch_article_content, args): args for args in batch}
            
            for future in as_completed(futures):
                try:
                    article = future.result(timeout=60)
                    if article:
                        enqueue_to_shard(article, SHARD_ID)
                        stats["enqueued"] += 1
                        stats["fetch_ok"] += 1
                    else:
                        stats["fetch_fail"] += 1
                except Exception:
                    stats["fetch_fail"] += 1
                
                done = batch_start + sum(1 for f in futures if f.done())
                if done % 50 == 0:
                    elapsed = time.time() - start_time
                    rate = stats["enqueued"] / max(elapsed, 1) * 60
                    logger.info(
                        f"[{done}/{len(deduped)}] "
                        f"enqueued={stats['enqueued']} "
                        f"ok={stats['fetch_ok']} "
                        f"fail={stats['fetch_fail']} "
                        f"({rate:.0f}/min)"
                    )
    
    elapsed = time.time() - start_time
    
    logger.info(f"\n{'='*60}")
    logger.info(f"SCRAPING COMPLETE")
    logger.info(f"{'='*60}")
    logger.info(f"Time: {elapsed/60:.1f} min")
    logger.info(f"URLs found: {stats['urls_found']}")
    logger.info(f"Fetched OK: {stats['fetch_ok']}")
    logger.info(f"Fetched fail: {stats['fetch_fail']}")
    logger.info(f"Enqueued: {stats['enqueued']}")
    logger.info(f"Shard: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")
    
    return stats["enqueued"]


if __name__ == "__main__":
    total = main()
    print(f"\nTotal enqueued: {total}")
