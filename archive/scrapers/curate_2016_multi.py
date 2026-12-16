"""Process NDTV 2016 sitemap URLs from multiple months."""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import time
import logging
import re
import gc
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2016.log", mode='a'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

RATE_LIMIT = 2
SHARD_ID = 20

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
}

URL_FILES = [
    "ndtv_sep_2016_urls.txt",
    "ndtv_jan_2016_urls.txt",
    "ndtv_jul_2016_urls.txt",
]


def fetch_ndtv_article(url):
    """Fetch an NDTV article and extract content."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        if not html or len(html) < 500:
            return None

        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                   include_links=False, url=url)
        if not body or len(body) < 100:
            return None

        meta = extract_metadata(html, default_url=url)

        date_str = None
        if meta and meta.date:
            date_str = meta.date[:10]

        if not date_str:
            m = re.search(r'(?:This Article is From|Published on|Published:)\s*(\w+ \d+, \d{4})', html)
            if m:
                try:
                    from datetime import datetime
                    parsed = datetime.strptime(m.group(1), '%b %d, %Y')
                    date_str = parsed.strftime('%Y-%m-%d')
                except:
                    pass

        if not date_str:
            m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', html)
            if m:
                date_str = m.group(1)[:10]

        title = None
        if meta and meta.title:
            title = meta.title
        if not title:
            m = re.search(r'<title[^>]*>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
            if m:
                title = m.group(1).strip()
                title = re.sub(r'\s*-\s*NDTV.*$', '', title)

        author = meta.author if meta and meta.author else None

        return {
            "title": title,
            "body_text": body,
            "author": author,
            "date": date_str,
            "url": url,
        }
    except Exception as e:
        return None


def run():
    """Main scraping loop."""
    total_added = 0
    total_checked = 0

    all_urls = []
    for url_file in URL_FILES:
        try:
            with open(url_file) as f:
                urls = [line.strip() for line in f if line.strip()]
            all_urls.extend(urls)
            logger.info(f"Loaded {len(urls)} URLs from {url_file}")
        except FileNotFoundError:
            logger.warning(f"File not found: {url_file}")

    logger.info(f"Total URLs to process: {len(all_urls)}")

    for url in all_urls:
        time.sleep(RATE_LIMIT)
        total_checked += 1

        result = fetch_ndtv_article(url)
        if not result:
            continue

        date_str = result.get("date", "")
        if not date_str or not date_str.startswith("2016"):
            continue

        article = {
            "canonical_url": result["url"],
            "title": result.get("title", "") or "Untitled",
            "body_text": result.get("body_text", ""),
            "published_date": date_str,
            "outlet_slug": "ndtv",
            "source_type": "wayback",
            "author": result.get("author", ""),
            "article_type": "news",
            "language": "en",
        }

        enqueue_to_shard(article, SHARD_ID)
        total_added += 1
        title_str = (result.get('title') or 'untitled')[:60]
        logger.info(f"  [{total_added}] ndtv ({date_str}): {title_str}")

        if total_checked % 50 == 0:
            logger.info(f"  Progress: checked {total_checked}, added {total_added}")

        gc.collect()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_added} articles added from {total_checked} checked")
    return total_added


if __name__ == "__main__":
    total = run()
    print(f"\nTotal articles added: {total}")
