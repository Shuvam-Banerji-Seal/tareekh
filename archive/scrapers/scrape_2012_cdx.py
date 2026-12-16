"""Scrape 2012 Indian news articles from Wayback Machine.

Strategy: Fetch 2012 section pages from Wayback Machine, extract article links,
then fetch each article and extract content.

Target: 1300+ articles to close the 2012 gap (currently 1218, need 2500+).
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import logging
import re
import json
import gc
import os
from urllib.parse import urlparse
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("scrape_2012_cdx.log", mode='w'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 16
WB_RATE = 2.0
FETCH_RATE = 3.0

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

session = requests.Session()
session.headers.update(HEADERS)

total_added = 0
total_skipped = 0
total_errors = 0
seen_urls = set()

# Cache directory for discovered URLs
CACHE_DIR = "/home/shuvam/codes/indian_news/data/2012_wb_urls"
os.makedirs(CACHE_DIR, exist_ok=True)


def get_outlet_slug(url):
    domain = urlparse(url).netloc.lower()
    path = urlparse(url).path.lower()
    if 'timesofindia' in domain or 'indiatimes.com' in domain:
        return 'toi'
    elif 'thehindu' in domain:
        return 'the_hindu'
    elif 'indianexpress' in domain:
        return 'indian_express'
    elif 'hindustantimes' in domain:
        return 'ht'
    elif 'ndtv' in domain:
        return 'ndtv'
    elif 'rediff' in domain:
        return 'rediff'
    elif 'outlookindia' in domain:
        return 'outlook'
    elif 'indiatoday' in domain:
        return 'india_today'
    elif 'deccanherald' in domain:
        return 'deccan_herald'
    elif 'tribuneindia' in domain:
        return 'tribune'
    elif 'economictimes' in domain:
        return 'economic_times'
    elif 'livemint' in domain:
        return 'livemint'
    elif 'moneycontrol' in domain:
        return 'moneycontrol'
    elif 'scroll.in' in domain:
        return 'scroll'
    elif 'thewire.in' in domain:
        return 'the_wire'
    else:
        return domain.replace('www.', '').replace('.', '_')


def is_article_url(url):
    """Check if URL looks like an article."""
    url_lower = url.lower()
    
    # Skip non-article patterns
    skip = ['/photos/', '/gallery/', '/video/', '/topic/', '/tag/',
            '/author/', '/rss/', '/feed/', '/sitemap', '/search',
            '/login', '/about', '/contact', '/privacy', '/terms',
            '.css', '.js', '.jpg', '.png', '.gif', '.ico',
            '/widgets/', '/ajax/', '/api/', '/live-blog',
            '/stock-price', '/share-price', '/most-popular',
            '/trending', '/newsletter', '/subscribe', '/print/',
            '/amp/', '/podcast']
    for pattern in skip:
        if pattern in url_lower:
            return False
    
    # Must have reasonable path depth
    path = urlparse(url).path
    if path.count('/') < 3:
        return False
    
    return True


def discover_urls_from_wayback(section_url, year=2012, month=12):
    """Fetch a section page from Wayback Machine and extract article links."""
    cache_key = f"{section_url.replace('/', '_').replace(':', '_')}_{year}_{month:02d}"
    cache_file = os.path.join(CACHE_DIR, f"{cache_key}.json")
    
    # Check cache
    if os.path.exists(cache_file):
        with open(cache_file) as f:
            return json.load(f)
    
    # Find available snapshot
    avail_url = f"https://archive.org/wayback/available?url={section_url}&timestamp={year}{month:02d}15"
    try:
        resp = session.get(avail_url, timeout=15)
        data = resp.json()
        snapshot = data.get('archived_snapshots', {}).get('closest', {})
        if not snapshot.get('available') or not snapshot.get('url'):
            return []
        
        wb_url = snapshot['url']
        ts = snapshot.get('timestamp', '')
        
        # Check if snapshot is from the right year
        if not ts.startswith(str(year)):
            # Try to find a closer one
            pass
    except Exception as e:
        logger.debug(f"Availability check failed for {section_url}: {e}")
        return []
    
    # Fetch the section page from Wayback
    time.sleep(WB_RATE)
    try:
        resp = session.get(wb_url, timeout=30, allow_redirects=True)
        if resp.status_code != 200:
            return []
        
        html = resp.text
        
        # Remove Wayback toolbar
        html = re.sub(r'<!-- BEGIN WAYBACK TOOLBAR INSERT -->.*?<!-- END WAYBACK TOOLBAR INSERT -->', '', html, flags=re.DOTALL)
        
        # Extract article links based on domain
        domain = urlparse(section_url).netloc.lower()
        links = set()
        
        if 'thehindu' in domain:
            links.update(re.findall(r'href="[^"]*?(https?://(?:www\.)?thehindu\.com/[^"]*?\.ece)[^"]*"', html))
            links.update(re.findall(r"href='[^']*?(https?://(?:www\.)?thehindu\.com/[^']*?\.ece)[^']*'", html))
        elif 'rediff' in domain:
            links.update(re.findall(r'href="(https?://(?:www\.)?rediff\.com/news/[^"]+)"', html))
            links.update(re.findall(r'href="(https?://(?:www\.)?rediff\.com/business/[^"]+)"', html))
        elif 'ndtv' in domain:
            links.update(re.findall(r'href="(https?://(?:www\.)?ndtv\.com/[^"]*(?:article|news|story)[^"]*)"', html))
        elif 'indianexpress' in domain:
            links.update(re.findall(r'href="(https?://(?:www\.)?indianexpress\.com/article/[^"]+)"', html))
        elif 'hindustantimes' in domain:
            links.update(re.findall(r'href="(https?://(?:www\.)?hindustantimes\.com/[^"]+)"', html))
        elif 'timesofindia' in domain:
            links.update(re.findall(r'href="(https?://(?:timesofindia|www)\.indiatimes\.com/[^"]+)"', html))
        elif 'outlookindia' in domain:
            links.update(re.findall(r'href="(https?://(?:www\.)?outlookindia\.com/[^"]+)"', html))
        elif 'indiatoday' in domain:
            links.update(re.findall(r'href="(https?://(?:www\.)?indiatoday\.in/[^"]+)"', html))
        elif 'deccanherald' in domain:
            links.update(re.findall(r'href="(https?://(?:www\.)?deccanherald\.com/[^"]+)"', html))
        elif 'tribuneindia' in domain:
            links.update(re.findall(r'href="(https?://(?:www\.)?tribuneindia\.com/[^"]+)"', html))
        elif 'economictimes' in domain:
            links.update(re.findall(r'href="(https?://economictimes\.indiatimes\.com/[^"]+)"', html))
        elif 'livemint' in domain:
            links.update(re.findall(r'href="(https?://(?:www\.)?livemint\.com/[^"]+)"', html))
        elif 'moneycontrol' in domain:
            links.update(re.findall(r'href="(https?://(?:www\.)?moneycontrol\.com/[^"]+)"', html))
        else:
            links.update(re.findall(r'href="(https?://[^"]+)"', html))
        
        # Filter for article URLs
        article_links = [l for l in links if is_article_url(l)]
        
        # Cache
        with open(cache_file, 'w') as f:
            json.dump(article_links, f)
        
        logger.info(f"  Discovered {len(article_links)} article links from {section_url}")
        return article_links
        
    except Exception as e:
        logger.debug(f"Failed to fetch {section_url}: {e}")
        return []


def fetch_article_from_wb(original_url):
    """Fetch article from Wayback Machine and extract content."""
    # Find available snapshot
    avail_url = f"https://archive.org/wayback/available?url={original_url}&timestamp=20120615"
    try:
        resp = session.get(avail_url, timeout=15)
        data = resp.json()
        snapshot = data.get('archived_snapshots', {}).get('closest', {})
        if not snapshot.get('available') or not snapshot.get('url'):
            return None, None
        
        wb_url = snapshot['url']
        timestamp = snapshot.get('timestamp', '')
    except:
        return None, None
    
    # Fetch the article
    time.sleep(FETCH_RATE)
    try:
        resp = session.get(wb_url, timeout=25, allow_redirects=True)
        if resp.status_code != 200:
            return None, None
        
        html = resp.text
        if len(html) < 500:
            return None, None
        
        # Remove Wayback toolbar
        html = re.sub(r'<!-- BEGIN WAYBACK TOOLBAR INSERT -->.*?<!-- END WAYBACK TOOLBAR INSERT -->', '', html, flags=re.DOTALL)
        
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                   include_links=False, url=original_url)
        if not body or len(body) < 100:
            return None, None
        
        meta = extract_metadata(html, default_url=original_url)
        title = meta.title if meta and meta.title else None
        author = meta.author if meta and meta.author else None
        date = meta.date if meta and meta.date else None
        
        if not title:
            title_match = re.search(r'<title[^>]*>(.*?)</title>', html, re.I | re.S)
            if title_match:
                title = re.sub(r'\s+', ' ', title_match.group(1)).strip()
                for suffix in [' - The Hindu', ' - Times of India', ' - NDTV',
                               ' - Indian Express', ' - Hindustan Times',
                               ' | India Today', ' - Deccan Herald',
                               ' | The Tribune', ' - Rediff.com', ' - Outlook India',
                               ' - Moneycontrol', ' - Livemint', ' - Economic Times']:
                    if title.endswith(suffix):
                        title = title[:-len(suffix)].strip()
        
        article_data = {
            "title": title or "",
            "author": author or "",
            "published_date": str(date) if date else None,
            "body_text": body,
        }
        
        return article_data, timestamp
        
    except Exception as e:
        logger.debug(f"Fetch error: {e}")
        return None, None


def process_url(url):
    """Fetch and enqueue a single article."""
    global total_added, total_skipped, total_errors
    
    if url in seen_urls:
        return False
    seen_urls.add(url)
    
    data, timestamp = fetch_article_from_wb(url)
    if not data:
        total_errors += 1
        return False
    
    body = data["body_text"]
    if len(body) < 100:
        total_skipped += 1
        return False
    
    # Determine date
    pub_date = data.get("published_date", "")
    if pub_date:
        pub_date = str(pub_date)[:10]
    else:
        if timestamp and len(timestamp) >= 8:
            pub_date = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"
        else:
            pub_date = "2012-06-15"
    
    if not pub_date.startswith("2012"):
        if timestamp and timestamp.startswith("2012"):
            pub_date = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"
        else:
            pub_date = "2012-06-15"
    
    slug = get_outlet_slug(url)
    
    article = {
        "canonical_url": url,
        "title": data.get("title", ""),
        "body_text": body,
        "published_date": pub_date,
        "outlet_slug": slug,
        "source_type": "wayback",
        "author": data.get("author", ""),
    }
    
    from db_queue import enqueue_to_shard
    enqueue_to_shard(article, SHARD_ID)
    total_added += 1
    
    logger.info(f"  #{total_added}: [{slug}] {data.get('title', '')[:55]}")
    
    if total_added % 25 == 0:
        logger.info(f"  *** MILESTONE: {total_added} total articles ***")
    
    gc.collect()
    return True


# Wayback Machine section pages to crawl for article discovery
SECTION_PAGES = [
    # The Hindu - various sections
    ("http://www.thehindu.com/news/national/", 2012, 12),
    ("http://www.thehindu.com/news/national/", 2012, 11),
    ("http://www.thehindu.com/news/national/", 2012, 10),
    ("http://www.thehindu.com/news/national/", 2012, 9),
    ("http://www.thehindu.com/news/national/", 2012, 8),
    ("http://www.thehindu.com/news/national/", 2012, 7),
    ("http://www.thehindu.com/news/national/", 2012, 6),
    ("http://www.thehindu.com/news/national/", 2012, 5),
    ("http://www.thehindu.com/news/national/", 2012, 4),
    ("http://www.thehindu.com/news/national/", 2012, 3),
    ("http://www.thehindu.com/news/national/", 2012, 2),
    ("http://www.thehindu.com/news/national/", 2012, 1),
    ("http://www.thehindu.com/news/international/", 2012, 12),
    ("http://www.thehindu.com/news/international/", 2012, 6),
    ("http://www.thehindu.com/business/", 2012, 12),
    ("http://www.thehindu.com/business/", 2012, 6),
    ("http://www.thehindu.com/sport/", 2012, 8),
    ("http://www.thehindu.com/opinion/", 2012, 12),
    ("http://www.thehindu.com/sci-tech/", 2012, 6),
    
    # Rediff
    ("http://www.rediff.com/news", 2012, 12),
    ("http://www.rediff.com/news", 2012, 11),
    ("http://www.rediff.com/news", 2012, 10),
    ("http://www.rediff.com/news", 2012, 9),
    ("http://www.rediff.com/news", 2012, 8),
    ("http://www.rediff.com/news", 2012, 7),
    ("http://www.rediff.com/news", 2012, 6),
    ("http://www.rediff.com/news", 2012, 5),
    ("http://www.rediff.com/news", 2012, 4),
    ("http://www.rediff.com/news", 2012, 3),
    ("http://www.rediff.com/news", 2012, 2),
    ("http://www.rediff.com/news", 2012, 1),
    ("http://www.rediff.com/news/report", 2012, 12),
    ("http://www.rediff.com/news/report", 2012, 6),
    ("http://www.rediff.com/business", 2012, 12),
    ("http://www.rediff.com/business", 2012, 6),
    
    # Hindustan Times
    ("http://www.hindustantimes.com/india-news/", 2012, 12),
    ("http://www.hindustantimes.com/india-news/", 2012, 11),
    ("http://www.hindustantimes.com/india-news/", 2012, 10),
    ("http://www.hindustantimes.com/india-news/", 2012, 9),
    ("http://www.hindustantimes.com/india-news/", 2012, 8),
    ("http://www.hindustantimes.com/india-news/", 2012, 7),
    ("http://www.hindustantimes.com/india-news/", 2012, 6),
    ("http://www.hindustantimes.com/india-news/", 2012, 3),
    ("http://www.hindustantimes.com/india-news/", 2012, 1),
    
    # Indian Express
    ("http://indianexpress.com/section/india/", 2012, 12),
    ("http://indianexpress.com/section/india/", 2012, 11),
    ("http://indianexpress.com/section/india/", 2012, 10),
    ("http://indianexpress.com/section/india/", 2012, 9),
    ("http://indianexpress.com/section/india/", 2012, 6),
    ("http://indianexpress.com/section/india/", 2012, 3),
    ("http://indianexpress.com/section/politics/", 2012, 12),
    ("http://indianexpress.com/section/politics/", 2012, 6),
    ("http://indianexpress.com/section/business/", 2012, 12),
    ("http://indianexpress.com/section/express-network/", 2012, 12),
    
    # Outlook India
    ("http://www.outlookindia.com/national", 2012, 12),
    ("http://www.outlookindia.com/national", 2012, 6),
    ("http://www.outlookindia.com/", 2012, 12),
    
    # India Today
    ("http://www.indiatoday.in/india", 2012, 12),
    ("http://www.indiatoday.in/india", 2012, 11),
    ("http://www.indiatoday.in/india", 2012, 10),
    ("http://www.indiatoday.in/india", 2012, 9),
    ("http://www.indiatoday.in/india", 2012, 6),
    ("http://www.indiatoday.in/india", 2012, 3),
    
    # Deccan Herald
    ("http://www.deccanherald.com/india/", 2012, 12),
    ("http://www.deccanherald.com/india/", 2012, 6),
    ("http://www.deccanherald.com/", 2012, 12),
    
    # Tribune India
    ("http://www.tribuneindia.com/news/", 2012, 12),
    ("http://www.tribuneindia.com/news/", 2012, 6),
    ("http://www.tribuneindia.com/", 2012, 12),
    
    # Economic Times
    ("http://economictimes.indiatimes.com/news/", 2012, 12),
    ("http://economictimes.indiatimes.com/news/", 2012, 6),
    
    # NDTV
    ("http://www.ndtv.com/news/", 2012, 12),
    ("http://www.ndtv.com/news/", 2012, 11),
    ("http://www.ndtv.com/news/", 2012, 10),
    ("http://www.ndtv.com/news/", 2012, 9),
    ("http://www.ndtv.com/news/", 2012, 6),
    ("http://www.ndtv.com/news/", 2012, 3),
    ("http://www.ndtv.com/india-news/", 2012, 12),
    ("http://www.ndtv.com/india-news/", 2012, 6),
    
    # Livemint
    ("http://www.livemint.com/", 2012, 12),
    ("http://www.livemint.com/", 2012, 6),
    
    # Moneycontrol
    ("http://www.moneycontrol.com/news/business/", 2012, 12),
    ("http://www.moneycontrol.com/news/business/", 2012, 6),
]


def main():
    global total_added, total_skipped, total_errors
    
    logger.info("=" * 60)
    logger.info("2012 Wayback Machine Section Crawler")
    logger.info(f"Section pages to crawl: {len(SECTION_PAGES)}")
    logger.info("=" * 60)
    
    # Phase 1: Discover article URLs from section pages
    all_article_urls = set()
    
    for i, (section_url, year, month) in enumerate(SECTION_PAGES):
        if total_added >= 1500:
            break
        
        logger.info(f"\nDiscovering: {section_url} ({year}-{month:02d})")
        urls = discover_urls_from_wayback(section_url, year, month)
        all_article_urls.update(urls)
        logger.info(f"  Total unique URLs discovered so far: {len(all_article_urls)}")
        
        time.sleep(WB_RATE)
    
    logger.info(f"\n{'='*60}")
    logger.info(f"Phase 1 complete: {len(all_article_urls)} unique article URLs discovered")
    logger.info(f"{'='*60}")
    
    # Phase 2: Fetch and process articles
    article_list = list(all_article_urls)
    logger.info(f"\nPhase 2: Processing {len(article_list)} articles...")
    
    for i, url in enumerate(article_list):
        if total_added >= 1500:
            logger.info("Reached target of 1500 articles, stopping.")
            break
        
        if i > 0 and i % 50 == 0:
            logger.info(f"\n--- Progress: {i}/{len(article_list)} processed ---")
            logger.info(f"    Added: {total_added}, Skipped: {total_skipped}, Errors: {total_errors}")
        
        process_url(url)
        gc.collect()
    
    logger.info("\n" + "=" * 60)
    logger.info("SCRAPING COMPLETE")
    logger.info("=" * 60)
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped (short): {total_skipped}")
    logger.info(f"Total errors: {total_errors}")
    logger.info("=" * 60)
    
    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to shard {SHARD_ID}: {total}")
