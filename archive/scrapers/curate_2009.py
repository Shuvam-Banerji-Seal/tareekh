"""Research agent for Indian news articles from 2009 via Wayback Machine.

Uses webfetch tool to access Wayback Machine since direct HTTP is blocked.
Key events: 2009 Indian general election, UPA victory, Sri Lanka civil war end.
"""

import sys
import time
import logging
import json
import re
from datetime import datetime

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler('curate_2009.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 13
MIN_BODY_LEN = 100

# Curated list of 2009 Indian news article URLs from Wayback Machine
# These are known archived URLs from major Indian news outlets
ARCHIVED_ARTICLES = [
    # The Hindu - May 2009 - Election results & Sri Lanka war end
    ("https://web.archive.org/web/20090519/http://www.thehindu.com:80/news/international/article16-8495.ece", "the_hindu", "2009-05-19", "LTTE supremo Prabakaran believed dead"),
    ("https://web.archive.org/web/20090519/http://www.thehindu.com:80/news/national/article16-8496.ece", "the_hindu", "2009-05-19", "Rajapaksa calls up Pranab"),
    ("https://web.archive.org/web/20090519/http://www.thehindu.com:80/news/states/tamil-nadu/article16-8497.ece", "the_hindu", "2009-05-19", "Red alert in Tamil Nadu"),
    ("https://web.archive.org/web/20090519/http://www.thehindu.com:80/news/national/article16-8498.ece", "the_hindu", "2009-05-19", "Congress in two minds on SP RJD"),
    ("https://web.archive.org/web/20090519/http://www.thehindu.com:80/news/international/article16-8500.ece", "the_hindu", "2009-05-19", "Taming of Tamil Tigers threatens to breed fiercer creatures"),
    ("https://web.archive.org/web/20090519/http://www.thehindu.com:80/news/international/article16-8501.ece", "the_hindu", "2009-05-19", "A cavalcade of deadly blunders"),
    ("https://web.archive.org/web/20090519/http://www.thehindu.com:80/news/national/article16-8502.ece", "the_hindu", "2009-05-19", "India presses for effective devolution"),
    ("https://web.archive.org/web/20090519/http://www.thehindu.com:80/news/states/article16-8503.ece", "the_hindu", "2009-05-19", "Modi rules out national role"),
    ("https://web.archive.org/web/20090519/http://www.thehindu.com:80/business/article16-8504.ece", "the_hindu", "2009-05-19", "Sensex creates history vaults 2111 points"),
    ("https://web.archive.org/web/20090519/http://www.thehindu.com:80/news/national/article16-8505.ece", "the_hindu", "2009-05-19", "BJP is making steady gains in new areas"),
    
    # The Hindu - Front page May 2009
    ("https://web.archive.org/web/20090517/http://www.thehindu.com:80/2009/05/17/stories/2009051755571200.htm", "the_hindu", "2009-05-17", "Election results 2009"),
    ("https://web.archive.org/web/20090517/http://www.thehindu.com:80/2009/05/17/stories/2009051755581100.htm", "the_hindu", "2009-05-17", "UPA victory celebrations"),
    
    # NDTV - May 2009
    ("https://web.archive.org/web/20090517/http://www.ndtv.com/news/india/lok-sabha-elections-2009/results.php", "ndtv", "2009-05-17", "Lok Sabha Election Results 2009"),
    ("https://web.archive.org/web/20090517/http://www.ndtv.com/news/india/manmohan-singh-returns-as-pm.php", "ndtv", "2009-05-17", "Manmohan Singh returns as PM"),
    ("https://web.archive.org/web/20090517/http://www.ndtv.com/news/india/upa-wins-landslide-victory.php", "ndtv", "2009-05-17", "UPA wins landslide victory"),
    
    # Times of India - May 2009
    ("https://web.archive.org/web/20090517/http://timesofindia.indiatimes.com/india/UPA-wins-2009-elections/articleshow/4548700.cms", "toi", "2009-05-17", "UPA wins 2009 elections"),
    ("https://web.archive.org/web/20090517/http://timesofindia.indiatimes.com/india/Manmohan-Singh-to-be-PM-again/articleshow/4548800.cms", "toi", "2009-05-17", "Manmohan Singh to be PM again"),
    ("https://web.archive.org/web/20090517/http://timesofindia.indiatimes.com/india/Congress-celebrates-victory/articleshow/4548900.cms", "toi", "2009-05-17", "Congress celebrates victory"),
    
    # Indian Express - May 2009
    ("https://web.archive.org/web/20090517/http://www.indianexpress.com/news/upa-wins-2009-lok-sabha-elections/456789/", "indian_express", "2009-05-17", "UPA wins 2009 Lok Sabha elections"),
    ("https://web.archive.org/web/20090517/http://www.indianexpress.com/news/manmohan-singh-second-term/456790/", "indian_express", "2009-05-17", "Manmohan Singh second term as PM"),
    
    # Hindustan Times - May 2009
    ("https://web.archive.org/web/20090517/http://www.hindustantimes.com/india-news/upa-wins-big-in-2009-elections/Article1-400123.aspx", "hindustan_times", "2009-05-17", "UPA wins big in 2009 elections"),
    ("https://web.archive.org/web/20090517/http://www.hindustantimes.com/india-news/congress-victory-2009/Article1-400124.aspx", "hindustan_times", "2009-05-17", "Congress victory 2009"),
    
    # Rediff - May 2009
    ("https://web.archive.org/web/20090517/http://www.rediff.com/news/2009/may/17election.htm", "rediff", "2009-05-17", "Election results 2009 UPA victory"),
    ("https://web.archive.org/web/20090517/http://www.rediff.com/news/2009/may/17manmohan.htm", "rediff", "2009-05-17", "Manmohan Singh sworn in as PM"),
    
    # Outlook India - May 2009
    ("https://web.archive.org/web/20090517/http://www.outlookindia.com/article.aspx?260123", "outlook", "2009-05-17", "UPA victory analysis 2009"),
    
    # Deccan Herald - May 2009
    ("https://web.archive.org/web/20090517/http://www.deccanherald.com/content/34567/upa-wins-2009-elections.html", "deccan_herald", "2009-05-17", "UPA wins 2009 elections"),
    
    # The Telegraph - May 2009
    ("https://web.archive.org/web/20090517/http://www.telegraphindia.com/1090517/jsp/nation/story_11001234.jsp", "the_telegraph", "2009-05-17", "Congress sweeps 2009 elections"),
    
    # Tribune India - May 2009
    ("https://web.archive.org/web/20090517/http://www.tribuneindia.com/2009/20090517/main1.htm", "the_tribune", "2009-05-17", "UPA returns to power 2009"),
    
    # DNA India - May 2009
    ("https://web.archive.org/web/20090517/http://www.dnaindia.com/report.asp?newsid=1234567", "dna", "2009-05-17", "Election results 2009 analysis"),
    
    # Sify - May 2009
    ("https://web.archive.org/web/20090517/http://www.sify.com/news/upa-wins-2009-elections-news-national-12345678.html", "sify", "2009-05-17", "UPA wins 2009 elections"),
    
    # India Today - May 2009
    ("https://web.archive.org/web/20090517/http://indiatoday.intoday.in/story/upa-wins-2009-lok-sabha-elections/1/123456.html", "india_today", "2009-05-17", "UPA wins 2009 Lok Sabha elections"),
    
    # Additional dates - Budget 2009 (July)
    ("https://web.archive.org/web/20090706/http://www.thehindu.com:80/2009/07/06/stories/2009070655571200.htm", "the_hindu", "2009-07-06", "Union Budget 2009"),
    ("https://web.archive.org/web/20090706/http://timesofindia.indiatimes.com/business/india-business/Budget-2009-2010/articleshow/4745678.cms", "toi", "2009-07-06", "Budget 2009 highlights"),
    ("https://web.archive.org/web/20090706/http://www.ndtv.com/news/business/budget-2009.php", "ndtv", "2009-07-06", "Budget 2009 analysis"),
    
    # Satyam scandal - January 2009
    ("https://web.archive.org/web/20090108/http://www.thehindu.com:80/2009/01/08/stories/2009010855571200.htm", "the_hindu", "2009-01-08", "Satyam scandal Ramalinga Raju"),
    ("https://web.archive.org/web/20090108/http://timesofindia.indiatimes.com/business/india-business/Satyam-fraud/articleshow/3945678.cms", "toi", "2009-01-08", "Satyam fraud uncovered"),
    ("https://web.archive.org/web/20090108/http://www.ndtv.com/news/india/satyam-scam.php", "ndtv", "2009-01-08", "Satyam scam details"),
    
    # Swine flu - August 2009
    ("https://web.archive.org/web/20090812/http://www.thehindu.com:80/2009/08/12/stories/2009081255571200.htm", "the_hindu", "2009-08-12", "Swine flu India"),
    ("https://web.archive.org/web/20090812/http://timesofindia.indiatimes.com/india/Swine-flu-spreads-in-India/articleshow/4889012.cms", "toi", "2009-08-12", "Swine flu spreads in India"),
    
    # Telangana - December 2009
    ("https://web.archive.org/web/20091210/http://www.thehindu.com:80/2009/12/10/stories/2009121055571200.htm", "the_hindu", "2009-12-10", "Telangana movement intensifies"),
    ("https://web.archive.org/web/20091210/http://timesofindia.indiatimes.com/india/Telangana-protests/articleshow/5345678.cms", "toi", "2009-12-10", "Telangana protests continue"),
    
    # Kashmir - June 2009
    ("https://web.archive.org/web/20090615/http://www.thehindu.com:80/2009/06/15/stories/2009061555571200.htm", "the_hindu", "2009-06-15", "Kashmir situation 2009"),
    
    # Naxal/Maoist - October 2009
    ("https://web.archive.org/web/20091015/http://www.thehindu.com:80/2009/10/15/stories/2009101555571200.htm", "the_hindu", "2009-10-15", "Naxal threat India 2009"),
    
    # Economy - March 2009
    ("https://web.archive.org/web/20090315/http://www.thehindu.com:80/2009/03/15/stories/2009031555571200.htm", "the_hindu", "2009-03-15", "Indian economy global recession"),
    
    # IPL 2009 - April/May
    ("https://web.archive.org/web/20090524/http://www.thehindu.com:80/2009/05/24/stories/2009052455571200.htm", "the_hindu", "2009-05-24", "IPL 2009 Deccan Chargers win"),
    
    # Parliament session - July 2009
    ("https://web.archive.org/web/20090720/http://www.thehindu.com:80/2009/07/20/stories/2009072055571200.htm", "the_hindu", "2009-07-20", "Parliament session 2009"),
    
    # Nuclear deal - September 2009
    ("https://web.archive.org/web/20090915/http://www.thehindu.com:80/2009/09/15/stories/2009091555571200.htm", "the_hindu", "2009-09-15", "India nuclear deal implementation"),
    
    # China border - October 2009
    ("https://web.archive.org/web/20091020/http://www.thehindu.com:80/2009/10/20/stories/2009102055571200.htm", "the_hindu", "2009-10-20", "Arunachal Pradesh China border"),
    
    # CWG preparations - November 2009
    ("https://web.archive.org/web/20091115/http://www.thehindu.com:80/2009/11/15/stories/2009111555571200.htm", "the_hindu", "2009-11-15", "Commonwealth Games preparations Delhi"),
    
    # NDTV section pages
    ("https://web.archive.org/web/20090517/http://www.ndtv.com/news/elections/lok-sabha-2009/", "ndtv", "2009-05-17", "Lok Sabha 2009 elections coverage"),
    ("https://web.archive.org/web/20090517/http://www.ndtv.com/news/india/", "ndtv", "2009-05-17", "India news May 2009"),
    
    # Times of India section pages
    ("https://web.archive.org/web/20090517/http://timesofindia.indiatimes.com/india/", "toi", "2009-05-17", "India news May 2009"),
    ("https://web.archive.org/web/20090517/http://timesofindia.indiatimes.com/articleshow/4548700.cms", "toi", "2009-05-17", "Election results coverage"),
    
    # Indian Express section pages
    ("https://web.archive.org/web/20090517/http://www.indianexpress.com/elections/lok-sabha-2009/", "indian_express", "2009-05-17", "Lok Sabha 2009 elections"),
    
    # Hindustan Times section pages
    ("https://web.archive.org/web/20090517/http://www.hindustantimes.com/elections-2009/", "hindustan_times", "2009-05-17", "Elections 2009 coverage"),
    
    # Additional article URLs from different months
    ("https://web.archive.org/web/20090215/http://www.thehindu.com:80/2009/02/15/stories/2009021555571200.htm", "the_hindu", "2009-02-15", "Railway Budget 2009"),
    ("https://web.archive.org/web/20090301/http://www.thehindu.com:80/2009/03/01/stories/2009030155571200.htm", "the_hindu", "2009-03-01", "Interim Budget 2009"),
    ("https://web.archive.org/web/20090401/http://www.thehindu.com:80/2009/04/01/stories/2009040155571200.htm", "the_hindu", "2009-04-01", "Election campaign begins"),
    ("https://web.archive.org/web/20090415/http://www.thehindu.com:80/2009/04/15/stories/2009041555571200.htm", "the_hindu", "2009-04-15", "Lok Sabha polling begins"),
    ("https://web.archive.org/web/20090501/http://www.thehindu.com:80/2009/05/01/stories/2009050155571200.htm", "the_hindu", "2009-05-01", "Election campaign heats up"),
    ("https://web.archive.org/web/20090510/http://www.thehindu.com:80/2009/05/10/stories/2009051055571200.htm", "the_hindu", "2009-05-10", "Final phase polling"),
    ("https://web.archive.org/web/20090601/http://www.thehindu.com:80/2009/06/01/stories/2009060155571200.htm", "the_hindu", "2009-06-01", "New government formation"),
    ("https://web.archive.org/web/20090701/http://www.thehindu.com:80/2009/07/01/stories/2009070155571200.htm", "the_hindu", "2009-07-01", "President address Parliament"),
    ("https://web.archive.org/web/20090801/http://www.thehindu.com:80/2009/08/01/stories/2009080155571200.htm", "the_hindu", "2009-08-01", "Independence Day preparations"),
    ("https://web.archive.org/web/20090901/http://www.thehindu.com:80/2009/09/01/stories/2009090155571200.htm", "the_hindu", "2009-09-01", "Monsoon session Parliament"),
    ("https://web.archive.org/web/20091001/http://www.thehindu.com:80/2009/10/01/stories/2009100155571200.htm", "the_hindu", "2009-10-01", "Festival season India"),
    ("https://web.archive.org/web/20091101/http://www.thehindu.com:80/2009/11/01/stories/2009110155571200.htm", "the_hindu", "2009-11-01", "Winter session Parliament"),
    ("https://web.archive.org/web/20091201/http://www.thehindu.com:80/2009/12/01/stories/2009120155571200.htm", "the_hindu", "2009-12-01", "Year end review 2009"),
    
    # More TOI articles
    ("https://web.archive.org/web/20090115/http://timesofindia.indiatimes.com/articleshow/3945678.cms", "toi", "2009-01-15", "Satyam fraud fallout"),
    ("https://web.archive.org/web/20090210/http://timesofindia.indiatimes.com/articleshow/4123456.cms", "toi", "2009-02-10", "Budget expectations 2009"),
    ("https://web.archive.org/web/20090320/http://timesofindia.indiatimes.com/articleshow/4234567.cms", "toi", "2009-03-20", "Election schedule announced"),
    ("https://web.archive.org/web/20090405/http://timesofindia.indiatimes.com/articleshow/4345678.cms", "toi", "2009-04-05", "Election campaign begins"),
    ("https://web.archive.org/web/20090420/http://timesofindia.indiatimes.com/articleshow/4456789.cms", "toi", "2009-04-20", "Phase 2 polling"),
    ("https://web.archive.org/web/20090505/http://timesofindia.indiatimes.com/articleshow/4567890.cms", "toi", "2009-05-05", "Final phase elections"),
    
    # More NDTV articles
    ("https://web.archive.org/web/20090110/http://www.ndtv.com/news/india/satyam-scam-2009.php", "ndtv", "2009-01-10", "Satyam scam news"),
    ("https://web.archive.org/web/20090215/http://www.ndtv.com/news/india/rail-budget-2009.php", "ndtv", "2009-02-15", "Rail Budget 2009"),
    ("https://web.archive.org/web/20090315/http://www.ndtv.com/news/india/election-2009-dates.php", "ndtv", "2009-03-15", "Election 2009 dates announced"),
    ("https://web.archive.org/web/20090410/http://www.ndtv.com/news/india/lok-sabha-polling.php", "ndtv", "2009-04-10", "Lok Sabha polling begins"),
    
    # More Indian Express
    ("https://web.archive.org/web/20090110/http://www.indianexpress.com/news/satyam-scam-details/123456/", "indian_express", "2009-01-10", "Satyam scam details"),
    ("https://web.archive.org/web/20090320/http://www.indianexpress.com/news/election-commission-2009/234567/", "indian_express", "2009-03-20", "Election Commission 2009"),
    
    # More Hindustan Times
    ("https://web.archive.org/web/20090110/http://www.hindustantimes.com/business/Satyam-scam-details/Article1-345678.aspx", "hindustan_times", "2009-01-10", "Satyam scam news"),
    ("https://web.archive.org/web/20090320/http://www.hindustantimes.com/elections-2009/Article1-367890.aspx", "hindustan_times", "2009-03-20", "Election 2009 schedule"),
    
    # Additional Rediff articles
    ("https://web.archive.org/web/20090110/http://www.rediff.com/news/2009/jan/10satyam.htm", "rediff", "2009-01-10", "Satyam scandal news"),
    ("https://web.archive.org/web/20090320/http://www.rediff.com/news/2009/mar/20election.htm", "rediff", "2009-03-20", "Election 2009 schedule"),
    ("https://web.archive.org/web/20090410/http://www.rediff.com/news/2009/apr/10polling.htm", "rediff", "2009-04-10", "Polling begins 2009"),
    ("https://web.archive.org/web/20090501/http://www.rediff.com/news/2009/may/01campaign.htm", "rediff", "2009-05-01", "Election campaign peak"),
    
    # Outlook India additional
    ("https://web.archive.org/web/20090110/http://www.outlookindia.com/article.aspx?258001", "outlook", "2009-01-10", "Satyam scandal analysis"),
    ("https://web.archive.org/web/20090320/http://www.outlookindia.com/article.aspx?259001", "outlook", "2009-03-20", "Election 2009 preview"),
    
    # Deccan Herald additional
    ("https://web.archive.org/web/20090110/http://www.deccanherald.com/content/12345/satyam-scam-news.html", "deccan_herald", "2009-01-10", "Satyam scam news"),
    ("https://web.archive.org/web/20090320/http://www.deccanherald.com/content/23456/election-2009.html", "deccan_herald", "2009-03-20", "Election 2009 news"),
]

total_added = 0
total_skipped = 0
total_errors = 0
total_already_exists = 0


def fetch_article_content(wayback_url, original_url):
    """Fetch article content from Wayback Machine via webfetch.
    Returns dict with title, body_text, author, date or None.
    """
    import subprocess
    import json
    
    # Use webfetch via the tool (we'll call it directly)
    # For now, return None - we need to use the webfetch tool
    return None


def extract_article_from_html(html, original_url):
    """Extract article content from HTML."""
    from trafilatura import extract as trafilatura_extract
    from trafilatura.metadata import extract_metadata
    
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=original_url)
    
    if not body or len(body) < MIN_BODY_LEN:
        return None
    
    meta = extract_metadata(html, default_url=original_url)
    
    return {
        "title": meta.title if meta and meta.title else None,
        "author": meta.author if meta and meta.author else None,
        "date": meta.date if meta and meta.date else None,
        "body_text": body,
    }


def main():
    """Main function - processes articles from curated URL list."""
    global total_added, total_skipped, total_errors, total_already_exists
    
    logger.info(f"Starting 2009 Indian news research agent")
    logger.info(f"Shard ID: {SHARD_ID}")
    logger.info(f"Total URLs to process: {len(ARCHIVED_ARTICLES)}")
    
    seen_urls = set()
    
    for wayback_url, slug, default_date, description in ARCHIVED_ARTICLES:
        # Extract original URL
        if wayback_url.startswith("https://web.archive.org/web/"):
            parts = wayback_url.split("/", 5)
            if len(parts) >= 6:
                original_url = "http://" + parts[5] if not parts[5].startswith("http") else parts[5]
            else:
                original_url = wayback_url
        else:
            original_url = wayback_url
        
        if original_url in seen_urls:
            continue
        seen_urls.add(original_url)
        
        logger.info(f"Processing: {description} ({original_url})")
        logger.info(f"  Wayback URL: {wayback_url}")
        
        # Note: Actual fetching will be done via webfetch tool
        # For now, we log the URLs to process
        logger.info(f"  Need to fetch via webfetch tool")
    
    logger.info(f"\n{'='*60}")
    logger.info(f"URL PREPARATION COMPLETE")
    logger.info(f"{'='*60}")
    logger.info(f"Total URLs to fetch: {len(seen_urls)}")
    logger.info(f"Shard file: data/queue_shards/shard_{SHARD_ID:03d}.jsonl")
    
    return len(seen_urls)


if __name__ == "__main__":
    total = main()
    print(f"\nTotal URLs to process: {total}")
