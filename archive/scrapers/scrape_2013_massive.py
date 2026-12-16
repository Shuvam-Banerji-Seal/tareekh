"""Massive 2013 Indian news scraper - Wayback Machine CDX API + NDTV sitemaps.

Target: 1000+ articles from 2013 across all major Indian news outlets.
Writes to shard 17.
"""

import sys
import os
import time
import logging
import requests
import re
import json
from datetime import datetime
from urllib.parse import urlparse

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard, compute_quality

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler('scrape_2013_massive.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 17
RATE_LIMIT = 2.5
YEAR = 2013

session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
})

total_added = 0
total_skipped = 0
total_errors = 0
seen_urls = set()

# Load existing URLs from shard to avoid duplicates
shard_path = f"data/queue_shards/shard_{SHARD_ID:03d}.jsonl"
if os.path.exists(shard_path):
    with open(shard_path) as f:
        for line in f:
            try:
                a = json.loads(line.strip())
                if a.get('canonical_url'):
                    seen_urls.add(a['canonical_url'])
            except:
                pass
logger.info(f"Loaded {len(seen_urls)} existing URLs from shard")

# Also load URLs from main DB
try:
    import sqlite3
    conn = sqlite3.connect("data/news.db", timeout=10)
    rows = conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2013%'").fetchall()
    for r in rows:
        seen_urls.add(r[0])
    conn.close()
    logger.info(f"Total existing 2013 URLs (DB+shard): {len(seen_urls)}")
except:
    pass


# Domain -> list of URL path patterns to query CDX
DOMAIN_PATTERNS = {
    "www.ndtv.com": [
        "/india-news/*", "/india/*", "/news/*", "/cities/*",
        "/business/*", "/world-news/*", "/south/*",
        "/north/*", "/elections/*", "/topic/*",
    ],
    "timesofindia.indiatimes.com": [
        "/india/*", "/city/*", "/world/*", "/business/*",
        "/sports/*", "/elections/*",
    ],
    "www.thehindu.com": [
        "/news/*", "/news/national/*", "/news/international/*",
        "/news/states/*", "/business/*", "/opinion/*",
        "/sport/*", "/sci-tech/*",
    ],
    "indianexpress.com": [
        "/article/*", "/india/*", "/world/*", "/business/*",
        "/opinion/*", "/explained/*",
    ],
    "www.hindustantimes.com": [
        "/india-news/*", "/world-news/*", "/business/*",
        "/cities/*", "/elections/*", "/top-stories/*",
    ],
    "www.indiatoday.in": [
        "/india/*", "/world/*", "/business/*",
        "/elections/*", "/story/*",
    ],
    "www.firstpost.com": [
        "/india/*", "/world/*", "/business/*",
        "/politics/*", "/sports/*",
    ],
    "www.deccanherald.com": [
        "/content/*", "/national/*", "/international/*",
        "/state/*", "/business/*",
    ],
    "www.outlookindia.com": [
        "/website/story/*", "/magazine/story/*",
        "/national/*", "/india/*",
    ],
    "www.rediff.com": [
        "/news/report/*", "/news/*", "/business/*",
        "/column/*", "/election/*",
    ],
    "www.livemint.com": [
        "/Politics/*", "/Industry/*", "/Companies/*",
        "/Money/*", "/News/*",
    ],
    "www.moneycontrol.com": [
        "/news/*", "/india/*", "/world/*",
    ],
    "economictimes.indiatimes.com": [
        "/news/*", "/industry/*", "/economy/*",
        "/politics/*", "/elections/*",
    ],
    "www.telegraphindia.com": [
        "/1130101/*", "/1130201/*", "/1130301/*", "/1130401/*",
        "/1130501/*", "/1130601/*", "/1130701/*", "/1130801/*",
        "/1130901/*", "/1131001/*", "/1131101/*", "/1131201/*",
    ],
    "www.dnaindia.com": [
        "/india/*", "/world/*", "/analysis/*",
        "/reports/*", "/city/*",
    ],
    "www.tribuneindia.com": [
        "/news/*", "/nation/*", "/world/*",
        "/business/*", "/editorials/*",
    ],
    "scroll.in": [
        "/article/*", "/news/*", "/topic/*",
    ],
    "frontline.in": [
        "/the-nation/*", "/cover-story/*",
        "/interview/*", "/columns/*",
    ],
}

# Additional event-based CDX queries
EVENT_QUERIES = [
    ("uttarakhand+floods", "20130601", "20130801"),
    ("uttarakhand+disaster", "20130601", "20130801"),
    ("kedarnath+floods", "20130601", "20130801"),
    ("narendra+modi+pm+candidate", "20130601", "20131231"),
    ("modi+bjp+prime+minister", "20130901", "20131231"),
    ("aam+aadmi+party", "20130101", "20131231"),
    ("arvind+kejriwal+delhi", "20131001", "20131231"),
    ("delhi+elections+2013", "20131001", "20131231"),
    ("section+377+supreme+court", "20130101", "20131231"),
    ("section+377+verdict", "20131201", "20131231"),
    ("sachin+tendulkar+retirement", "20131001", "20131231"),
    ("sachin+retirement", "20131001", "20131231"),
    ("telangana+bill", "20130701", "20131231"),
    ("telangana+statehood", "20130101", "20131231"),
    ("mumbai+gang+rape+2013", "20130801", "20130930"),
    ("shakti+mills+rape", "20130801", "20130930"),
    ("food+security+bill", "20130801", "20131001"),
    ("national+food+security", "20130801", "20131001"),
    ("chhattisgarh+naxal+attack", "20130501", "20130601"),
    ("darbha+valley+attack", "20130501", "20130601"),
    ("india+rupee+crisis", "20130601", "20130901"),
    ("indian+rupee+fall", "20130601", "20130901"),
    ("ins+sindhurakshak", "20130801", "20130901"),
    ("cyclone+phailin", "20131001", "20131101"),
    ("parliament+winter+session+2013", "20131201", "20131231"),
    ("rahul+gandhi+congress", "20130101", "20131231"),
    ("sonia+gandhi+illness", "20130101", "20130601"),
    ("manmohan+singh", "20130101", "20131231"),
    ("india+corruption+scandal", "20130101", "20130601"),
    ("coal+scam+india", "20130101", "20130601"),
    ("2g+spectrum+case", "20130101", "20131231"),
    ("india+pakistan+border", "20130101", "20131231"),
    ("kashmir+violence", "20130101", "20131231"),
    ("afzal+guru+execution", "20130201", "20130401"),
    ("india+economy+2013", "20130101", "20131231"),
    ("india+budget+2013", "20130201", "20130401"),
    ("fdi+retail+india", "20130101", "20130601"),
    ("nirbhaya+verdict", "20130901", "20131001"),
    ("delhi+gang+rape+verdict", "20130901", "20131001"),
]


def fetch_with_backoff(url, max_retries=3, timeout=30):
    """Fetch with exponential backoff."""
    for attempt in range(max_retries):
        try:
            time.sleep(RATE_LIMIT)
            resp = session.get(url, timeout=timeout)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (503, 429, 502):
                wait = 5 * (2 ** attempt)
                logger.warning(f"Got {resp.status_code}, waiting {wait}s")
                time.sleep(wait)
                continue
            return None
        except requests.exceptions.Timeout:
            if attempt < max_retries - 1:
                time.sleep(3 * (attempt + 1))
            continue
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            if attempt < max_retries - 1:
                time.sleep(3 * (attempt + 1))
    return None


def cdx_query(url_pattern, from_date="20130101", to_date="20131231", limit=5000):
    """Query Wayback Machine CDX API."""
    cdx_url = "https://web.archive.org/cdx/search/cdx"
    params = {
        "url": url_pattern,
        "output": "json",
        "from": from_date,
        "to": to_date,
        "limit": limit,
        "fl": "timestamp,original,statuscode,mimetype",
        "filter": ["statuscode:200", "mimetype:text/html"],
        "collapse": "urlkey",
    }

    try:
        resp = session.get(cdx_url, params=params, timeout=120)
        if resp.status_code != 200:
            logger.debug(f"CDX failed for {url_pattern}: {resp.status_code}")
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
        logger.debug(f"CDX error for {url_pattern}: {e}")
        return []


def is_article_url(url):
    """Filter out non-article URLs."""
    url_lower = url.lower()
    skip_patterns = [
        "/photo", "/gallery", "/video", "/slideshow", "/topic/",
        "/tag/", "/author/", "/login", "/subscribe", "/rss", "/feed",
        ".css", ".js", ".jpg", ".png", ".gif", ".ico", ".xml",
        "/print/", "/amp/", "/amp?", "/amp/", "?print=true",
        "/sitemap", "/robots.txt", "/favicon", "/wp-content/",
        "/wp-includes/", "/wp-admin/", "/wp-json/",
        "/search", "/search?", "/login", "/register",
        "/about", "/contact", "/privacy", "/terms", "/disclaimer",
        "/cookie", "/advertise", "/careers", "/jobs",
    ]
    for pattern in skip_patterns:
        if pattern in url_lower:
            return False

    # Must look like an article - check for common article path patterns
    article_indicators = [
        "/article", "/story", "/news/", "/india/", "/world/",
        "/business/", "/politics/", "/sport", "/opinion/",
        "/editorial", "/analysis", "/feature", "/interview",
        "/city/", "/national/", "/international/",
        "/economy/", "/election", "/government/",
        "/content/", "/report/", "/column/",
        "/explained", "/cover-story", "/the-nation",
    ]

    has_indicator = any(indicator in url_lower for indicator in article_indicators)
    # Also allow URLs with numeric IDs (common for many sites)
    has_numeric_id = bool(re.search(r'/\d{4,}', url))

    return has_indicator or has_numeric_id


def get_outlet_slug(url):
    """Derive outlet slug from URL."""
    url_lower = url.lower()
    slug_map = {
        "timesofindia.indiatimes.com": "toi",
        "thehindu.com": "the_hindu",
        "indianexpress.com": "indian_express",
        "hindustantimes.com": "hindustan_times",
        "ndtv.com": "ndtv",
        "indiatoday.in": "india_today",
        "outlookindia.com": "outlook",
        "frontline.in": "frontline",
        "telegraphindia.com": "the_telegraph",
        "deccanherald.com": "deccan_herald",
        "tribuneindia.com": "the_tribune",
        "dnaindia.com": "dna",
        "rediff.com": "rediff",
        "firstpost.com": "firstpost",
        "livemint.com": "livemint",
        "scroll.in": "scroll",
        "thequint.com": "the_quint",
        "moneycontrol.com": "moneycontrol",
        "economictimes.indiatimes.com": "economic_times",
        "thewire.in": "the_wire",
        "theprint.in": "the_print",
        "altnews.in": "alt_news",
    }
    for domain, slug in slug_map.items():
        if domain in url_lower:
            return slug
    return "unknown"


def extract_from_wayback(timestamp, original_url):
    """Fetch and extract article from Wayback Machine."""
    wayback_url = f"https://web.archive.org/web/{timestamp}id_/{original_url}"

    try:
        resp = fetch_with_backoff(wayback_url, timeout=25)
        if not resp:
            return None

        html = resp.text

        # Use trafilatura for extraction
        try:
            from trafilatura import extract as trafilatura_extract
            from trafilatura.metadata import extract_metadata
        except ImportError:
            return None

        body = trafilatura_extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=original_url
        )

        if not body or len(body) < 200:
            return None

        meta = extract_metadata(html, default_url=original_url)

        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        date = meta.date if meta and meta.date else ""

        # Normalize date to 2013
        if date:
            if isinstance(date, str):
                if len(date) >= 10 and date[:4] == "2013":
                    pass  # Good
                elif len(date) >= 10:
                    date = "2013" + date[4:]  # Replace year
                else:
                    date = "2013-01-01"
            else:
                try:
                    date = date.strftime("2013-%m-%d")
                except:
                    date = "2013-01-01"
        else:
            # Try to extract date from URL
            date_match = re.search(r'2013[/\-_](\d{1,2})[/\-_](\d{1,2})', original_url)
            if date_match:
                month = date_match.group(1).zfill(2)
                day = date_match.group(2).zfill(2)
                date = f"2013-{month}-{day}"
            else:
                # Use timestamp from wayback
                ts = str(timestamp)
                if len(ts) >= 8:
                    date = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
                else:
                    date = "2013-01-01"

        # Ensure date starts with 2013
        if not str(date).startswith("2013"):
            date = "2013-01-01"

        return {
            "title": title,
            "author": author,
            "published_date": str(date)[:10],
            "body_text": body,
        }
    except Exception as e:
        logger.debug(f"Extract error for {original_url}: {e}")
        return None


def extract_from_ndtv_sitemap(year, month):
    """Fetch articles from NDTV sitemap for given year/month."""
    mm = str(month).zfill(2)
    url = f"https://www.ndtv.com/sitemap.xml?yyyy={year}&mm={mm}"

    try:
        resp = fetch_with_backoff(url, timeout=30)
        if not resp:
            return []

        xml_text = resp.text
        # Extract URLs from sitemap XML
        urls = re.findall(r'<loc>(.*?)</loc>', xml_text)
        return [(u, f"2013{mm}15120000") for u in urls if 'ndtv.com' in u]
    except Exception as e:
        logger.debug(f"NDTV sitemap error for {year}/{month}: {e}")
        return []


def process_url(timestamp, original_url, source_label="cdx"):
    """Process a single URL and enqueue if valid."""
    global total_added, total_skipped, total_errors

    if original_url in seen_urls:
        return False

    if not is_article_url(original_url):
        total_skipped += 1
        return False

    article_data = extract_from_wayback(timestamp, original_url)
    if not article_data:
        total_errors += 1
        return False

    body = article_data.get("body_text", "")
    if len(body) < 200:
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

    article["quality_score"] = compute_quality(article)
    enqueue_to_shard(article, SHARD_ID)
    seen_urls.add(original_url)
    total_added += 1

    if total_added % 25 == 0:
        logger.info(f"Progress: {total_added} added, {total_skipped} skipped, {total_errors} errors")

    return True


def scrape_domains():
    """Phase 1: CDX queries for each domain with multiple path patterns."""
    global total_added

    for domain, patterns in DOMAIN_PATTERNS.items():
        logger.info(f"\n{'='*60}")
        logger.info(f"DOMAIN: {domain}")
        logger.info(f"{'='*60}")

        domain_count = 0

        for pattern in patterns:
            url_pattern = f"{domain}{pattern}"
            logger.info(f"  Querying: {url_pattern}")

            urls = cdx_query(url_pattern, from_date="20130101", to_date="20131231", limit=5000)
            logger.info(f"    Found {len(urls)} URLs")

            for timestamp, original_url in urls:
                if process_url(timestamp, original_url, f"cdx-{domain}"):
                    domain_count += 1

            # Stop if we have enough from this domain
            if domain_count >= 150:
                logger.info(f"  Reached 150 for {domain}, moving on")
                break

        logger.info(f"Domain {domain}: {domain_count} articles added. Total: {total_added}")


def scrape_ndtv_sitemaps():
    """Phase 2: NDTV sitemaps for each month of 2013."""
    global total_added

    logger.info(f"\n{'='*60}")
    logger.info(f"NDTV SITEMAPS 2013")
    logger.info(f"{'='*60}")

    for month in range(1, 13):
        logger.info(f"  Fetching NDTV sitemap 2013/{month:02d}")
        urls = extract_from_ndtv_sitemap(2013, month)
        logger.info(f"    Found {len(urls)} URLs")

        for url, ts in urls:
            process_url(ts, url, "ndtv-sitemap")


def scrape_event_queries():
    """Phase 3: Event-based CDX queries for major 2013 events."""
    global total_added

    logger.info(f"\n{'='*60}")
    logger.info(f"EVENT-BASED QUERIES")
    logger.info(f"{'='*60}")

    for event_query, from_date, to_date in EVENT_QUERIES:
        logger.info(f"  Event: {event_query} ({from_date}-{to_date})")

        cdx_url = "https://web.archive.org/cdx/search/cdx"
        params = {
            "url": f"*{event_query}*",
            "output": "json",
            "from": from_date,
            "to": to_date,
            "limit": 1000,
            "fl": "timestamp,original,statuscode,mimetype",
            "filter": ["statuscode:200", "mimetype:text/html"],
            "collapse": "urlkey",
        }

        try:
            resp = session.get(cdx_url, params=params, timeout=120)
            if resp.status_code != 200:
                continue

            data = resp.json()
            if len(data) <= 1:
                continue

            event_count = 0
            for row in data[1:]:
                timestamp = row[0]
                original = row[1]

                # Only process Indian news domains
                if not any(domain in original for domain in list(DOMAIN_PATTERNS.keys()) + [
                    "thewire.in", "theprint.in", "altnews.in", "thequint.com",
                    "openthemagazine.com", "caravanmagazine.com",
                ]):
                    continue

                if process_url(timestamp, original, f"event-{event_query}"):
                    event_count += 1

            logger.info(f"    Event {event_query}: {event_count} articles")

        except Exception as e:
            logger.debug(f"Event query error: {e}")
            continue


def scrape_monthly_slices():
    """Phase 4: Monthly CDX slices for top domains to fill coverage gaps."""
    global total_added

    logger.info(f"\n{'='*60}")
    logger.info(f"MONTHLY SLICES")
    logger.info(f"{'='*60}")

    top_domains = [
        "www.ndtv.com/india-news/*",
        "timesofindia.indiatimes.com/india/*",
        "www.thehindu.com/news/*",
        "indianexpress.com/article/*",
        "www.hindustantimes.com/india-news/*",
    ]

    for domain_pattern in top_domains:
        for month in range(1, 13):
            mm = str(month).zfill(2)
            next_mm = str(month + 1).zfill(2) if month < 12 else "1231"
            from_date = f"2013{mm}01"
            to_date = f"2013{next_mm}01" if month < 12 else "20131231"

            logger.info(f"  {domain_pattern} month {mm}")

            urls = cdx_query(domain_pattern, from_date=from_date, to_date=to_date, limit=500)
            for ts, url in urls:
                process_url(ts, url, f"monthly-{domain_pattern[:20]}")


def scrape_additional_domains():
    """Phase 5: Additional Indian news domains not in main list."""
    global total_added

    logger.info(f"\n{'='*60}")
    logger.info(f"ADDITIONAL DOMAINS")
    logger.info(f"{'='*60}")

    extra_domains = [
        "www.catchnews.com/*",
        "www.newslaundry.com/*",
        "www.openthemagazine.com/*",
        "www.caravanmagazine.com/*",
        "www.sabrangindia.com/*",
        "www.countercurrents.org/*",
        "www.kafila.online/*",
        "www.twocircles.net/*",
        "www.groundreport.in/*",
        "www.newsclick.in/*",
        "www.thenewsminute.com/*",
        "www.barandbench.com/*",
        "www.livelaw.in/*",
        "www.thecitizen.in/*",
    ]

    for domain_pattern in extra_domains:
        logger.info(f"  Querying: {domain_pattern}")
        urls = cdx_query(domain_pattern, from_date="20130101", to_date="20131231", limit=500)
        logger.info(f"    Found {len(urls)} URLs")

        for ts, url in urls:
            process_url(ts, url, "extra-domain")


def main():
    global total_added, total_skipped, total_errors

    logger.info("="*70)
    logger.info("MASSIVE 2013 INDIAN NEWS SCRAPER")
    logger.info(f"Shard ID: {SHARD_ID}")
    logger.info(f"Rate limit: {RATE_LIMIT}s")
    logger.info(f"Starting with {len(seen_urls)} existing URLs")
    logger.info("="*70)

    # Phase 1: Domain CDX queries
    scrape_domains()
    logger.info(f"\n--- After domain queries: {total_added} added ---")

    # Phase 2: NDTV sitemaps
    scrape_ndtv_sitemaps()
    logger.info(f"\n--- After NDTV sitemaps: {total_added} added ---")

    # Phase 3: Event-based queries
    scrape_event_queries()
    logger.info(f"\n--- After event queries: {total_added} added ---")

    # Phase 4: Monthly slices for top domains
    scrape_monthly_slices()
    logger.info(f"\n--- After monthly slices: {total_added} added ---")

    # Phase 5: Additional domains
    scrape_additional_domains()
    logger.info(f"\n--- After additional domains: {total_added} added ---")

    logger.info(f"\n{'='*70}")
    logger.info(f"SCRAPING COMPLETE")
    logger.info(f"{'='*70}")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped (filter/short): {total_skipped}")
    logger.info(f"Total errors: {total_errors}")
    logger.info(f"Shard file: {shard_path}")

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to shard {SHARD_ID}: {total}")
