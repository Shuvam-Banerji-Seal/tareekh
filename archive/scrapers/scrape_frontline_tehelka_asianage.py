"""Deep scrape Frontline, Tehelka, Asian Age via Wayback CDX API (1996-2017).

Uses CDX API to discover archived URLs, fetches from Wayback Machine,
extracts with trafilatura, enqueues via db_queue.
"""

import sys
import time
import json
import re
import gc
import logging
from collections import defaultdict
from urllib.parse import urlparse

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

# ── Logging ──────────────────────────────────────────────────────────────────
LOG_PATH = "data/logs/frontline_tehelka_asianage.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH, mode="a"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

# ── Config ───────────────────────────────────────────────────────────────────
CDX_BASE = "https://web.archive.org/cdx/search/cdx"
CDX_RATE_LIMIT = 5  # seconds between CDX queries
FETCH_RATE_LIMIT = 3  # seconds between Wayback fetches
MAX_RETRIES = 3
MIN_BODY = 100
SHARD_ID = 99  # dedicated shard for these 3 outlets

OUTLETS = [
    {
        "slug": "asianage",
        "name": "Asian Age",
        "domains": ["www.asianage.com", "asianage.com", "theasianage.com"],
        "years": range(2016, 2018),
        "type": "print",
    },
]

SKIP_PATTERNS = [
    "/index.html", "/index.htm", "/sitemap", "/about", "/contact",
    "/privacy", "/terms", "/rss", "/feed", "/tag/", "/category/",
    "/author/", "/page/", ".css", ".js", ".jpg", ".png", ".gif",
    ".ico", ".xml", ".txt", ".pdf", "/search", "/login", "/signup",
    "/subscribe", "/advert", "/ads/", "/promo", "/wp-content/uploads/",
    "/wp-includes/", "/wp-admin/", "/wp-login", "/cgi-bin/",
    ".jpg?", ".png?", ".gif?", ".css?", ".js?",
]


# ── Helpers ──────────────────────────────────────────────────────────────────

def get_session():
    s = requests.Session()
    s.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Media Analysis; +https://example.org/research)",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })
    return s


def is_article_url(url):
    """Heuristic: is this URL likely an article page?"""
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


def fetch_with_retry(session, url, retries=MAX_RETRIES):
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=45)
            if resp.status_code == 200:
                return resp
            elif resp.status_code in (503, 429):
                wait = 2 ** (attempt + 2)
                logger.warning(f"HTTP {resp.status_code} for {url}, waiting {wait}s...")
                time.sleep(wait)
            else:
                return None
        except requests.exceptions.Timeout:
            time.sleep(2)
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            time.sleep(2)
    return None


def extract_article(html, url):
    """Extract article content with trafilatura."""
    body = trafilatura_extract(
        html, include_comments=False, include_tables=True,
        include_links=False, url=url
    )
    if not body or len(body) < MIN_BODY:
        return None

    meta = extract_metadata(html, default_url=url)

    result = {
        "body_text": body,
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "date": meta.date if meta and meta.date else None,
        "word_count": len(body.split()),
    }

    if result["date"] and hasattr(result["date"], "strftime"):
        result["date"] = result["date"].strftime("%Y-%m-%d")
    elif result["date"]:
        result["date"] = str(result["date"])[:10]

    if not result["date"]:
        m = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", url)
        if m:
            result["date"] = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    return result


def query_cdx(session, domain, year):
    """Query CDX API for a domain+year, return list of (timestamp, original_url)."""
    cdx_url = (
        f"{CDX_BASE}?url={domain}/*"
        f"&from={year}0101&to={year}1231"
        f"&output=json&fl=timestamp,original,statuscode"
        f"&filter=statuscode:200"
        f"&limit=300&collapse=urlkey"
    )
    try:
        resp = session.get(cdx_url, timeout=60)
        if resp.status_code != 200:
            logger.debug(f"  CDX {resp.status_code} for {domain} {year}")
            return []
        data = resp.json()
        if len(data) < 2:
            return []
        entries = []
        for row in data[1:]:
            if len(row) >= 2:
                entries.append((row[0], row[1]))
        return entries
    except Exception as e:
        logger.debug(f"  CDX error for {domain} {year}: {e}")
        return []


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    session = get_session()

    # Track per-outlet per-year stats
    stats = {}
    for outlet in OUTLETS:
        stats[outlet["slug"]] = defaultdict(int)

    for outlet in OUTLETS:
        slug = outlet["slug"]
        name = outlet["name"]
        domains = outlet["domains"]
        years = outlet["years"]

        logger.info(f"\n{'='*60}")
        logger.info(f"Processing: {name} ({slug})")
        logger.info(f"  Domains: {', '.join(domains)}")
        logger.info(f"  Years: {years.start}-{years.stop - 1}")

        # Set shard per outlet
        shard_map = {"frontline": 91, "tehelka": 92, "asianage": 93}
        shard_id = shard_map[slug]

        for year in years:
            all_entries = []
            for domain in domains:
                time.sleep(CDX_RATE_LIMIT)
                entries = query_cdx(session, domain, year)
                logger.info(f"  CDX {domain} {year}: {len(entries)} raw URLs")
                all_entries.extend(entries)

            # Deduplicate by original URL
            seen = set()
            unique_entries = []
            for ts, orig in all_entries:
                if orig not in seen:
                    seen.add(orig)
                    unique_entries.append((ts, orig))

            # Filter to likely article URLs
            article_entries = [(ts, orig) for ts, orig in unique_entries if is_article_url(orig)]
            logger.info(f"  {year}: {len(unique_entries)} unique -> {len(article_entries)} article candidates")

            year_new = 0
            year_errors = 0

            for timestamp, original_url in article_entries:
                # Fetch from Wayback
                wb_url = f"https://web.archive.org/web/{timestamp}id_/{original_url}"
                time.sleep(FETCH_RATE_LIMIT)
                resp = fetch_with_retry(session, wb_url)
                if not resp:
                    year_errors += 1
                    continue

                article = extract_article(resp.text, original_url)
                if not article:
                    year_errors += 1
                    continue

                date_str = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"

                article_dict = {
                    "canonical_url": original_url,
                    "title": article.get("title"),
                    "body_text": article.get("body_text"),
                    "published_date": article.get("date") or date_str,
                    "outlet_slug": slug,
                    "source_type": "wayback",
                }

                enqueue_to_shard(article_dict, shard_id)
                year_new += 1
                stats[slug][year] += 1

                if year_new % 10 == 0:
                    title = (article.get("title") or "untitled")[:60]
                    logger.info(f"    [{year_new} new] {date_str}: {title}")

                gc.collect()

            if year_new > 0 or year_errors > 0:
                logger.info(f"  {year}: +{year_new} new, {year_errors} errors")

        total_for_outlet = sum(stats[slug].values())
        logger.info(f"  {name} total: +{total_for_outlet} new articles queued")

    # ── Summary ──────────────────────────────────────────────────────────
    logger.info(f"\n{'='*60}")
    logger.info("SUMMARY")
    logger.info(f"{'='*60}")
    grand_total = 0
    for outlet in OUTLETS:
        slug = outlet["slug"]
        name = outlet["name"]
        outlet_total = sum(stats[slug].values())
        grand_total += outlet_total
        logger.info(f"\n{name} ({slug}): {outlet_total} total")
        for year in sorted(stats[slug].keys()):
            logger.info(f"  {year}: {stats[slug][year]}")

    logger.info(f"\nGrand total: {grand_total} articles queued")
    logger.info(f"Shard files written: data/queue_shards/shard_091.jsonl, shard_092.jsonl, shard_093.jsonl")

    # Print structured JSON summary for caller
    summary = {}
    for outlet in OUTLETS:
        slug = outlet["slug"]
        summary[slug] = {str(y): stats[slug][y] for y in sorted(stats[slug].keys())}
    logger.info(f"\nJSON summary:\n{json.dumps(summary, indent=2)}")


if __name__ == "__main__":
    main()
