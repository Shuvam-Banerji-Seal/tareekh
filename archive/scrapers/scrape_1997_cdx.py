"""Scrape 1997 Indian news articles from Wayback Machine CDX API."""
import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import json
import time
import logging
import re
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse
from db_queue import enqueue_to_shard

LOG_PATH = "/home/shuvam/codes/indian_news/data/logs/curate_1997.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("curate_1997")

RATE_LIMIT = 3
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
SHARD_ID = 1
MIN_BODY_LEN = 100

# Domains and their section paths to crawl via CDX
DOMAINS = [
    ("timesofindia.indiatimes.com", "toi"),
    ("thehindu.com", "the_hindu"),
    ("indianexpress.com", "indian_express"),
    ("hindustantimes.com", "hindustan_times"),
    ("ndtv.com", "ndtv"),
    ("rediff.com", "rediff"),
    ("outlookindia.com", "outlook"),
    ("indiatoday.in", "india_today"),
    ("tribuneindia.com", "the_tribune"),
    ("deccanherald.com", "deccan_herald"),
    ("thestatesman.com", "the_statesman"),
    ("sify.com", "sify"),
    ("telegraphindia.com", "the_telegraph"),
    ("frontline.in", "frontline"),
]

# Paths to search for each domain
SECTION_PATHS = [
    "/news/", "/india/", "/world/", "/politics/", "/opinion/",
    "/editorial/", "/business/", "/sports/", "/features/",
    "/national/", "/international/", "/articles/", "/story/",
    "/news/india/", "/news/world/", "/news/politics/",
]

total_added = 0
total_fetched = 0
total_skipped = 0


def cdx_search(session, domain, path, year=1997, limit=50):
    """Search Wayback Machine CDX API for URLs."""
    url_pattern = f"{domain}{path}*"
    cdx_url = (
        f"http://web.archive.org/cdx/search/cdx?"
        f"url={url_pattern}&output=json&from={year}0101&to={year}1231"
        f"&filter=statuscode:200&limit={limit}&fl=timestamp,original,statuscode,mimetype"
    )
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(cdx_url, timeout=30)
        if resp.status_code != 200:
            return []
        data = resp.json()
        if len(data) <= 1:
            return []
        results = []
        for row in data[1:]:
            ts, orig_url, status, mime = row
            if "text/html" in mime:
                wb_url = f"https://web.archive.org/web/{ts}/{orig_url}"
                results.append((wb_url, orig_url, ts))
        return results
    except Exception as e:
        logger.debug(f"CDX error for {url_pattern}: {e}")
        return []


def fetch_page(session, url, max_retries=2):
    """Fetch a page with retries."""
    for attempt in range(max_retries):
        try:
            time.sleep(RATE_LIMIT)
            resp = session.get(url, timeout=45, headers=HEADERS)
            if resp.status_code == 200:
                return resp.text
            if resp.status_code in (503, 429):
                wait = 10 * (2 ** attempt)
                logger.warning(f"Rate limited ({resp.status_code}), waiting {wait}s")
                time.sleep(wait)
                continue
            return None
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            if attempt < max_retries - 1:
                time.sleep(5)
    return None


def extract_article(html, orig_url, timestamp):
    """Extract article content from HTML."""
    try:
        from trafilatura import extract as te
        from trafilatura.metadata import extract_metadata

        body = te(html, include_comments=False, include_tables=True, url=orig_url)
        if not body or len(body) < MIN_BODY_LEN:
            return None

        meta = extract_metadata(html, default_url=orig_url)
        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        date = meta.date if meta and meta.date else ""

        if not date and timestamp:
            date = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"

        return {
            "title": title,
            "body": body,
            "author": author,
            "date": date
        }
    except Exception as e:
        logger.debug(f"Trafilatura error: {e}")

    # Fallback to BeautifulSoup
    try:
        soup = BeautifulSoup(html, "lxml")

        # Remove script/style/nav elements
        for tag in soup.find_all(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()

        title = ""
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"]
        elif soup.title:
            title = soup.title.get_text(strip=True)

        author = ""
        date = ""
        for m in soup.find_all("meta"):
            if m.get("name") == "author" and m.get("content"):
                author = m["content"]
            if m.get("property") == "article:published_time" and m.get("content"):
                date = m["content"][:10]

        if not date and timestamp:
            date = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"

        # Try article or content div
        art = soup.find("article") or soup.find("div", class_=re.compile(r"content|story|article|body|text"))
        if art:
            body = art.get_text(separator="\n", strip=True)
        else:
            body = soup.get_text(separator="\n", strip=True)

        if not body or len(body) < MIN_BODY_LEN:
            return None

        return {"title": title, "body": body, "author": author, "date": date}
    except Exception as e:
        logger.debug(f"BS4 error: {e}")
        return None


def process_url(session, wb_url, orig_url, timestamp, slug):
    """Fetch, extract, and enqueue a single article."""
    global total_added, total_fetched, total_skipped

    html = fetch_page(session, wb_url)
    if not html:
        total_skipped += 1
        return False

    data = extract_article(html, orig_url, timestamp)
    if not data or len(data["body"]) < MIN_BODY_LEN:
        total_skipped += 1
        return False

    # Clean up title - remove Wayback Machine prefixes
    title = data["title"]
    if title:
        title = re.sub(r'^\[?\d{8}\]?\s*', '', title).strip()
        title = re.sub(r'^Wayback Machine\s*-?\s*', '', title).strip()

    article = {
        'canonical_url': orig_url,
        'title': title,
        'body_text': data["body"],
        'published_date': data["date"] if data["date"] else f"1997-{timestamp[4:6]}-{timestamp[6:8]}",
        'outlet_slug': slug,
        'source_type': 'wayback',
        'author': data["author"] if data["author"] else None,
    }

    enqueue_to_shard(article, SHARD_ID)
    total_added += 1
    total_fetched += 1

    if total_added % 10 == 0:
        logger.info(f"[PROGRESS] {total_added} articles added to queue")

    return True


def main():
    global total_added, total_fetched, total_skipped

    session = requests.Session()
    session.headers.update(HEADERS)

    logger.info("=" * 60)
    logger.info("Starting 1997 Indian news article scrape via CDX API")
    logger.info("=" * 60)

    # Track seen URLs to avoid duplicates
    seen_urls = set()

    for domain, slug in DOMAINS:
        logger.info(f"\n--- Processing {domain} ({slug}) ---")
        domain_count = 0

        for path in SECTION_PATHS:
            results = cdx_search(session, domain, path, year=1997, limit=50)
            if not results:
                continue

            logger.info(f"  {domain}{path}: found {len(results)} snapshots")

            for wb_url, orig_url, ts in results:
                if orig_url in seen_urls:
                    continue
                seen_urls.add(orig_url)

                success = process_url(session, wb_url, orig_url, ts, slug)
                if success:
                    domain_count += 1

                # Rate limit already in fetch_page
                if total_fetched % 50 == 0 and total_fetched > 0:
                    logger.info(f"  [BRIEF PAUSE] Fetched {total_fetched} pages, sleeping 10s")
                    time.sleep(10)

        logger.info(f"  {domain}: +{domain_count} articles")
        logger.info(f"  Running total: {total_added} articles added")

    # Now try CDX search for article-level URLs (more specific patterns)
    logger.info("\n--- Searching for article-level URLs ---")
    article_patterns = [
        ("timesofindia.indiatimes.com", "toi", ["/articleshow/", "/articles/"]),
        ("thehindu.com", "the_hindu", ["/2003/", "/1997/"]),
        ("indianexpress.com", "indian_express", ["/news/", "/article/"]),
        ("ndtv.com", "ndtv", ["/news/", "/article/"]),
        ("rediff.com", "rediff", ["/news/", "/news/report/"]),
        ("outlookindia.com", "outlook", ["/national/", "/newsnation/"]),
        ("hindustantimes.com", "hindustan_times", ["/india-news/", "/ht-city/"]),
    ]

    for domain, slug, paths in article_patterns:
        logger.info(f"\n--- Article-level: {domain} ({slug}) ---")
        domain_count = 0

        for path in paths:
            results = cdx_search(session, domain, path, year=1997, limit=100)
            if not results:
                continue

            logger.info(f"  {domain}{path}: found {len(results)} article snapshots")

            for wb_url, orig_url, ts in results:
                if orig_url in seen_urls:
                    continue
                seen_urls.add(orig_url)

                success = process_url(session, wb_url, orig_url, ts, slug)
                if success:
                    domain_count += 1

                if total_fetched % 50 == 0 and total_fetched > 0:
                    logger.info(f"  [BRIEF PAUSE] Fetched {total_fetched} pages, sleeping 10s")
                    time.sleep(10)

        logger.info(f"  {domain} articles: +{domain_count}")

    logger.info("\n" + "=" * 60)
    logger.info(f"SCRAPE COMPLETE")
    logger.info(f"Total articles added to queue: {total_added}")
    logger.info(f"Total pages fetched: {total_fetched}")
    logger.info(f"Total skipped (short/error): {total_skipped}")
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
