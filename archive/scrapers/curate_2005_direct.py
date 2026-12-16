"""Research agent for Indian news articles from 2005 via direct URL testing."""

import sys
import time
import logging
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler('curate_2005.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 9
RATE_LIMIT = 2

session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
})

total_added = 0
total_skipped = 0
total_errors = 0


def fetch_with_backoff(url, max_retries=2):
    for attempt in range(max_retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=15, allow_redirects=True)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (503, 429):
                wait = 3 * (2 ** attempt)
                time.sleep(wait)
                continue
            return None
        except Exception as e:
            if attempt < max_retries - 1:
                time.sleep(2)
    return None


def extract_article_content(url):
    """Fetch and extract article content."""
    try:
        resp = fetch_with_backoff(url)
        if not resp:
            return None
        
        html = resp.text
        body = trafilatura_extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )
        
        if not body or len(body) < 100:
            return None
        
        meta = extract_metadata(html, default_url=url)
        
        title = meta.title if meta and meta.title else None
        author = meta.author if meta and meta.author else None
        date = meta.date if meta and meta.date else None
        
        if not date:
            date = "2005-01-01"
        elif isinstance(date, str):
            if len(date) >= 4 and not date.startswith("2005"):
                return None
        
        return {
            "title": title,
            "author": author,
            "published_date": date,
            "body_text": body,
        }
    except Exception as e:
        logger.debug(f"Extract error for {url}: {e}")
        return None


def process_url(url, outlet_slug):
    """Process a single URL."""
    global total_added, total_skipped, total_errors
    
    article_data = extract_article_content(url)
    if not article_data:
        total_errors += 1
        return False
    
    body = article_data.get("body_text", "")
    if len(body) < 100:
        total_skipped += 1
        return False
    
    article = {
        "canonical_url": url,
        "title": article_data.get("title", ""),
        "body_text": body,
        "published_date": article_data.get("published_date", "2005-01-01"),
        "outlet_slug": outlet_slug,
        "source_type": "wayback",
        "author": article_data.get("author", ""),
    }
    
    enqueue_to_shard(article, SHARD_ID)
    total_added += 1
    
    if total_added % 10 == 0:
        logger.info(f"Progress: {total_added} articles added, {total_skipped} skipped, {total_errors} errors")
    
    return True


def main():
    global total_added, total_skipped, total_errors
    
    logger.info(f"Starting 2005 Indian news research agent (direct URL testing)")
    logger.info(f"Shard ID: {SHARD_ID}")
    logger.info(f"Rate limit: {RATE_LIMIT}s")
    
    # Times of India article IDs from 2005
    # Based on testing, IDs around 1194399-1300003 work
    toi_base = "https://timesofindia.indiatimes.com/articleshow/{}.cms"
    toi_ranges = [
        range(1190000, 1200000, 100),  # Around July-August 2005
        range(1200000, 1210000, 100),  # August-September 2005
        range(1210000, 1220000, 100),  # September 2005
        range(1220000, 1230000, 100),  # September-October 2005
        range(1230000, 1240000, 100),  # October 2005
        range(1240000, 1250000, 100),  # October 2005
        range(1250000, 1260000, 100),  # October 2005
        range(1260000, 1270000, 100),  # October-November 2005
        range(1270000, 1280000, 100),  # November 2005
        range(1280000, 1290000, 100),  # November 2005
        range(1290000, 1300000, 100),  # November 2005
        range(1300000, 1310000, 100),  # November-December 2005
    ]
    
    logger.info(f"\n{'='*50}")
    logger.info(f"Testing Times of India article IDs")
    logger.info(f"{'='*50}")
    
    for id_range in toi_ranges:
        for article_id in id_range:
            url = toi_base.format(article_id)
            process_url(url, "toi")
    
    # The Hindu 2005 articles
    # The Hindu URLs from 2005 typically follow pattern: /2005/MM/DD/stories/YYYYMMDD*.htm
    logger.info(f"\n{'='*50}")
    logger.info(f"Testing The Hindu article URLs")
    logger.info(f"{'='*50}")
    
    the_hindu_base = "https://www.thehindu.com/2005/{:02d}/{:02d}/stories/2005{:02d}{:02d}{}.htm"
    
    for month in range(1, 13):
        for day in range(1, 32):
            try:
                # Try different story ID patterns
                for story_id in ["00010100", "00010200", "00010300", "00020100", "00020200"]:
                    url = the_hindu_base.format(month, day, month, day, story_id)
                    process_url(url, "the_hindu")
            except:
                pass
    
    # Indian Express 2005 articles
    logger.info(f"\n{'='*50}")
    logger.info(f"Testing Indian Express article URLs")
    logger.info(f"{'='*50}")
    
    ie_base = "https://indianexpress.com/article/india/2005{:02d}{:02d}{}"
    
    for month in range(1, 13):
        for day in range(1, 32):
            for article_num in range(1, 10):
                try:
                    url = ie_base.format(month, day, article_num)
                    process_url(url, "indian_express")
                except:
                    pass
    
    logger.info(f"\n{'='*60}")
    logger.info(f"RESEARCH COMPLETE")
    logger.info(f"{'='*60}")
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped (short body): {total_skipped}")
    logger.info(f"Total errors: {total_errors}")
    logger.info(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")
    
    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to queue: {total}")
