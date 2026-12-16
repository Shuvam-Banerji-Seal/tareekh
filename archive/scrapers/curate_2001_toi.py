"""Fetch 2001 TOI articles from Wayback Machine."""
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
logger = logging.getLogger("curate_2001_toi")

SESSION = requests.Session()
SESSION.headers.update({
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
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
    except Exception as e:
        logger.debug(f"Trafilatura failed: {e}")

    # Fallback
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
        if art:
            body = art.get_text(separator="\n", strip=True)
        else:
            body = soup.get_text(separator="\n", strip=True)
        
        if len(body) >= 100:
            return {"title": title, "body": body, "author": author, "date": date}
    except Exception as e:
        logger.debug(f"BS4 failed: {e}")
    
    return None

def fetch_and_enqueue(url, timestamp, outlet_slug="toi"):
    """Fetch from Wayback and enqueue."""
    global articles_added
    
    wb_url = f"https://web.archive.org/web/{timestamp}id_/{url}"
    try:
        resp = SESSION.get(wb_url, timeout=60)
        if resp.status_code != 200:
            logger.warning(f"  HTTP {resp.status_code} for {wb_url}")
            return False
        
        data = extract_article(resp.text, url)
        if not data:
            logger.info(f"  Extraction failed for {url}")
            return False
        
        date = data.get("date", "")
        if not date and timestamp:
            date = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"
        if not date:
            date = "2001-06-15"
        if len(date) > 10:
            date = date[:10]
        
        article = {
            "canonical_url": url,
            "title": data["title"] or "",
            "body_text": data["body"],
            "published_date": date,
            "outlet_slug": outlet_slug,
            "source_type": "wayback"
        }
        
        enqueue_to_shard(article, SHARD_ID)
        articles_added += 1
        logger.info(f"[{outlet_slug}] +1 ({articles_added} total) | {data['title'][:60]}")
        return True
        
    except Exception as e:
        logger.error(f"  Error fetching {url}: {e}")
        return False

def cdx_query(url_pattern, from_date="20010101", to_date="20011231", limit=50):
    """Query CDX API using HTTPS."""
    api = "https://web.archive.org/cdx/search/cdx"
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

def main():
    global articles_added
    
    logger.info("=" * 50)
    logger.info("Fetching 2001 TOI articles from Wayback Machine")
    logger.info("=" * 50)
    
    # Query CDX for TOI articles from different time periods
    queries = [
        ("timesofindia.indiatimes.com/articleshow*", "20010101", "20010331", 20),  # Q1
        ("timesofindia.indiatimes.com/articleshow*", "20010401", "20010630", 20),  # Q2
        ("timesofindia.indiatimes.com/articleshow*", "20010701", "20010930", 20),  # Q3
        ("timesofindia.indiatimes.com/articleshow*", "20011001", "20011231", 20),  # Q4
    ]
    
    all_urls = []
    for pattern, from_d, to_d, limit in queries:
        logger.info(f"Querying CDX: {pattern} ({from_d} to {to_d})")
        time.sleep(5)
        results = cdx_query(pattern, from_d, to_d, limit)
        logger.info(f"  Found {len(results)} URLs")
        all_urls.extend(results)
    
    # Deduplicate
    seen = set()
    unique_urls = []
    for url, ts in all_urls:
        if url not in seen:
            seen.add(url)
            unique_urls.append((url, ts))
    
    logger.info(f"Total unique URLs: {len(unique_urls)}")
    
    # Filter to article URLs only
    article_urls = []
    for url, ts in unique_urls:
        if "articleshow" in url.lower() and "art_id" in url.lower():
            article_urls.append((url, ts))
    
    logger.info(f"Article URLs: {len(article_urls)}")
    
    # Fetch each article
    for url, ts in article_urls:
        logger.info(f"Fetching: {url}")
        time.sleep(6)  # Rate limit
        fetch_and_enqueue(url, ts, "toi")
    
    # Also try other outlets
    other_queries = [
        ("www.rediff.com/news/*/*htm", "20010101", "20011231", 20, "rediff"),
        ("www.thehindu.com/2001/*", "20010101", "20011231", 15, "the_hindu"),
        ("www.expressindia.com/*", "20010101", "20011231", 15, "indian_express"),
        ("www.deccanherald.com/*", "20010101", "20011231", 10, "deccan_herald"),
        ("www.outlookindia.com/*", "20010101", "20011231", 10, "outlook"),
        ("www.sify.com/news/*", "20010101", "20011231", 10, "sify"),
        ("www.frontline.in/*", "20010101", "20011231", 10, "frontline"),
        ("www.tribuneindia.com/2001*", "20010101", "20011231", 10, "the_tribune"),
    ]
    
    for pattern, from_d, to_d, limit, slug in other_queries:
        logger.info(f"\nQuerying CDX: {pattern} ({slug})")
        time.sleep(8)
        results = cdx_query(pattern, from_d, to_d, limit)
        if results:
            logger.info(f"  Found {len(results)} URLs for {slug}")
            count = 0
            for url, ts in results:
                if count >= limit:
                    break
                # Skip homepages and non-article URLs
                url_lower = url.lower()
                if re.match(r"^https?://[^/]+/?$", url_lower):
                    continue
                if any(p in url_lower for p in ["/index.", "/home.", "/default."]):
                    continue
                if re.search(r"\.(css|js|jpg|jpeg|png|gif|ico|xml|rss)$", url_lower):
                    continue
                
                logger.info(f"  Fetching: {url}")
                time.sleep(6)
                if fetch_and_enqueue(url, ts, slug):
                    count += 1
        else:
            logger.info(f"  No results for {slug}")
    
    logger.info(f"\n{'='*50}")
    logger.info(f"TOTAL ARTICLES ADDED: {articles_added}")
    logger.info(f"{'='*50}")
    print(f"\nTotal articles added: {articles_added}")

if __name__ == "__main__":
    main()
