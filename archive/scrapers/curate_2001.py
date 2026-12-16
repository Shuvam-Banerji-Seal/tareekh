"""Curate 2001 Indian news articles from Wayback Machine."""
import requests
import time
import json
import logging
import re
import sys
import os

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2001.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("curate_2001")

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"})

RATE_LIMIT = 4  # seconds between requests
SHARD_ID = 5
articles_added = 0
urls_attempted = 0

def rate_limit():
    time.sleep(RATE_LIMIT)

def cdx_query(url_pattern, from_date="20010101", to_date="20011231", limit=50):
    """Query Wayback Machine CDX API for URLs."""
    api = "http://web.archive.org/cdx/search/cdx"
    params = {
        "url": url_pattern,
        "from": from_date,
        "to": to_date,
        "output": "json",
        "limit": limit,
        "fl": "original,timestamp",
        "filter": "statuscode:200",
        "collapse": "urlkey"
    }
    try:
        rate_limit()
        resp = SESSION.get(api, params=params, timeout=60)
        if resp.status_code == 200:
            data = resp.json()
            if len(data) > 1:
                return data[1:]  # Skip header row
        logger.warning(f"CDX query failed for {url_pattern}: status={resp.status_code}")
    except Exception as e:
        logger.error(f"CDX error for {url_pattern}: {e}")
    return []

def fetch_wayback(url, timestamp):
    """Fetch a page from the Wayback Machine."""
    wb_url = f"https://web.archive.org/web/{timestamp}id_/{url}"
    try:
        rate_limit()
        resp = SESSION.get(wb_url, timeout=45)
        if resp.status_code == 200:
            return resp.text
        logger.warning(f"Wayback fetch failed for {wb_url}: status={resp.status_code}")
    except Exception as e:
        logger.error(f"Wayback fetch error for {wb_url}: {e}")
    return None

def extract_article(html, url):
    """Extract article content from HTML using trafilatura."""
    try:
        from trafilatura import extract as te
        body = te(html, include_comments=False, include_tables=True, url=url)
        if body and len(body) >= 100:
            from trafilatura.metadata import extract_metadata
            meta = extract_metadata(html, default_url=url)
            title = meta.title if meta and meta.title else ""
            author = meta.author if meta and meta.author else ""
            date = meta.date if meta and meta.date else ""
            return {
                "title": title,
                "body": body,
                "author": author,
                "date": date
            }
    except Exception as e:
        logger.debug(f"Trafilatura extraction failed: {e}")

    # Fallback to BeautifulSoup
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        
        # Remove script and style elements
        for tag in soup(["script", "style", "nav", "header", "footer"]):
            tag.decompose()
        
        title = ""
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"]
        elif soup.title:
            title = soup.title.string or ""
        
        author = ""
        date = ""
        for m in soup.find_all("meta"):
            if m.get("name") == "author" and m.get("content"):
                author = m["content"]
            if m.get("property") == "article:published_time" and m.get("content"):
                date = m["content"][:10]
        
        # Try to find article body
        art = soup.find("article") or soup.find("div", class_=re.compile(r"content|story|article|body|text", re.I))
        if art:
            body = art.get_text(separator="\n", strip=True)
        else:
            body = soup.get_text(separator="\n", strip=True)
        
        if len(body) >= 100:
            return {"title": title, "body": body, "author": author, "date": date}
    except Exception as e:
        logger.debug(f"BeautifulSoup extraction failed: {e}")
    
    return None

def derive_outlet_slug(url):
    """Derive outlet slug from URL."""
    url_lower = url.lower()
    if "timesofindia" in url_lower or "indiatimes.com" in url_lower:
        return "toi"
    elif "thehindu" in url_lower:
        return "the_hindu"
    elif "indianexpress" in url_lower or "expressindia" in url_lower:
        return "indian_express"
    elif "hindustantimes" in url_lower:
        return "hindustan_times"
    elif "ndtv" in url_lower:
        return "ndtv"
    elif "rediff" in url_lower:
        return "rediff"
    elif "deccanherald" in url_lower:
        return "deccan_herald"
    elif "telegraphindia" in url_lower:
        return "the_telegraph"
    elif "tribuneindia" in url_lower:
        return "the_tribune"
    elif "outlookindia" in url_lower:
        return "outlook"
    elif "frontline" in url_lower:
        return "frontline"
    elif "sify" in url_lower:
        return "sify"
    elif "indiatoday" in url_lower:
        return "india_today"
    elif "newindpress" in url_lower:
        return "newindpress"
    else:
        return "unknown"

def is_article_url(url):
    """Check if URL looks like an article (not a homepage/section page)."""
    url_lower = url.lower()
    
    # Skip homepages and section pages
    skip_patterns = [
        r"^https?://[^/]+/?$",
        r"/(index|home|default)\.(html|htm|asp)$",
        r"/(news|sports|business|entertainment|world|india)/?$",
        r"\.(css|js|jpg|jpeg|png|gif|ico|xml)$",
        r"/(rss|feed|sitemap)",
        r"/(login|register|subscribe|contact|about)",
    ]
    for pat in skip_patterns:
        if re.search(pat, url_lower):
            return False
    
    # Prefer URLs with article-like patterns
    article_patterns = [
        r"articleshow",
        r"/news/",
        r"/\d{4}/\d{2}/",
        r"/article",
        r"/story",
        r"/\d+\.htm",
        r"art_id=",
        r"art_ID=",
    ]
    for pat in article_patterns:
        if re.search(pat, url_lower):
            return True
    
    # If URL has a meaningful path (not just domain)
    from urllib.parse import urlparse
    parsed = urlparse(url)
    path = parsed.path
    if path and path != "/" and len(path) > 5:
        return True
    
    return False

def clean_wayback_url(url):
    """Remove Wayback Machine prefixes from URLs."""
    # Remove web.archive.org/web/timestampid_/ prefix
    url = re.sub(r"https?://web\.archive\.org/web/\d+(?:id_)?/", "", url)
    return url

def enqueue_article(url, title, body, date, outlet_slug, source_type="wayback"):
    """Enqueue a single article to the shard."""
    global articles_added
    
    if not body or len(body) < 100:
        logger.debug(f"Body too short ({len(body) if body else 0} chars): {url}")
        return False
    
    if not date or len(date) < 8:
        date = "2001-06-15"  # Default mid-2001
    
    # Clean up date
    if len(date) > 10:
        date = date[:10]
    
    article = {
        "canonical_url": url,
        "title": title or "",
        "body_text": body,
        "published_date": date,
        "outlet_slug": outlet_slug,
        "source_type": source_type
    }
    
    try:
        enqueue_to_shard(article, SHARD_ID)
        articles_added += 1
        logger.info(f"[{outlet_slug}] +1 ({articles_added} total) | {title[:60]}")
        return True
    except Exception as e:
        logger.error(f"Enqueue error: {e}")
        return False

def process_cdx_results(results, outlet_slug, max_articles=15):
    """Process CDX results: fetch and extract articles."""
    global urls_attempted
    processed = 0
    
    for row in results:
        if processed >= max_articles:
            break
        
        original_url = row[0]
        timestamp = row[1]
        
        # Skip non-article URLs
        if not is_article_url(original_url):
            continue
        
        urls_attempted += 1
        logger.info(f"Fetching: {original_url} (ts={timestamp})")
        
        html = fetch_wayback(original_url, timestamp)
        if not html:
            continue
        
        data = extract_article(html, original_url)
        if not data:
            continue
        
        # Use the original URL (cleaned)
        clean_url = clean_wayback_url(original_url)
        
        # Determine date
        date = data.get("date", "")
        if not date and timestamp:
            # Extract date from timestamp (YYYYMMDDHHmmss)
            try:
                date = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"
            except:
                date = "2001-06-15"
        
        if enqueue_article(clean_url, data["title"], data["body"], date, outlet_slug):
            processed += 1
    
    return processed

def main():
    global articles_added, urls_attempted
    
    logger.info("=" * 60)
    logger.info("Starting 2001 Indian News Article Curation")
    logger.info("=" * 60)
    
    # Define search queries for CDX API
    cdx_queries = [
        # TOI articleshow pages
        ("timesofindia.indiatimes.com/articleshow*", "toi", 20),
        # Rediff news articles  
        ("www.rediff.com/news/*/2001/*htm", "rediff", 15),
        ("www.rediff.com/news/*/*2001*.htm", "rediff", 10),
        # The Hindu
        ("www.thehindu.com/2001/*/*/*article*", "the_hindu", 15),
        ("www.thehindu.com/2001/*", "the_hindu", 15),
        # Indian Express / ExpressIndia
        ("www.expressindia.com/*", "indian_express", 15),
        ("www.indianexpress.com/*2001*", "indian_express", 10),
        # NDTV
        ("www.ndtv.com/2001*", "ndtv", 10),
        ("ndtv.com/news/*2001*", "ndtv", 10),
        # Hindustan Times
        ("www.hindustantimes.com/*2001*", "hindustan_times", 10),
        # Deccan Herald
        ("www.deccanherald.com/*2001*", "deccan_herald", 10),
        # Outlook India
        ("www.outlookindia.com/*2001*", "outlook", 10),
        # Sify
        ("www.sify.com/news/*", "sify", 10),
        # Frontline
        ("www.frontline.in/*2001*", "frontline", 10),
        # Tribune India
        ("www.tribuneindia.com/2001*", "the_tribune", 10),
        # Telegraph India
        ("www.telegraphindia.com/*2001*", "the_telegraph", 10),
    ]
    
    for url_pattern, outlet_slug, max_count in cdx_queries:
        logger.info(f"\n--- Querying CDX: {url_pattern} ({outlet_slug}) ---")
        results = cdx_query(url_pattern, limit=max_count * 2)  # Get extra to filter
        if results:
            logger.info(f"Found {len(results)} URLs for {outlet_slug}")
            processed = process_cdx_results(results, outlet_slug, max_articles=max_count)
            logger.info(f"Processed {processed} articles for {outlet_slug}")
        else:
            logger.info(f"No results for {outlet_slug}")
    
    # Also try specific known article URLs for major events
    logger.info("\n--- Fetching specific known 2001 event articles ---")
    
    specific_articles = [
        # Gujarat Earthquake coverage
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1000591578", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1001468072", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1002214008", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1000270278", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=10039973", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1004330922", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=100450707", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=100638435", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1006782125", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1006927968", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1004853991", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1002679596", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1003175013", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1006090249", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1004364602", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1002782191", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1002233551", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1003157240", "toi"),
        ("https://timesofindia.indiatimes.com/articleshow.asp?art_id=1006832334", "toi"),
    ]
    
    for url, outlet_slug in specific_articles:
        logger.info(f"Fetching specific article: {url}")
        # Use Wayback availability API
        try:
            rate_limit()
            avail_resp = SESSION.get(
                f"https://archive.org/wayback/available?url={url}&timestamp=20010615",
                timeout=20
            )
            if avail_resp.status_code == 200:
                avail_data = avail_resp.json()
                snap = avail_data.get("archived_snapshots", {}).get("closest", {})
                if snap.get("available"):
                    wb_url = snap.get("url")
                    ts = snap.get("timestamp", "20010615000000")
                    logger.info(f"  Wayback snapshot: {wb_url}")
                    
                    rate_limit()
                    resp = SESSION.get(wb_url, timeout=45)
                    if resp.status_code == 200:
                        data = extract_article(resp.text, url)
                        if data:
                            date = data.get("date", "")
                            if not date:
                                date = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
                            enqueue_article(url, data["title"], data["body"], date, outlet_slug)
                        else:
                            logger.info(f"  Extraction failed")
                    else:
                        logger.info(f"  Fetch failed: {resp.status_code}")
                else:
                    logger.info(f"  No Wayback snapshot available")
            else:
                logger.info(f"  Availability API failed: {avail_resp.status_code}")
        except Exception as e:
            logger.error(f"  Error: {e}")
    
    logger.info("\n" + "=" * 60)
    logger.info(f"CURATION COMPLETE")
    logger.info(f"URLs attempted: {urls_attempted}")
    logger.info(f"Articles added: {articles_added}")
    logger.info("=" * 60)
    
    print(f"\nTotal articles added to shard: {articles_added}")

if __name__ == "__main__":
    main()
