"""Deep scrape for 1996 Indian news articles using Wayback Machine CDX API.

Strategy:
1. Use CDX API to find actual article URLs captured in 1996
2. Filter for article-like paths (containing dates, news sections, etc.)
3. Fetch snapshots and extract with trafilatura
4. Write to shard queue for DB insertion
"""
import json, time, logging, re, os, sys
import requests
from urllib.parse import urlparse

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("/home/shuvam/codes/indian_news/data/logs/curate_1996.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("curate_1996")

RATE = 3.5  # seconds between wayback requests
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
QUEUE_DIR = "/home/shuvam/codes/indian_news/data/queue_shards"
SHARD_ID = 0

# Domains and their CDX patterns to search
# We'll search for article-like URLs from 1996
DOMAINS = [
    # (domain, outlet_slug, url_pattern_for_cdx)
    ("timesofindia.indiatimes.com", "toi", "timesofindia.indiatimes.com/*"),
    ("thehindu.com", "the_hindu", "thehindu.com/*"),
    ("www.thehindu.com", "the_hindu", "www.thehindu.com/*"),
    ("indianexpress.com", "indian_express", "indianexpress.com/*"),
    ("www.indianexpress.com", "indian_express", "www.indianexpress.com/*"),
    ("hindustantimes.com", "hindustan_times", "hindustantimes.com/*"),
    ("www.hindustantimes.com", "hindustan_times", "www.hindustantimes.com/*"),
    ("ndtv.com", "ndtv", "ndtv.com/*"),
    ("www.ndtv.com", "ndtv", "www.ndtv.com/*"),
    ("rediff.com", "rediff", "www.rediff.com/*"),
    ("www.rediff.com", "rediff", "www.rediff.com/*"),
    ("deccanherald.com", "deccan_herald", "deccanherald.com/*"),
    ("www.deccanherald.com", "deccan_herald", "www.deccanherald.com/*"),
    ("telegraphindia.com", "the_telegraph", "telegraphindia.com/*"),
    ("www.telegraphindia.com", "the_telegraph", "www.telegraphindia.com/*"),
    ("tribuneindia.com", "tribune", "tribuneindia.com/*"),
    ("www.tribuneindia.com", "tribune", "www.tribuneindia.com/*"),
    ("outlookindia.com", "outlook", "outlookindia.com/*"),
    ("www.outlookindia.com", "outlook", "www.outlookindia.com/*"),
    ("frontline.in", "frontline", "frontline.in/*"),
    ("www.frontline.in", "frontline", "www.frontline.in/*"),
    ("the-statesman.net", "the_statesman", "the-statesman.net/*"),
    ("www.the-statesman.net", "the_statesman", "www.the-statesman.net/*"),
    ("indiatoday.in", "india_today", "indiatoday.in/*"),
    ("www.indiatoday.in", "india_today", "www.indiatoday.in/*"),
    ("asianage.com", "asian_age", "asianage.com/*"),
    ("www.asianage.com", "asian_age", "www.asianage.com/*"),
    ("economictimes.indiatimes.com", "economic_times", "economictimes.indiatimes.com/*"),
    ("sify.com", "sify", "sify.com/*"),
    ("www.sify.com", "sify", "www.sify.com/*"),
]

# Article-like URL patterns (paths that suggest actual articles, not homepages)
ARTICLE_PATTERNS = [
    r'/\d{4}',           # year in path
    r'/news/',           # news sections
    r'/india/',
    r'/world/',
    r'/politics/',
    r'/election',
    r'/story/',
    r'/article/',
    r'/\d{2}/\d{2}',    # date patterns like /01/15
    r'/jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec',
    r'/features/',
    r'/opinion/',
    r'/editorial/',
    r'/sports/',
    r'/cricket/',
    r'/business/',
    r'/economy/',
    r'/society/',
    r'/special/',
    r'/interview/',
    r'/column/',
]

# Patterns to SKIP (not articles)
SKIP_PATTERNS = [
    r'\.(jpg|jpeg|png|gif|css|js|ico|xml|rss|pdf|mp3|mp4|avi|zip|gz)$',
    r'/ads/',
    r'/advertisement',
    r'/sitemap',
    r'/robots\.txt',
    r'/favicon',
    r'/search\?',
    r'/login',
    r'/subscribe',
    r'/terms',
    r'/privacy',
    r'/about',
    r'/contact',
    r'/feedback',
    r'/help/',
    r'/faq/',
]


def is_article_url(url):
    """Check if URL looks like an article (not a homepage or asset)."""
    parsed = urlparse(url)
    path = parsed.path.lower()

    # Skip non-article patterns
    for pat in SKIP_PATTERNS:
        if re.search(pat, path):
            return False

    # Must have some path depth (not just /)
    if len(path) < 5:
        return False

    # Check article patterns
    for pat in ARTICLE_PATTERNS:
        if re.search(pat, path):
            return True

    # If path has multiple segments and a file-like ending, probably an article
    segments = [s for s in path.split('/') if s]
    if len(segments) >= 2:
        # Check if last segment looks like an article slug
        last = segments[-1]
        if len(last) > 10 and not last.endswith(('.html', '.htm', '.php', '.asp')):
            return True
        if re.search(r'\d{4,}', last):  # has numbers (likely date/id)
            return True

    return False


def cdx_query(session, url_pattern, from_date="19960101", to_date="19961231", limit=500):
    """Query Wayback Machine CDX API for URLs matching pattern in date range."""
    api = "http://web.archive.org/cdx/search/cdx"
    params = {
        "url": url_pattern,
        "output": "json",
        "from": from_date,
        "to": to_date,
        "filter": "statuscode:200",
        "limit": limit,
        "fl": "original,timestamp,statuscode,mimetype",
        "collapse": "urlkey",  # collapse similar URLs
    }
    try:
        time.sleep(2)
        resp = session.get(api, params=params, timeout=60, headers=HEADERS)
        if resp.status_code == 200:
            data = resp.json()
            if data and len(data) > 1:
                # First row is headers
                return data[1:]  # [(original, timestamp, statuscode, mimetype), ...]
        elif resp.status_code == 429:
            logger.warning("CDX rate limited, waiting 10s")
            time.sleep(10)
            return cdx_query(session, url_pattern, from_date, to_date, limit)
        else:
            logger.warning(f"CDX returned {resp.status_code} for {url_pattern}")
    except Exception as e:
        logger.error(f"CDX error for {url_pattern}: {e}")
    return []


def fetch_extract(session, wayback_url, original_url):
    """Fetch a Wayback snapshot and extract article content."""
    try:
        time.sleep(RATE)
        resp = session.get(wayback_url, timeout=45, headers=HEADERS)
        if resp.status_code != 200:
            return None
        html = resp.text
        if not html or len(html) < 500:
            return None

        # Try trafilatura first
        try:
            from trafilatura import extract as te
            from trafilatura.metadata import extract_metadata
            body = te(html, include_comments=False, include_tables=True, url=original_url)
            if body and len(body) >= 100:
                meta = extract_metadata(html, default_url=original_url)
                return {
                    "body": body,
                    "title": meta.title if meta and meta.title else "",
                    "author": meta.author if meta and meta.author else "",
                    "date": meta.date if meta and meta.date else "",
                }
        except Exception as e:
            logger.debug(f"Trafilatura error: {e}")

        # Fallback to BeautifulSoup
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "lxml")

        # Remove wayback toolbar
        for div in soup.find_all("div", id=re.compile("wm-|__wb|donato")):
            div.decompose()
        for script in soup.find_all("script"):
            script.decompose()

        title = ""
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"]
        elif soup.title:
            title = soup.title.get_text(strip=True)

        author = ""
        date = ""
        for m in soup.find_all("meta"):
            name = m.get("name", "").lower()
            prop = m.get("property", "").lower()
            content = m.get("content", "")
            if name == "author" and content:
                author = content
            if prop in ("article:published_time", "og:article:published_time") and content:
                date = content[:10]
            if name == "date" and content:
                date = content[:10]

        # Extract body
        body = ""
        for selector in ["article", "div.story-content", "div.article-content",
                        "div.content-body", "div.story", "div#content",
                        "td.content", "table.content"]:
            parts = selector.split(".")
            tag = parts[0]
            cls = parts[1] if len(parts) > 1 else None
            if cls:
                art = soup.find(tag, class_=re.compile(cls, re.I))
            elif tag.startswith("div#"):
                art = soup.find("div", id=tag[4:])
            else:
                art = soup.find(tag)
            if art:
                body = art.get_text(separator="\n", strip=True)
                if len(body) > 100:
                    break

        if not body or len(body) < 100:
            # Try broader extraction
            body = soup.get_text(separator="\n", strip=True)
            # Remove wayback chrome
            body = re.sub(r'(?i)(wayback machine|web archive|archive\.org).*?\n', '', body)
            body = re.sub(r'\n{3,}', '\n\n', body).strip()

        if len(body) < 100:
            return None

        return {"body": body, "title": title, "author": author, "date": date}
    except Exception as e:
        logger.debug(f"Fetch error for {wayback_url}: {e}")
        return None


def enqueue_article(article):
    """Write article to shard queue."""
    os.makedirs(QUEUE_DIR, exist_ok=True)
    shard_path = os.path.join(QUEUE_DIR, f"shard_{SHARD_ID:03d}.jsonl")
    line = json.dumps(article, ensure_ascii=False, default=str) + "\n"
    with open(shard_path, "a", encoding="utf-8") as f:
        f.write(line)


def get_existing_urls():
    """Get set of URLs already in DB to avoid duplicates."""
    import sqlite3
    conn = sqlite3.connect("/home/shuvam/codes/indian_news/data/news.db", timeout=30)
    rows = conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '1996%'").fetchall()
    conn.close()
    return {r[0] for r in rows}


def main():
    session = requests.Session()
    existing = get_existing_urls()
    logger.info(f"Starting 1996 deep scrape. Existing 1996 articles: {len(existing)}")

    total_found = 0
    total_extracted = 0
    total_enqueued = 0

    for domain, slug, pattern in DOMAINS:
        logger.info(f"Querying CDX for {domain} ({slug})...")
        results = cdx_query(session, pattern, limit=500)
        if not results:
            logger.info(f"  No results for {domain}")
            continue

        # Filter for article URLs
        article_urls = []
        for row in results:
            original_url = row[0]
            timestamp = row[1]
            if original_url in existing:
                continue
            if is_article_url(original_url):
                article_urls.append((original_url, timestamp))

        total_found += len(article_urls)
        logger.info(f"  Found {len(article_urls)} article URLs from {domain}")

        # Process each article URL
        dom_extracted = 0
        for original_url, timestamp in article_urls[:80]:  # Limit per domain to manage time
            if original_url in existing:
                continue

            wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
            d = fetch_extract(session, wayback_url, original_url)

            if d and d["body"] and len(d["body"]) >= 100:
                # Determine date
                date = d["date"]
                if not date or len(date) < 10:
                    # Try to extract date from URL
                    url_date = re.search(r'(\d{4})[/-](\d{2})[/-](\d{2})', original_url)
                    if url_date:
                        date = f"{url_date.group(1)}-{url_date.group(2)}-{url_date.group(3)}"
                    else:
                        # Use timestamp from wayback
                        ts = str(timestamp)
                        if len(ts) >= 8:
                            date = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
                        else:
                            date = "1996-06-15"

                # Ensure date is in 1996
                if not date.startswith("1996"):
                    # If the wayback timestamp is from 1996, use that
                    ts = str(timestamp)
                    if ts.startswith("1996"):
                        date = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
                    else:
                        date = "1996-06-15"

                article = {
                    "canonical_url": original_url,
                    "title": d["title"] or "",
                    "body_text": d["body"],
                    "author": d["author"] or "",
                    "published_date": date,
                    "outlet_slug": slug,
                    "source_type": "wayback",
                }
                enqueue_article(article)
                existing.add(original_url)
                dom_extracted += 1
                total_enqueued += 1

                if dom_extracted % 10 == 0:
                    logger.info(f"  [{slug}] Extracted {dom_extracted} articles so far...")

        total_extracted += dom_extracted
        logger.info(f"  {domain}: extracted {dom_extracted} articles")

    logger.info(f"\n=== SUMMARY ===")
    logger.info(f"Total article URLs found: {total_found}")
    logger.info(f"Total extracted: {total_extracted}")
    logger.info(f"Total enqueued: {total_enqueued}")
    logger.info(f"Queue file: {QUEUE_DIR}/shard_{SHARD_ID:03d}.jsonl")


if __name__ == "__main__":
    main()
