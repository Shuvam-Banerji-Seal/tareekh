"""Curate more 2002 articles - batch 3.

Focuses on finding more articles from outlets with fewer results.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import logging
import re
import gc

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2002.log", mode='a'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

CDX_API = "https://web.archive.org/cdx/search/cdx"
WAYBACK_FETCH = "https://web.archive.org/web/{timestamp}id_/{url}"
RATE_LIMIT = 5
MAX_RETRIES = 3

# Batch 3 - More targeted queries
CDX_QUERIES = [
    # More The Hindu
    {"url": "www.thehindu.com/2002/01/*", "year": "2002", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2002/02/*", "year": "2002", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2002/03/*", "year": "2002", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2002/04/*", "year": "2002", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2002/05/*", "year": "2002", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2002/06/*", "year": "2002", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2002/07/*", "year": "2002", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2002/08/*", "year": "2002", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2002/09/*", "year": "2002", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2002/10/*", "year": "2002", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2002/11/*", "year": "2002", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2002/12/*", "year": "2002", "limit": 100, "slug": "the_hindu"},
    # More Rediff
    {"url": "www.rediff.com/news/2002/jan/*", "year": "2002", "limit": 100, "slug": "rediff"},
    {"url": "www.rediff.com/news/2002/feb/*", "year": "2002", "limit": 100, "slug": "rediff"},
    {"url": "www.rediff.com/news/2002/mar/*", "year": "2002", "limit": 100, "slug": "rediff"},
    {"url": "www.rediff.com/news/2002/apr/*", "year": "2002", "limit": 100, "slug": "rediff"},
    {"url": "www.rediff.com/news/2002/may/*", "year": "2002", "limit": 100, "slug": "rediff"},
    {"url": "www.rediff.com/news/2002/jun/*", "year": "2002", "limit": 100, "slug": "rediff"},
    {"url": "www.rediff.com/news/2002/jul/*", "year": "2002", "limit": 100, "slug": "rediff"},
    {"url": "www.rediff.com/news/2002/aug/*", "year": "2002", "limit": 100, "slug": "rediff"},
    {"url": "www.rediff.com/news/2002/sep/*", "year": "2002", "limit": 100, "slug": "rediff"},
    {"url": "www.rediff.com/news/2002/oct/*", "year": "2002", "limit": 100, "slug": "rediff"},
    {"url": "www.rediff.com/news/2002/nov/*", "year": "2002", "limit": 100, "slug": "rediff"},
    {"url": "www.rediff.com/news/2002/dec/*", "year": "2002", "limit": 100, "slug": "rediff"},
    # TOI - try without www
    {"url": "timesofindia.indiatimes.com/*", "year": "2002", "limit": 200, "slug": "toi"},
    # Indian Express
    {"url": "www.indianexpress.com/*", "year": "2002", "limit": 200, "slug": "indian_express"},
    # NDTV
    {"url": "www.ndtv.com/*", "year": "2002", "limit": 200, "slug": "ndtv"},
    # Hindustan Times
    {"url": "www.hindustantimes.com/*", "year": "2002", "limit": 200, "slug": "hindustan_times"},
    # Outlook
    {"url": "www.outlookindia.com/*", "year": "2002", "limit": 200, "slug": "outlook"},
    # Frontline
    {"url": "www.frontline.in/*", "year": "2002", "limit": 200, "slug": "frontline"},
]

SKIP_PATTERNS = re.compile(
    r'\.(css|js|gif|jpg|jpeg|png|ico|xml|rss|feed)$|'
    r'/(?:tag|category|author|search|login|register|subscribe|contact|'
    r'about|privacy|terms|advertise|sitemap|static|assets|wp-content|'
    r'wp-includes|theme|plugins|uploads|media)/',
    re.IGNORECASE
)


def fetch_with_backoff(session, url, max_retries=MAX_RETRIES):
    for attempt in range(max_retries):
        try:
            resp = session.get(url, timeout=45)
            if resp.status_code == 200:
                return resp
            elif resp.status_code in (429, 503):
                wait = 2 ** (attempt + 2) + 3
                logger.warning(f"Rate limited ({resp.status_code}), waiting {wait}s")
                time.sleep(wait)
            else:
                return None
        except Exception as e:
            wait = 2 ** attempt + 2
            logger.debug(f"Fetch error attempt {attempt+1}: {e}")
            time.sleep(wait)
    return None


def query_cdx(session, query):
    params = {
        "url": query["url"],
        "output": "json",
        "from": f"{query['year']}0101",
        "to": f"{query['year']}1231",
        "filter": "statuscode:200",
        "limit": query["limit"],
        "fl": "timestamp,original,statuscode",
        "collapse": "urlkey:40",
    }
    try:
        resp = session.get(CDX_API, params=params, timeout=90)
        if resp.status_code != 200:
            logger.debug(f"CDX returned {resp.status_code}")
            return []

        data = resp.json()
        if not data or len(data) < 2:
            return []

        results = []
        for row in data[1:]:
            if len(row) >= 2:
                timestamp, original = row[0], row[1]
                if not SKIP_PATTERNS.search(original):
                    results.append((timestamp, original))
        return results

    except Exception as e:
        logger.debug(f"CDX error: {e}")
        return []


def extract_article(html, url):
    try:
        from trafilatura import extract as trafilatura_extract
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                   include_links=False, url=url)
        if not body or len(body) < 100:
            return None

        title = None
        author = None
        date = None

        from bs4 import BeautifulSoup
        try:
            soup = BeautifulSoup(html, "lxml")
            og = soup.find("meta", property="og:title")
            if og and og.get("content"):
                title = og["content"].strip()
            if not title:
                h1 = soup.find("h1")
                if h1:
                    title = h1.get_text(strip=True)

            for meta_name in ["author", "article:author"]:
                meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
                if meta and meta.get("content"):
                    author = meta["content"].strip()
                    break

            for meta_name in ["article:published_time", "datePublished", "date"]:
                meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
                if meta and meta.get("content"):
                    date = meta["content"][:10]
                    break
        except:
            pass

        return {
            "title": title,
            "author": author,
            "published_date": date,
            "body_text": body,
        }
    except Exception as e:
        logger.debug(f"Extraction error: {e}")
        return None


def main():
    from db_queue import enqueue_to_shard

    session = requests.Session()
    session.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Research; contact: research@example.com)"
    })

    total_added = 0
    total_skipped = 0
    total_errors = 0
    seen_urls = set()

    logger.info("=" * 60)
    logger.info("Starting additional 2002 collection (CDX batch 3)")
    logger.info("=" * 60)

    for query in CDX_QUERIES:
        slug = query["slug"]
        logger.info(f"\n--- {slug} ({query['url']}) ---")

        time.sleep(RATE_LIMIT)

        snapshots = query_cdx(session, query)
        if not snapshots:
            logger.info(f"  No snapshots found")
            continue

        logger.info(f"  Found {len(snapshots)} snapshots")
        domain_added = 0

        for timestamp, original_url in snapshots:
            if original_url in seen_urls:
                continue
            seen_urls.add(original_url)

            time.sleep(RATE_LIMIT)

            archive_url = WAYBACK_FETCH.format(timestamp=timestamp, url=original_url)

            resp = fetch_with_backoff(session, archive_url)
            if not resp:
                total_errors += 1
                continue

            data = extract_article(resp.text, original_url)
            if not data:
                total_skipped += 1
                del resp
                gc.collect()
                continue

            pub_date = data.get("published_date", "")
            if not pub_date and timestamp and len(timestamp) >= 8:
                pub_date = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"
            elif not pub_date:
                pub_date = "2002-06-15"

            article = {
                'canonical_url': original_url,
                'title': data.get("title", "") or "",
                'body_text': data.get("body_text", ""),
                'published_date': pub_date,
                'outlet_slug': slug,
                'source_type': 'wayback',
                'author': data.get("author", "") or "",
            }

            enqueue_to_shard(article, 6)
            domain_added += 1
            total_added += 1

            if total_added % 5 == 0:
                logger.info(f"  Progress: {total_added} articles added")

            del resp
            gc.collect()

        logger.info(f"  {slug}: +{domain_added} articles")

    logger.info("\n" + "=" * 60)
    logger.info("BATCH 3 COLLECTION COMPLETE")
    logger.info("=" * 60)
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped: {total_skipped}")
    logger.info(f"Total errors: {total_errors}")
    logger.info("=" * 60)

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added: {total}")
