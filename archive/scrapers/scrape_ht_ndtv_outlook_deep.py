"""Deep scrape HT, NDTV, Outlook India for 1996-2010 via CDX + Wayback.

Phase 1: CDX API queries per outlet per year (matchType=domain, limit=300, collapse=urlkey)
Phase 2: Fetch from Wayback Machine, extract with trafilatura
Phase 3: Enqueue to shard 20

Log: data/logs/ht_ndtv_outlook_deep.log
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import logging
import re
import gc
from collections import defaultdict

from db_queue import enqueue_to_shard

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_PATH = "data/logs/ht_ndtv_outlook_deep.log"
import os
os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH, mode="a"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
CDX_BASE = "https://web.archive.org/cdx/search/cdx"
WB_BASE = "https://web.archive.org/web"
CDX_RATE_LIMIT = 5
FETCH_RATE_LIMIT = 2
MIN_BODY = 100
MAX_RETRIES = 3
SHARD_ID = 20
YEAR_MIN = 1996
YEAR_MAX = 2010

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

SKIP_PATTERNS = [
    ".css", ".js", ".gif", ".jpg", ".jpeg", ".png", ".ico", ".svg",
    ".xml", ".txt", ".pdf", ".zip", ".tar", ".gz",
    "logo", "spacer", "banner", "advert", "/img/", "/images/",
    "robots.txt", "favicon", "stylesheet", "sitemap",
    "/print/", "/printer/", "printable", "/rss/", "/feed/",
    "/tag/", "/category/", "/author/", "/page/",
    "/search", "/login", "/signup", "/subscribe",
    "/about", "/contact", "/privacy", "/terms",
    ".mp3", ".mp4", ".avi", ".mov", ".wmv",
]

OUTLETS = [
    {
        "domain": "www.hindustantimes.com",
        "slug": "hindustantimes",
        "name": "Hindustan Times",
        "type": "print",
    },
    {
        "domain": "ndtv.com",
        "slug": "ndtv",
        "name": "NDTV",
        "type": "tv",
    },
    {
        "domain": "www.outlookindia.com",
        "slug": "outlookindia",
        "name": "Outlook India",
        "type": "magazine",
    },
]


def is_article_url(url):
    url_lower = url.lower()
    for pat in SKIP_PATTERNS:
        if pat in url_lower:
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


def cdx_query(domain, year, limit=300):
    """Query CDX with matchType=domain for a given year."""
    from_date = f"{year}0101"
    to_date = f"{year}1231"
    params = [
        ("url", domain),
        ("matchType", "domain"),
        ("output", "json"),
        ("from", from_date),
        ("to", to_date),
        ("filter", "statuscode:200"),
        ("filter", "mimetype:text/html"),
        ("limit", str(limit)),
        ("collapse", "urlkey"),
    ]
    for attempt in range(MAX_RETRIES):
        try:
            resp = requests.get(CDX_BASE, params=params, timeout=120, headers=HEADERS)
            if resp.status_code == 200:
                try:
                    data = resp.json()
                except Exception:
                    return []
                if not data or len(data) <= 1:
                    return []
                results = []
                for row in data[1:]:
                    ts = row[1] if len(row) > 1 else ""
                    orig = row[2] if len(row) > 2 else ""
                    if not orig:
                        continue
                    if any(skip in orig.lower() for skip in SKIP_PATTERNS):
                        continue
                    results.append((orig, ts))
                return results
            elif resp.status_code == 429:
                wait = 60 * (attempt + 1)
                logger.warning(f"  CDX 429, sleeping {wait}s")
                time.sleep(wait)
            else:
                logger.debug(f"  CDX {resp.status_code}")
                return []
        except requests.exceptions.Timeout:
            logger.warning(f"  CDX timeout (attempt {attempt+1})")
            time.sleep(10)
        except Exception as e:
            logger.debug(f"  CDX error: {e}")
            time.sleep(5)
    return []


def fetch_wayback(url, timestamp):
    wb_url = f"{WB_BASE}/{timestamp}id_/{url}"
    for attempt in range(MAX_RETRIES):
        try:
            resp = requests.get(wb_url, timeout=45, headers=HEADERS, allow_redirects=True)
            if resp.status_code == 200:
                return resp.text
            elif resp.status_code in (429, 503):
                time.sleep(2 ** (attempt + 2))
            elif resp.status_code == 404:
                wb_url2 = f"{WB_BASE}/{timestamp}/{url}"
                try:
                    resp2 = requests.get(wb_url2, timeout=45, headers=HEADERS, allow_redirects=True)
                    if resp2.status_code == 200:
                        return resp2.text
                except Exception:
                    pass
                return None
            else:
                return None
        except requests.exceptions.Timeout:
            time.sleep(2 ** attempt)
        except Exception:
            time.sleep(2 ** attempt)
    return None


def extract_article(html, url):
    try:
        from trafilatura import extract as te
        body = te(html, include_comments=False, include_tables=True, include_links=False, url=url)
        if not body or len(body) < MIN_BODY:
            return None

        title = author = date = None
        try:
            from trafilatura.metadata import extract_metadata
            meta = extract_metadata(html, default_url=url)
            if meta:
                title = meta.title
                author = meta.author
                date = meta.date
        except Exception:
            pass

        if not title:
            m = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', html, re.I)
            if m:
                title = m.group(1).strip()
            else:
                m = re.search(r'<title[^>]*>(.*?)</title>', html, re.I | re.S)
                if m:
                    title = re.sub(r"\s+", " ", m.group(1)).strip()

        return {"title": title or "", "author": author or "", "published_date": date, "body_text": body}
    except Exception:
        return None


def ts_to_date(ts):
    if ts and len(ts) >= 8:
        return f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
    return ""


def main():
    session = requests.Session()
    session.headers.update(HEADERS)

    stats = defaultdict(lambda: defaultdict(lambda: {"added": 0, "errors": 0, "candidates": 0}))
    grand_added = 0
    grand_errors = 0
    grand_candidates = 0
    seen = set()

    for outlet in OUTLETS:
        domain = outlet["domain"]
        slug = outlet["slug"]
        name = outlet["name"]

        logger.info(f"\n{'='*60}")
        logger.info(f"  {name} ({domain})")
        logger.info(f"{'='*60}")

        for year in range(YEAR_MIN, YEAR_MAX + 1):
            logger.info(f"  CDX {domain} year={year}")
            results = cdx_query(domain, year, limit=300)
            logger.info(f"    -> {len(results)} URLs from CDX")
            time.sleep(CDX_RATE_LIMIT)

            # Filter article URLs and deduplicate
            articles = []
            for orig_url, ts in results:
                if orig_url in seen:
                    continue
                if not is_article_url(orig_url):
                    continue
                seen.add(orig_url)
                articles.append((orig_url, ts))

            stats[slug][year]["candidates"] += len(articles)
            grand_candidates += len(articles)

            if not articles:
                continue

            year_added = 0
            for orig_url, ts in articles:
                time.sleep(FETCH_RATE_LIMIT)

                html = fetch_wayback(orig_url, ts)
                if not html:
                    stats[slug][year]["errors"] += 1
                    grand_errors += 1
                    continue

                data = extract_article(html, orig_url)
                if not data:
                    stats[slug][year]["errors"] += 1
                    grand_errors += 1
                    del html
                    gc.collect()
                    continue

                pub_date = data.get("published_date", "") or ts_to_date(ts)
                if not str(pub_date):
                    pub_date = f"{year}-01-01"
                pub_date_str = str(pub_date)[:10]

                article = {
                    "canonical_url": orig_url,
                    "title": data.get("title", "") or "",
                    "body_text": data.get("body_text", ""),
                    "published_date": pub_date_str,
                    "outlet_slug": slug,
                    "source_type": "wayback",
                    "author": data.get("author", "") or "",
                }

                if len(article["body_text"]) < MIN_BODY:
                    stats[slug][year]["errors"] += 1
                    del html, data
                    gc.collect()
                    continue

                enqueue_to_shard(article, SHARD_ID)
                stats[slug][year]["added"] += 1
                grand_added += 1
                year_added += 1

                if grand_added % 10 == 0:
                    title_short = (article["title"] or "untitled")[:50]
                    logger.info(f"    [+{grand_added}] {slug}/{year}: {title_short}")

                del html, data
                gc.collect()

            yr_stats = stats[slug][year]
            logger.info(
                f"    {year} done: +{yr_stats['added']} added, {yr_stats['errors']} errors, {yr_stats['candidates']} candidates"
            )

    # -----------------------------------------------------------------------
    # Summary
    # -----------------------------------------------------------------------
    logger.info(f"\n{'='*60}")
    logger.info("SUMMARY")
    logger.info(f"{'='*60}")
    logger.info(f"Grand total added: {grand_added}")
    logger.info(f"Grand total errors: {grand_errors}")
    logger.info(f"Total candidates: {grand_candidates}")
    logger.info(f"Unique URLs seen: {len(seen)}")
    logger.info("")

    for outlet in OUTLETS:
        slug = outlet["slug"]
        logger.info(f"  {outlet['name']} ({slug}):")
        outlet_total = 0
        for year in range(YEAR_MIN, YEAR_MAX + 1):
            yr = stats[slug][year]
            if yr["added"] > 0 or yr["candidates"] > 0:
                logger.info(f"    {year}: +{yr['added']} added, {yr['candidates']} candidates, {yr['errors']} errors")
                outlet_total += yr["added"]
        logger.info(f"    TOTAL: +{outlet_total}")
        logger.info("")

    logger.info(f"{'='*60}")
    logger.info("DONE")
    logger.info(f"{'='*60}")

    return grand_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles enqueued to shard {SHARD_ID}: {total}")
