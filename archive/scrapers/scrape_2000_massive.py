"""Massive 2000 scraper - CDX API for Indian news domains.

Uses fl= format which works reliably with CDX API.
Enqueues to shard 4.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import re
import json
import logging
import gc
import sqlite3
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("scrape_2000_massive.log"),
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
    ("ndtv.com", "ndtv"),
    ("www.ndtv.com", "ndtv"),
    ("rediff.com", "rediff"),
    ("www.rediff.com", "rediff"),
    ("www.outlookindia.com", "outlook"),
    ("indiatoday.in", "india_today"),
    ("www.indiatoday.in", "india_today"),
    ("www.deccanherald.com", "deccan_herald"),
    ("www.tribuneindia.com", "the_tribune"),
    ("www.thestatesman.net", "the_statesman"),
    ("telegraphindia.com", "the_telegraph"),
    ("www.telegraphindia.com", "the_telegraph"),
    ("economictimes.indiatimes.com", "economic_times"),
    ("www.moneycontrol.com", "moneycontrol"),
    ("www.dnaindia.com", "dna"),
    ("www.firstpost.com", "firstpost"),
    ("www.sify.com", "sify"),
    ("www.livemint.com", "livemint"),
    ("frontline.thehindu.com", "frontline"),
]

SKIP_PATTERNS = [
    "/index.html", "/index.htm", "/sitemap", "/about", "/contact",
    "/privacy", "/terms", "/rss", "/feed", "/tag/", "/category/",
    "/author/", "/page/", ".css", ".js", ".jpg", ".png", ".gif",
    ".ico", ".xml", ".txt", "/search", "/login", "/signup",
    "/subscribe", "/advert", "/ads/", "/promo", "/gallery/",
    "/video/", "/podcast/", "/slideshow/", "/photo/",
    "/print/", "/email/", "/share/", "/comment/",
]


def is_article_url(url):
    url_lower = url.lower()
    for pattern in SKIP_PATTERNS:
        if pattern in url_lower:
            return False
    path = url.split("//", 1)[-1]
    if "/" in path:
        path = path.split("/", 1)[-1]
    else:
        path = ""
    if not path or path in ("", "index.html", "index.htm"):
        return False
    if len(path) > 15:
        return True
    if re.search(r"\d{4}[-/]\d{2}[-/]\d{2}", url):
        return True
    if re.search(r"/\d{5,}", url):
        return True
    if re.search(r"(article|story|news|india|politics|world|sport|cricket)", url_lower):
        return True
    return False


def is_2000_url(url, timestamp):
    ts = timestamp[:8]
    if not (20000101 <= int(ts) <= 20001231):
        return False
    url_lower = url.lower()
    if "/2000/" in url_lower:
        return True
    if re.search(r"2000[-/]", url_lower):
        return True
    if is_article_url(url):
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
    if not body or len(body) < 80:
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


def cdx_query(session, domain, limit=300):
    cdx_url = (
        f"{CDX_BASE}?url={domain}/*"
        f"&from={YEAR}0101&to={YEAR}1231"
        f"&output=json&fl=timestamp,original,statuscode,mimetype"
        f"&filter=statuscode:200&filter=mimetype:text/html"
        f"&limit={limit}&collapse=urlkey"
    )
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(cdx_url, timeout=180)
        if resp.status_code != 200:
            logger.warning(f"  CDX {resp.status_code} for {domain}")
            return []
        data = resp.json()
        if len(data) < 2:
            return []
        return data[1:]
    except Exception as e:
        logger.warning(f"  CDX error for {domain}: {e}")
        return []


def get_existing_urls():
    urls = set()
    try:
        conn = sqlite3.connect('/home/shuvam/codes/indian_news/data/news.db', timeout=60)
        rows = conn.execute(
            "SELECT canonical_url FROM articles WHERE published_date LIKE '2000%'"
        ).fetchall()
        for row in rows:
            if row[0]:
                urls.add(row[0])
        conn.close()
        logger.info(f"Loaded {len(urls)} existing 2000 URLs")
    except Exception as e:
        logger.warning(f"Could not load existing URLs: {e}")
    return urls


def main():
    session = get_session()
    total_added = 0
    total_errors = 0
    total_skipped = 0
    total_cdx_fetched = 0
    seen_urls = set()

    existing_urls = get_existing_urls()

    for domain, slug in DOMAINS:
        site_added = 0
        logger.info(f"\n=== {slug} ({domain}) ===")

        entries = cdx_query(session, domain, limit=300)
        total_cdx_fetched += len(entries)
        logger.info(f"  CDX returned {len(entries)} entries")

        candidates = []
        for entry in entries:
            if len(entry) < 4:
                continue
            timestamp, original_url, statuscode, mimetype = entry[0], entry[1], entry[2], entry[3]
            if is_article_url(original_url):
                candidates.append((timestamp, original_url))

        logger.info(f"  {len(candidates)} article candidates after filtering")

        for timestamp, original_url in candidates:
            if original_url in seen_urls or original_url in existing_urls:
                total_skipped += 1
                continue
            seen_urls.add(original_url)

            wb_url = f"https://web.archive.org/web/{timestamp}id_/{original_url}"
            time.sleep(RATE_LIMIT)
            resp = fetch_with_retry(session, wb_url)
            if not resp:
                total_errors += 1
                continue

            article = extract_article(resp.text, original_url)
            if not article:
                total_errors += 1
                continue

            date_str = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"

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

            if total_added % 25 == 0:
                title = article.get("title", "untitled")[:60]
                logger.info(f"  [{total_added} total] {date_str}: {title}")

        logger.info(f"  {slug}: +{site_added} articles enqueued")
        gc.collect()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_added} articles enqueued to shard {SHARD_ID}")
    logger.info(f"  CDX entries fetched: {total_cdx_fetched}")
    logger.info(f"  Errors: {total_errors}")
    logger.info(f"  Skipped (dup): {total_skipped}")
    logger.info(f"  Log: scrape_2000_massive.log")

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added: {total}")
