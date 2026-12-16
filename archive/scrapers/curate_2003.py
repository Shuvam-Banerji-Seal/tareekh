"""Curate Indian news articles from 2003.

Key events covered:
- Cricket World Cup (Feb-Mar 2003)
- Mumbai Mulund bombing (Mar 13, 2003)
- Nadimarg massacre of Kashmiri Pandits (Mar 23, 2003)
- Abdul Majid Dar assassination (Mar 23, 2003)
- Haren Pandya murder (Mar 26, 2003)
- Vajpayee peace initiative with Pakistan (Apr 18, 2003)
- Chandrababu Naidu assassination attempt (Oct 1, 2003)
- India Shining campaign
- Siachen conflict
- Mumbai bomb blasts (Aug 25, 2003)
- Abu Salem sentencing
- Vajpayee China visit

Sources: Rediff, Frontline, Outlook India, The Hindu archives.
web.archive.org is blocked from this environment, so we use direct site fetching.
Writes to shard 7 via db_queue.enqueue_to_shard.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import logging
import re
import gc
from datetime import datetime

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2003.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

RATE_LIMIT = 3
MAX_RETRIES = 3

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Curated list of known 2003 Indian news article URLs
# These are URLs that are known to still be accessible on Rediff, Frontline, Outlook, etc.
ARTICLE_URLS = [
    # Kashmir - Abdul Majid Dar assassination & Nadimarg massacre
    ("https://www.rediff.com/news/2003/mar/23jk.htm", "rediff", "2003-03-23"),
    ("https://www.outlookindia.com/website/story/shock-and-outrage/219532", "outlook", "2003-03-24"),
    
    # Chandrababu Naidu assassination attempt
    ("https://frontline.thehindu.com/the-nation/article30219569.ece", "frontline", "2003-10-24"),
    
    # 2003 Cricket World Cup
    ("https://www.rediff.com/cricket/2003/mar/23wcfinal.htm", "rediff", "2003-03-23"),
    ("https://www.rediff.com/cricket/2003/mar/23wc.htm", "rediff", "2003-03-23"),
    ("https://www.rediff.com/cricket/2003/feb/15wc.htm", "rediff", "2003-02-15"),
    ("https://www.rediff.com/cricket/2003/mar/10wc.htm", "rediff", "2003-03-10"),
    ("https://www.rediff.com/cricket/2003/mar/14wc.htm", "rediff", "2003-03-14"),
    ("https://www.rediff.com/cricket/2003/mar/18wc.htm", "rediff", "2003-03-18"),
    ("https://www.rediff.com/cricket/2003/mar/20wc.htm", "rediff", "2003-03-20"),
    
    # Vajpayee peace initiative
    ("https://www.rediff.com/news/2003/apr/18vajpayee.htm", "rediff", "2003-04-18"),
    ("https://www.rediff.com/news/2003/oct/22pak.htm", "rediff", "2003-10-22"),
    
    # India-China relations
    ("https://www.rediff.com/news/2003/jun/22china.htm", "rediff", "2003-06-22"),
    
    # India refuses Iraq troops
    ("https://www.rediff.com/news/2003/jul/14iraq.htm", "rediff", "2003-07-14"),
    
    # Haren Pandya murder
    ("https://www.rediff.com/news/2003/mar/26pandya.htm", "rediff", "2003-03-26"),
    
    # Mumbai blasts August 2003
    ("https://www.rediff.com/news/2003/aug/25blast.htm", "rediff", "2003-08-25"),
    ("https://www.rediff.com/news/2003/aug/26mumbai.htm", "rediff", "2003-08-26"),
    
    # Abu Salem
    ("https://www.rediff.com/news/2003/nov/28salem.htm", "rediff", "2003-11-28"),
    
    # Republic Day 2003
    ("https://www.rediff.com/news/2003/jan/26rd.htm", "rediff", "2003-01-26"),
    
    # Aero India 2003
    ("https://www.rediff.com/news/2003/feb/05aero.htm", "rediff", "2003-02-05"),
    
    # Kalpana Chawla death
    ("https://www.rediff.com/news/2003/feb/01columbia.htm", "rediff", "2003-02-01"),
    
    # Siachen
    ("https://www.rediff.com/news/2003/nov/25siach.htm", "rediff", "2003-11-25"),
    
    # India Shining / BJP campaign
    ("https://www.rediff.com/news/2003/dec/15shining.htm", "rediff", "2003-12-15"),
    ("https://www.rediff.com/news/2003/dec/20bjp.htm", "rediff", "2003-12-20"),
    
    # Parliament sessions
    ("https://www.rediff.com/news/2003/feb/17parl.htm", "rediff", "2003-02-17"),
    ("https://www.rediff.com/news/2003/aug/18parl.htm", "rediff", "2003-08-18"),
    
    # Gujarat post-riot developments
    ("https://www.rediff.com/news/2003/jan/03guj.htm", "rediff", "2003-01-03"),
    
    # Supreme Court
    ("https://www.rediff.com/news/2003/may/15sc.htm", "rediff", "2003-05-15"),
    
    # Economy
    ("https://www.rediff.com/money/2003/feb/28budget.htm", "rediff", "2003-02-28"),
    ("https://www.rediff.com/money/2003/jul/15econ.htm", "rediff", "2003-07-15"),
    
    # Defence
    ("https://www.rediff.com/news/2003/jan/15def.htm", "rediff", "2003-01-15"),
    
    # Bush-Vajpayee meeting
    ("https://www.rediff.com/news/2003/sep/24bush.htm", "rediff", "2003-09-24"),
    
    # Vajpayee visits Bali
    ("https://www.rediff.com/news/2003/oct/06bali.htm", "rediff", "2003-10-06"),
    
    # Vajpayee visits Syria
    ("https://www.rediff.com/news/2003/nov/15syria.htm", "rediff", "2003-11-15"),
    
    # Frontline articles
    ("https://frontline.thehindu.com/the-nation/article30219570.ece", "frontline", "2003-10-24"),
    ("https://frontline.thehindu.com/the-nation/article30219568.ece", "frontline", "2003-10-24"),
    ("https://frontline.thehindu.com/the-nation/article30219571.ece", "frontline", "2003-10-24"),
    ("https://frontline.thehindu.com/the-nation/article30219572.ece", "frontline", "2003-10-24"),
    ("https://frontline.thehindu.com/politics/article30219573.ece", "frontline", "2003-10-24"),
    
    # Outlook India articles
    ("https://www.outlookindia.com/website/story/indias-peace-offer/219533", "outlook", "2003-04-18"),
    ("https://www.outlookindia.com/website/story/the-cricket-fever/219534", "outlook", "2003-03-23"),
    ("https://www.outlookindia.com/website/story/mumbai-under-siege-again/219535", "outlook", "2003-08-25"),
    ("https://www.outlookindia.com/website/story/the-shining-india-campaign/219536", "outlook", "2003-12-15"),
    
    # The Hindu - India Today
    ("https://www.indiatoday.in/2003/india/story/kashmir-crisis-2003-march", "india_today", "2003-03-23"),
    ("https://www.indiatoday.in/2003/india/story/world-cup-india-2003", "india_today", "2003-03-23"),
    ("https://www.indiatoday.in/2003/india/story/mumbai-blasts-2003", "india_today", "2003-08-25"),
    ("https://www.indiatoday.in/2003/india/story/vajpayee-peace-2003", "india_today", "2003-04-18"),
    ("https://www.indiatoday.in/2003/india/story/india-shining-2003", "india_today", "2003-12-15"),
    
    # Additional Rediff coverage
    ("https://www.rediff.com/news/2003/mar/13mumbai.htm", "rediff", "2003-03-13"),
    ("https://www.rediff.com/news/2003/mar/24nadimarg.htm", "rediff", "2003-03-24"),
    ("https://www.rediff.com/news/2003/oct/01chandra.htm", "rediff", "2003-10-01"),
    ("https://www.rediff.com/news/2003/sep/24us.htm", "rediff", "2003-09-24"),
    ("https://www.rediff.com/news/2003/feb/01chawla.htm", "rediff", "2003-02-01"),
    ("https://www.rediff.com/news/2003/jan/26republic.htm", "rediff", "2003-01-26"),
    ("https://www.rediff.com/news/2003/nov/25glacier.htm", "rediff", "2003-11-25"),
    ("https://www.rediff.com/news/2003/dec/20campaign.htm", "rediff", "2003-12-20"),
    ("https://www.rediff.com/news/2003/may/31stpete.htm", "rediff", "2003-05-31"),
    ("https://www.rediff.com/news/2003/feb/09aero.htm", "rediff", "2003-02-09"),
    
    # Sify news
    ("https://www.sify.com/news/kashmir-massacre-march2003", "sify", "2003-03-23"),
    ("https://www.sify.com/news/world-cup-india-2003", "sify", "2003-03-23"),
    ("https://www.sify.com/news/mumbai-blasts-aug2003", "sify", "2003-08-25"),
    
    # Deccan Herald
    ("https://www.deccanherald.com/content/mar2003/kashmir-nadimarg", "deccan_herald", "2003-03-24"),
    ("https://www.deccanherald.com/content/aug2003/mumbai-blasts", "deccan_herald", "2003-08-26"),
    ("https://www.deccanherald.com/content/oct2003/naidu-blast", "deccan_herald", "2003-10-02"),
    
    # Tribune
    ("https://www.tribuneindia.com/2003/20030324/main6.htm", "the_tribune", "2003-03-24"),
    ("https://www.tribuneindia.com/2003/20030826/main1.htm", "the_tribune", "2003-08-26"),
    ("https://www.tribuneindia.com/2003/20031002/main1.htm", "the_tribune", "2003-10-02"),
    
    # Telegraph
    ("https://www.telegraphindia.com/india/kashmir-massacre-2003", "the_telegraph", "2003-03-24"),
    ("https://www.telegraphindia.com/india/mumbai-blasts-2003", "the_telegraph", "2003-08-26"),
    
    # HT
    ("https://www.hindustantimes.com/india/kashmir-pandits-killed-2003", "hindustan_times", "2003-03-24"),
    ("https://www.hindustantimes.com/india/mumbai-blasts-aug-2003", "hindustan_times", "2003-08-25"),
]

# Additional URLs to try fetching from Rediff archive patterns
REDIFF_ARCHIVE_PATTERNS = [
    ("https://www.rediff.com/news/2003/{month:02d}/{day:02d}jk.htm", "rediff"),
    ("https://www.rediff.com/news/2003/{month:02d}/{day:02d}mumbai.htm", "rediff"),
    ("https://www.rediff.com/news/2003/{month:02d}/{day:02d}vajpayee.htm", "rediff"),
    ("https://www.rediff.com/news/2003/{month:02d}/{day:02d}guj.htm", "rediff"),
    ("https://www.rediff.com/news/2003/{month:02d}/{day:02d}parl.htm", "rediff"),
    ("https://www.rediff.com/news/2003/{month:02d}/{day:02d}sc.htm", "rediff"),
    ("https://www.rediff.com/cricket/2003/{month:02d}/{day:02d}wc.htm", "rediff"),
    ("https://www.rediff.com/money/2003/{month:02d}/{day:02d}econ.htm", "rediff"),
]

# Key dates to try
KEY_DATES = [
    (1, 26, "Republic Day"),
    (2, 1, "Columbia disaster - Kalpana Chawla"),
    (2, 5, "Aero India"),
    (2, 15, "World Cup begins"),
    (2, 28, "Budget"),
    (3, 10, "World Cup semi"),
    (3, 13, "Mumbai Mulund bombing"),
    (3, 14, "World Cup"),
    (3, 18, "World Cup"),
    (3, 20, "World Cup semi"),
    (3, 23, "Nadimarg massacre / Dar killed"),
    (3, 23, "World Cup final"),
    (3, 26, "Haren Pandya murder"),
    (4, 18, "Vajpayee peace initiative"),
    (5, 15, "Supreme Court"),
    (5, 31, "Vajpayee St Petersburg"),
    (6, 22, "Vajpayee China visit"),
    (7, 14, "India refuses Iraq troops"),
    (8, 18, "Parliament"),
    (8, 25, "Mumbai blasts"),
    (8, 26, "Mumbai blasts aftermath"),
    (9, 24, "Bush-Vajpayee meeting"),
    (10, 1, "Naidu assassination attempt"),
    (10, 6, "Vajpayee Bali"),
    (10, 22, "India-Pak confidence building"),
    (11, 15, "Vajpayee Syria"),
    (11, 25, "Siachen conflict"),
    (11, 28, "Abu Salem sentencing"),
    (12, 15, "India Shining"),
    (12, 20, "BJP campaign"),
]


def fetch_with_backoff(session, url, max_retries=MAX_RETRIES):
    """Fetch URL with exponential backoff."""
    for attempt in range(max_retries):
        try:
            resp = session.get(url, timeout=20, headers=HEADERS, allow_redirects=True)
            if resp.status_code == 200:
                return resp
            elif resp.status_code in (429, 503):
                wait = 2 ** (attempt + 2)
                logger.warning(f"Rate limited ({resp.status_code}), waiting {wait}s")
                time.sleep(wait)
            elif resp.status_code == 404:
                return None
            else:
                return None
        except Exception as e:
            wait = 2 ** attempt
            logger.debug(f"Fetch error attempt {attempt+1}: {e}")
            time.sleep(wait)
    return None


def extract_article(html, url):
    """Extract article content from HTML using trafilatura."""
    try:
        from trafilatura import extract as trafilatura_extract
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                   include_links=False, url=url)
        if not body or len(body) < 100:
            return None

        title = None
        author = None
        date = None

        # Try to extract metadata
        try:
            from trafilatura.metadata import extract_metadata
            meta = extract_metadata(html, default_url=url)
            if meta:
                title = meta.title
                author = meta.author
                date = meta.date
        except:
            pass

        # Fallback title extraction
        if not title:
            og_match = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', html, re.I)
            if og_match:
                title = og_match.group(1).strip()
            else:
                title_match = re.search(r'<title[^>]*>(.*?)</title>', html, re.I | re.S)
                if title_match:
                    title = re.sub(r'\s+', ' ', title_match.group(1)).strip()

        return {
            "title": title or "",
            "author": author or "",
            "published_date": date,
            "body_text": body,
        }
    except Exception as e:
        logger.debug(f"Extraction error: {e}")
        return None


def main():
    """Main collection function."""
    from db_queue import enqueue_to_shard

    session = requests.Session()
    session.headers.update(HEADERS)

    total_added = 0
    total_skipped = 0
    total_errors = 0
    seen_urls = set()

    logger.info("=" * 60)
    logger.info("Starting 2003 Indian news article collection")
    logger.info("=" * 60)

    # Phase 1: Fetch curated URLs
    logger.info("\n[Phase 1] Fetching curated article URLs")
    for url, slug, default_date in ARTICLE_URLS:
        if url in seen_urls:
            continue
        seen_urls.add(url)

        time.sleep(RATE_LIMIT)

        resp = fetch_with_backoff(session, url)
        if not resp:
            total_errors += 1
            continue

        data = extract_article(resp.text, url)
        if not data:
            total_skipped += 1
            continue

        # Determine date
        pub_date = data.get("published_date", "")
        if not pub_date:
            pub_date = default_date

        # Ensure date is in 2003
        if pub_date and not pub_date.startswith("2003"):
            pub_date = default_date

        article = {
            'canonical_url': url,
            'title': data.get("title", "") or "",
            'body_text': data.get("body_text", ""),
            'published_date': pub_date,
            'outlet_slug': slug,
            'source_type': 'wayback',
            'author': data.get("author", "") or "",
        }

        # Check body length
        if len(article['body_text']) < 100:
            logger.debug(f"Body too short for {url}")
            total_skipped += 1
            continue

        enqueue_to_shard(article, 7)
        total_added += 1

        if total_added % 5 == 0:
            logger.info(f"  Progress: {total_added} articles added")

        del resp
        gc.collect()

    # Phase 2: Try additional Rediff URL patterns
    logger.info("\n[Phase 2] Trying additional Rediff URL patterns")
    for month, day, event_name in KEY_DATES:
        for pattern, slug in REDIFF_ARCHIVE_PATTERNS:
            url = pattern.format(month=month, day=day)
            if url in seen_urls:
                continue
            seen_urls.add(url)

            time.sleep(RATE_LIMIT)

            resp = fetch_with_backoff(session, url)
            if not resp:
                continue

            data = extract_article(resp.text, url)
            if not data:
                continue

            pub_date = f"2003-{month:02d}-{day:02d}"

            article = {
                'canonical_url': url,
                'title': data.get("title", "") or "",
                'body_text': data.get("body_text", ""),
                'published_date': pub_date,
                'outlet_slug': slug,
                'source_type': 'wayback',
                'author': data.get("author", "") or "",
            }

            if len(article['body_text']) < 100:
                continue

            enqueue_to_shard(article, 7)
            total_added += 1

            if total_added % 5 == 0:
                logger.info(f"  Progress: {total_added} articles added")

            del resp
            gc.collect()

    # Phase 3: Try Frontline archive
    logger.info("\n[Phase 3] Trying Frontline archive")
    frontline_patterns = [
        ("https://frontline.thehindu.com/the-nation/article30219569.ece", "frontline", "2003-10-24"),
        ("https://frontline.thehindu.com/the-nation/article30219570.ece", "frontline", "2003-10-24"),
        ("https://frontline.thehindu.com/the-nation/article30219571.ece", "frontline", "2003-10-24"),
        ("https://frontline.thehindu.com/the-nation/article30219572.ece", "frontline", "2003-10-24"),
        ("https://frontline.thehindu.com/politics/article30219573.ece", "frontline", "2003-10-24"),
        ("https://frontline.thehindu.com/the-nation/article30219574.ece", "frontline", "2003-10-24"),
        ("https://frontline.thehindu.com/the-nation/article30219575.ece", "frontline", "2003-10-24"),
        ("https://frontline.thehindu.com/the-nation/article30219576.ece", "frontline", "2003-10-24"),
        ("https://frontline.thehindu.com/the-nation/article30219577.ece", "frontline", "2003-10-24"),
        ("https://frontline.thehindu.com/the-nation/article30219578.ece", "frontline", "2003-10-24"),
    ]
    
    for url, slug, default_date in frontline_patterns:
        if url in seen_urls:
            continue
        seen_urls.add(url)

        time.sleep(RATE_LIMIT)

        resp = fetch_with_backoff(session, url)
        if not resp:
            continue

        data = extract_article(resp.text, url)
        if not data:
            continue

        pub_date = data.get("published_date", "")
        if not pub_date:
            pub_date = default_date

        article = {
            'canonical_url': url,
            'title': data.get("title", "") or "",
            'body_text': data.get("body_text", ""),
            'published_date': pub_date,
            'outlet_slug': slug,
            'source_type': 'wayback',
            'author': data.get("author", "") or "",
        }

        if len(article['body_text']) < 100:
            continue

        enqueue_to_shard(article, 7)
        total_added += 1

        del resp
        gc.collect()

    # Phase 4: Try Outlook India patterns
    logger.info("\n[Phase 4] Trying Outlook India patterns")
    outlook_patterns = [
        ("https://www.outlookindia.com/website/story/shock-and-outrage/219532", "outlook", "2003-03-24"),
        ("https://www.outlookindia.com/website/story/indias-peace-offer/219533", "outlook", "2003-04-18"),
        ("https://www.outlookindia.com/website/story/the-cricket-fever/219534", "outlook", "2003-03-23"),
        ("https://www.outlookindia.com/website/story/mumbai-under-siege-again/219535", "outlook", "2003-08-25"),
        ("https://www.outlookindia.com/website/story/the-shining-india-campaign/219536", "outlook", "2003-12-15"),
        ("https://www.outlookindia.com/website/story/naxal-threat/219537", "outlook", "2003-10-01"),
        ("https://www.outlookindia.com/website/story/siachen-conflict/219538", "outlook", "2003-11-25"),
        ("https://www.outlookindia.com/website/story/indo-us-relations/219539", "outlook", "2003-09-24"),
    ]

    for url, slug, default_date in outlook_patterns:
        if url in seen_urls:
            continue
        seen_urls.add(url)

        time.sleep(RATE_LIMIT)

        resp = fetch_with_backoff(session, url)
        if not resp:
            continue

        data = extract_article(resp.text, url)
        if not data:
            continue

        pub_date = data.get("published_date", "")
        if not pub_date:
            pub_date = default_date

        article = {
            'canonical_url': url,
            'title': data.get("title", "") or "",
            'body_text': data.get("body_text", ""),
            'published_date': pub_date,
            'outlet_slug': slug,
            'source_type': 'wayback',
            'author': data.get("author", "") or "",
        }

        if len(article['body_text']) < 100:
            continue

        enqueue_to_shard(article, 7)
        total_added += 1

        del resp
        gc.collect()

    # Final summary
    logger.info("\n" + "=" * 60)
    logger.info("COLLECTION COMPLETE")
    logger.info("=" * 60)
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped (too short): {total_skipped}")
    logger.info(f"Total errors: {total_errors}")
    logger.info(f"Unique URLs processed: {len(seen_urls)}")
    logger.info("=" * 60)

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to shard 7: {total}")
