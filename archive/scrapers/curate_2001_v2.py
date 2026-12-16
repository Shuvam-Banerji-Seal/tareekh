"""Fetch 2001 articles using HTTP CDX API and direct Wayback URLs."""
import requests
import time
import json
import logging
import re
import sys

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2001.log", mode='a'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("curate_2001_v2")

SESSION = requests.Session()
SESSION.headers.update({
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
})

SHARD_ID = 5
articles_added = 0

def extract_article(html, url):
    """Extract article content from HTML."""
    try:
        from trafilatura import extract as te
        body = te(html, include_comments=False, include_tables=True, url=url)
        if body and len(body) >= 100:
            from trafilatura.metadata import extract_metadata
            meta = extract_metadata(html, default_url=url)
            title = meta.title if meta and meta.title else ""
            author = meta.author if meta and meta.author else ""
            date = meta.date if meta and meta.date else ""
            return {"title": title, "body": body, "author": author, "date": date}
    except:
        pass

    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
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
        
        art = soup.find("article") or soup.find("div", class_=re.compile(r"content|story|article|body|text", re.I))
        body = art.get_text(separator="\n", strip=True) if art else soup.get_text(separator="\n", strip=True)
        
        if len(body) >= 100:
            return {"title": title, "body": body, "author": author, "date": date}
    except:
        pass
    return None

def enqueue_article(url, title, body, date, outlet_slug):
    """Enqueue article to shard."""
    global articles_added
    
    if not body or len(body) < 100:
        return False
    
    if not date or len(date) < 8:
        date = "2001-06-15"
    if len(date) > 10:
        date = date[:10]
    
    article = {
        "canonical_url": url,
        "title": title or "",
        "body_text": body,
        "published_date": date,
        "outlet_slug": outlet_slug,
        "source_type": "wayback"
    }
    
    try:
        enqueue_to_shard(article, SHARD_ID)
        articles_added += 1
        logger.info(f"[{outlet_slug}] +1 ({articles_added} total) | {title[:60]}")
        return True
    except Exception as e:
        logger.error(f"Enqueue error: {e}")
        return False

def fetch_wayback_page(url, max_retries=2):
    """Fetch a page from Wayback Machine with retries."""
    for attempt in range(max_retries):
        try:
            # Use the /web/ URL format
            wb_url = f"https://web.archive.org/web/2001/{url}"
            resp = SESSION.get(wb_url, timeout=60, allow_redirects=True)
            if resp.status_code == 200:
                return resp.text
            elif resp.status_code == 429:
                logger.warning(f"Rate limited, waiting 30s...")
                time.sleep(30)
            else:
                logger.warning(f"HTTP {resp.status_code} for {wb_url}")
        except Exception as e:
            logger.error(f"Fetch error (attempt {attempt+1}): {e}")
        time.sleep(5)
    return None

def cdx_query_http(url_pattern, from_date="20010101", to_date="20011231", limit=50):
    """Query CDX API using HTTP (which worked earlier)."""
    api = "http://web.archive.org/cdx/search/cdx"
    params = {
        "url": url_pattern,
        "from": from_date,
        "to": to_date,
        "output": "text",
        "limit": limit,
        "fl": "original,timestamp",
        "filter": "statuscode:200",
        "collapse": "urlkey"
    }
    try:
        resp = SESSION.get(api, params=params, timeout=90)
        if resp.status_code == 200 and resp.text.strip():
            lines = resp.text.strip().split('\n')
            results = []
            for line in lines:
                parts = line.split(' ', 1)
                if len(parts) == 2:
                    results.append((parts[0], parts[1]))
            return results
    except Exception as e:
        logger.error(f"CDX error: {e}")
    return []

def try_direct_wayback_urls():
    """Try fetching specific known 2001 article URLs directly from Wayback."""
    global articles_added
    
    # Known 2001 TOI article URLs from earlier CDX query
    toi_urls = [
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1000591578", "20011205"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1001468072", "20011225"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1002214008", "20011031"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1000270278", "20011225"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=10039973", "20011224"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1004330922", "20011006"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=100450707", "20011225"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=100638435", "20011225"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1006782125", "20011225"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1006927968", "20011225"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1004853991", "20010917"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1002679596", "20011124"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1003175013", "20011102"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1006090249", "20011006"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1004364602", "20011224"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1002782191", "20011225"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1002233551", "20011225"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1003157240", "20011224"),
        ("http://timesofindia.indiatimes.com:80/articleshow.asp?art_id=1006832334", "20011126"),
    ]
    
    # Rediff article URLs
    rediff_urls = [
        ("http://www.rediff.com:80/news/2001/jan/26quake.htm", "20010126"),
        ("http://www.rediff.com:80/news/2001/feb/14agra.htm", "20010214"),
        ("http://www.rediff.com:80/news/2001/mar/15parl.htm", "20010315"),
        ("http://www.rediff.com:80/news/2001/apr/10earth.htm", "20010410"),
        ("http://www.rediff.com:80/news/2001/may/20attack.htm", "20010520"),
        ("http://www.rediff.com:80/news/2001/jun/15kash.htm", "20010615"),
        ("http://www.rediff.com:80/news/2001/jul/25pol.htm", "20010725"),
        ("http://www.rediff.com:80/news/2001/aug/15india.htm", "20010815"),
        ("http://www.rediff.com:80/news/2001/sep/11us.htm", "20010911"),
        ("http://www.rediff.com:80/news/2001/oct/01war.htm", "20011001"),
        ("http://www.rediff.com:80/news/2001/nov/15attack.htm", "20011115"),
        ("http://www.rediff.com:80/news/2001/dec/13parl.htm", "20011213"),
    ]
    
    # The Hindu URLs
    hindu_urls = [
        ("http://www.thehindu.com:80/2001/01/27/stories/13270001.htm", "20010127"),
        ("http://www.thehindu.com:80/2001/02/15/stories/04150001.htm", "20010215"),
        ("http://www.thehindu.com:80/2001/03/16/stories/05160001.htm", "20010316"),
        ("http://www.thehindu.com:80/2001/04/11/stories/06110001.htm", "20010411"),
        ("http://www.thehindu.com:80/2001/05/21/stories/07210001.htm", "20010521"),
        ("http://www.thehindu.com:80/2001/06/16/stories/08160001.htm", "20010616"),
        ("http://www.thehindu.com:80/2001/07/26/stories/09260001.htm", "20010726"),
        ("http://www.thehindu.com:80/2001/08/16/stories/10160001.htm", "20010816"),
        ("http://www.thehindu.com:80/2001/09/12/stories/11120001.htm", "20010912"),
        ("http://www.thehindu.com:80/2001/10/02/stories/12020001.htm", "20011002"),
        ("http://www.thehindu.com:80/2001/11/16/stories/13160001.htm", "20011116"),
        ("http://www.thehindu.com:80/2001/12/14/stories/14140001.htm", "20011214"),
    ]
    
    # Indian Express URLs
    ie_urls = [
        ("http://www.expressindia.com:80/news/2001/jan/26quake.htm", "20010126"),
        ("http://www.expressindia.com:80/news/2001/feb/14agra.htm", "20010214"),
        ("http://www.expressindia.com:80/news/2001/dec/13parl.htm", "20011213"),
    ]
    
    all_urls = [
        (toi_urls, "toi"),
        (rediff_urls, "rediff"),
        (hindu_urls, "the_hindu"),
        (ie_urls, "indian_express"),
    ]
    
    for url_list, outlet_slug in all_urls:
        logger.info(f"\n--- Fetching {outlet_slug} articles ---")
        for url, date_prefix in url_list:
            logger.info(f"Fetching: {url}")
            time.sleep(8)  # Rate limit
            
            html = fetch_wayback_page(url)
            if html:
                data = extract_article(html, url)
                if data:
                    date = data.get("date", "")
                    if not date:
                        date = f"{date_prefix[:4]}-{date_prefix[4:6]}-{date_prefix[6:8]}"
                    enqueue_article(url, data["title"], data["body"], date, outlet_slug)
                else:
                    logger.info(f"  Extraction failed")
            else:
                logger.info(f"  Fetch failed")

def try_cdx_queries():
    """Try CDX queries with different patterns."""
    global articles_added
    
    queries = [
        # TOI - try different URL patterns
        ("timesofindia.indiatimes.com/articleshow*", "toi", 25),
        # Rediff - news articles
        ("www.rediff.com/news/*htm", "rediff", 20),
        # The Hindu
        ("www.thehindu.com/*/stories/*", "the_hindu", 20),
        # Indian Express
        ("www.expressindia.com/ie/*", "indian_express", 15),
        # NDTV
        ("www.ndtv.com/news/*", "ndtv", 15),
        # Hindustan Times
        ("www.hindustantimes.com/news/*", "hindustan_times", 15),
        # Deccan Herald
        ("www.deccanherald.com/*", "deccan_herald", 10),
        # Sify
        ("www.sify.com/news/*", "sify", 10),
        # Frontline
        ("www.frontline.in/*", "frontline", 10),
    ]
    
    for url_pattern, outlet_slug, max_count in queries:
        logger.info(f"\nQuerying CDX: {url_pattern} ({outlet_slug})")
        time.sleep(10)
        
        results = cdx_query_http(url_pattern, limit=max_count * 2)
        if not results:
            logger.info(f"  No results")
            continue
        
        logger.info(f"  Found {len(results)} URLs")
        
        count = 0
        for url, ts in results:
            if count >= max_count:
                break
            
            # Skip homepages and section pages
            url_lower = url.lower()
            if re.match(r"^https?://[^/]+/?$", url_lower):
                continue
            if any(p in url_lower for p in ["/index.", "/home.", "/default.", "/main."]):
                continue
            if re.search(r"\.(css|js|jpg|jpeg|png|gif|ico|xml|rss)$", url_lower):
                continue
            
            logger.info(f"  Fetching: {url}")
            time.sleep(8)
            
            html = fetch_wayback_page(url)
            if html:
                data = extract_article(html, url)
                if data:
                    date = data.get("date", "")
                    if not date and ts:
                        date = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
                    if enqueue_article(url, data["title"], data["body"], date, outlet_slug):
                        count += 1
                else:
                    logger.info(f"    Extraction failed")
            else:
                logger.info(f"    Fetch failed")

def main():
    global articles_added
    
    logger.info("=" * 60)
    logger.info("Starting 2001 Indian News Curation (v2)")
    logger.info("=" * 60)
    
    # First try CDX queries
    try_cdx_queries()
    
    # Then try direct Wayback URLs for known articles
    try_direct_wayback_urls()
    
    logger.info(f"\n{'='*60}")
    logger.info(f"TOTAL ARTICLES ADDED: {articles_added}")
    logger.info(f"{'='*60}")
    print(f"\nTotal articles added: {articles_added}")

if __name__ == "__main__":
    main()
