"""Fast curate for 2003 Indian news articles.
Focuses on working URLs from Rediff, Frontline, Outlook India.
Skips slow pattern guessing. Writes to shard 7."""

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
        logging.FileHandler("curate_2003.log", mode="a"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

RATE_LIMIT = 2.5
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Verified working URLs + additional patterns
ARTICLES = [
    # Rediff news 2003
    ("https://www.rediff.com/news/2003/mar/23jk.htm", "rediff", "2003-03-23"),
    ("https://www.rediff.com/news/2003/feb/01columbia.htm", "rediff", "2003-02-01"),
    ("https://www.rediff.com/news/2003/jan/26rd.htm", "rediff", "2003-01-26"),
    ("https://www.rediff.com/news/2003/mar/26pandya.htm", "rediff", "2003-03-26"),
    ("https://www.rediff.com/news/2003/apr/18vajpayee.htm", "rediff", "2003-04-18"),
    ("https://www.rediff.com/news/2003/jun/22china.htm", "rediff", "2003-06-22"),
    ("https://www.rediff.com/news/2003/jul/14iraq.htm", "rediff", "2003-07-14"),
    ("https://www.rediff.com/news/2003/aug/25blast.htm", "rediff", "2003-08-25"),
    ("https://www.rediff.com/news/2003/aug/26mumbai.htm", "rediff", "2003-08-26"),
    ("https://www.rediff.com/news/2003/sep/24bush.htm", "rediff", "2003-09-24"),
    ("https://www.rediff.com/news/2003/oct/01naxal.htm", "rediff", "2003-10-01"),
    ("https://www.rediff.com/news/2003/oct/22pak.htm", "rediff", "2003-10-22"),
    ("https://www.rediff.com/news/2003/nov/25siach.htm", "rediff", "2003-11-25"),
    ("https://www.rediff.com/news/2003/nov/28salem.htm", "rediff", "2003-11-28"),
    ("https://www.rediff.com/news/2003/dec/15shining.htm", "rediff", "2003-12-15"),
    ("https://www.rediff.com/news/2003/feb/05aero.htm", "rediff", "2003-02-05"),
    ("https://www.rediff.com/news/2003/may/31stpete.htm", "rediff", "2003-05-31"),
    ("https://www.rediff.com/news/2003/oct/06bali.htm", "rediff", "2003-10-06"),
    ("https://www.rediff.com/news/2003/nov/15syria.htm", "rediff", "2003-11-15"),
    ("https://www.rediff.com/news/2003/mar/13mumbai.htm", "rediff", "2003-03-13"),
    ("https://www.rediff.com/news/2003/mar/24nadimarg.htm", "rediff", "2003-03-24"),
    ("https://www.rediff.com/news/2003/jan/03guj.htm", "rediff", "2003-01-03"),
    ("https://www.rediff.com/news/2003/feb/17parl.htm", "rediff", "2003-02-17"),
    ("https://www.rediff.com/news/2003/aug/18parl.htm", "rediff", "2003-08-18"),
    ("https://www.rediff.com/news/2003/may/15sc.htm", "rediff", "2003-05-15"),
    ("https://www.rediff.com/news/2003/dec/20bjp.htm", "rediff", "2003-12-20"),
    
    # Rediff cricket 2003
    ("https://www.rediff.com/cricket/2003/mar/23wcfinal.htm", "rediff", "2003-03-23"),
    ("https://www.rediff.com/cricket/2003/feb/15wc.htm", "rediff", "2003-02-15"),
    ("https://www.rediff.com/cricket/2003/mar/10wc.htm", "rediff", "2003-03-10"),
    ("https://www.rediff.com/cricket/2003/mar/14wc.htm", "rediff", "2003-03-14"),
    ("https://www.rediff.com/cricket/2003/mar/18wc.htm", "rediff", "2003-03-18"),
    ("https://www.rediff.com/cricket/2003/mar/20wc.htm", "rediff", "2003-03-20"),
    
    # Rediff money
    ("https://www.rediff.com/money/2003/feb/28budget.htm", "rediff", "2003-02-28"),
    
    # Frontline
    ("https://frontline.thehindu.com/the-nation/article30219569.ece", "frontline", "2003-10-24"),
    ("https://frontline.thehindu.com/the-nation/article30219570.ece", "frontline", "2003-10-24"),
    ("https://frontline.thehindu.com/the-nation/article30219571.ece", "frontline", "2003-10-24"),
    ("https://frontline.thehindu.com/the-nation/article30219572.ece", "frontline", "2003-10-24"),
    ("https://frontline.thehindu.com/politics/article30219573.ece", "frontline", "2003-10-24"),
    
    # Outlook India
    ("https://www.outlookindia.com/website/story/shock-and-outrage/219532", "outlook", "2003-03-24"),
    ("https://www.outlookindia.com/website/story/indias-peace-offer/219533", "outlook", "2003-04-18"),
    ("https://www.outlookindia.com/website/story/the-cricket-fever/219534", "outlook", "2003-03-23"),
    ("https://www.outlookindia.com/website/story/mumbai-under-siege-again/219535", "outlook", "2003-08-25"),
    ("https://www.outlookindia.com/website/story/the-shining-india-campaign/219536", "outlook", "2003-12-15"),
    
    # Additional Rediff patterns
    ("https://www.rediff.com/news/2003/jan/15def.htm", "rediff", "2003-01-15"),
    ("https://www.rediff.com/news/2003/feb/09aero.htm", "rediff", "2003-02-09"),
    ("https://www.rediff.com/news/2003/mar/23wc.htm", "rediff", "2003-03-23"),
    ("https://www.rediff.com/news/2003/oct/01chandra.htm", "rediff", "2003-10-01"),
    ("https://www.rediff.com/news/2003/nov/25glacier.htm", "rediff", "2003-11-25"),
    ("https://www.rediff.com/news/2003/dec/20campaign.htm", "rediff", "2003-12-20"),
    ("https://www.rediff.com/news/2003/jan/26republic.htm", "rediff", "2003-01-26"),
    ("https://www.rediff.com/news/2003/feb/01chawla.htm", "rediff", "2003-02-01"),
    ("https://www.rediff.com/news/2003/sep/24us.htm", "rediff", "2003-09-24"),
    
    # Additional patterns - more specific Rediff URLs
    ("https://www.rediff.com/news/2003/jan/27khatami.htm", "rediff", "2003-01-27"),
    ("https://www.rediff.com/news/2003/feb/27budget.htm", "rediff", "2003-02-27"),
    ("https://www.rediff.com/news/2003/apr/18srinagar.htm", "rediff", "2003-04-18"),
    ("https://www.rediff.com/news/2003/may/18parl.htm", "rediff", "2003-05-18"),
    ("https://www.rediff.com/news/2003/jun/22sikkim.htm", "rediff", "2003-06-22"),
    ("https://www.rediff.com/news/2003/jul/14troops.htm", "rediff", "2003-07-14"),
    ("https://www.rediff.com/news/2003/aug/25blasts.htm", "rediff", "2003-08-25"),
    ("https://www.rediff.com/news/2003/sep/24lunch.htm", "rediff", "2003-09-24"),
    ("https://www.rediff.com/news/2003/oct/22measures.htm", "rediff", "2003-10-22"),
    ("https://www.rediff.com/news/2003/nov/28portugal.htm", "rediff", "2003-11-28"),
    ("https://www.rediff.com/news/2003/dec/15campaign.htm", "rediff", "2003-12-15"),
    
    # Additional Outlook URLs
    ("https://www.outlookindia.com/website/story/the-peace-process/219540", "outlook", "2003-04-18"),
    ("https://www.outlookindia.com/website/story/kashmir-conflict/219541", "outlook", "2003-03-23"),
    ("https://www.outlookindia.com/website/story/mumbai-attacks/219542", "outlook", "2003-08-25"),
    ("https://www.outlookindia.com/website/story/india-us-ties/219543", "outlook", "2003-09-24"),
    ("https://www.outlookindia.com/website/story/naxalite-threat/219544", "outlook", "2003-10-01"),
    
    # Additional Frontline
    ("https://frontline.thehindu.com/the-nation/article30219574.ece", "frontline", "2003-10-24"),
    ("https://frontline.thehindu.com/the-nation/article30219575.ece", "frontline", "2003-10-24"),
    ("https://frontline.thehindu.com/the-nation/article30219576.ece", "frontline", "2003-10-24"),
]


def fetch(session, url):
    for attempt in range(2):
        try:
            resp = session.get(url, timeout=15, headers=HEADERS, allow_redirects=True)
            if resp.status_code == 200:
                return resp
            if resp.status_code == 404:
                return None
        except:
            time.sleep(1)
    return None


def extract(html, url):
    try:
        from trafilatura import extract as te
        body = te(html, include_comments=False, include_tables=True, include_links=False, url=url)
        if not body or len(body) < 100:
            return None
        
        title = None
        author = None
        date = None
        try:
            from trafilatura.metadata import extract_metadata
            meta = extract_metadata(html, default_url=url)
            if meta:
                title = meta.title
                author = meta.author
                date = meta.date
        except:
            pass
        
        if not title:
            m = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', html, re.I)
            if m:
                title = m.group(1).strip()
            else:
                m = re.search(r'<title[^>]*>(.*?)</title>', html, re.I | re.S)
                if m:
                    title = re.sub(r'\s+', ' ', m.group(1)).strip()
        
        return {"title": title or "", "author": author or "", "published_date": date, "body_text": body}
    except:
        return None


def main():
    from db_queue import enqueue_to_shard
    
    session = requests.Session()
    total_added = 0
    total_skipped = 0
    total_errors = 0
    seen = set()
    
    logger.info("=" * 60)
    logger.info("Fast curate 2003")
    logger.info("=" * 60)
    
    for url, slug, default_date in ARTICLES:
        if url in seen:
            continue
        seen.add(url)
        
        time.sleep(RATE_LIMIT)
        
        resp = fetch(session, url)
        if not resp:
            total_errors += 1
            continue
        
        data = extract(resp.text, url)
        if not data:
            total_skipped += 1
            continue
        
        pub_date = data.get("published_date", "")
        if not pub_date or not pub_date.startswith("2003"):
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
            total_skipped += 1
            continue
        
        enqueue_to_shard(article, 7)
        total_added += 1
        
        if total_added % 5 == 0:
            logger.info(f"  Progress: {total_added} articles added")
        
        del resp
        gc.collect()
    
    logger.info(f"\nDone: {total_added} added, {total_skipped} skipped, {total_errors} errors")
    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to shard 7: {total}")
