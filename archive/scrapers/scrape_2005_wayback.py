"""Scrape 2005 Indian news articles from Wayback Machine CDX API.
Target: 1250+ new articles to reach 2500+ total for 2005.
Key events: Mumbai floods (Jul 26), NREGA, Bihar elections, India-US nuclear deal."""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import time
import logging
import re
import gc
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from db_queue import enqueue_to_shard

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

RATE_LIMIT = 3.0
MIN_BODY_LEN = 400
SHARD_ID = 9
MAX_PER_DOMAIN = 300

HEADERS = {"User-Agent": "IndianNewsResearch/1.0 (Academic Research)"}

# All 14 target domains with slugs
DOMAINS = [
    ("timesofindia.indiatimes.com", "toi"),
    ("www.thehindu.com", "the_hindu"),
    ("indianexpress.com", "indian_express"),
    ("www.hindustantimes.com", "hindustan_times"),
    ("ndtv.com", "ndtv"),
    ("rediff.com", "rediff"),
    ("www.outlookindia.com", "outlook"),
    ("indiatoday.in", "india_today"),
    ("www.deccanherald.com", "deccan_herald"),
    ("www.tribuneindia.com", "the_tribune"),
    ("economictimes.indiatimes.com", "economic_times"),
    ("www.livemint.com", "livemint"),
    ("www.moneycontrol.com", "moneycontrol"),
    # Extra domains for coverage
    ("expressindia.com", "indian_express"),
    ("sify.com", "sify"),
    ("dnaindia.com", "dna"),
    ("telegraphindia.com", "the_telegraph"),
    ("frontline.in", "frontline"),
    ("news18.com", "news18"),
    ("zeenews.india.com", "zee_news"),
    ("ibnlive.in.com", "cnn_ibn"),
    ("oneindia.com", "oneindia"),
    ("mid-day.com", "mid_day"),
    ("thestatesman.com", "the_statesman"),
    ("www.firstpost.com", "firstpost"),
    ("www.newindexpress.com", "new_indian_express"),
]

# Additional URL path patterns for better article detection
ARTICLE_PATTERNS = [
    "/news/", "/article/", "/story/", "/opinion/", "/editorial/",
    "/column/", "/feature/", "/analysis/", "/india/", "/world/",
    "/politics/", "/business/", "/sports/", "/science/", "/technology/",
    "/entertainment/", "/lifestyle/", "/education/", "/health/",
    "/top-stories/", "/latest-news/", "/city/", "/national/",
    "/international/", "/economy/", "/markets/", "/companies/",
    "/interview/", "/special/", "/lead/", "/frontpage/",
    "/election/", "/budget/", "/parliament/", "/court/",
    "/mumbai/", "/delhi/", "/bangalore/", "/chennai/", "/kolkata/",
    "/hyderabad/", "/pune/", "/ahmedabad/",
]

SKIP_PATTERNS = [
    "/tag/", "/category/", "/author/", "/page/", "/search", "/login",
    "/register", "/subscribe", "/about", "/contact", "/privacy",
    "/terms", "/rss", "/feed", "/wp-admin", "/wp-content", "/wp-includes",
    "/static/", "/css/", "/js/", "/images/", "/img/", "/photo/",
    "/gallery/", "/video/", "/slideshow/", "/podcast/", "/sitemap",
    "/index.", "/archives", "/archiv", "/print/", "/email/",
    "/newsletter", "/subscription", "/subscribe", "/help/",
    "/faq/", "/advertise", "/careers", "/jobs",
]


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def cdx_query(session, domain, limit=MAX_PER_DOMAIN):
    """Query CDX API for all archived URLs from a domain in 2005."""
    url = "https://web.archive.org/cdx/search/cdx"
    params = {
        "url": f"{domain}/*",
        "output": "json",
        "from": "20050101",
        "to": "20051231",
        "filter": "statuscode:200",
        "limit": limit,
        "collapse": "urlkey",
        "fl": "original,timestamp,statuscode,mimetype",
    }
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, params=params, timeout=90)
        if resp.status_code == 200:
            data = resp.json()
            if data and len(data) > 1:
                return data[1:]  # Skip header
    except Exception as e:
        logger.debug(f"CDX query failed for {domain}: {e}")
    return []


def is_article_url(url):
    """Check if URL looks like an article page."""
    path = urlparse(url).path.lower()
    # Must have some depth
    if path.count("/") < 2:
        return False
    # Must match at least one article pattern
    if not any(p in path for p in ARTICLE_PATTERNS):
        return False
    # Must not match skip patterns
    if any(s in path for s in SKIP_PATTERNS):
        return False
    # Skip non-HTML
    if any(path.endswith(ext) for ext in [".jpg", ".jpeg", ".png", ".gif", ".pdf", ".css", ".js", ".xml", ".json", ".mp3", ".mp4", ".avi", ".zip"]):
        return False
    return True


def fetch_wayback(session, original_url, timestamp):
    """Fetch archived page from Wayback Machine."""
    wb_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(wb_url, timeout=30, allow_redirects=True)
        if resp.status_code == 200:
            return resp.text
    except Exception as e:
        logger.debug(f"Wayback fetch failed: {e}")
    return None


def extract_article(html, original_url):
    """Extract article content from HTML."""
    body = trafilatura_extract(
        html, include_comments=False, include_tables=True,
        include_links=False, url=original_url
    )
    if not body or len(body) < MIN_BODY_LEN:
        return None

    meta = extract_metadata(html, default_url=original_url)
    soup = BeautifulSoup(html, "lxml")

    title = None
    if meta and meta.title:
        title = meta.title
    elif soup.title:
        title = soup.title.get_text(strip=True)

    # Clean title - remove site name suffixes
    if title:
        for suffix in [" - The Times of India", " - Times of India", " | The Hindu",
                        " - The Hindu", " - Indian Express", " - Hindustan Times",
                        " - NDTV.com", " - Rediff.com", " - Outlook India",
                        " - India Today", " - Deccan Herald", " - Tribune India",
                        " - Economic Times", " - Livemint", " - Moneycontrol",
                        " - News18", " - Zee News", " - Sify.com", " - DNA India",
                        " - The Telegraph", " - Firstpost", " - Oneindia",
                        " - Mid-Day", " - The Statesman", " - Frontline",
                        " - IBNLive", " - New Indian Express"]:
            if suffix in title:
                title = title.replace(suffix, "").strip()

    author = meta.author if meta and meta.author else None
    date = None
    if meta and meta.date:
        date = meta.date[:10]

    return {
        "title": title,
        "author": author,
        "body_text": body,
        "published_date": date,
        "word_count": len(body.split()),
    }


def main():
    session = get_session()
    total_added = 0
    total_skipped = 0
    total_errors = 0
    urls_seen = set()

    for domain, slug in DOMAINS:
        logger.info(f"\n{'='*60}")
        logger.info(f"CDX: {domain} ({slug})")
        logger.info(f"{'='*60}")

        entries = cdx_query(session, domain)
        logger.info(f"  CDX returned {len(entries)} URLs")

        domain_added = 0
        domain_skipped = 0

        for entry in entries:
            if len(entry) < 2:
                continue

            original_url = entry[0]
            timestamp = entry[1]
            mimetype = entry[3] if len(entry) > 3 else ""

            # Skip non-HTML mimetypes
            if mimetype and "text/html" not in mimetype and "application/xhtml" not in mimetype:
                continue

            if not is_article_url(original_url):
                continue

            # Deduplicate URLs
            url_key = original_url.lower().rstrip("/")
            if url_key in urls_seen:
                continue
            urls_seen.add(url_key)

            html = fetch_wayback(session, original_url, timestamp)
            if not html:
                total_errors += 1
                continue

            article = extract_article(html, original_url)
            if not article:
                total_skipped += 1
                continue

            # Determine published date from timestamp if not from metadata
            pub_date = article.get("published_date", "")
            if not pub_date or not pub_date.startswith("2005"):
                # Use Wayback timestamp as fallback
                if len(timestamp) >= 8:
                    pub_date = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"

            # Only keep 2005 articles
            if not pub_date or not pub_date.startswith("2005"):
                total_skipped += 1
                continue

            enqueue_to_shard({
                "canonical_url": original_url,
                "title": article.get("title", ""),
                "body_text": article.get("body_text", ""),
                "published_date": pub_date,
                "outlet_slug": slug,
                "source_type": "wayback",
                "author": article.get("author", ""),
            }, SHARD_ID)

            domain_added += 1
            total_added += 1

            if domain_added % 20 == 0:
                logger.info(f"  [{slug}] {domain_added} added, {domain_skipped} skipped")

            # Explicit cleanup every 50 articles
            if total_added % 50 == 0:
                gc.collect()

        logger.info(f"  [{slug}] DONE: {domain_added} added, {domain_skipped} skipped")
        total_skipped += domain_skipped

    logger.info(f"\n{'='*60}")
    logger.info(f"COMPLETE: {total_added} articles added to shard {SHARD_ID}")
    logger.info(f"Skipped: {total_skipped}, Errors: {total_errors}")
    logger.info(f"{'='*60}")


if __name__ == "__main__":
    main()
