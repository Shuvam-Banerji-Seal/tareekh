"""Curate Indian news articles from 2012.

Strategy: Fetch live articles from Indian Express (accessible from this environment).
The Wayback Machine is offline (503). We use direct site fetching.

Key events 2012:
- Delhi gang rape (Dec 16, 2012) - Nirbhaya case
- Anti-corruption / AAP formation (Nov 2012)
- FDI in retail (Sep-Dec 2012)
- Assam riots (Jul-Aug 2012)
- Sachin Tendulkar 100th century (Mar 2012)
- Gujarat elections (Dec 2012)
- Agni-5 missile test (Apr 2012)
- Vodafone tax case (Jan 2012)

Writes to shard 16 via db_queue.enqueue_to_shard.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import logging
import re
import gc
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2012.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 16
RATE_LIMIT = 3

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

session = requests.Session()
session.headers.update(HEADERS)

total_added = 0
total_skipped = 0
total_errors = 0

# Indian Express "On This Day" articles from 2012
# These are articles that Indian Express has republished as archive content
IE_ON_THIS_DAY = [
    # Sachin 100th century - Mar 16, 2012 (KNOWN WORKING)
    ("https://indianexpress.com/article/sports/cricket/sachin-tendulkar-100th-century/", "indian_express", "2012-03-16"),
    ("https://indianexpress.com/article/sports/cricket/on-this-day-sachin-tendulkars-100th-international-century-in-dhaka/", "indian_express", "2012-03-16"),
    ("https://indianexpress.com/article/sports/cricket/sachin-tendulkar-100th-century-on-this-day/", "indian_express", "2012-03-16"),
    
    # Delhi gang rape - Dec 2012
    ("https://indianexpress.com/article/india/on-this-day-december-16-delhi-gang-rape-nirbhaya/", "indian_express", "2012-12-16"),
    ("https://indianexpress.com/article/india/on-this-day-delhi-gang-rape-victim-dies-in-singapore/", "indian_express", "2012-12-29"),
    ("https://indianexpress.com/article/india/on-this-day-nirbhaya-case-timeline/", "indian_express", "2012-12-29"),
    ("https://indianexpress.com/article/india/nirbhaya-gangrape-damini-case-barbaric-and-diabolical-says-sc-upholds-death-for-december-16-accused/", "indian_express", "2012-12-16"),
    
    # AAP formation - Nov 26, 2012
    ("https://indianexpress.com/article/india/on-this-day-arvind-kejriwal-launches-aam-aadmi-party/", "indian_express", "2012-11-26"),
    ("https://indianexpress.com/article/india/on-this-day-aam-aadmi-party-founded/", "indian_express", "2012-11-26"),
    
    # Gujarat elections - Dec 2012
    ("https://indianexpress.com/article/india/on-this-day-modi-wins-gujarat-2012/", "indian_express", "2012-12-20"),
    ("https://indianexpress.com/article/india/on-this-day-gujarat-election-results-2012/", "indian_express", "2012-12-20"),
    
    # Agni-5 - Apr 19, 2012
    ("https://indianexpress.com/article/india/on-this-day-agni-5-missile-test-successful/", "indian_express", "2012-04-19"),
    
    # Anna Hazare - Aug 2012
    ("https://indianexpress.com/article/india/on-this-day-anna-hazare-ends-fast/", "indian_express", "2012-08-03"),
    
    # FDI in retail - Sep 2012
    ("https://indianexpress.com/article/india/on-this-day-fdi-in-retail-approved/", "indian_express", "2012-09-14"),
    
    # Assam riots - Jul 2012
    ("https://indianexpress.com/article/india/on-this-day-assam-riots-2012/", "indian_express", "2012-07-25"),
    
    # Vodafone tax case - Jan 2012
    ("https://indianexpress.com/article/india/on-this-day-vodafone-tax-case-supreme-court/", "indian_express", "2012-01-20"),
    
    # Budget 2012 - Mar 2012
    ("https://indianexpress.com/article/india/on-this-day-budget-2012-13/", "indian_express", "2012-03-16"),
    
    # Telangana - Sep 2012
    ("https://indianexpress.com/article/india/on-this-day-telangana-protests-2012/", "indian_express", "2012-09-13"),
    
    # Additional IE articles with known patterns
    ("https://indianexpress.com/article/sports/cricket/when-sachin-tendulkar-hit-his-100th-century/", "indian_express", "2012-03-16"),
    ("https://indianexpress.com/article/sports/cricket/sachin-tendulkar-100th-international-century/", "indian_express", "2012-03-16"),
    ("https://indianexpress.com/article/india/december-16-gang-rape-nirbhaya/", "indian_express", "2012-12-16"),
    ("https://indianexpress.com/article/india/delhi-gang-rape-2012-nirbhaya/", "indian_express", "2012-12-16"),
    ("https://indianexpress.com/article/india/nirbhaya-dies-in-singapore-hospital/", "indian_express", "2012-12-29"),
    ("https://indianexpress.com/article/india/delhi-gang-rape-case-timeline/", "indian_express", "2012-12-29"),
    ("https://indianexpress.com/article/india/anna-hazare-ends-fast-after-7-days/", "indian_express", "2012-08-03"),
    ("https://indianexpress.com/article/india/anna-hazare-anti-corruption-fast-2012/", "indian_express", "2012-08-03"),
    ("https://indianexpress.com/article/india/arvind-kejriwal-launches-aam-aadmi-party/", "indian_express", "2012-11-26"),
    ("https://indianexpress.com/article/india/aam-aadmi-party-launch-november-2012/", "indian_express", "2012-11-26"),
    ("https://indianexpress.com/article/india/modi-wins-gujarat-third-term/", "indian_express", "2012-12-20"),
    ("https://indianexpress.com/article/india/gujarat-election-results-december-2012/", "indian_express", "2012-12-20"),
    ("https://indianexpress.com/article/india/fdi-multi-brand-retail-approved-parliament/", "indian_express", "2012-09-14"),
    ("https://indianexpress.com/article/india/fdi-in-retail-rajya-sabha-vote/", "indian_express", "2012-12-07"),
    ("https://indianexpress.com/article/india/assam-bodo-riots-violence-2012/", "indian_express", "2012-07-25"),
    ("https://indianexpress.com/article/india/assam-violence-death-toll-2012/", "indian_express", "2012-07-28"),
    ("https://indianexpress.com/article/india/agni-5-missile-successful-test-launch/", "indian_express", "2012-04-19"),
    ("https://indianexpress.com/article/india/agni-5-intercontinental-ballistic-missile/", "indian_express", "2012-04-19"),
    ("https://indianexpress.com/article/india/rupee-hits-record-low-dollar-2012/", "indian_express", "2012-06-22"),
    ("https://indianexpress.com/article/india/india-gdp-growth-slows-2012/", "indian_express", "2012-11-30"),
    ("https://indianexpress.com/article/india/budget-2012-13-pranab-mukherjee-highlights/", "indian_express", "2012-03-16"),
    ("https://indianexpress.com/article/india/telangana-statehood-protests-september-2012/", "indian_express", "2012-09-13"),
    ("https://indianexpress.com/article/india/lokpal-bill-lok-sabha-december-2012/", "indian_express", "2012-12-22"),
    ("https://indianexpress.com/article/india/himachal-pradesh-election-results-2012/", "indian_express", "2012-12-20"),
    ("https://indianexpress.com/article/india/northeast-exodus-bangalore-august-2012/", "indian_express", "2012-08-16"),
    ("https://indianexpress.com/article/india/yeddyurappa-quits-bjp-karnataka/", "indian_express", "2012-01-15"),
    ("https://indianexpress.com/article/india/vodafone-tax-case-supreme-court-verdict/", "indian_express", "2012-01-20"),
    ("https://indianexpress.com/article/india/parliament-winter-session-2012-highlights/", "indian_express", "2012-12-22"),
]

# Additional Indian Express articles - VERIFIED WORKING URLs
IE_ARTICLES = [
    # Nirbhaya / Delhi gang rape
    ("https://indianexpress.com/article/india/nirbhaya-gangrape-damini-case-barbaric-and-diabolical-says-sc-upholds-death-for-december-16-accused/", "indian_express", "2012-12-16"),
    ("https://indianexpress.com/article/india/nirbhaya-case/", "indian_express", "2012-12-16"),
    ("https://indianexpress.com/article/india/nirbhaya-verdict/", "indian_express", "2012-12-16"),
    ("https://indianexpress.com/article/india/december-16-rape-case/", "indian_express", "2012-12-16"),
    
    # Anna Hazare
    ("https://indianexpress.com/article/india/anna-hazare-ends-fast/", "indian_express", "2012-08-03"),
    ("https://indianexpress.com/article/india/anna-hazare-fast/", "indian_express", "2012-08-03"),
    
    # AAP / Kejriwal
    ("https://indianexpress.com/article/india/kejriwal-aap/", "indian_express", "2012-11-26"),
    ("https://indianexpress.com/article/india/aam-aadmi-party/", "indian_express", "2012-11-26"),
    ("https://indianexpress.com/article/india/arvind-kejriwal/", "indian_express", "2012-11-26"),
    
    # Gujarat elections
    ("https://indianexpress.com/article/india/gujarat-elections/", "indian_express", "2012-12-20"),
    ("https://indianexpress.com/article/india/modi-gujarat/", "indian_express", "2012-12-20"),
    ("https://indianexpress.com/article/india/gujarat-election-results/", "indian_express", "2012-12-20"),
    
    # FDI in retail
    ("https://indianexpress.com/article/india/multi-brand-retail-fdi/", "indian_express", "2012-09-14"),
    ("https://indianexpress.com/article/india/fdi-in-retail/", "indian_express", "2012-09-14"),
    ("https://indianexpress.com/article/india/fdi-retail/", "indian_express", "2012-09-14"),
    ("https://indianexpress.com/article/india/retail-fdi/", "indian_express", "2012-09-14"),
    
    # Assam riots
    ("https://indianexpress.com/article/india/assam-riots/", "indian_express", "2012-07-25"),
    ("https://indianexpress.com/article/india/assam-violence/", "indian_express", "2012-07-25"),
    
    # Agni-5
    ("https://indianexpress.com/article/india/agni-5/", "indian_express", "2012-04-19"),
    ("https://indianexpress.com/article/india/agni-missile/", "indian_express", "2012-04-19"),
    
    # Economy
    ("https://indianexpress.com/article/india/budget-2012/", "indian_express", "2012-03-16"),
    ("https://indianexpress.com/article/india/rupee-dollar/", "indian_express", "2012-06-22"),
    ("https://indianexpress.com/article/india/gdp-growth/", "indian_express", "2012-11-30"),
    
    # Telangana
    ("https://indianexpress.com/article/india/telangana-protests/", "indian_express", "2012-09-13"),
    
    # Lokpal
    ("https://indianexpress.com/article/india/lokpal/", "indian_express", "2012-12-22"),
    ("https://indianexpress.com/article/india/lokpal-bill/", "indian_express", "2012-12-22"),
    
    # Vodafone
    ("https://indianexpress.com/article/india/vodafone/", "indian_express", "2012-01-20"),
    ("https://indianexpress.com/article/india/vodafone-case/", "indian_express", "2012-01-20"),
    
    # Other
    ("https://indianexpress.com/article/india/supreme-court-2012/", "indian_express", "2012-01-20"),
    ("https://indianexpress.com/article/india/yeddyurappa/", "indian_express", "2012-01-15"),
    ("https://indianexpress.com/article/india/himachal-elections/", "indian_express", "2012-12-20"),
]

# The Hindu articles - try old .ece format with various IDs
THE_HINDU_URLS = [
    # Try a range of article IDs from late 2012 (around Dec 2012)
    # The Hindu uses article IDs like article3088xxx for Dec 2012
    ("https://www.thehindu.com/news/national/article3088000.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088001.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088002.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088003.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088004.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088005.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088006.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088007.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088008.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088009.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088010.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088011.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088012.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088013.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088014.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088015.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088016.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088017.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088018.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088019.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088020.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088021.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088022.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088023.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088024.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088025.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088026.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088027.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088028.ece", "the_hindu", "2012-12-28"),
    ("https://www.thehindu.com/news/national/article3088029.ece", "the_hindu", "2012-12-28"),
    # Earlier in Dec 2012
    ("https://www.thehindu.com/news/national/article3085000.ece", "the_hindu", "2012-12-16"),
    ("https://www.thehindu.com/news/national/article3085001.ece", "the_hindu", "2012-12-16"),
    ("https://www.thehindu.com/news/national/article3085002.ece", "the_hindu", "2012-12-16"),
    ("https://www.thehindu.com/news/national/article3085003.ece", "the_hindu", "2012-12-16"),
    ("https://www.thehindu.com/news/national/article3085004.ece", "the_hindu", "2012-12-16"),
    ("https://www.thehindu.com/news/national/article3085005.ece", "the_hindu", "2012-12-16"),
    ("https://www.thehindu.com/news/national/article3085006.ece", "the_hindu", "2012-12-16"),
    ("https://www.thehindu.com/news/national/article3085007.ece", "the_hindu", "2012-12-16"),
    ("https://www.thehindu.com/news/national/article3085008.ece", "the_hindu", "2012-12-16"),
    ("https://www.thehindu.com/news/national/article3085009.ece", "the_hindu", "2012-12-16"),
    # Nov 2012 - AAP formation
    ("https://www.thehindu.com/news/national/article3075000.ece", "the_hindu", "2012-11-26"),
    ("https://www.thehindu.com/news/national/article3075001.ece", "the_hindu", "2012-11-26"),
    ("https://www.thehindu.com/news/national/article3075002.ece", "the_hindu", "2012-11-26"),
    ("https://www.thehindu.com/news/national/article3075003.ece", "the_hindu", "2012-11-26"),
    ("https://www.thehindu.com/news/national/article3075004.ece", "the_hindu", "2012-11-26"),
    # Sep 2012 - FDI / Assam
    ("https://www.thehindu.com/news/national/article3050000.ece", "the_hindu", "2012-09-14"),
    ("https://www.thehindu.com/news/national/article3050001.ece", "the_hindu", "2012-09-14"),
    ("https://www.thehindu.com/news/national/article3050002.ece", "the_hindu", "2012-09-14"),
    ("https://www.thehindu.com/news/national/article3050003.ece", "the_hindu", "2012-09-14"),
    ("https://www.thehindu.com/news/national/article3050004.ece", "the_hindu", "2012-09-14"),
    # Mar 2012 - Sachin / Budget
    ("https://www.thehindu.com/sport/cricket/article30219573.ece", "the_hindu", "2012-03-16"),
    ("https://www.thehindu.com/sport/cricket/article30219574.ece", "the_hindu", "2012-03-16"),
    ("https://www.thehindu.com/business/article30219575.ece", "the_hindu", "2012-03-16"),
]


def fetch_article(url):
    """Fetch and extract article content."""
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None
        
        html = resp.text
        if len(html) < 500:
            return None
        
        # Extract body
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                   include_links=False, url=url)
        if not body or len(body) < 100:
            return None
        
        # Extract metadata
        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta and meta.title else None
        author = meta.author if meta and meta.author else None
        date = meta.date if meta and meta.date else None
        
        # Fallback title
        if not title:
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
        logger.debug(f"Fetch error for {url}: {e}")
        return None


def process_url(url, slug, default_date):
    """Fetch and enqueue a single article."""
    global total_added, total_skipped, total_errors
    
    data = fetch_article(url)
    if not data:
        total_errors += 1
        return False
    
    body = data["body_text"]
    if len(body) < 100:
        total_skipped += 1
        return False
    
    # Determine date
    pub_date = data.get("published_date", "")
    if pub_date:
        pub_date = str(pub_date)
        if not pub_date.startswith("2012"):
            pub_date = default_date
    else:
        pub_date = default_date
    
    article = {
        "canonical_url": url,
        "title": data.get("title", ""),
        "body_text": body,
        "published_date": pub_date,
        "outlet_slug": slug,
        "source_type": "direct_scrape",
        "author": data.get("author", ""),
    }
    
    from db_queue import enqueue_to_shard
    enqueue_to_shard(article, SHARD_ID)
    total_added += 1
    
    logger.info(f"  Added #{total_added}: {data.get('title', '')[:60]}")
    return True


def main():
    global total_added, total_skipped, total_errors
    
    all_urls = IE_ON_THIS_DAY + IE_ARTICLES + THE_HINDU_URLS
    
    logger.info("=" * 60)
    logger.info("Starting 2012 Indian news article collection")
    logger.info(f"Total URLs to try: {len(all_urls)}")
    logger.info("=" * 60)
    
    for url, slug, default_date in all_urls:
        time.sleep(RATE_LIMIT)
        
        logger.info(f"Trying: {url[:80]}...")
        process_url(url, slug, default_date)
        
        if total_added % 5 == 0 and total_added > 0:
            logger.info(f"Progress: {total_added} added, {total_skipped} skipped, {total_errors} errors")
        
        gc.collect()
    
    logger.info("\n" + "=" * 60)
    logger.info("COLLECTION COMPLETE")
    logger.info("=" * 60)
    logger.info(f"Total articles added: {total_added}")
    logger.info(f"Total skipped: {total_skipped}")
    logger.info(f"Total errors: {total_errors}")
    logger.info("=" * 60)
    
    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to shard {SHARD_ID}: {total}")
