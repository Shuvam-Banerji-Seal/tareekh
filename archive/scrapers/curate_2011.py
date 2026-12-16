"""Curate 2011 Indian news articles via Wayback Machine CDX API - Part 3.

Focus on The Hindu date-based URLs, NDTV different categories, and more.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import logging
import re
import gc
import sqlite3

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2011.log", mode='a'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

CDX_API = "https://web.archive.org/cdx/search/cdx"
WAYBACK_FETCH = "https://web.archive.org/web/{timestamp}id_/{url}"
RATE_LIMIT = 3
MAX_RETRIES = 3
DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"

# Additional CDX queries - different URL patterns
CDX_QUERIES = [
    # The Hindu date-based URLs (2011/month/day/...)
    {"url": "www.thehindu.com/2011/01/*", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2011/02/*", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2011/03/*", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2011/04/*", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2011/05/*", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2011/06/*", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2011/07/*", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2011/08/*", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2011/09/*", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2011/10/*", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2011/11/*", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/2011/12/*", "limit": 100, "slug": "the_hindu"},

    # NDTV different article categories
    {"url": "www.ndtv.com/article/india-news/*", "limit": 100, "slug": "ndtv"},
    {"url": "www.ndtv.com/article/top-stories/*", "limit": 100, "slug": "ndtv"},
    {"url": "www.ndtv.com/article/cities/*", "limit": 100, "slug": "ndtv"},
    {"url": "www.ndtv.com/article/education/*", "limit": 100, "slug": "ndtv"},
    {"url": "www.ndtv.com/article/health/*", "limit": 100, "slug": "ndtv"},
    {"url": "www.ndtv.com/article/auto/*", "limit": 100, "slug": "ndtv"},
    {"url": "www.ndtv.com/article/food/*", "limit": 100, "slug": "ndtv"},
    {"url": "www.ndtv.com/article/travel/*", "limit": 100, "slug": "ndtv"},
    {"url": "www.ndtv.com/article/people/*", "limit": 100, "slug": "ndtv"},

    # Indian Express more categories
    {"url": "www.indianexpress.com/news/indian-express/*", "limit": 100, "slug": "indian_express"},
    {"url": "www.indianexpress.com/opinion/*", "limit": 100, "slug": "indian_express"},
    {"url": "www.indianexpress.com/technology/*", "limit": 100, "slug": "indian_express"},

    # Times of India
    {"url": "articles.timesofindia.indiatimes.com/*", "limit": 100, "slug": "toi"},

    # Hindustan Times
    {"url": "www.hindustantimes.com/*", "limit": 100, "slug": "hindustan_times"},

    # Economic Times
    {"url": "economictimes.indiatimes.com/news/*", "limit": 100, "slug": "economic_times"},

    # Sify
    {"url": "www.sify.com/*", "limit": 100, "slug": "sify"},

    # Mid-Day
    {"url": "www.mid-day.com/*", "limit": 100, "slug": "mid_day"},

    # The Telegraph
    {"url": "www.telegraphindia.com/*", "limit": 100, "slug": "the_telegraph"},

    # The New Indian Express
    {"url": "www.newindianexpress.com/*", "limit": 100, "slug": "new_indian_express"},
]

SKIP_PATTERNS = re.compile(
    r'\.(css|js|gif|jpg|jpeg|png|ico|xml|rss|feed)$|'
    r'/(?:tag|category|author|search|login|register|subscribe|contact|'
    r'about|privacy|terms|advertise|sitemap|static|assets|wp-content|'
    r'wp-includes|theme|plugins|uploads|media)/',
    re.IGNORECASE
)


def get_existing_urls():
    """Get set of URLs already in DB for 2011."""
    try:
        conn = sqlite3.connect(DB_PATH, timeout=10)
        rows = conn.execute(
            "SELECT canonical_url FROM articles WHERE published_date LIKE '2011%'"
        ).fetchall()
        conn.close()
        return {r[0] for r in rows}
    except Exception as e:
        logger.debug(f"Error getting existing URLs: {e}")
        return set()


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
        "from": "20110101",
        "to": "20111231",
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

    logger.info("Loading existing 2011 URLs from DB...")
    existing_urls = get_existing_urls()
    logger.info(f"Found {len(existing_urls)} existing 2011 articles")

    session = requests.Session()
    session.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Research; contact: research@example.com)"
    })

    total_added = 0
    total_skipped = 0
    total_errors = 0
    total_dupes = 0
    seen_urls = set()

    logger.info("=" * 60)
    logger.info("Starting 2011 Indian news collection (Part 3)")
    logger.info("Focus: The Hindu monthly, NDTV categories, TOI, HT, etc.")
    logger.info("=" * 60)

    for query in CDX_QUERIES:
        slug = query["slug"]
        logger.info(f"\nQuerying: {slug} ({query['url']})")

        time.sleep(RATE_LIMIT)

        snapshots = query_cdx(session, query)
        if not snapshots:
            logger.info(f"  No snapshots found")
            continue

        logger.info(f"  Found {len(snapshots)} snapshots")
        domain_added = 0

        for timestamp, original_url in snapshots:
            if original_url in seen_urls or original_url in existing_urls:
                total_dupes += 1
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
                pub_date = "2011-06-15"

            article = {
                'canonical_url': original_url,
                'title': data.get("title", "") or "",
                'body_text': data.get("body_text", ""),
                'published_date': pub_date,
                'outlet_slug': slug,
                'source_type': 'wayback',
                'author': data.get("author", "") or "",
            }

            enqueue_to_shard(article, 15)
            domain_added += 1
            total_added += 1

            if total_added % 5 == 0:
                logger.info(f"  Progress: {total_added} new articles added")

            del resp
            gc.collect()

        logger.info(f"  {slug}: +{domain_added} articles")

    logger.info("\n" + "=" * 60)
    logger.info("2011 COLLECTION PART 3 COMPLETE")
    logger.info("=" * 60)
    logger.info(f"Total new articles added: {total_added}")
    logger.info(f"Total skipped (short/no content): {total_skipped}")
    logger.info(f"Total errors: {total_errors}")
    logger.info(f"Total duplicates skipped: {total_dupes}")
    logger.info("=" * 60)

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal new articles added: {total}")
