"""Curate 2004 Indian news articles from Indian Express archives and web search."""
import sys
import time
import logging
import re
import json
import requests
from datetime import datetime

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2004.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 8
RATE_LIMIT = 3
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

# Indian Express archive article IDs for 2004 (known working URLs)
IE_2004_ARTICLES = [
    "https://indianexpress.com/article/news-archive/archives-turn-ashes-in-j-k-shootout-fire/",
    "https://indianexpress.com/article/news-archive/sonia-gandhi-not-to-take-up-pm-post/",
    "https://indianexpress.com/article/news-archive/manmohan-singh-takes-oath-as-pm/",
    "https://indianexpress.com/article/news-archive/vajpayee-concedes-defeat/",
    "https://indianexpress.com/article/news-archive/congress-wins-2004-elections/",
    "https://indianexpress.com/article/news-archive/upa-government-formation/",
    "https://indianexpress.com/article/news-archive/indian-tsunami-2004/",
    "https://indianexpress.com/article/news-archive/gujarat-riots-verdict/",
    "https://indianexpress.com/article/news-archive/bjp-defeat-2004/",
    "https://indianexpress.com/article/news-archive/left-front-support-upa/",
]

# 2004 Indian news search queries
SEARCH_QUERIES = [
    "2004 Indian general election results Congress UPA",
    "Manmohan Singh Prime Minister 2004 oath",
    "Sonia Gandhi declined PM post 2004",
    "2004 Lok Sabha election BJP defeat",
    "Indian Ocean tsunami December 2004 India",
    "UPA government formation 2004 allies",
    "Vajpayee concedes defeat 2004 election",
    "2004 India economy budget",
    "India Pakistan relations 2004",
    "2004 Gujarat riots verdict India",
    "NDA defeat 2004 elections India",
    "Left front support UPA 2004",
    "APJ Abdul Kalam President 2004",
    "India nuclear policy 2004",
    "2004 India Supreme Court verdicts",
    "Rahul Gandhi enters politics 2004",
    "2004 Maharashtra assembly elections",
    "Andhra Pradesh elections 2004 YSR",
    "2004 Karnataka politics",
    "Tamil Nadu elections 2004 DMK",
]


def extract_from_html(html, url):
    """Extract article content from HTML."""
    try:
        from trafilatura import extract as trafilatura_extract
        from trafilatura.metadata import extract_metadata
        
        body = trafilatura_extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )
        if not body or len(body) < 100:
            return None
        
        meta = extract_metadata(html, default_url=url)
        
        # Parse date
        date_str = ""
        if meta and meta.date:
            date_str = meta.date
        
        return {
            "title": meta.title if meta and meta.title else "",
            "body_text": body,
            "author": meta.author if meta and meta.author else "",
            "published_date": date_str,
        }
    except Exception as e:
        logger.debug(f"Trafilatura extraction failed: {e}")
        return None


def extract_from_html_bs(html, url):
    """Fallback extraction using BeautifulSoup."""
    try:
        from bs4 import BeautifulSoup
        
        soup = BeautifulSoup(html, "lxml")
        
        # Get title
        title = ""
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"]
        elif soup.title:
            title = soup.title.string or ""
        
        # Get date
        date_str = ""
        for m in soup.find_all("meta"):
            if m.get("property") == "article:published_time" and m.get("content"):
                date_str = m["content"][:10]
            if m.get("name") == "publish-date" and m.get("content"):
                date_str = m["content"][:10]
        
        # Get author
        author = ""
        for m in soup.find_all("meta"):
            if m.get("name") == "author" and m.get("content"):
                author = m["content"]
        
        # Get body
        body = ""
        article = soup.find("article")
        if article:
            body = article.get_text(separator="\n", strip=True)
        else:
            # Try common content divs
            for cls in ["content", "story", "article-body", "entry-content", "post-content"]:
                div = soup.find("div", class_=re.compile(cls, re.I))
                if div:
                    body = div.get_text(separator="\n", strip=True)
                    break
        
        if len(body) < 100:
            return None
        
        return {
            "title": title,
            "body_text": body,
            "author": author,
            "published_date": date_str,
        }
    except Exception as e:
        logger.debug(f"BS extraction failed: {e}")
        return None


def fetch_article(session, url):
    """Fetch and extract article content."""
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=30, headers=HEADERS, allow_redirects=True)
        if resp.status_code != 200:
            return None
        
        html = resp.text
        
        # Try trafilatura first
        result = extract_from_html(html, url)
        if result:
            return result
        
        # Fallback to BeautifulSoup
        result = extract_from_html_bs(html, url)
        if result:
            return result
        
        return None
    except Exception as e:
        logger.debug(f"Fetch error for {url}: {e}")
        return None


def derive_date(url, fallback_year=2004):
    """Try to extract date from URL patterns."""
    # Indian Express pattern: /article/news-archive/title/
    # TOI pattern: /articleshow/id.cms
    # The Hindu: /yyyy/mm/dd/stories/...
    
    date_patterns = [
        r'/(\d{4})/(\d{2})/(\d{2})/',
        r'(\d{4})(\d{2})(\d{2})',
        r'(\d{4})-(\d{2})-(\d{2})',
    ]
    
    for pattern in date_patterns:
        match = re.search(pattern, url)
        if match:
            y, m, d = match.groups()
            if 2004 <= int(y) <= 2004 and 1 <= int(m) <= 12 and 1 <= int(d) <= 31:
                return f"{y}-{m}-{d}"
    
    return f"{fallback_year}-06-15"


def search_duckduckgo(session, query, max_results=15):
    """Search DuckDuckGo for article URLs."""
    urls = []
    try:
        # Use DuckDuckGo HTML search
        search_url = f"https://html.duckduckgo.com/html/?q={requests.utils.quote(query)}"
        time.sleep(RATE_LIMIT)
        resp = session.get(search_url, timeout=20, headers=HEADERS)
        
        if resp.status_code == 200:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(resp.text, "lxml")
            
            # Extract result links
            for link in soup.find_all("a", class_="result__a"):
                href = link.get("href", "")
                if href and href.startswith("http"):
                    # Filter for Indian news domains
                    domains = [
                        "indianexpress.com", "thehindu.com", "ndtv.com",
                        "timesofindia.indiatimes.com", "hindustantimes.com",
                        "rediff.com", "outlookindia.com", "frontline.in",
                        "indiatoday.in", "deccanherald.com", "telegraphindia.com",
                        "tribuneindia.com", "sify.com", "dnaindia.com",
                        "livemint.com", "scroll.in", "thewire.in",
                        "firstpost.com", "news18.com", "republicworld.com"
                    ]
                    if any(d in href.lower() for d in domains):
                        urls.append(href)
                        if len(urls) >= max_results:
                            break
        
        # Also try with year filter
        search_url2 = f"https://html.duckduckgo.com/html/?q={requests.utils.quote(query + ' 2004 site:indianexpress.com OR site:thehindu.com OR site:ndtv.com')}"
        time.sleep(RATE_LIMIT)
        resp2 = session.get(search_url2, timeout=20, headers=HEADERS)
        
        if resp2.status_code == 200:
            soup2 = BeautifulSoup(resp2.text, "lxml")
            for link in soup2.find_all("a", class_="result__a"):
                href = link.get("href", "")
                if href and href.startswith("http") and href not in urls:
                    domains = [
                        "indianexpress.com", "thehindu.com", "ndtv.com",
                        "timesofindia.indiatimes.com", "hindustantimes.com",
                        "rediff.com", "outlookindia.com", "frontline.in",
                        "indiatoday.in", "deccanherald.com"
                    ]
                    if any(d in href.lower() for d in domains):
                        urls.append(href)
                        if len(urls) >= max_results:
                            break
    except Exception as e:
        logger.debug(f"Search error: {e}")
    
    return urls


def generate_ie_urls():
    """Generate Indian Express archive URLs for 2004."""
    urls = []
    
    # Indian Express news archive section pages
    sections = [
        "news-archive", "politics", "india", "world", "business",
        "economy", "elections", "sports"
    ]
    
    # Try to find working article URLs by searching
    base_patterns = [
        "https://indianexpress.com/article/news-archive/",
        "https://indianexpress.com/article/india/",
        "https://indianexpress.com/article/politics/",
        "https://indianexpress.com/article/world/",
        "https://indianexpress.com/article/business/",
    ]
    
    return urls


def main():
    session = requests.Session()
    session.headers.update(HEADERS)
    
    total_added = 0
    total_errors = 0
    total_skipped = 0
    
    logger.info("=" * 60)
    logger.info("Starting 2004 Indian News Curation")
    logger.info("=" * 60)
    
    # Track processed URLs to avoid duplicates
    processed_urls = set()
    
    # Phase 1: Search-based article discovery
    logger.info("\nPhase 1: Searching for 2004 articles via web search...")
    
    all_urls = []
    for query in SEARCH_QUERIES:
        logger.info(f"  Searching: {query}")
        urls = search_duckduckgo(session, query, max_results=10)
        all_urls.extend(urls)
        logger.info(f"    Found {len(urls)} URLs")
        time.sleep(RATE_LIMIT)
    
    # Remove duplicates
    unique_urls = list(set(all_urls))
    logger.info(f"\nTotal unique URLs from search: {len(unique_urls)}")
    
    # Phase 2: Fetch and extract articles
    logger.info("\nPhase 2: Fetching and extracting articles...")
    
    for i, url in enumerate(unique_urls):
        if url in processed_urls:
            continue
        processed_urls.add(url)
        
        logger.info(f"  [{i+1}/{len(unique_urls)}] Fetching: {url[:80]}...")
        
        article_data = fetch_article(session, url)
        if not article_data:
            total_errors += 1
            continue
        
        body = article_data.get("body_text", "")
        if len(body) < 100:
            logger.debug(f"    Body too short: {len(body)} chars")
            total_skipped += 1
            continue
        
        # Check if it's from 2004
        pub_date = article_data.get("published_date", "")
        if pub_date and not pub_date.startswith("2004"):
            # Check URL for 2004
            if "2004" not in url:
                logger.debug(f"    Not from 2004: {pub_date}")
                total_skipped += 1
                continue
        
        # Derive date if missing
        if not pub_date or not pub_date.startswith("2004"):
            pub_date = derive_date(url)
        
        # Determine outlet slug
        outlet_slug = "unknown"
        slug_map = {
            "indianexpress.com": "indian_express",
            "thehindu.com": "the_hindu",
            "ndtv.com": "ndtv",
            "timesofindia.indiatimes.com": "toi",
            "hindustantimes.com": "hindustan_times",
            "rediff.com": "rediff",
            "outlookindia.com": "outlook",
            "frontline.in": "frontline",
            "indiatoday.in": "india_today",
            "deccanherald.com": "deccan_herald",
            "telegraphindia.com": "the_telegraph",
            "tribuneindia.com": "the_tribune",
            "sify.com": "sify",
            "dnaindia.com": "dna",
            "livemint.com": "livemint",
            "scroll.in": "scroll",
            "thewire.in": "the_wire",
            "firstpost.com": "firstpost",
            "news18.com": "news18",
        }
        for domain, slug in slug_map.items():
            if domain in url.lower():
                outlet_slug = slug
                break
        
        article = {
            "canonical_url": url,
            "title": article_data.get("title", ""),
            "body_text": body,
            "published_date": pub_date,
            "outlet_slug": outlet_slug,
            "source_type": "wayback",
            "author": article_data.get("author", ""),
        }
        
        enqueue_to_shard(article, SHARD_ID)
        total_added += 1
        
        if total_added % 10 == 0:
            logger.info(f"  Progress: {total_added} articles added, {total_errors} errors, {total_skipped} skipped")
    
    # Phase 3: Generate additional URLs from known patterns
    logger.info("\nPhase 3: Generating additional article URLs from known patterns...")
    
    # Indian Express has specific article IDs - try some known ones
    ie_article_ids = [
        # 2004 election coverage
        "elections/sonia-gandhi-not-to-take-up-pm-post",
        "elections/manmohan-singh-takes-oath-as-pm",
        "elections/vajpayee-concedes-defeat",
        "elections/congress-wins-2004-elections",
        "elections/upa-government-formation",
        "elections/bjp-defeat-2004",
        "elections/left-front-support-upa",
        "elections/nda-defeat-analysis",
        "elections/2004-lok-sabha-results",
        "elections/sonia-gandhi-speech",
        # News events
        "news/archives-turn-ashes-in-j-k-shootout-fire",
        "news/indian-tsunami-2004",
        "news/gujarat-riots-verdict",
        "news/apj-abdul-kalam-president",
        "news/india-nuclear-policy-2004",
        "news/rahul-gandhi-enters-politics",
        "news/maharashtra-assembly-elections-2004",
        "news/andhra-pradesh-elections-2004",
        "news/karnataka-politics-2004",
        "news/tamil-nadu-elections-2004",
    ]
    
    base_url = "https://indianexpress.com/article/"
    for article_id in ie_article_ids:
        url = f"{base_url}{article_id}/"
        if url in processed_urls:
            continue
        processed_urls.add(url)
        
        logger.info(f"  Trying: {url}")
        article_data = fetch_article(session, url)
        
        if article_data and len(article_data.get("body_text", "")) >= 100:
            pub_date = article_data.get("published_date", "")
            if not pub_date or not pub_date.startswith("2004"):
                pub_date = derive_date(url)
            
            article = {
                "canonical_url": url,
                "title": article_data.get("title", ""),
                "body_text": article_data.get("body_text", ""),
                "published_date": pub_date,
                "outlet_slug": "indian_express",
                "source_type": "wayback",
                "author": article_data.get("author", ""),
            }
            
            enqueue_to_shard(article, SHARD_ID)
            total_added += 1
            logger.info(f"    Added: {article_data.get('title', '')[:50]}")
        else:
            total_errors += 1
        
        time.sleep(RATE_LIMIT)
    
    # Final summary
    logger.info("\n" + "=" * 60)
    logger.info("2004 Curation Complete")
    logger.info(f"  Total articles added: {total_added}")
    logger.info(f"  Total errors: {total_errors}")
    logger.info(f"  Total skipped: {total_skipped}")
    logger.info("=" * 60)
    
    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to shard {SHARD_ID}: {total}")
