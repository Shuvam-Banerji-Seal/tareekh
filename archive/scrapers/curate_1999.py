"""Curate Indian news articles from 1999 via Wayback Machine CDX API."""
import json, time, logging, re, sys, os
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("/home/shuvam/codes/indian_news/curate_1999.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("curate_1999")

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
RATE = 3.5
SHARD_ID = 3
session = requests.Session()
session.headers.update(HEADERS)

total_added = 0

# CDX URL patterns for 1999 Indian news
CDX_QUERIES = [
    # Rediff - excellent 1999 coverage
    "http://web.archive.org/cdx/search/cdx?url=rediff.com/news/1999/*&from=19990101&to=19991231&output=json&limit=200&fl=timestamp,original,statuscode&filter=statuscode:200&collapse=urlkey",
    # TOI
    "http://web.archive.org/cdx/search/cdx?url=timesofindia.indiatimes.com/articleshow/*&from=19990101&to=19991231&output=json&limit=200&fl=timestamp,original,statuscode&filter=statuscode:200&collapse=urlkey",
    # The Hindu
    "http://web.archive.org/cdx/search/cdx?url=thehindu.com/*1999*&from=19990101&to=19991231&output=json&limit=100&fl=timestamp,original,statuscode&filter=statuscode:200&collapse=urlkey",
    # Hindustan Times
    "http://web.archive.org/cdx/search/cdx?url=hindustantimes.com/1999/*&from=19990101&to=19991231&output=json&limit=100&fl=timestamp,original,statuscode&filter=statuscode:200&collapse=urlkey",
    # Indian Express
    "http://web.archive.org/cdx/search/cdx?url=indianexpress.com/*1999*&from=19990101&to=19991231&output=json&limit=100&fl=timestamp,original,statuscode&filter=statuscode:200&collapse=urlkey",
    # NDTV
    "http://web.archive.org/cdx/search/cdx?url=ndtv.com/news/*1999*&from=19990101&to=19991231&output=json&limit=100&fl=timestamp,original,statuscode&filter=statuscode:200&collapse=urlkey",
    # Outlook India
    "http://web.archive.org/cdx/search/cdx?url=outlookindia.com/*1999*&from=19990101&to=19991231&output=json&limit=100&fl=timestamp,original,statuscode&filter=statuscode:200&collapse=urlkey",
    # Rediff elections
    "http://web.archive.org/cdx/search/cdx?url=rediff.com/election/*&from=19990901&to=19991231&output=json&limit=100&fl=timestamp,original,statuscode&filter=statuscode:200&collapse=urlkey",
    # Sify news
    "http://web.archive.org/cdx/search/cdx?url=sify.com/news/*1999*&from=19990101&to=19991231&output=json&limit=100&fl=timestamp,original,statuscode&filter=statuscode:200&collapse=urlkey",
    # Deccan Herald
    "http://web.archive.org/cdx/search/cdx?url=deccanherald.com/1999/*&from=19990101&to=19991231&output=json&limit=100&fl=timestamp,original,statuscode&filter=statuscode:200&collapse=urlkey",
    # The Tribune
    "http://web.archive.org/cdx/search/cdx?url=tribuneindia.com/1999/*&from=19990101&to=19991231&output=json&limit=100&fl=timestamp,original,statuscode&filter=statuscode:200&collapse=urlkey",
]

# Known 1999 URLs to try directly (Kargil, election coverage)
KNOWN_URLS = [
    ("http://www.rediff.com/news/1999/may/26kargil.htm", "rediff", "1999-05-26"),
    ("http://www.rediff.com/news/1999/jul/05kargil.htm", "rediff", "1999-07-05"),
    ("http://www.rediff.com/news/1999/jun/15kargil.htm", "rediff", "1999-06-15"),
    ("http://www.rediff.com/news/1999/may/28kargil.htm", "rediff", "1999-05-28"),
    ("http://www.rediff.com/news/1999/jul/12kargil.htm", "rediff", "1999-07-12"),
    ("http://www.rediff.com/news/1999/oct/06elect.htm", "rediff", "1999-10-06"),
    ("http://www.rediff.com/news/1999/sep/09elect.htm", "rediff", "1999-09-09"),
    ("http://www.rediff.com/news/1999/dec/25hijack.htm", "rediff", "1999-12-25"),
    ("http://www.rediff.com/news/1999/dec/27hijack.htm", "rediff", "1999-12-27"),
    ("http://www.rediff.com/news/1999/dec/31hijack.htm", "rediff", "1999-12-31"),
    ("http://www.rediff.com/news/1999/mar/28vajpayee.htm", "rediff", "1999-03-28"),
    ("http://www.rediff.com/news/1999/apr/17vajpayee.htm", "rediff", "1999-04-17"),
    ("http://www.rediff.com/news/1999/nov/22bjp.htm", "rediff", "1999-11-22"),
    ("http://www.rediff.com/news/1999/oct/13elect.htm", "rediff", "1999-10-13"),
    ("http://www.rediff.com/news/1999/oct/07elect.htm", "rediff", "1999-10-07"),
    ("http://www.rediff.com/news/1999/aug/10kargil.htm", "rediff", "1999-08-10"),
    ("http://www.rediff.com/news/1999/jul/26kargil.htm", "rediff", "1999-07-26"),
    ("http://www.rediff.com/news/1999/jun/06kargil.htm", "rediff", "1999-06-06"),
    ("http://www.rediff.com/news/1999/feb/15pak.htm", "rediff", "1999-02-15"),
    ("http://www.rediff.com/news/1999/feb/20vajpayee.htm", "rediff", "1999-02-20"),
    ("http://www.rediff.com/news/1999/jan/11kashmir.htm", "rediff", "1999-01-11"),
    ("http://www.rediff.com/news/1999/may/10war.htm", "rediff", "1999-05-10"),
    ("http://www.rediff.com/news/1999/may/15war.htm", "rediff", "1999-05-15"),
    ("http://www.rediff.com/news/1999/may/20war.htm", "rediff", "1999-05-20"),
    ("http://www.rediff.com/news/1999/may/25war.htm", "rediff", "1999-05-25"),
    ("http://www.rediff.com/news/1999/jun/01war.htm", "rediff", "1999-06-01"),
    ("http://www.rediff.com/news/1999/jun/10war.htm", "rediff", "1999-06-10"),
    ("http://www.rediff.com/news/1999/jun/20war.htm", "rediff", "1999-06-20"),
    ("http://www.rediff.com/news/1999/jul/01war.htm", "rediff", "1999-07-01"),
    ("http://www.rediff.com/news/1999/jul/10war.htm", "rediff", "1999-07-10"),
    ("http://www.rediff.com/news/1999/jul/15war.htm", "rediff", "1999-07-15"),
    ("http://www.rediff.com/news/1999/jul/20war.htm", "rediff", "1999-07-20"),
    ("http://www.rediff.com/news/1999/nov/15sonia.htm", "rediff", "1999-11-15"),
    ("http://www.rediff.com/news/1999/oct/01elect.htm", "rediff", "1999-10-01"),
    ("http://www.rediff.com/news/1999/sep/15elect.htm", "rediff", "1999-09-15"),
]


def get_domain_slug(url):
    """Derive outlet slug from URL."""
    domain = urlparse(url).netloc.lower().replace("www.", "")
    slug_map = {
        "rediff.com": "rediff",
        "timesofindia.indiatimes.com": "toi",
        "thehindu.com": "the_hindu",
        "hindustantimes.com": "hindustan_times",
        "indianexpress.com": "indian_express",
        "ndtv.com": "ndtv",
        "outlookindia.com": "outlook",
        "sify.com": "sify",
        "deccanherald.com": "deccan_herald",
        "tribuneindia.com": "the_tribune",
        "frontline.in": "frontline",
        "telegraphindia.com": "the_telegraph",
    }
    for key, slug in slug_map.items():
        if key in domain:
            return slug
    return domain.replace(".", "_")


def cdx_query(url_pattern, from_date="19990101", to_date="19991231", limit=200):
    """Query CDX API for archived URLs."""
    api = f"http://web.archive.org/cdx/search/cdx?url={url_pattern}&from={from_date}&to={to_date}&output=json&limit={limit}&fl=timestamp,original,statuscode&filter=statuscode:200&collapse=urlkey"
    try:
        time.sleep(RATE)
        resp = session.get(api, timeout=60)
        if resp.status_code != 200:
            logger.warning(f"CDX API returned {resp.status_code}")
            return []
        data = resp.json()
        if len(data) <= 1:
            return []
        return data[1:]  # skip header
    except Exception as e:
        logger.error(f"CDX query failed: {e}")
        return []


def get_wayback_snapshot(original_url, timestamp):
    """Get a wayback machine snapshot of the URL."""
    wb_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
    try:
        time.sleep(RATE)
        resp = session.get(wb_url, timeout=45)
        if resp.status_code != 200:
            return None
        return resp.text
    except Exception as e:
        logger.error(f"Failed to fetch {wb_url}: {e}")
        return None


def extract_article(html, url):
    """Extract article content from HTML."""
    try:
        from trafilatura import extract as te
        body = te(html, include_comments=False, include_tables=True, url=url)
        if body and len(body) >= 100:
            from trafilatura.metadata import extract_metadata
            meta = extract_metadata(html, default_url=url)
            return {
                "body": body,
                "title": meta.title if meta else "",
                "author": meta.author if meta else "",
                "date": meta.date if meta else "",
            }
    except Exception:
        pass

    # Fallback to BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")

    # Remove script, style, nav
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

    # Clean up body
    lines = [l.strip() for l in body.split("\n") if l.strip() and len(l.strip()) > 20]
    body = "\n".join(lines)

    return {"body": body, "title": title, "author": author, "date": date}


def extract_date_from_url(url):
    """Try to extract date from URL patterns."""
    # Rediff: /news/1999/MM/DD...
    m = re.search(r'/1999/(\d{2})/(\d{2})', url)
    if m:
        return f"1999-{m.group(1)}-{m.group(2)}"
    # Generic 1999 pattern
    m = re.search(r'1999(\d{2})(\d{2})', url)
    if m:
        return f"1999-{m.group(1)}-{m.group(2)}"
    return None


def fetch_and_enqueue(url, slug, fallback_date=None, timestamp=None):
    """Fetch URL from Wayback and enqueue article."""
    global total_added

    if not timestamp:
        # Try to get from CDX
        time.sleep(1)
        try:
            api = f"http://web.archive.org/wayback/available?url={url}&timestamp=19990615"
            resp = session.get(api, timeout=20)
            data = resp.json()
            snap = data.get("archived_snapshots", {}).get("closest", {})
            if snap.get("available"):
                wb_url = snap.get("url")
                timestamp = snap.get("timestamp")
            else:
                return False
        except:
            return False

    wb_url = f"https://web.archive.org/web/{timestamp}/{url}"
    logger.info(f"Fetching: {wb_url}")

    try:
        time.sleep(RATE)
        resp = session.get(wb_url, timeout=45)
        if resp.status_code != 200:
            logger.warning(f"HTTP {resp.status_code} for {url}")
            return False
        html = resp.text
    except Exception as e:
        logger.error(f"Fetch error: {e}")
        return False

    data = extract_article(html, url)
    if not data or not data.get("body") or len(data["body"]) < 100:
        logger.debug(f"Body too short for {url}: {len(data.get('body', '')) if data else 0}")
        return False

    # Determine date
    pub_date = data.get("date") or fallback_date or extract_date_from_url(url)
    if not pub_date:
        pub_date = "1999-06-15"  # Default mid-year
    # Normalize date
    if len(pub_date) == 4:  # Just year
        pub_date = "1999-06-15"
    elif len(pub_date) == 7:  # Year-month
        pub_date += "-15"

    title = data.get("title", "").strip()
    if not title or len(title) < 5:
        title = url.split("/")[-1].replace(".htm", "").replace("_", " ").replace("-", " ").title()

    # Clean title of wayback artifacts
    title = re.sub(r'\s*\|\s*Wayback Machine.*', '', title)
    title = re.sub(r'\s*\|\s*Internet Archive.*', '', title)

    article = {
        "canonical_url": url,
        "title": title[:500],
        "body_text": data["body"][:10000],
        "published_date": pub_date,
        "outlet_slug": slug,
        "source_type": "wayback",
    }

    if data.get("author"):
        article["author"] = data["author"][:200]

    enqueue_to_shard(article, SHARD_ID)
    total_added += 1
    logger.info(f"[{total_added}] Added: {title[:80]} | {pub_date} | {slug}")
    return True


def process_cdx_results():
    """Process CDX API queries and fetch articles."""
    global total_added

    for query in CDX_QUERIES:
        logger.info(f"CDX query: {query[:80]}...")
        results = cdx_query(query.split("url=")[1].split("&")[0] if "url=" in query else "")
        if not results:
            logger.info("No results")
            continue

        count = 0
        for row in results:
            if total_added >= 50:
                break
            timestamp = row[0]
            url = row[1]

            # Skip non-article URLs
            if any(skip in url.lower() for skip in ['.jpg', '.gif', '.png', '.css', '.js', 'index.html', 'default.asp', 'archivesearch']):
                continue

            # Only process .htm/.html or article-like paths
            if not (url.endswith('.htm') or url.endswith('.html') or '/news/' in url or '/article' in url):
                continue

            slug = get_domain_slug(url)
            date = extract_date_from_url(url) or "1999-06-15"

            if fetch_and_enqueue(url, slug, fallback_date=date, timestamp=timestamp):
                count += 1

            if count >= 20:
                break

        logger.info(f"CDX batch done: {count} articles added")
        if total_added >= 50:
            break


def process_known_urls():
    """Process known important 1999 URLs."""
    global total_added

    for url, slug, date in KNOWN_URLS:
        if total_added >= 60:
            break
        logger.info(f"Known URL: {url}")
        fetch_and_enqueue(url, slug, fallback_date=date)


def main():
    global total_added
    logger.info("=" * 60)
    logger.info("Starting 1999 India news curation")
    logger.info("=" * 60)

    # Process known URLs first (high-quality, event-specific)
    logger.info("Phase 1: Processing known 1999 URLs...")
    process_known_urls()
    logger.info(f"After Phase 1: {total_added} articles added")

    # Process CDX API results
    logger.info("Phase 2: Processing CDX API results...")
    process_cdx_results()
    logger.info(f"After Phase 2: {total_added} articles added")

    logger.info("=" * 60)
    logger.info(f"TOTAL ARTICLES ADDED: {total_added}")
    logger.info("=" * 60)
    print(f"\nTotal articles added: {total_added}")


if __name__ == "__main__":
    main()
