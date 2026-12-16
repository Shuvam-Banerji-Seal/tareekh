"""Curate Indian news articles from year 2000 via Wayback Machine CDX API.

Targets major Indian news domains. Enqueues to shard 4.
Logs to curate_2000.log.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import re
import json
import logging
import gc
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2000.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

CDX_BASE = "https://web.archive.org/cdx/search/cdx"
RATE_LIMIT = 3
MAX_RETRIES = 3
YEAR = 2000
SHARD_ID = 4

DOMAINS = [
    ("timesofindia.indiatimes.com", "toi"),
    ("www.thehindu.com", "the_hindu"),
    ("indianexpress.com", "indian_express"),
    ("www.hindustantimes.com", "hindustan_times"),
    ("www.ndtv.com", "ndtv"),
    ("www.rediff.com", "rediff"),
    ("www.sify.com", "sify"),
    ("www.deccanherald.com", "deccan_herald"),
    ("www.telegraphindia.com", "the_telegraph"),
    ("www.tribuneindia.com", "the_tribune"),
    ("www.outlookindia.com", "outlook"),
    ("frontline.thehindu.com", "frontline"),
    ("www.indiatoday.in", "india_today"),
]

SKIP_PATTERNS = [
    "/index.html", "/index.htm", "/sitemap", "/about", "/contact",
    "/privacy", "/terms", "/rss", "/feed", "/tag/", "/category/",
    "/author/", "/page/", ".css", ".js", ".jpg", ".png", ".gif",
    ".ico", ".xml", ".txt", "/search", "/login", "/signup",
    "/subscribe", "/advert", "/ads/", "/promo",
]

KEY_EVENT_PATHS = [
    "/news/", "/india/", "/world/", "/politics/", "/opinion/",
    "/budget/", "/elections/", "/sports/", "/cricket/",
    "/2000/", "/news/india/", "/news/world/",
]

def is_article_url(url):
    url_lower = url.lower()
    for pattern in SKIP_PATTERNS:
        if pattern in url_lower:
            return False
    path = url.split("//")[-1].split("/", 1)[-1] if "/" in url.split("//")[-1] else ""
    if not path or path in ("", "index.html", "index.htm"):
        return False
    if len(path) > 20:
        return True
    if re.search(r"\d{4}[-/]\d{2}[-/]\d{2}", url):
        return True
    if re.search(r"/\d{5,}", url):
        return True
    return False


def get_session():
    s = requests.Session()
    s.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Media Analysis Project)",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })
    return s


def fetch_with_retry(session, url, retries=MAX_RETRIES):
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=45)
            if resp.status_code == 200:
                return resp
            elif resp.status_code in (503, 429):
                wait = 2 ** (attempt + 2)
                logger.warning(f"HTTP {resp.status_code}, waiting {wait}s...")
                time.sleep(wait)
                continue
            else:
                return None
        except requests.exceptions.Timeout:
            time.sleep(2)
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            time.sleep(2)
    return None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < 100:
        return None

    meta = extract_metadata(html, default_url=url)

    result = {
        "body_text": body,
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "date": meta.date if meta else None,
        "word_count": len(body.split()),
    }

    if not result["date"]:
        m = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", url)
        if m:
            result["date"] = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    return result


def cdx_query(session, domain, path="*", limit=300):
    """Query CDX API for a domain in year 2000."""
    cdx_url = (
        f"{CDX_BASE}?url={domain}/{path}"
        f"&from={YEAR}0101&to={YEAR}1231"
        f"&output=json&fl=timestamp,original,statuscode,mimetype"
        f"&filter=statuscode:200&filter=mimetype:text/html"
        f"&limit={limit}&collapse=urlkey"
    )
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(cdx_url, timeout=60)
        if resp.status_code != 200:
            logger.debug(f"  CDX {resp.status_code} for {domain}")
            return []
        data = resp.json()
        if len(data) < 2:
            return []
        return data[1:]
    except Exception as e:
        logger.debug(f"  CDX error for {domain}: {e}")
        return []


def main():
    session = get_session()
    total_added = 0
    total_errors = 0
    total_skipped = 0
    seen_urls = set()

    logger.info(f"Starting 2000 India news curation (shard {SHARD_ID})")

    for domain, slug in DOMAINS:
        site_added = 0
        logger.info(f"\n=== {slug} ({domain}) ===")

        # Query CDX for main paths
        all_entries = []
        for path in KEY_EVENT_PATHS:
            entries = cdx_query(session, domain, path + "*", limit=200)
            all_entries.extend(entries)

        # Also query wildcard
        entries = cdx_query(session, domain, "*", limit=300)
        all_entries.extend(entries)

        # Deduplicate by URL
        url_set = set()
        unique_entries = []
        for entry in all_entries:
            if len(entry) >= 2 and entry[1] not in url_set:
                url_set.add(entry[1])
                unique_entries.append(entry)

        # Filter for article URLs
        articles = [e for e in unique_entries if is_article_url(e[1])]
        logger.info(f"  Found {len(articles)} candidate articles")

        for entry in articles:
            if total_added >= 150:
                break

            timestamp = entry[0]
            original_url = entry[1]

            if original_url in seen_urls:
                total_skipped += 1
                continue
            seen_urls.add(original_url)

            # Fetch from Wayback
            wb_url = f"https://web.archive.org/web/{timestamp}id_/{original_url}"
            time.sleep(RATE_LIMIT)
            resp = fetch_with_retry(session, wb_url)
            if not resp:
                total_errors += 1
                continue

            # Extract article
            article = extract_article(resp.text, original_url)
            if not article:
                total_errors += 1
                continue

            # Date from timestamp
            date_str = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"

            # Enqueue to shard
            article_data = {
                "canonical_url": original_url,
                "title": article.get("title", ""),
                "body_text": article.get("body_text", ""),
                "published_date": article.get("date") or date_str,
                "outlet_slug": slug,
                "source_type": "wayback",
                "author": article.get("author", ""),
            }

            enqueue_to_shard(article_data, SHARD_ID)
            site_added += 1
            total_added += 1

            if total_added % 10 == 0:
                title = article.get("title", "untitled")[:60]
                logger.info(f"  [{total_added} total] {date_str}: {title}")

        logger.info(f"  {slug}: +{site_added} articles enqueued")
        gc.collect()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_added} articles enqueued to shard {SHARD_ID}")
    logger.info(f"  Errors: {total_errors}")
    logger.info(f"  Skipped (dup): {total_skipped}")
    logger.info(f"  Log: curate_2000.log")

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added: {total}")
