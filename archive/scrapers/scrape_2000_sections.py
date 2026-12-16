"""Targeted section crawler for 2000 articles.

Focuses on section pages (news, india, world, business, sports) 
with more specific dates. Follows links 2 levels deep.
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
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from datetime import date, timedelta
from urllib.parse import urljoin, urlparse
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("scrape_2000_sections.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 4
MIN_BODY_LEN = 100
FETCH_DELAY = 2
NAV_DELAY = 2
MAX_WORKERS = 5

write_lock = Lock()
stats_lock = Lock()
stats = {"added": 0, "errors": 0, "pages_crawled": 0, "links_found": 0}


def get_session():
    s = requests.Session()
    s.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Media Analysis Project)",
    })
    return s


def get_existing_urls():
    urls = set()
    try:
        conn = sqlite3.connect('/home/shuvam/codes/indian_news/data/news.db', timeout=60)
        rows = conn.execute(
            "SELECT canonical_url FROM articles WHERE published_date >= '2000-01-01' AND published_date <= '2000-12-31'"
        ).fetchall()
        for row in rows:
            if row[0]:
                urls.add(row[0])
        conn.close()
        logger.info(f"Loaded {len(urls)} existing 2000 URLs")
    except Exception as e:
        logger.warning(f"Could not load existing URLs: {e}")
    return urls


KNOWN_DOMAINS = [
    "rediff.com", "thehindu.com", "tribuneindia.com",
    "telegraphindia.com", "tehelka.com", "timesofindia.indiatimes.com",
    "hindustantimes.com", "ndtv.com", "outlookindia.com",
    "deccanherald.com", "indianexpress.com", "thestatesman.net",
    "sify.com", "dnaindia.com", "moneycontrol.com",
    "economictimes.indiatimes.com", "livemint.com",
    "firstpost.com", "oneindia.com", "dailypioneer.com",
    "indiatoday.in", "frontline.thehindu.com"
]


def is_known_domain(url):
    return any(d in url.lower() for d in KNOWN_DOMAINS)


def get_slug_from_url(url):
    url_lower = url.lower()
    if "rediff.com" in url_lower: return "rediff"
    if "thehindu.com" in url_lower and "frontline" not in url_lower: return "the_hindu"
    if "tribuneindia.com" in url_lower: return "the_tribune"
    if "telegraphindia.com" in url_lower: return "the_telegraph"
    if "tehelka.com" in url_lower: return "tehelka"
    if "timesofindia.indiatimes.com" in url_lower: return "toi"
    if "hindustantimes.com" in url_lower: return "hindustan_times"
    if "ndtv.com" in url_lower: return "ndtv"
    if "outlookindia.com" in url_lower: return "outlook"
    if "deccanherald.com" in url_lower: return "deccan_herald"
    if "indianexpress.com" in url_lower: return "indian_express"
    if "thestatesman.net" in url_lower: return "the_statesman"
    if "sify.com" in url_lower: return "sify"
    if "dnaindia.com" in url_lower: return "dna"
    if "moneycontrol.com" in url_lower: return "moneycontrol"
    if "economictimes" in url_lower: return "economic_times"
    if "livemint.com" in url_lower: return "livemint"
    if "firstpost.com" in url_lower: return "firstpost"
    if "oneindia.com" in url_lower: return "oneindia"
    if "dailypioneer.com" in url_lower: return "dailypioneer"
    if "indiatoday.in" in url_lower: return "india_today"
    if "frontline.thehindu.com" in url_lower: return "frontline"
    return "unknown"


def fetch_page(session, url, timeout=60):
    time.sleep(NAV_DELAY)
    try:
        resp = session.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code == 200:
            return resp.text, resp.url
    except:
        pass
    return None, None


def extract_links(html):
    links = set()
    for m in re.finditer(r'href=["\']([^"\']+)["\']', html, re.IGNORECASE):
        href = m.group(1)
        skip = ["javascript:", "mailto:", "#", ".css", ".js", ".jpg", ".png",
                ".gif", ".ico", ".xml", ".txt", "archive.org/_static",
                "web-static.archive.org", "support.archive.org"]
        if any(s in href.lower() for s in skip):
            continue
        wb_match = re.search(r'/web/\d+(?:id_)?/(https?://[^\s"\'<>]+)', href)
        if wb_match:
            original_url = wb_match.group(1)
        elif href.startswith("http") and is_known_domain(href):
            original_url = href
        else:
            continue
        original_url = re.sub(r':80(?=/|$)', '', original_url)
        path = urlparse(original_url).path.lower()
        if any(p in path for p in ["/index.html", "/sitemap", "/about", "/contact",
                                    "/privacy", "/terms", "/rss", "/feed", "/login",
                                    "/subscribe", "/ads/", "/gallery/", "/video/",
                                    "/podcast/", "/photo/", "/print/", ".css", ".js"]):
            continue
        if path.count("/") < 2:
            continue
        links.add(original_url)
    return links


def extract_article_content(session, wb_url, original_url, slug):
    try:
        time.sleep(FETCH_DELAY)
        resp = session.get(wb_url, timeout=45, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                   include_links=False, url=original_url)
        if not body or len(body) < MIN_BODY_LEN:
            return None
        meta = extract_metadata(html, default_url=original_url)
        title = ""
        if meta and meta.title:
            title = meta.title
        if not title:
            m = re.search(r'<title[^>]*>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
            if m:
                title = m.group(1).strip()[:200]
        author = ""
        if meta and meta.author:
            author = meta.author
        date_str = None
        if meta and meta.date:
            date_str = meta.date
        if not date_str:
            m = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", original_url)
            if m:
                date_str = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        ts_match = re.search(r'/web/(\d{14})', resp.url)
        ts = ts_match.group(1) if ts_match else "20000101000000"
        if not date_str:
            date_str = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
        if date_str and not date_str.startswith("2000"):
            return None
        article_data = {
            "canonical_url": original_url,
            "title": title,
            "body_text": body,
            "published_date": date_str,
            "outlet_slug": slug,
            "source_type": "wayback",
            "author": author,
        }
        with write_lock:
            enqueue_to_shard(article_data, SHARD_ID)
        with stats_lock:
            stats["added"] += 1
            if stats["added"] % 25 == 0:
                logger.info(f"  [TOTAL {stats['added']}] {date_str}: {title[:60]}")
        return article_data
    except Exception as e:
        with stats_lock:
            stats["errors"] += 1
        return None


def generate_entries():
    """Generate massive list of section page entry points."""
    entries = []

    # Generate dates: every 2 days of 2000
    d = date(2000, 1, 1)
    end = date(2000, 12, 31)
    dates = []
    while d <= end:
        dates.append(d.strftime("%Y%m%d"))
        d += timedelta(days=2)

    # Rediff sections
    for ts in dates:
        for section in ["news", "cricket", "business", "movies", "sports", "money",
                        "interview", "special", "election", "tech"]:
            entries.append(f"http://web.archive.org/web/{ts}/http://www.rediff.com:80/{section}/")

    # The Hindu sections
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.thehindu.com:80/")
        for section in ["news", "sports", "business", "sci-tech", "opinion", "features"]:
            entries.append(f"http://web.archive.org/web/{ts}/http://www.thehindu.com:80/{section}/")

    # Tribune sections
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.tribuneindia.com:80/")
        for section in ["nation", "world", "business", "sports", "edit", "opinion"]:
            entries.append(f"http://web.archive.org/web/{ts}/http://www.tribuneindia.com:80/{section}.htm")

    # Telegraph sections
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.telegraphindia.com:80/")
        for section in ["national", "international", "business", "sports", "edit"]:
            entries.append(f"http://web.archive.org/web/{ts}/http://www.telegraphindia.com:80/{section}.htm")

    # TOI sections
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://timesofindia.indiatimes.com:80/")
        for section in ["news", "india", "world", "business", "sports", "cricket"]:
            entries.append(f"http://web.archive.org/web/{ts}/http://timesofindia.indiatimes.com:80/{section}/")

    # HT sections
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.hindustantimes.com:80/")
        for section in ["news", "india", "world", "business", "sports"]:
            entries.append(f"http://web.archive.org/web/{ts}/http://www.hindustantimes.com:80/{section}/")

    # NDTV sections
    for ts in dates:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.ndtv.com:80/")
        for section in ["news", "india", "world", "business", "sports", "cricket"]:
            entries.append(f"http://web.archive.org/web/{ts}/http://www.ndtv.com:80/{section}/")

    # Outlook sections
    for ts in dates[::2]:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.outlookindia.com:80/")

    # Deccan Herald
    for ts in dates[::2]:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.deccanherald.com:80/")

    # Indian Express
    for ts in dates[::2]:
        entries.append(f"http://web.archive.org/web/{ts}/http://indianexpress.com:80/")

    # Statesman
    for ts in dates[::2]:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.thestatesman.net:80/")

    # Sify
    for ts in dates[::3]:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.sify.com:80/")

    # Tehelka
    for ts in dates[::3]:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.tehelka.com:80/")

    # Other domains
    for ts in dates[::4]:
        entries.append(f"http://web.archive.org/web/{ts}/http://www.dnaindia.com:80/")
        entries.append(f"http://web.archive.org/web/{ts}/http://economictimes.indiatimes.com:80/")
        entries.append(f"http://web.archive.org/web/{ts}/http://www.moneycontrol.com:80/")
        entries.append(f"http://web.archive.org/web/{ts}/http://www.indiatoday.in:80/")
        entries.append(f"http://web.archive.org/web/{ts}/http://www.livemint.com:80/")
        entries.append(f"http://web.archive.org/web/{ts}/http://frontline.thehindu.com:80/")

    return entries


def main():
    session = get_session()
    existing_urls = get_existing_urls()
    discovered_links = {}  # url -> (slug, ts)
    crawled_pages = set()

    # Generate and crawl entry pages
    entry_urls = generate_entries()
    logger.info(f"Generated {len(entry_urls)} entry point URLs")

    for entry_url in entry_urls:
        if entry_url in crawled_pages:
            continue
        crawled_pages.add(entry_url)

        html, final_url = fetch_page(session, entry_url)
        if not html:
            continue

        with stats_lock:
            stats["pages_crawled"] += 1

        links = extract_links(html)
        for link in links:
            if link not in existing_urls and link not in discovered_links:
                slug = get_slug_from_url(link)
                ts_match = re.search(r'/web/(\d{8})', entry_url)
                ts = ts_match.group(1) + "120000" if ts_match else "20000615120000"
                discovered_links[link] = (slug, ts)

        with stats_lock:
            stats["links_found"] += len(links)

        if stats["pages_crawled"] % 100 == 0:
            logger.info(f"  Crawled {stats['pages_crawled']} pages, {len(discovered_links)} unique links")

        if len(discovered_links) >= 6000:
            logger.info(f"  Reached 6000 links, stopping crawl")
            break

    logger.info(f"Crawl done: {len(discovered_links)} unique article links")

    # Fetch articles
    logger.info("=" * 60)
    logger.info("Fetching articles...")
    logger.info("=" * 60)

    articles = list(discovered_links.items())
    logger.info(f"  Processing {len(articles)} article URLs")

    def fetch_one(item):
        url, (slug, ts) = item
        wb_url = f"http://web.archive.org/web/{ts}id_/{url}"
        return extract_article_content(session, wb_url, url, slug)

    processed = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(fetch_one, item): item for item in articles}
        for f in as_completed(futures):
            f.result()
            processed += 1
            if processed % 200 == 0:
                logger.info(f"  Processed {processed}/{len(articles)}, added {stats['added']}")

    logger.info(f"\n{'='*60}")
    logger.info(f"FINAL: {stats['added']} added | Pages: {stats['pages_crawled']} | Links: {len(discovered_links)} | Errors: {stats['errors']}")
    logger.info(f"{'='*60}")

    return stats["added"]


if __name__ == "__main__":
    total = main()
    print(f"\n=== TOTAL ENQUEUED: {total} ===")
