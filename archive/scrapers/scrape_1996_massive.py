"""Massive 1996 article scraper using Wayback Machine CDX API.

Strategy:
1. CDX search for URLs containing '1996' in path for each domain
2. CDX search for specific 1996 event terms
3. Fetch via wayback, extract with trafilatura (min 100 chars for 1996)
4. Write to queue shard
"""
import sys, json, time, logging, re, os
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("/home/shuvam/codes/indian_news/data/logs/scrape_1996_massive.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("scrape_1996")

SHARD_ID = 0
RATE = 4  # seconds between wayback fetches
CDX_RATE = 3  # seconds between CDX queries
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}

# Domains with their outlet slugs and known 1996 path patterns
DOMAINS = [
    # Major newspapers - search for year in path
    ("rediff.com", "rediff", ["/news/1996/", "/news/1996"]),
    ("www.rediff.com", "rediff", ["/news/1996/", "/news/1996"]),
    ("telegraphindia.com", "the_telegraph", ["/1996/", "/1196/", "/1296/"]),
    ("www.telegraphindia.com", "the_telegraph", ["/1996/", "/1196/", "/1296/"]),
    ("thehindu.com", "the_hindu", ["/1996/", "/0196/", "/0296/"]),
    ("www.thehindu.com", "the_hindu", ["/1996/", "/0196/", "/0296/"]),
    ("indianexpress.com", "indian_express", ["/1996/"]),
    ("www.indianexpress.com", "indian_express", ["/1996/"]),
    ("hindustantimes.com", "hindustan_times", ["/1996/"]),
    ("www.hindustantimes.com", "hindustan_times", ["/1996/"]),
    ("timesofindia.indiatimes.com", "toi", ["/1996/"]),
    ("ndtv.com", "ndtv", ["/1996/"]),
    ("www.ndtv.com", "ndtv", ["/1996/"]),
    ("outlookindia.com", "outlook", ["/1996/"]),
    ("www.outlookindia.com", "outlook", ["/1996/"]),
    ("indiatoday.in", "india_today", ["/1996/"]),
    ("www.indiatoday.in", "india_today", ["/1996/"]),
    ("deccanherald.com", "deccan_herald", ["/1996/"]),
    ("www.deccanherald.com", "deccan_herald", ["/1996/"]),
    ("tribuneindia.com", "the_tribune", ["/1996/"]),
    ("www.tribuneindia.com", "the_tribune", ["/1996/"]),
    ("thestatesman.net", "the_statesman", ["/1996/"]),
    ("www.thestatesman.net", "the_statesman", ["/1996/"]),
    ("dnaindia.com", "dna", ["/1996/"]),
    ("www.dnaindia.com", "dna", ["/1996/"]),
    ("firstpost.com", "firstpost", ["/1996/"]),
    ("www.firstpost.com", "firstpost", ["/1996/"]),
    ("sify.com", "sify", ["/1996/"]),
    ("www.sify.com", "sify", ["/1996/"]),
    ("frontline.in", "frontline", ["/1996/"]),
    ("www.frontline.in", "frontline", ["/1996/"]),
    ("asianage.com", "asian_age", ["/1996/"]),
    ("www.asianage.com", "asian_age", ["/1996/"]),
    ("business-standard.com", "business_standard", ["/1996/"]),
    ("www.business-standard.com", "business_standard", ["/1996/"]),
    ("financialexpress.com", "financial_express", ["/1996/"]),
    ("www.financialexpress.com", "financial_express", ["/1996/"]),
    ("economictimes.indiatimes.com", "economic_times", ["/1996/"]),
    ("pioneer.co.in", "the_pioneer", ["/1996/"]),
    ("www.pioneer.co.in", "the_pioneer", ["/1996/"]),
]

# Also try homepage captures from 1996
HOMEPAGE_DOMAINS = [
    ("rediff.com", "rediff"),
    ("www.rediff.com", "rediff"),
    ("telegraphindia.com", "the_telegraph"),
    ("www.telegraphindia.com", "the_telegraph"),
    ("thehindu.com", "the_hindu"),
    ("www.thehindu.com", "the_hindu"),
    ("indianexpress.com", "indian_express"),
    ("www.indianexpress.com", "indian_express"),
    ("hindustantimes.com", "hindustan_times"),
    ("www.hindustantimes.com", "hindustan_times"),
    ("timesofindia.indiatimes.com", "toi"),
    ("outlookindia.com", "outlook"),
    ("www.outlookindia.com", "outlook"),
    ("deccanherald.com", "deccan_herald"),
    ("www.deccanherald.com", "deccan_herald"),
    ("tribuneindia.com", "the_tribune"),
    ("www.tribuneindia.com", "the_tribune"),
    ("thestatesman.net", "the_statesman"),
    ("www.thestatesman.net", "the_statesman"),
    ("sify.com", "sify"),
    ("www.sify.com", "sify"),
    ("frontline.in", "frontline"),
    ("www.frontline.in", "frontline"),
]

# Event search queries for CDX
EVENT_SEARCHES = [
    "rediff.com/news/1996",
    "rediff.com/news/1997",  # Some 1996 events reported in 1997
    "thehindu.com/1996",
    "thehindu.com/yr1996",
    "indianexpress.com/1996",
    "hindustantimes.com/1996",
    "outlookindia.com/1996",
    "telegraphindia.com/1996",
    "deccanherald.com/1996",
    "tribuneindia.com/1996",
    "sify.com/1996",
    "frontline.in/1996",
]

# Existing URLs to skip
existing_urls = set()


def load_existing_urls():
    """Load existing 1996 article URLs from DB."""
    import sqlite3
    conn = sqlite3.connect("/home/shuvam/codes/indian_news/data/news.db", timeout=30)
    rows = conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '1996%'").fetchall()
    for r in rows:
        if r[0]:
            existing_urls.add(r[0])
    conn.close()
    logger.info(f"Loaded {len(existing_urls)} existing 1996 URLs")


def cdx_query(session, query_url, limit=200):
    """Query CDX API."""
    url = f"https://web.archive.org/cdx/search/cdx?url={query_url}&output=json&filter=statuscode:200&limit={limit}&collapse=urlkey"
    try:
        time.sleep(CDX_RATE)
        resp = session.get(url, timeout=45, headers=HEADERS)
        if resp.status_code != 200:
            if resp.status_code == 429:
                logger.warning("CDX rate limited, waiting 60s...")
                time.sleep(60)
                resp = session.get(url, timeout=45, headers=HEADERS)
            if resp.status_code != 200:
                return []
        data = resp.json()
        if not data or len(data) < 2:
            return []
        results = []
        for row in data[1:]:
            if len(row) >= 4:
                original = row[2]
                timestamp = row[1]
                mimetype = row[3]
                results.append((original, timestamp, mimetype))
        return results
    except Exception as e:
        logger.debug(f"CDX error: {e}")
        return []


def cdx_query_with_date(session, query_url, limit=200):
    """Query CDX API with date filter."""
    url = f"https://web.archive.org/cdx/search/cdx?url={query_url}&output=json&filter=statuscode:200&from=19960101&to=19970630&limit={limit}&collapse=urlkey"
    try:
        time.sleep(CDX_RATE)
        resp = session.get(url, timeout=45, headers=HEADERS)
        if resp.status_code != 200:
            if resp.status_code == 429:
                logger.warning("CDX rate limited, waiting 60s...")
                time.sleep(60)
                resp = session.get(url, timeout=45, headers=HEADERS)
            if resp.status_code != 200:
                return []
        data = resp.json()
        if not data or len(data) < 2:
            return []
        results = []
        for row in data[1:]:
            if len(row) >= 4:
                results.append((row[2], row[1], row[3]))
        return results
    except Exception as e:
        logger.debug(f"CDX error: {e}")
        return []


def fetch_and_extract(session, wayback_url, original_url):
    """Fetch wayback page and extract article content."""
    try:
        time.sleep(RATE)
        resp = session.get(wayback_url, timeout=60, headers=HEADERS)
        if resp.status_code != 200:
            if resp.status_code == 429:
                logger.warning("Wayback rate limited, waiting 90s...")
                time.sleep(90)
                resp = session.get(wayback_url, timeout=60, headers=HEADERS)
            if resp.status_code != 200:
                return None
        
        html = resp.text
        if not html or len(html) < 300:
            return None
        
        # Skip non-article pages
        if len(html) < 500 and '1996' not in html:
            return None
        
        # Try trafilatura first
        try:
            from trafilatura import extract as te
            from trafilatura.metadata import extract_metadata
            
            body = te(html, include_comments=False, include_tables=True, url=original_url)
            if body and len(body) >= 100:
                meta = extract_metadata(html, default_url=original_url)
                title = meta.title if meta and meta.title else ""
                author = meta.author if meta and meta.author else ""
                date = meta.date if meta and meta.date else ""
                return {
                    "body": body,
                    "title": title,
                    "author": author,
                    "date": date,
                    "url": original_url,
                }
        except Exception:
            pass
        
        # Fallback to BeautifulSoup
        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html, "lxml")
            
            # Remove wayback chrome
            for tag in soup.find_all(id="wm-ipp-base"):
                tag.decompose()
            for tag in soup.find_all(id="wm-ipp"):
                tag.decompose()
            for tag in soup.find_all("script"):
                tag.decompose()
            for tag in soup.find_all("style"):
                tag.decompose()
            
            title = ""
            author = ""
            date = ""
            
            # Try meta tags
            og = soup.find("meta", property="og:title")
            if og and og.get("content"):
                title = og["content"].strip()
            if not title:
                t = soup.find("title")
                if t:
                    title = t.get_text(strip=True)
            if not title:
                h1 = soup.find("h1")
                if h1:
                    title = h1.get_text(strip=True)
            
            for m in soup.find_all("meta"):
                if m.get("name") == "author" and m.get("content"):
                    author = m["content"].strip()
                if m.get("property") == "article:published_time" and m.get("content"):
                    date = m["content"][:10]
                if m.get("name") == "date" and m.get("content"):
                    date = m["content"][:10]
            
            # Try to find article body
            body = ""
            art = soup.find("article")
            if not art:
                # Try common content divs
                for cls in ["content", "story", "article-body", "post-content", "entry-content",
                           "article-content", "story-content", "news-content", "main-content",
                           "body-content", "text", "articleText", "artText"]:
                    art = soup.find("div", class_=re.compile(cls, re.I))
                    if art:
                        break
                    art = soup.find("div", id=re.compile(cls, re.I))
                    if art:
                        break
            
            if art:
                body = art.get_text(separator="\n", strip=True)
            
            if not body or len(body) < 100:
                # Try all paragraphs
                paras = soup.find_all("p")
                if paras:
                    body = "\n".join(p.get_text(strip=True) for p in paras if len(p.get_text(strip=True)) > 20)
            
            if body and len(body) >= 100:
                return {
                    "body": body,
                    "title": title,
                    "author": author,
                    "date": date,
                    "url": original_url,
                }
        except Exception:
            pass
        
        return None
    except Exception as e:
        logger.debug(f"Fetch error: {e}")
        return None


def derive_outlet_slug(url, fallback_slug):
    """Derive outlet slug from URL."""
    url_lower = url.lower()
    if "timesofindia" in url_lower or "indiatimes.com" in url_lower:
        return "toi"
    elif "thehindu" in url_lower:
        return "the_hindu"
    elif "indianexpress" in url_lower:
        return "indian_express"
    elif "hindustantimes" in url_lower:
        return "hindustan_times"
    elif "ndtv" in url_lower:
        return "ndtv"
    elif "rediff" in url_lower:
        return "rediff"
    elif "outlookindia" in url_lower:
        return "outlook"
    elif "indiatoday" in url_lower:
        return "india_today"
    elif "deccanherald" in url_lower:
        return "deccan_herald"
    elif "tribuneindia" in url_lower:
        return "the_tribune"
    elif "thestatesman" in url_lower or "statesman" in url_lower:
        return "the_statesman"
    elif "telegraphindia" in url_lower:
        return "the_telegraph"
    elif "dnaindia" in url_lower or "dna" in url_lower:
        return "dna"
    elif "firstpost" in url_lower:
        return "firstpost"
    elif "sify" in url_lower:
        return "sify"
    elif "frontline" in url_lower:
        return "frontline"
    elif "asianage" in url_lower:
        return "asian_age"
    elif "pioneer" in url_lower:
        return "the_pioneer"
    elif "business-standard" in url_lower:
        return "business_standard"
    elif "financialexpress" in url_lower:
        return "financial_express"
    elif "economictimes" in url_lower:
        return "economic_times"
    return fallback_slug


def derive_date(timestamp, fallback="1996-06-15"):
    """Derive date from wayback timestamp."""
    if not timestamp or len(timestamp) < 8:
        return fallback
    try:
        year = timestamp[:4]
        month = timestamp[4:6]
        day = timestamp[6:8]
        if int(year) < 1995 or int(year) > 1997:
            return fallback
        if int(month) < 1 or int(month) > 12:
            month = "06"
        if int(day) < 1 or int(day) > 31:
            day = "15"
        return f"{year}-{month}-{day}"
    except:
        return fallback


def normalize_url(url):
    """Normalize URL for dedup."""
    url = url.replace(":80/", "/").replace(":443/", "/")
    url = re.sub(r'^http://www\.', 'http://', url)
    url = re.sub(r'^https://www\.', 'https://', url)
    if '?' in url:
        url = url.split('?')[0]
    return url


def enqueue_article(data, outlet_slug, timestamp=None):
    """Enqueue a single article to the shard."""
    url = data.get("url", "")
    norm_url = normalize_url(url)
    
    if not url or norm_url in existing_urls:
        return False
    
    title = data.get("title", "").strip()
    body = data.get("body", "").strip()
    
    if not body or len(body) < 100:
        return False
    
    # Clean title
    if title:
        title = re.sub(r'\s+', ' ', title).strip()
        title = title[:500]  # Limit title length
    
    if not title:
        lines = [l.strip() for l in body.split("\n") if l.strip()]
        for line in lines:
            if 10 < len(line) < 200:
                title = line
                break
    
    date = data.get("date", "").strip()
    if date and len(date) >= 10 and date[4] == "-" and date[7] == "-":
        if date.startswith("1996"):
            pass  # Good
        elif date.startswith("1995") or date.startswith("1997"):
            pass  # Close enough
        else:
            date = derive_date(timestamp)
    else:
        date = derive_date(timestamp)
    
    author = data.get("author", "").strip() or None
    
    # Clean body
    body = re.sub(r'\n{3,}', '\n\n', body)
    body = body.strip()
    
    article = {
        "canonical_url": url,
        "title": title,
        "body_text": body,
        "published_date": date,
        "outlet_slug": outlet_slug,
        "source_type": "wayback",
        "author": author,
    }
    
    enqueue_to_shard(article, SHARD_ID)
    existing_urls.add(norm_url)
    return True


def main():
    load_existing_urls()
    
    session = requests.Session()
    session.headers.update(HEADERS)
    
    total_added = 0
    total_fetched = 0
    total_errors = 0
    seen_urls = set()
    
    logger.info(f"Starting 1996 massive scrape. Existing URLs: {len(existing_urls)}")
    
    # Phase 1: CDX queries for domains with year in path
    logger.info("=== Phase 1: Domain + year path CDX queries ===")
    
    for domain, slug, paths in DOMAINS:
        domain_added = 0
        for path in paths:
            query = f"{domain}{path}*"
            results = cdx_query(session, query, limit=300)
            logger.info(f"  {domain}{path}: {len(results)} results")
            
            for original_url, timestamp, mimetype in results:
                if "text/html" not in mimetype:
                    continue
                
                norm_url = normalize_url(original_url)
                if norm_url in seen_urls or norm_url in existing_urls:
                    continue
                seen_urls.add(norm_url)
                
                wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
                data = fetch_and_extract(session, wayback_url, original_url)
                total_fetched += 1
                
                if data:
                    actual_slug = derive_outlet_slug(original_url, slug)
                    if enqueue_article(data, actual_slug, timestamp):
                        domain_added += 1
                        total_added += 1
                        if total_added % 25 == 0:
                            logger.info(f"  >>> Progress: {total_added} articles added, {total_fetched} fetched, {total_errors} errors")
                else:
                    total_errors += 1
        
        logger.info(f"  {domain}: +{domain_added} articles")
    
    # Phase 2: Homepage captures from 1996
    logger.info("=== Phase 2: Homepage captures from 1996 ===")
    
    for domain, slug in HOMEPAGE_DOMAINS:
        results = cdx_query_with_date(session, domain, limit=50)
        if not results:
            continue
        
        domain_added = 0
        for original_url, timestamp, mimetype in results:
            if "text/html" not in mimetype:
                continue
            
            norm_url = normalize_url(original_url)
            if norm_url in seen_urls or norm_url in existing_urls:
                continue
            seen_urls.add(norm_url)
            
            wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
            data = fetch_and_extract(session, wayback_url, original_url)
            total_fetched += 1
            
            if data:
                actual_slug = derive_outlet_slug(original_url, slug)
                if enqueue_article(data, actual_slug, timestamp):
                    domain_added += 1
                    total_added += 1
                    if total_added % 25 == 0:
                        logger.info(f"  >>> Progress: {total_added} articles added")
            else:
                total_errors += 1
        
        if domain_added > 0:
            logger.info(f"  Homepage {domain}: +{domain_added} articles")
    
    # Phase 3: Event-specific CDX searches
    logger.info("=== Phase 3: Event-specific CDX searches ===")
    
    for query in EVENT_SEARCHES:
        results = cdx_query(session, query, limit=200)
        logger.info(f"  '{query}': {len(results)} results")
        
        query_added = 0
        for original_url, timestamp, mimetype in results:
            if "text/html" not in mimetype:
                continue
            
            norm_url = normalize_url(original_url)
            if norm_url in seen_urls or norm_url in existing_urls:
                continue
            seen_urls.add(norm_url)
            
            wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
            data = fetch_and_extract(session, wayback_url, original_url)
            total_fetched += 1
            
            if data:
                actual_slug = derive_outlet_slug(original_url, "rediff")
                if enqueue_article(data, actual_slug, timestamp):
                    query_added += 1
                    total_added += 1
                    if total_added % 25 == 0:
                        logger.info(f"  >>> Progress: {total_added} articles added")
            else:
                total_errors += 1
        
        if query_added > 0:
            logger.info(f"  '{query}': +{query_added} articles")
    
    # Phase 4: Deep path exploration for rediff (has most 1996 content)
    logger.info("=== Phase 4: Deep rediff exploration ===")
    
    rediff_paths = [
        "rediff.com/news/1996",
        "www.rediff.com/news/1996",
        "rediff.com/election/1996",
        "www.rediff.com/election/1996",
        "rediff.com/cricket/1996",
        "www.rediff.com/cricket/1996",
        "rediff.com/budget/1996",
        "www.rediff.com/budget/1996",
        "rediff.com/sports/1996",
        "www.rediff.com/sports/1996",
        "rediff.com/india/1996",
        "www.rediff.com/india/1996",
    ]
    
    for query in rediff_paths:
        results = cdx_query(session, f"{query}/*", limit=300)
        logger.info(f"  '{query}': {len(results)} results")
        
        query_added = 0
        for original_url, timestamp, mimetype in results:
            if "text/html" not in mimetype:
                continue
            
            norm_url = normalize_url(original_url)
            if norm_url in seen_urls or norm_url in existing_urls:
                continue
            seen_urls.add(norm_url)
            
            wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
            data = fetch_and_extract(session, wayback_url, original_url)
            total_fetched += 1
            
            if data:
                if enqueue_article(data, "rediff", timestamp):
                    query_added += 1
                    total_added += 1
                    if total_added % 25 == 0:
                        logger.info(f"  >>> Progress: {total_added} articles added")
            else:
                total_errors += 1
        
        if query_added > 0:
            logger.info(f"  '{query}': +{query_added} articles")
    
    # Phase 5: Telegraph India deep dive (has archived content)
    logger.info("=== Phase 5: Telegraph India deep dive ===")
    
    telegraph_queries = [
        "telegraphindia.com/1196",
        "telegraphindia.com/1296",
        "telegraphindia.com/1096",
        "telegraphindia.com/0996",
        "telegraphindia.com/0896",
        "telegraphindia.com/0796",
        "telegraphindia.com/0696",
        "telegraphindia.com/0596",
        "telegraphindia.com/0496",
        "telegraphindia.com/0396",
        "telegraphindia.com/0296",
        "telegraphindia.com/0196",
        "www.telegraphindia.com/1196",
        "www.telegraphindia.com/1296",
        "www.telegraphindia.com/1096",
        "www.telegraphindia.com/0996",
        "www.telegraphindia.com/0896",
        "www.telegraphindia.com/0796",
        "www.telegraphindia.com/0696",
        "www.telegraphindia.com/0596",
        "www.telegraphindia.com/0496",
        "www.telegraphindia.com/0396",
        "www.telegraphindia.com/0296",
        "www.telegraphindia.com/0196",
    ]
    
    for query in telegraph_queries:
        results = cdx_query(session, f"{query}/*", limit=100)
        if not results:
            continue
        logger.info(f"  '{query}': {len(results)} results")
        
        query_added = 0
        for original_url, timestamp, mimetype in results:
            if "text/html" not in mimetype:
                continue
            
            norm_url = normalize_url(original_url)
            if norm_url in seen_urls or norm_url in existing_urls:
                continue
            seen_urls.add(norm_url)
            
            wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
            data = fetch_and_extract(session, wayback_url, original_url)
            total_fetched += 1
            
            if data:
                if enqueue_article(data, "the_telegraph", timestamp):
                    query_added += 1
                    total_added += 1
                    if total_added % 25 == 0:
                        logger.info(f"  >>> Progress: {total_added} articles added")
            else:
                total_errors += 1
        
        if query_added > 0:
            logger.info(f"  '{query}': +{query_added} articles")
    
    logger.info(f"=== COMPLETE ===")
    logger.info(f"Total fetched: {total_fetched}")
    logger.info(f"Total added: {total_added}")
    logger.info(f"Total errors: {total_errors}")
    logger.info(f"URLs seen: {len(seen_urls)}")


if __name__ == "__main__":
    main()
