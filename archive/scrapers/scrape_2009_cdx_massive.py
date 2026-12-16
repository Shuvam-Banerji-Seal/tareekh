"""CDX-based scraper for 2009 Indian news articles.

Queries Wayback Machine CDX API for all 14 major Indian news domains,
fetches archived pages, extracts articles with trafilatura, and enqueues to shard 13.

Target: 3000+ articles for 2009 (currently 1662).
"""

import sys
import time
import json
import re
import logging
import gc
import os

sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler('scrape_2009_cdx.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

CDX_BASE = "https://web.archive.org/cdx/search/cdx"
SHARD_ID = 13
RATE_LIMIT = 3
MAX_RETRIES = 3
MIN_BODY_LEN = 150
STATE_FILE = "data/cdx_2009_state.json"

DOMAINS = [
    {"domain": "timesofindia.indiatimes.com", "slug": "toi"},
    {"domain": "www.thehindu.com", "slug": "the_hindu"},
    {"domain": "indianexpress.com", "slug": "indian_express"},
    {"domain": "www.hindustantimes.com", "slug": "hindustan_times"},
    {"domain": "ndtv.com", "slug": "ndtv"},
    {"domain": "rediff.com", "slug": "rediff"},
    {"domain": "www.outlookindia.com", "slug": "outlook"},
    {"domain": "indiatoday.in", "slug": "india_today"},
    {"domain": "www.deccanherald.com", "slug": "deccan_herald"},
    {"domain": "www.tribuneindia.com", "slug": "the_tribune"},
    {"domain": "economictimes.indiatimes.com", "slug": "economic_times"},
    {"domain": "www.livemint.com", "slug": "livemint"},
    {"domain": "www.moneycontrol.com", "slug": "moneycontrol"},
    {"domain": "www.sify.com", "slug": "sify"},
]

SKIP_PATTERNS = [
    "/index.html", "/index.htm", "/sitemap", "/about", "/contact",
    "/privacy", "/terms", "/rss", "/feed", "/tag/", "/category/",
    "/author/", "/page/", ".css", ".js", ".jpg", ".png", ".gif",
    ".ico", ".xml", ".txt", "/search", "/login", "/signup",
    "/subscribe", "/advert", "/ads/", "/promo", "/comments",
    "/widgets/", "/ajax/", "/json/", "/api/", "/print/",
    "/amp/", "/gallery/", "/video/", "/podcast/",
    "/topic/", "/section/", "/latest/", "/trending/",
]

# Patterns that indicate article URLs
ARTICLE_PATTERNS = [
    r"/\d{4}/\d{2}/\d{2}/",           # Date in path: /2009/05/17/
    r"/articleshow/\d+",                # TOI: /articleshow/4548700
    r"/article\d+-\d+\.ece",           # The Hindu: /article16-8495.ece
    r"/news/.*\d{5,}",                 # News with ID
    r"/\d{5,}\.cms",                   # TOI CMS IDs
    r"/story/",                        # Story URLs
    r"/article/",                      # Article URLs
    r"/report/",                       # Report URLs
    r"/\d{4}/\w{3}/\d{2}/",           # /2009/may/17/
    r"Article\d+-\d+\.aspx",          # HT: Article1-400123.aspx
    r"/content/\d+",                   # DH: /content/34567/
    r"/\d{6,}\.html",                  # Long numeric IDs
    r"/news/\d{4}",                    # /news/2009/
    r"/article\.aspx\?\\d+",           # Outlook: /article.aspx?260123
    r"/news/[a-z-]+-\d{5,}",          # News with numeric suffix
]


def get_session():
    s = requests.Session()
    s.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Media Analysis Project)",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })
    return s


def is_article_url(url):
    url_lower = url.lower()
    for pattern in SKIP_PATTERNS:
        if pattern in url_lower:
            return False
    path = url.split("//")[-1].split("/", 1)[-1] if "/" in url.split("//")[-1] else ""
    if not path or path in ("", "index.html", "index.htm"):
        return False
    for pat in ARTICLE_PATTERNS:
        if re.search(pat, url):
            return True
    if len(path) > 30:
        return True
    if re.search(r"\d{5,}", url):
        return True
    return False


def fetch_with_retry(session, url, retries=MAX_RETRIES):
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=60)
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
            time.sleep(3)
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            time.sleep(2)
    return None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < MIN_BODY_LEN:
        return None

    meta = extract_metadata(html, default_url=url)

    title = None
    if meta and meta.title:
        title = meta.title
    if not title:
        m = re.search(r'<title[^>]*>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
        if m:
            title = m.group(1).strip()
            # Remove site name suffixes
            for suffix in [' - The Hindu', ' - Times of India', ' - NDTV',
                           ' - Indian Express', ' - Hindustan Times',
                           ' - Rediff', ' - India Today', ' - Deccan Herald',
                           ' - Tribune India', ' - Economic Times',
                           ' - Livemint', ' - Moneycontrol', ' - Sify',
                           ' | The Hindu', ' | Times of India', ' | NDTV',
                           ' - Hindustan Times', ' News']:
                title = title.replace(suffix, '')

    author = meta.author if meta and meta.author else ''
    date = meta.date if meta and meta.date else None

    if not date:
        m = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", url)
        if m:
            date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    return {
        "title": title,
        "author": author,
        "date": date,
        "body_text": body,
    }


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE) as f:
            return json.load(f)
    return {"processed_urls": [], "domain_index": 0, "cdx_urls": {}}


def save_state(state):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)


def main():
    state = load_state()
    processed_set = set(state.get("processed_urls", []))

    session = get_session()
    total_added = 0
    total_skipped = 0
    total_errors = 0

    # First pass: collect all CDX URLs for all domains
    all_cdx_entries = []
    cdx_urls = state.get("cdx_urls", {})

    for site in DOMAINS:
        domain = site["domain"]
        slug = site["slug"]

        if domain in cdx_urls:
            logger.info(f"Using cached CDX for {domain}: {len(cdx_urls[domain])} URLs")
            for entry in cdx_urls[domain]:
                all_cdx_entries.append((entry[0], entry[1], slug))
            continue

        logger.info(f"Querying CDX for {domain}...")
        cdx_url = (
            f"{CDX_BASE}?url={domain}/*"
            f"&from=20090101&to=20091231"
            f"&output=json&fl=timestamp,original,statuscode,mimetype"
            f"&filter=statuscode:200&filter=mimetype:text/html"
            f"&limit=300&collapse=urlkey"
        )

        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(cdx_url, timeout=120)
            if resp.status_code != 200:
                logger.warning(f"CDX returned {resp.status_code} for {domain}")
                continue
            data = resp.json()
            if len(data) < 2:
                logger.info(f"No results for {domain}")
                cdx_urls[domain] = []
                continue
            entries = data[1:]
            cdx_urls[domain] = entries
            logger.info(f"  Got {len(entries)} URLs from CDX for {domain}")
        except Exception as e:
            logger.error(f"CDX error for {domain}: {e}")
            cdx_urls[domain] = []
            continue

        for entry in entries:
            if len(entry) >= 2:
                all_cdx_entries.append((entry[0], entry[1], slug))

    state["cdx_urls"] = cdx_urls
    save_state(state)

    logger.info(f"\nTotal CDX entries collected: {len(all_cdx_entries)}")

    # Filter for article URLs
    article_entries = []
    for timestamp, original_url, slug in all_cdx_entries:
        if original_url in processed_set:
            continue
        if is_article_url(original_url):
            article_entries.append((timestamp, original_url, slug))

    logger.info(f"Article-like URLs after filtering: {len(article_entries)}")

    # Deduplicate by original URL
    seen_urls = set()
    unique_entries = []
    for timestamp, original_url, slug in article_entries:
        if original_url not in seen_urls:
            seen_urls.add(original_url)
            unique_entries.append((timestamp, original_url, slug))

    logger.info(f"Unique article URLs: {len(unique_entries)}")

    # Process each article
    for i, (timestamp, original_url, slug) in enumerate(unique_entries):
        if original_url in processed_set:
            continue

        wb_url = f"https://web.archive.org/web/{timestamp}id_/{original_url}"

        time.sleep(RATE_LIMIT)
        resp = fetch_with_retry(session, wb_url)
        if not resp:
            total_errors += 1
            processed_set.add(original_url)
            if i % 50 == 0 and i > 0:
                logger.info(f"Progress: {i}/{len(unique_entries)} | Added: {total_added} | Errors: {total_errors}")
            continue

        article = extract_article(resp.text, original_url)
        if not article:
            total_skipped += 1
            processed_set.add(original_url)
            continue

        date_str = article.get("date") or f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"

        article_dict = {
            'canonical_url': original_url,
            'title': article.get("title", ""),
            'body_text': article.get("body_text", ""),
            'published_date': date_str,
            'outlet_slug': slug,
            'source_type': 'wayback',
            'author': article.get("author", ""),
        }

        enqueue_to_shard(article_dict, SHARD_ID)
        total_added += 1
        processed_set.add(original_url)

        if total_added % 25 == 0:
            title = article.get("title", "untitled")[:60]
            logger.info(f"[{total_added} added] {date_str} | {slug} | {title}")

        # Save state periodically
        if total_added % 50 == 0:
            state["processed_urls"] = list(processed_set)
            save_state(state)

        gc.collect()

    # Final save
    state["processed_urls"] = list(processed_set)
    save_state(state)

    logger.info(f"\n{'='*60}")
    logger.info(f"2009 CDX SCRAPE COMPLETE")
    logger.info(f"{'='*60}")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped (too short): {total_skipped}")
    logger.info(f"Total errors: {total_errors}")
    logger.info(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to queue: {total}")
