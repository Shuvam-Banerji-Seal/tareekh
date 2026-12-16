"""2020 Indian news scraper with parallel WARC fetching.

Uses Common Crawl CDX API for URL discovery and concurrent WARC fetches
for speed. Filters for 2020 publication dates.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import re
import time
import json
import gzip
import logging
import gc
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

from db_queue import enqueue_to_shard

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

MIN_BODY = 200
SHARD_ID = 24
CC_DATA = "https://data.commoncrawl.org/"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
}


def create_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch_warc_record(filename, offset, length):
    """Fetch and decompress a single WARC record."""
    session = create_session()
    url = f"{CC_DATA}{filename}"
    headers = {"Range": f"bytes={offset}-{offset+length-1}"}
    try:
        resp = session.get(url, headers=headers, timeout=30)
        if resp.status_code not in (200, 206):
            return None
        decompressed = gzip.decompress(resp.content)
        text = decompressed.decode("utf-8", errors="replace")
        idx = text.find("\r\n\r\n")
        if idx == -1:
            idx = text.find("\n\n")
        if idx == -1:
            return None
        html = text[idx+4:]
        if html.startswith("HTTP/"):
            idx2 = html.find("\r\n\r\n")
            if idx2 == -1:
                idx2 = html.find("\n\n")
            if idx2 != -1:
                html = html[idx2+4:]
        return html
    except Exception:
        return None


def process_entry(entry):
    """Fetch WARC, extract article, return data if 2020."""
    url = entry["url"]
    filename = entry.get("filename", "")
    offset = int(entry.get("offset", 0))
    length = int(entry.get("length", 0))
    if not filename or not length:
        return None

    html = fetch_warc_record(filename, offset, length)
    if not html:
        return None

    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < MIN_BODY:
        return None

    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta and meta.title else None
    author = meta.author if meta and meta.author else None
    date = meta.date if meta and meta.date else None

    if not date:
        m = re.search(r"(\d{4})/(\d{2})/(\d{2})", url)
        if m:
            date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    if not date:
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", url)
        if m:
            date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    if not author:
        am = re.search(r'"author"\s*:\s*"?([^"<,]+)"?', html)
        if am:
            author = am.group(1).strip()
    if not date:
        dm = re.search(r'"datePublished"\s*:\s*"([^"]+)"', html)
        if dm:
            date = dm.group(1)[:10]

    if not date or not date.startswith("2020"):
        return None

    return {
        "canonical_url": url,
        "title": title or "",
        "body_text": body,
        "published_date": date,
        "author": author or "",
    }


# CDX queries: (crawl, url_prefix, slug, max_articles)
CDX_QUERIES = [
    # High-yield: The Hindu (no date in URL, need metadata check)
    ("CC-MAIN-2020-24", "www.thehindu.com/news/national/", "the_hindu", 80),
    ("CC-MAIN-2020-24", "www.thehindu.com/news/international/", "the_hindu", 50),
    ("CC-MAIN-2020-24", "www.thehindu.com/opinion/", "the_hindu", 30),
    ("CC-MAIN-2020-24", "www.thehindu.com/business/", "the_hindu", 30),
    ("CC-MAIN-2020-29", "www.thehindu.com/news/national/", "the_hindu", 80),
    ("CC-MAIN-2020-29", "www.thehindu.com/news/international/", "the_hindu", 50),
    ("CC-MAIN-2020-29", "www.thehindu.com/opinion/", "the_hindu", 30),
    ("CC-MAIN-2020-45", "www.thehindu.com/news/national/", "the_hindu", 80),
    ("CC-MAIN-2020-45", "www.thehindu.com/news/international/", "the_hindu", 50),
    ("CC-MAIN-2020-34", "www.thehindu.com/news/national/", "the_hindu", 80),
    ("CC-MAIN-2020-50", "www.thehindu.com/news/national/", "the_hindu", 80),
    # NDTV
    ("CC-MAIN-2020-24", "www.ndtv.com/india-news/", "ndtv", 80),
    ("CC-MAIN-2020-24", "www.ndtv.com/world-news/", "ndtv", 40),
    ("CC-MAIN-2020-29", "www.ndtv.com/india-news/", "ndtv", 80),
    ("CC-MAIN-2020-29", "www.ndtv.com/world-news/", "ndtv", 40),
    ("CC-MAIN-2020-45", "www.ndtv.com/india-news/", "ndtv", 80),
    ("CC-MAIN-2020-34", "www.ndtv.com/india-news/", "ndtv", 80),
    ("CC-MAIN-2020-50", "www.ndtv.com/india-news/", "ndtv", 80),
    # Indian Express
    ("CC-MAIN-2020-24", "indianexpress.com/article/india/", "indian_express", 80),
    ("CC-MAIN-2020-24", "indianexpress.com/article/world/", "indian_express", 40),
    ("CC-MAIN-2020-29", "indianexpress.com/article/india/", "indian_express", 80),
    ("CC-MAIN-2020-45", "indianexpress.com/article/india/", "indian_express", 80),
    ("CC-MAIN-2020-34", "indianexpress.com/article/india/", "indian_express", 80),
    ("CC-MAIN-2020-50", "indianexpress.com/article/india/", "indian_express", 80),
    # TOI
    ("CC-MAIN-2020-24", "timesofindia.indiatimes.com/india/", "toi", 80),
    ("CC-MAIN-2020-24", "timesofindia.indiatimes.com/world/", "toi", 40),
    ("CC-MAIN-2020-29", "timesofindia.indiatimes.com/india/", "toi", 80),
    ("CC-MAIN-2020-45", "timesofindia.indiatimes.com/india/", "toi", 80),
    ("CC-MAIN-2020-34", "timesofindia.indiatimes.com/india/", "toi", 80),
    ("CC-MAIN-2020-50", "timesofindia.indiatimes.com/india/", "toi", 80),
    # HT
    ("CC-MAIN-2020-24", "www.hindustantimes.com/india-news/", "hindustan_times", 50),
    ("CC-MAIN-2020-24", "www.hindustantimes.com/world-news/", "hindustan_times", 30),
    ("CC-MAIN-2020-29", "www.hindustantimes.com/india-news/", "hindustan_times", 50),
    ("CC-MAIN-2020-45", "www.hindustantimes.com/india-news/", "hindustan_times", 50),
    # Firstpost
    ("CC-MAIN-2020-24", "www.firstpost.com/india/", "firstpost", 40),
    ("CC-MAIN-2020-24", "www.firstpost.com/world/", "firstpost", 30),
    ("CC-MAIN-2020-29", "www.firstpost.com/india/", "firstpost", 40),
    # The Wire
    ("CC-MAIN-2020-24", "thewire.in/", "the_wire", 80),
    ("CC-MAIN-2020-29", "thewire.in/", "the_wire", 80),
    ("CC-MAIN-2020-45", "thewire.in/", "the_wire", 80),
    # Scroll
    ("CC-MAIN-2020-24", "scroll.in/", "scroll", 60),
    ("CC-MAIN-2020-29", "scroll.in/", "scroll", 60),
    ("CC-MAIN-2020-45", "scroll.in/", "scroll", 60),
    # The Print
    ("CC-MAIN-2020-24", "theprint.in/", "the_print", 60),
    ("CC-MAIN-2020-29", "theprint.in/", "the_print", 60),
    ("CC-MAIN-2020-45", "theprint.in/", "the_print", 60),
    # India Today
    ("CC-MAIN-2020-24", "www.indiatoday.in/", "india_today", 50),
    ("CC-MAIN-2020-29", "www.indiatoday.in/", "india_today", 50),
    # Economic Times
    ("CC-MAIN-2020-24", "economictimes.indiatimes.com/", "economic_times", 50),
    ("CC-MAIN-2020-29", "economictimes.indiatimes.com/", "economic_times", 50),
    # Livemint
    ("CC-MAIN-2020-24", "www.livemint.com/", "livemint", 40),
    ("CC-MAIN-2020-29", "www.livemint.com/", "livemint", 40),
    # Deccan Herald
    ("CC-MAIN-2020-24", "www.deccanherald.com/", "deccan_herald", 30),
    ("CC-MAIN-2020-29", "www.deccanherald.com/", "deccan_herald", 30),
    # Tribune
    ("CC-MAIN-2020-24", "www.tribuneindia.com/", "the_tribune", 30),
    # Outlook
    ("CC-MAIN-2020-24", "www.outlookindia.com/", "outlook", 30),
    # The Quint
    ("CC-MAIN-2020-24", "www.thequint.com/", "the_quint", 30),
    ("CC-MAIN-2020-29", "www.thequint.com/", "the_quint", 30),
    # Countercurrents (has /2020/ in URLs)
    ("CC-MAIN-2020-24", "www.countercurrents.org/", "countercurrents", 40),
    ("CC-MAIN-2020-29", "www.countercurrents.org/", "countercurrents", 40),
    # Newsclick
    ("CC-MAIN-2020-24", "www.newsclick.in/", "newsclick", 30),
    ("CC-MAIN-2020-29", "www.newsclick.in/", "newsclick", 30),
    # Newslaundry
    ("CC-MAIN-2020-24", "www.newslaundry.com/", "newslaundry", 25),
    ("CC-MAIN-2020-29", "www.newslaundry.com/", "newslaundry", 25),
    # Alt News
    ("CC-MAIN-2020-24", "www.altnews.in/", "alt_news", 20),
    # Caravan
    ("CC-MAIN-2020-24", "www.caravanmagazine.in/", "caravan", 20),
    # Others
    ("CC-MAIN-2020-24", "www.moneycontrol.com/", "moneycontrol", 30),
    ("CC-MAIN-2020-24", "www.telegraphindia.com/", "the_telegraph", 25),
    ("CC-MAIN-2020-24", "www.dnaindia.com/", "dna_india", 25),
    ("CC-MAIN-2020-24", "www.asianage.com/", "asian_age", 20),
    ("CC-MAIN-2020-24", "www.boomlive.in/", "boom_live", 20),
    ("CC-MAIN-2020-24", "www.thecitizen.in/", "the_citizen", 20),
    ("CC-MAIN-2020-24", "www.millenniumpost.in/", "millennium_post", 20),
    ("CC-MAIN-2020-24", "www.nationalheraldindia.com/", "national_herald", 20),
    ("CC-MAIN-2020-24", "www.deccanchronicle.com/", "deccan_chronicle", 20),
    ("CC-MAIN-2020-24", "www.freepressjournal.in/", "free_press_journal", 20),
    ("CC-MAIN-2020-24", "frontline.thehindu.com/", "frontline", 20),
    ("CC-MAIN-2020-24", "www.hansindia.com/", "hans_india", 30),
    ("CC-MAIN-2020-29", "www.hansindia.com/", "hans_india", 30),
    ("CC-MAIN-2020-24", "www.newindianexpress.com/", "new_indian_express", 30),
    ("CC-MAIN-2020-29", "www.newindianexpress.com/", "new_indian_express", 30),
    ("CC-MAIN-2020-24", "www.sabrangindia.in/", "sabrang", 15),
    ("CC-MAIN-2020-24", "www.epw.in/", "epw", 15),
]


def run_query(crawl, url_prefix, slug, max_articles, seen_urls):
    """Run CDX query and fetch 2020 articles in parallel."""
    session = create_session()
    cc_index = f"https://index.commoncrawl.org/{crawl}-index"
    cdx_url = (
        f"{cc_index}?url={url_prefix}*"
        f"&output=json&fl=url,filename,offset,length"
        f"&filter=status:200&filter=mimetype:text/html"
        f"&limit=500&collapse=urlkey"
    )
    try:
        resp = session.get(cdx_url, timeout=120)
        if resp.status_code != 200:
            return 0
        entries = []
        for line in resp.text.strip().split("\n"):
            if not line:
                continue
            try:
                e = json.loads(line)
                u = e.get("url", "")
                if u and u not in seen_urls and e.get("filename") and e.get("length"):
                    entries.append(e)
                    seen_urls.add(u)
            except json.JSONDecodeError:
                continue
    except Exception:
        return 0

    if not entries:
        return 0

    # Process entries in parallel (4 threads)
    new = 0
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(process_entry, e): e for e in entries[:max_articles*3]}
        for future in as_completed(futures):
            if new >= max_articles:
                break
            try:
                result = future.result()
                if result:
                    article = {
                        **result,
                        "outlet_slug": slug,
                        "source_type": "wayback",
                    }
                    enqueue_to_shard(article, SHARD_ID)
                    new += 1
            except Exception:
                pass

    return new


def main():
    grand_total = 0
    seen_urls = set()

    logger.info("=" * 60)
    logger.info("2020 SCRAPER - Parallel WARC Fetching")
    logger.info(f"Total queries: {len(CDX_QUERIES)}")
    logger.info("=" * 60)

    for i, (crawl, url_prefix, slug, max_a) in enumerate(CDX_QUERIES):
        if grand_total >= 2000:
            break
        new = run_query(crawl, url_prefix, slug, max_a, seen_urls)
        if new > 0:
            logger.info(f"[{i+1}/{len(CDX_QUERIES)}] {crawl}/{url_prefix}: +{new}")
        grand_total += new
        gc.collect()

    logger.info("\n" + "=" * 60)
    logger.info(f"GRAND TOTAL: {grand_total} articles enqueued to shard {SHARD_ID}")
    logger.info("=" * 60)
    return grand_total


if __name__ == "__main__":
    total = main()
    print(f"\nTOTAL ARTICLES ADDED: {total}")
