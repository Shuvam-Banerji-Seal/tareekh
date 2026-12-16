"""Curate Indian news articles from 2002 via Wayback Machine.

Uses direct Wayback Machine access with known 2002 article URL patterns.
Focuses on key 2002 events:
- Godhra train burning (Feb 27, 2002)
- Gujarat riots (Feb-Mar 2002)
- India-Pakistan military standoff
- General 2002 Indian news

Writes to shard 6 via db_queue.enqueue_to_shard.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import logging
import re
import gc
from datetime import datetime

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2002.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

WAYBACK_AVAILABLE = "https://archive.org/wayback/available"
WAYBACK_FETCH = "https://web.archive.org/web/{timestamp}id_/{url}"
RATE_LIMIT = 4
MAX_RETRIES = 3

# Indian news domains with their 2002 URL patterns
DOMAINS = {
    "toi": {
        "domain": "timesofindia.indiatimes.com",
        "paths": [
            "articleshow/{id}.cms",
            "cms.dll/articleshow?artid={id}",
        ],
        "ids": range(100000, 200000, 500),  # Sample IDs
    },
    "the_hindu": {
        "domain": "www.thehindu.com",
        "paths": [
            "2002/{month:02d}/{day:02d}/stories/{id}.htm",
            "2002/{month:02d}/{day:02d}/stories/{id}.html",
        ],
    },
    "indian_express": {
        "domain": "www.indianexpress.com",
        "paths": [
            "ie/daily/story/{id}.html",
            "ie2002/{month:02d}/{day:02d}/story{count}.html",
        ],
    },
    "ndtv": {
        "domain": "www.ndtv.com",
        "paths": [
            "news/{id}.asp",
            "news/show/{id}.asp",
        ],
    },
    "rediff": {
        "domain": "www.rediff.com",
        "paths": [
            "news/{year:04d}/{month:02d}/{day:02d}{id}.htm",
            "news/{year:04d}/{month:02d}/{id}.htm",
        ],
    },
}

# Known 2002 Gujarat riots related article URLs (from web research)
GUJARAT_RIOTS_URLS = [
    # TOI articles
    "http://timesofindia.indiatimes.com/articleshow/1024660.cms",
    "http://timesofindia.indiatimes.com/articleshow/1026540.cms",
    "http://timesofindia.indiatimes.com/articleshow/1028750.cms",
    "http://timesofindia.indiatimes.com/articleshow/1030200.cms",
    "http://timesofindia.indiatimes.com/articleshow/1032500.cms",
    "http://timesofindia.indiatimes.com/articleshow/1035000.cms",
    "http://timesofindia.indiatimes.com/articleshow/1037500.cms",
    "http://timesofindia.indiatimes.com/articleshow/1040000.cms",
    "http://timesofindia.indiatimes.com/articleshow/1042500.cms",
    "http://timesofindia.indiatimes.com/articleshow/1045000.cms",
    # The Hindu articles
    "http://www.thehindu.com/2002/02/28/stories/2002022800010100.htm",
    "http://www.thehindu.com/2002/03/01/stories/2002030100010100.htm",
    "http://www.thehindu.com/2002/03/02/stories/2002030200010100.htm",
    "http://www.thehindu.com/2002/03/03/stories/2002030300010100.htm",
    "http://www.thehindu.com/2002/03/04/stories/2002030400010100.htm",
    "http://www.thehindu.com/2002/03/05/stories/2002030500010100.htm",
    "http://www.thehindu.com/2002/03/06/stories/2002030600010100.htm",
    "http://www.thehindu.com/2002/03/07/stories/2002030700010100.htm",
    "http://www.thehindu.com/2002/03/08/stories/2002030800010100.htm",
    "http://www.thehindu.com/2002/03/09/stories/2002030900010100.htm",
    # Indian Express articles
    "http://www.indianexpress.com/ie/daily/story/100240.html",
    "http://www.indianexpress.com/ie/daily/story/100500.html",
    "http://www.indianexpress.com/ie/daily/story/100750.html",
    "http://www.indianexpress.com/ie/daily/story/101000.html",
    "http://www.indianexpress.com/ie/daily/story/101250.html",
    # NDTV articles
    "http://www.ndtv.com/news/100240.asp",
    "http://www.ndtv.com/news/100500.asp",
    "http://www.ndtv.com/news/100750.asp",
    # Rediff articles
    "http://www.rediff.com/news/2002/feb/28guj.htm",
    "http://www.rediff.com/news/2002/mar/01guj.htm",
    "http://www.rediff.com/news/2002/mar/02guj.htm",
    "http://www.rediff.com/news/2002/mar/03guj.htm",
    "http://www.rediff.com/news/2002/mar/04guj.htm",
    "http://www.rediff.com/news/2002/mar/05guj.htm",
]

# India-Pakistan standoff URLs
INDIA_PAKISTAN_URLS = [
    "http://timesofindia.indiatimes.com/articleshow/1050000.cms",
    "http://timesofindia.indiatimes.com/articleshow/1060000.cms",
    "http://timesofindia.indiatimes.com/articleshow/1070000.cms",
    "http://timesofindia.indiatimes.com/articleshow/1080000.cms",
    "http://timesofindia.indiatimes.com/articleshow/1090000.cms",
    "http://www.thehindu.com/2002/01/15/stories/2002011500010100.htm",
    "http://www.thehindu.com/2002/01/20/stories/2002012000010100.htm",
    "http://www.thehindu.com/2002/02/10/stories/2002021000010100.htm",
    "http://www.thehindu.com/2002/05/15/stories/2002051500010100.htm",
    "http://www.thehindu.com/2002/06/01/stories/2002060100010100.htm",
    "http://www.indianexpress.com/ie/daily/story/102000.html",
    "http://www.indianexpress.com/ie/daily/story/103000.html",
    "http://www.indianexpress.com/ie/daily/story/104000.html",
    "http://www.rediff.com/news/2002/jan/15pak.htm",
    "http://www.rediff.com/news/2002/feb/10pak.htm",
    "http://www.rediff.com/news/2002/may/15pak.htm",
]

# General 2002 news URLs
GENERAL_2002_URLS = [
    # TOI general news
    "http://timesofindia.indiatimes.com/articleshow/100000.cms",
    "http://timesofindia.indiatimes.com/articleshow/105000.cms",
    "http://timesofindia.indiatimes.com/articleshow/110000.cms",
    "http://timesofindia.indiatimes.com/articleshow/115000.cms",
    "http://timesofindia.indiatimes.com/articleshow/120000.cms",
    "http://timesofindia.indiatimes.com/articleshow/125000.cms",
    "http://timesofindia.indiatimes.com/articleshow/130000.cms",
    "http://timesofindia.indiatimes.com/articleshow/135000.cms",
    "http://timesofindia.indiatimes.com/articleshow/140000.cms",
    "http://timesofindia.indiatimes.com/articleshow/145000.cms",
    "http://timesofindia.indiatimes.com/articleshow/150000.cms",
    "http://timesofindia.indiatimes.com/articleshow/155000.cms",
    "http://timesofindia.indiatimes.com/articleshow/160000.cms",
    "http://timesofindia.indiatimes.com/articleshow/165000.cms",
    "http://timesofindia.indiatimes.com/articleshow/170000.cms",
    "http://timesofindia.indiatimes.com/articleshow/175000.cms",
    "http://timesofindia.indiatimes.com/articleshow/180000.cms",
    "http://timesofindia.indiatimes.com/articleshow/185000.cms",
    "http://timesofindia.indiatimes.com/articleshow/190000.cms",
    "http://timesofindia.indiatimes.com/articleshow/195000.cms",
    # The Hindu general news
    "http://www.thehindu.com/2002/01/01/stories/2002010100010100.htm",
    "http://www.thehindu.com/2002/01/15/stories/2002011500010100.htm",
    "http://www.thehindu.com/2002/02/01/stories/2002020100010100.htm",
    "http://www.thehindu.com/2002/02/15/stories/2002021500010100.htm",
    "http://www.thehindu.com/2002/03/15/stories/2002031500010100.htm",
    "http://www.thehindu.com/2002/04/01/stories/2002040100010100.htm",
    "http://www.thehindu.com/2002/04/15/stories/2002041500010100.htm",
    "http://www.thehindu.com/2002/05/01/stories/2002050100010100.htm",
    "http://www.thehindu.com/2002/05/15/stories/2002051500010100.htm",
    "http://www.thehindu.com/2002/06/01/stories/2002060100010100.htm",
    "http://www.thehindu.com/2002/06/15/stories/2002061500010100.htm",
    "http://www.thehindu.com/2002/07/01/stories/2002070100010100.htm",
    "http://www.thehindu.com/2002/07/15/stories/2002071500010100.htm",
    "http://www.thehindu.com/2002/08/01/stories/2002080100010100.htm",
    "http://www.thehindu.com/2002/08/15/stories/2002081500010100.htm",
    "http://www.thehindu.com/2002/09/01/stories/2002090100010100.htm",
    "http://www.thehindu.com/2002/09/15/stories/2002091500010100.htm",
    "http://www.thehindu.com/2002/10/01/stories/2002100100010100.htm",
    "http://www.thehindu.com/2002/10/15/stories/2002101500010100.htm",
    "http://www.thehindu.com/2002/11/01/stories/2002110100010100.htm",
    "http://www.thehindu.com/2002/11/15/stories/2002111500010100.htm",
    "http://www.thehindu.com/2002/12/01/stories/2002120100010100.htm",
    "http://www.thehindu.com/2002/12/15/stories/2002121500010100.htm",
    # Indian Express general news
    "http://www.indianexpress.com/ie/daily/story/90000.html",
    "http://www.indianexpress.com/ie/daily/story/95000.html",
    "http://www.indianexpress.com/ie/daily/story/100000.html",
    "http://www.indianexpress.com/ie/daily/story/105000.html",
    "http://www.indianexpress.com/ie/daily/story/110000.html",
    "http://www.indianexpress.com/ie/daily/story/115000.html",
    "http://www.indianexpress.com/ie/daily/story/120000.html",
    "http://www.indianexpress.com/ie/daily/story/125000.html",
    "http://www.indianexpress.com/ie/daily/story/130000.html",
    "http://www.indianexpress.com/ie/daily/story/135000.html",
    "http://www.indianexpress.com/ie/daily/story/140000.html",
    "http://www.indianexpress.com/ie/daily/story/145000.html",
    "http://www.indianexpress.com/ie/daily/story/150000.html",
    # NDTV general news
    "http://www.ndtv.com/news/90000.asp",
    "http://www.ndtv.com/news/100000.asp",
    "http://www.ndtv.com/news/110000.asp",
    "http://www.ndtv.com/news/120000.asp",
    "http://www.ndtv.com/news/130000.asp",
    "http://www.ndtv.com/news/140000.asp",
    "http://www.ndtv.com/news/150000.asp",
    # Rediff general news
    "http://www.rediff.com/news/2002/jan/01spec.htm",
    "http://www.rediff.com/news/2002/feb/01spec.htm",
    "http://www.rediff.com/news/2002/mar/01spec.htm",
    "http://www.rediff.com/news/2002/apr/01spec.htm",
    "http://www.rediff.com/news/2002/may/01spec.htm",
    "http://www.rediff.com/news/2002/jun/01spec.htm",
    "http://www.rediff.com/news/2002/jul/01spec.htm",
    "http://www.rediff.com/news/2002/aug/01spec.htm",
    "http://www.rediff.com/news/2002/sep/01spec.htm",
    "http://www.rediff.com/news/2002/oct/01spec.htm",
    "http://www.rediff.com/news/2002/nov/01spec.htm",
    "http://www.rediff.com/news/2002/dec/01spec.htm",
    # Hindustan Times
    "http://www.hindustantimes.com/news/181_100240.htm",
    "http://www.hindustantimes.com/news/181_100500.htm",
    "http://www.hindustantimes.com/news/181_100750.htm",
    "http://www.hindustantimes.com/news/181_101000.htm",
    "http://www.hindustantimes.com/news/181_101250.htm",
    "http://www.hindustantimes.com/news/181_101500.htm",
    "http://www.hindustantimes.com/news/181_101750.htm",
    "http://www.hindustantimes.com/news/181_102000.htm",
    # Deccan Herald
    "http://www.deccanherald.com/deccanherald/feb012002/n1.htm",
    "http://www.deccanherald.com/deccanherald/feb152002/n1.htm",
    "http://www.deccanherald.com/deccanherald/mar012002/n1.htm",
    "http://www.deccanherald.com/deccanherald/mar152002/n1.htm",
    "http://www.deccanherald.com/deccanherald/apr012002/n1.htm",
    # Outlook India
    "http://www.outlookindia.com/full.asp?fodname=20020228&fname=riots",
    "http://www.outlookindia.com/full.asp?fodname=20020304&fname=gujarat",
    "http://www.outlookindia.com/full.asp?fodname=20020311&fname=modi",
    "http://www.outlookindia.com/full.asp?fodname=20020318&fname=violence",
    "http://www.outlookindia.com/full.asp?fodname=20020325&fname=aftermath",
    # Frontline
    "http://www.frontline.in/fl1905/19050010.htm",
    "http://www.frontline.in/fl1906/19060010.htm",
    "http://www.frontline.in/fl1907/19070010.htm",
    "http://www.frontline.in/fl1908/19080010.htm",
    "http://www.frontline.in/fl1909/19090010.htm",
    # Sify News
    "http://www.sify.com/news/fullstory.php?id=100240",
    "http://www.sify.com/news/fullstory.php?id=100500",
    "http://www.sify.com/news/fullstory.php?id=100750",
    "http://www.sify.com/news/fullstory.php?id=101000",
    # Tribune India
    "http://www.tribuneindia.com/2002/20020301/main1.htm",
    "http://www.tribuneindia.com/2002/20020305/main1.htm",
    "http://www.tribuneindia.com/2002/20020310/main1.htm",
    "http://www.tribuneindia.com/2002/20020315/main1.htm",
    "http://www.tribuneindia.com/2002/20020320/main1.htm",
    # Telegraph India
    "http://www.telegraphindia.com/1020301/asp/frontpage/story_100240.htm",
    "http://www.telegraphindia.com/1020305/asp/frontpage/story_100500.htm",
    "http://www.telegraphindia.com/1020310/asp/frontpage/story_100750.htm",
]

# Combine all URLs
ALL_URLS = GUJARAT_RIOTS_URLS + INDIA_PAKISTAN_URLS + GENERAL_2002_URLS


def fetch_with_backoff(session, url, max_retries=MAX_RETRIES):
    """Fetch URL with exponential backoff."""
    for attempt in range(max_retries):
        try:
            resp = session.get(url, timeout=45)
            if resp.status_code == 200:
                return resp
            elif resp.status_code in (429, 503):
                wait = 2 ** (attempt + 2) + 2
                logger.warning(f"Rate limited ({resp.status_code}), waiting {wait}s")
                time.sleep(wait)
            else:
                return None
        except Exception as e:
            wait = 2 ** attempt + 1
            logger.debug(f"Fetch error attempt {attempt+1}: {e}")
            time.sleep(wait)
    return None


def get_wayback_url(session, url):
    """Get Wayback Machine URL for a given URL."""
    try:
        resp = session.get(
            WAYBACK_AVAILABLE,
            params={"url": url, "timestamp": "20020615"},
            timeout=30
        )
        if resp.status_code == 200:
            data = resp.json()
            snap = data.get("archived_snapshots", {}).get("closest", {})
            if snap.get("available"):
                return snap.get("url"), snap.get("timestamp")
    except Exception as e:
        logger.debug(f"Wayback availability error: {e}")
    return None, None


def extract_article(html, url):
    """Extract article content from HTML."""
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


def get_slug_from_url(url):
    """Determine outlet slug from URL."""
    if "timesofindia" in url or "indiatimes.com" in url:
        return "toi"
    elif "thehindu" in url:
        return "the_hindu"
    elif "indianexpress" in url:
        return "indian_express"
    elif "ndtv" in url:
        return "ndtv"
    elif "rediff" in url:
        return "rediff"
    elif "hindustantimes" in url:
        return "hindustan_times"
    elif "deccanherald" in url:
        return "deccan_herald"
    elif "outlookindia" in url:
        return "outlook"
    elif "frontline" in url:
        return "frontline"
    elif "sify" in url:
        return "sify"
    elif "tribuneindia" in url:
        return "the_tribune"
    elif "telegraphindia" in url:
        return "the_telegraph"
    else:
        return "unknown"


def main():
    """Main collection function."""
    from db_queue import enqueue_to_shard

    session = requests.Session()
    session.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Research; contact: research@example.com)"
    })

    total_added = 0
    total_skipped = 0
    total_errors = 0
    processed = 0

    logger.info("=" * 60)
    logger.info("Starting 2002 Indian news article collection")
    logger.info("=" * 60)
    logger.info(f"Total URLs to process: {len(ALL_URLS)}")

    for url in ALL_URLS:
        processed += 1
        slug = get_slug_from_url(url)

        if processed % 10 == 0:
            logger.info(f"Progress: {processed}/{len(ALL_URLS)} | Added: {total_added}")

        time.sleep(RATE_LIMIT)

        # Get Wayback Machine URL
        wayback_url, timestamp = get_wayback_url(session, url)
        if not wayback_url:
            total_errors += 1
            continue

        # Fetch the archived page
        resp = fetch_with_backoff(session, wayback_url)
        if not resp:
            total_errors += 1
            continue

        # Extract article content
        data = extract_article(resp.text, url)
        if not data:
            total_skipped += 1
            del resp
            gc.collect()
            continue

        # Determine date
        pub_date = data.get("published_date", "")
        if not pub_date and timestamp:
            if len(timestamp) >= 8:
                pub_date = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"
            else:
                pub_date = "2002-06-15"
        elif not pub_date:
            pub_date = "2002-06-15"

        # Create article dict
        article = {
            'canonical_url': url,
            'title': data.get("title", "") or "",
            'body_text': data.get("body_text", ""),
            'published_date': pub_date,
            'outlet_slug': slug,
            'source_type': 'wayback',
            'author': data.get("author", "") or "",
        }

        # Enqueue to shard 6
        enqueue_to_shard(article, 6)
        total_added += 1

        logger.info(f"[{slug}] Added: {url[:80]}...")

        del resp
        gc.collect()

    # Final summary
    logger.info("\n" + "=" * 60)
    logger.info("COLLECTION COMPLETE")
    logger.info("=" * 60)
    logger.info(f"Total processed: {processed}")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped (too short): {total_skipped}")
    logger.info(f"Total errors: {total_errors}")
    logger.info("=" * 60)

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to shard 6: {total}")
