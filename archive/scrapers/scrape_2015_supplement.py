"""Supplementary 2015 scraper - uses section/sitemap CDX patterns for domains that failed."""

import sys
import time
import json
import logging
import re
import requests
from urllib.parse import urlparse

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler('scrape_2015_supplement.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 19
RATE_LIMIT = 2

session = requests.Session()
session.headers.update({
    "User-Agent": "IndianNewsResearch/1.0 (Academic Research on Indian Media History)"
})

stats = {"added": 0, "errors": 0, "skipped": 0}
seen_urls = set()

SKIP_PATTERNS = re.compile(
    r'/(photo|gallery|video|slideshow|topic/|tag/|author/|login|subscribe|rss|feed|amp|liveblog|widget|static|assets|images|img|css|js|fonts|favicon|robots\.txt|sitemap|\.xml|\.json|\.pdf|\.zip)',
    re.IGNORECASE
)


def fetch_with_backoff(url, max_retries=3):
    for attempt in range(max_retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=45)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (503, 429):
                wait = 8 * (2 ** attempt)
                time.sleep(wait)
                continue
            return None
        except Exception as e:
            if attempt < max_retries - 1:
                time.sleep(5)
    return None


def cdx_query(url_pattern, limit=300, from_date="20150101", to_date="20151231"):
    """Generic CDX query."""
    cdx_url = "http://web.archive.org/cdx/search/cdx"
    params = {
        "url": url_pattern,
        "output": "json",
        "from": from_date,
        "to": to_date,
        "limit": limit,
        "fl": "timestamp,original,statuscode",
        "filter": "statuscode:200",
        "collapse": "urlkey",
    }
    try:
        resp = session.get(cdx_url, params=params, timeout=120)
        if resp.status_code != 200:
            return []
        data = resp.json()
        if not data or len(data) <= 1:
            return []
        return [(row[0], row[1]) for row in data[1:]]
    except Exception as e:
        logger.debug(f"CDX error: {e}")
        return []


SLUG_MAP = {
    "timesofindia.indiatimes.com": "toi",
    "thehindu.com": "the_hindu",
    "www.thehindu.com": "the_hindu",
    "indianexpress.com": "indian_express",
    "www.indianexpress.com": "indian_express",
    "hindustantimes.com": "hindustan_times",
    "www.hindustantimes.com": "hindustan_times",
    "ndtv.com": "ndtv",
    "www.ndtv.com": "ndtv",
    "rediff.com": "rediff",
    "www.rediff.com": "rediff",
    "outlookindia.com": "outlook",
    "www.outlookindia.com": "outlook",
    "indiatoday.in": "india_today",
    "www.indiatoday.in": "india_today",
    "deccanherald.com": "deccan_herald",
    "www.deccanherald.com": "deccan_herald",
    "tribuneindia.com": "the_tribune",
    "www.tribuneindia.com": "the_tribune",
    "firstpost.com": "firstpost",
    "www.firstpost.com": "firstpost",
    "economictimes.indiatimes.com": "economic_times",
    "livemint.com": "livemint",
    "www.livemint.com": "livemint",
    "moneycontrol.com": "moneycontrol",
    "www.moneycontrol.com": "moneycontrol",
    "thewire.in": "the_wire",
    "scroll.in": "scroll",
    "theprint.in": "the_print",
    "www.theprint.in": "the_print",
    "thequint.com": "the_quint",
    "www.thequint.com": "the_quint",
    "news18.com": "news18",
    "www.news18.com": "news18",
    "businesstoday.in": "business_today",
    "www.businesstoday.in": "business_today",
    "asianage.com": "asian_age",
    "the.statesman.com": "the_statesman",
    "thestatesman.com": "the_statesman",
    "dnaindia.com": "dna",
    "www.dnaindia.com": "dna",
    "sify.com": "sify",
    "www.sify.com": "sify",
    "frontline.in": "frontline",
    "www.frontline.in": "frontline",
    "telegraphindia.com": "the_telegraph",
    "www.telegraphindia.com": "the_telegraph",
}


def get_slug(url):
    domain = urlparse(url).netloc.lower()
    if domain in SLUG_MAP:
        return SLUG_MAP[domain]
    for d, slug in SLUG_MAP.items():
        if d in domain:
            return slug
    return None


def extract_article(url, wayback_url):
    try:
        from trafilatura import extract as trafilatura_extract
        from trafilatura.metadata import extract_metadata
    except ImportError:
        return None

    resp = fetch_with_backoff(wayback_url)
    if not resp:
        return None

    html = resp.text
    body = trafilatura_extract(
        html, include_comments=False, include_tables=True,
        include_links=False, url=url
    )
    if not body or len(body) < 120:
        return None

    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta and meta.title else ""
    author = meta.author if meta and meta.author else ""
    date = meta.date if meta and meta.date else None

    if not date:
        date = "2015-06-15"
    elif isinstance(date, str) and len(date) >= 4:
        if not date.startswith("2015"):
            date = f"2015-{date[5:]}" if len(date) > 5 else "2015-06-15"

    return {"title": title, "author": author, "published_date": date, "body_text": body}


def process_url(timestamp, original_url, default_slug=None):
    if original_url in seen_urls:
        return False
    seen_urls.add(original_url)

    if SKIP_PATTERNS.search(original_url):
        stats["skipped"] += 1
        return False

    slug = get_slug(original_url) or default_slug
    if not slug:
        stats["skipped"] += 1
        return False

    wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
    data = extract_article(original_url, wayback_url)
    if not data:
        stats["errors"] += 1
        return False

    article = {
        "canonical_url": original_url,
        "title": data["title"],
        "body_text": data["body_text"],
        "published_date": data["published_date"],
        "outlet_slug": slug,
        "source_type": "wayback",
        "author": data["author"],
    }

    enqueue_to_shard(article, SHARD_ID)
    stats["added"] += 1

    if stats["added"] % 25 == 0:
        logger.info(f"Progress: +{stats['added']} added, {stats['errors']} err")

    return True


def main():
    logger.info("=" * 60)
    logger.info("2015 SUPPLEMENTARY SCRAPER - SECTION/DEEP CDX")
    logger.info("=" * 60)

    # Section-based CDX queries for domains that need them
    section_queries = [
        # NDTV - use section paths
        ("ndtv.com/india-news/*", "ndtv"),
        ("ndtv.com/india/*", "ndtv"),
        ("ndtv.com/politics/*", "ndtv"),
        ("ndtv.com/business/*", "ndtv"),
        ("ndtv.com/tech/*", "ndtv"),
        ("www.ndtv.com/india-news/*", "ndtv"),
        ("www.ndtv.com/india/*", "ndtv"),
        ("www.ndtv.com/business/*", "ndtv"),
        # Hindustan Times
        ("www.hindustantimes.com/india-news/*", "hindustan_times"),
        ("www.hindustantimes.com/business/*", "hindustan_times"),
        ("www.hindustantimes.com/india/*", "hindustan_times"),
        ("hindustantimes.com/india-news/*", "hindustan_times"),
        ("hindustantimes.com/india/*", "hindustan_times"),
        # Indian Express
        ("indianexpress.com/india/*", "indian_express"),
        ("indianexpress.com/article/*", "indian_express"),
        ("www.indianexpress.com/india/*", "indian_express"),
        # The Hindu sections
        ("www.thehindu.com/news/*", "the_hindu"),
        ("www.thehindu.com/business/*", "the_hindu"),
        ("www.thehindu.com/sport/*", "the_hindu"),
        # TOI sections
        ("timesofindia.indiatimes.com/india/*", "toi"),
        ("timesofindia.indiatimes.com/business/*", "toi"),
        # Firstpost
        ("www.firstpost.com/politics/*", "firstpost"),
        ("www.firstpost.com/business/*", "firstpost"),
        ("www.firstpost.com/india/*", "firstpost"),
        ("firstpost.com/politics/*", "firstpost"),
        ("firstpost.com/india/*", "firstpost"),
        # Outlook India
        ("www.outlookindia.com/national/*", "outlook"),
        ("www.outlookindia.com/business/*", "outlook"),
        ("www.outlookindia.com/newsscroll/*", "outlook"),
        # India Today
        ("www.indiatoday.in/india/*", "india_today"),
        ("www.indiatoday.in/business/*", "india_today"),
        ("indiatoday.in/india/*", "india_today"),
        # Deccan Herald
        ("www.deccanherald.com/national/*", "deccan_herald"),
        ("www.deccanherald.com/business/*", "deccan_herald"),
        # Tribune India
        ("www.tribuneindia.com/news/*", "the_tribune"),
        ("www.tribuneindia.com/business/*", "the_tribune"),
        # LiveMint
        ("www.livemint.com/Politics/*", "livemint"),
        ("www.livemint.com/Industry/*", "livemint"),
        ("livemint.com/Politics/*", "livemint"),
        # Moneycontrol
        ("www.moneycontrol.com/news/business/*", "moneycontrol"),
        ("www.moneycontrol.com/news/politics/*", "moneycontrol"),
        # Rediff
        ("www.rediff.com/news/*", "rediff"),
        ("www.rediff.com/business/*", "rediff"),
        ("rediff.com/news/*", "rediff"),
        # The Wire
        ("thewire.in/politics/*", "the_wire"),
        ("thewire.in/government/*", "the_wire"),
        ("thewire.in/economy/*", "the_wire"),
        # Scroll
        ("scroll.in/topic/*", "scroll"),
        ("scroll.in/article/*", "scroll"),
        # The Print
        ("theprint.in/national/*", "the_print"),
        ("theprint.in/economy/*", "the_print"),
        # The Quint
        ("www.thequint.com/news/*", "the_quint"),
        ("www.thequint.com/politics/*", "the_quint"),
        ("thequint.com/news/*", "the_quint"),
        ("thequint.com/politics/*", "the_quint"),
        # News18
        ("www.news18.com/news/*", "news18"),
        ("www.news18.com/politics/*", "news18"),
        ("news18.com/news/*", "news18"),
        # Economic Times
        ("economictimes.indiatimes.com/news/*", "economic_times"),
        ("economictimes.indiatimes.com/industry/*", "economic_times"),
    ]

    for pattern, slug in section_queries:
        logger.info(f"Section CDX: {pattern}")
        urls = cdx_query(pattern, limit=100)
        logger.info(f"  Found {len(urls)} URLs")
        for ts, url in urls:
            process_url(ts, url, default_slug=slug)
        logger.info(f"Running total: {stats['added']} added")

    # Event-based CDX with Indian domain filter
    event_queries = [
        "india+bihar+elections+2015",
        "india+dadri+lynching",
        "india+award+wapsi",
        "india+chennai+floods",
        "india+land+bill+2015",
        "india+intolerance+debate",
        "delhi+elections+february+2015",
        "india+nepal+earthquake+2015",
        "india+yakub+memon+execution",
        "india+JNU+protests+2016",
        "india+startup+standup",
        "modi+speech+2015",
        "india+parliament+monsoon+session+2015",
        "india+GST+bill+2015",
        "india+one+rank+one+pension",
        "beef+ban+india+maharashtra",
        "rohith+velmula+suicide",
    ]

    for query in event_queries:
        logger.info(f"Event CDX: {query}")
        results = cdx_query(f"*{query}*", limit=50)
        logger.info(f"  Found {len(results)} URLs")
        for ts, url in results:
            if any(d in url for d in SLUG_MAP):
                process_url(ts, url)
        logger.info(f"Running total: {stats['added']} added")

    # Wayback Machine search for specific article paths
    deep_paths = [
        "ndtv.com/india-news/*",
        "ndtv.com/topic/*",
        "www.hindustantimes.com/story/*",
        "indianexpress.com/article/*",
        "www.firstpost.com/*-*.html",
        "scroll.in/article/*",
        "thequint.com/story/*",
        "thewire.in/*",
    ]

    for path in deep_paths:
        logger.info(f"Deep path CDX: {path}")
        urls = cdx_query(path, limit=150)
        logger.info(f"  Found {len(urls)} URLs")
        for ts, url in urls:
            process_url(ts, url)
        logger.info(f"Running total: {stats['added']} added")

    logger.info("\n" + "=" * 60)
    logger.info("SUPPLEMENTARY SCRAPER COMPLETE")
    logger.info("=" * 60)
    logger.info(f"Articles added: {stats['added']}")
    logger.info(f"Errors: {stats['errors']}")
    logger.info(f"Skipped: {stats['skipped']}")

    return stats["added"]


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles enqueued: {total}")
