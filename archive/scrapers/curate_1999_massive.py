"""Massive 1999 article scraper - CDX API with proper rate limiting.
Focus: rediff (monthly), outlook (monthly), tribune, and retry loops for others.
Target: 2000+ articles."""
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
        logging.FileHandler("/home/shuvam/codes/indian_news/curate_1999.log", mode='a'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("curate_1999_massive")

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
CDX_DELAY = 7  # seconds between CDX requests
FETCH_DELAY = 3  # seconds between article fetches
SHARD_ID = 3
session = requests.Session()
session.headers.update(HEADERS)
session.verify = False

import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

total_added = 0
total_skipped = 0
total_fetched = 0
total_failed = 0

# Load existing URLs for dedup
EXISTING_URLS = set()
with open("/tmp/existing_1999_urls.txt") as f:
    for line in f:
        EXISTING_URLS.add(line.strip())
logger.info(f"Loaded {len(EXISTING_URLS)} existing 1999 URLs for dedup")


def cdx_query(url_pattern, from_date="19990101", to_date="19991231", limit=300):
    """Query CDX API with proper rate limiting and retries."""
    api = f"http://web.archive.org/cdx/search/cdx?url={url_pattern}&from={from_date}&to={to_date}&output=json&limit={limit}&fl=timestamp,original,statuscode&filter=statuscode:200&collapse=urlkey"
    for attempt in range(3):
        try:
            time.sleep(CDX_DELAY)
            resp = session.get(api, timeout=90)
            if resp.status_code == 200:
                data = resp.json()
                return data[1:] if len(data) > 1 else []
            elif resp.status_code == 429:
                logger.warning(f"Rate limited, waiting 30s...")
                time.sleep(30)
            else:
                logger.warning(f"CDX API returned {resp.status_code}")
                return []
        except Exception as e:
            logger.error(f"CDX query failed (attempt {attempt+1}): {e}")
            time.sleep(10)
    return []


def is_article_url(url):
    """Check if URL looks like an article."""
    url_lower = url.lower()
    skip_exts = ('.jpg', '.jpeg', '.gif', '.png', '.css', '.js', '.ico', '.svg',
                 '.mp3', '.mp4', '.pdf', '.xml', '.rss', '.swf', '.wav')
    if any(url_lower.endswith(ext) for ext in skip_exts):
        return False
    skip_patterns = ['/images/', '/img/', '/static/', '/css/', '/js/', '/scripts/',
                     '/favicon', '/robots.txt', '/rss/', '/feed/',
                     '/photos/', '/video/', '/gallery/', '/cartoon/',
                     '/advertisement', '/ads/', '/subscribe/',
                     '/terms', '/privacy', '/about', '/contact']
    if any(p in url_lower for p in skip_patterns):
        return False
    return True


def extract_date_from_url(url):
    """Extract date from URL."""
    # Rediff: /news/1999/MM/DD...
    m = re.search(r'/1999/(\w+)/(\d{2})', url)
    if m:
        months = {'jan': '01', 'feb': '02', 'mar': '03', 'apr': '04', 'may': '05',
                  'jun': '06', 'jul': '07', 'aug': '08', 'sep': '09', 'oct': '10',
                  'nov': '11', 'dec': '12'}
        mon = m.group(1).lower()[:3]
        if mon in months:
            return f"1999-{months[mon]}-{m.group(2)}"
    # Outlook: /YYYYMMDD/
    m = re.search(r'/(\d{8})/', url)
    if m and m.group(1).startswith('1999'):
        d = m.group(1)
        return f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    # Tribune: /1999/MM/DD/
    m = re.search(r'/1999/(\d{2})/(\d{2})', url)
    if m:
        return f"1999-{m.group(1)}-{m.group(2)}"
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
                "title": (meta.title or "") if meta else "",
                "author": (meta.author or "") if meta else "",
                "date": (meta.date or "") if meta else "",
            }
    except Exception:
        pass

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside"]):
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
        if m.get("name") == "date" and m.get("content"):
            if not date:
                date = m["content"][:10]

    art = soup.find("article") or soup.find("div", class_=re.compile(r"content|story|article|body|text|main", re.I))
    if art:
        body = art.get_text(separator="\n", strip=True)
    else:
        body = soup.get_text(separator="\n", strip=True)

    lines = [l.strip() for l in body.split("\n") if l.strip() and len(l.strip()) > 20]
    return {"body": "\n".join(lines), "title": title, "author": author, "date": date}


def fetch_and_enqueue(url, slug, fallback_date, timestamp):
    """Fetch URL from Wayback and enqueue article."""
    global total_added, total_skipped, total_fetched, total_failed

    if url in EXISTING_URLS:
        total_skipped += 1
        return False

    wb_url = f"https://web.archive.org/web/{timestamp}/{url}"
    total_fetched += 1

    try:
        time.sleep(FETCH_DELAY)
        resp = session.get(wb_url, timeout=45, allow_redirects=True)
        if resp.status_code != 200:
            total_failed += 1
            return False
        html = resp.text
    except Exception as e:
        total_failed += 1
        return False

    data = extract_article(html, url)
    if data is None:
        data = {"body": "", "title": "", "author": "", "date": ""}
    if not data.get("body") or len(data["body"]) < 100:
        total_failed += 1
        return False

    pub_date = (data.get("date") or "").strip() or fallback_date or extract_date_from_url(url) or "1999-06-15"
    pub_date = pub_date.strip()
    if len(pub_date) == 4:
        pub_date = "1999-06-15"
    elif len(pub_date) == 7:
        pub_date += "-15"
    if not pub_date.startswith("1999"):
        if len(pub_date) >= 10:
            pub_date = "1999" + pub_date[4:]
        else:
            pub_date = "1999-06-15"

    title = (data.get("title") or "").strip()
    if not title or len(title) < 5:
        title = url.split("/")[-1].replace(".htm", "").replace(".cms", "").replace("_", " ").replace("-", " ").title()
    title = re.sub(r'\s*\|\s*(Wayback Machine|Internet Archive|Rediff|The Hindu|NDTV|Times of India|Hindustan Times|Indian Express|Outlook|India Today).*', '', title, flags=re.I)
    title = re.sub(r'^Rediff On The NeT:\s*', '', title)

    if len(title) < 5:
        total_failed += 1
        return False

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
    EXISTING_URLS.add(url)
    logger.info(f"[{total_added}] Added: {title[:80]} | {pub_date} | {slug}")
    return True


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
        "indiatoday.in": "india_today",
        "deccanherald.com": "deccan_herald",
        "tribuneindia.com": "the_tribune",
        "sify.com": "sify",
        "frontline.in": "frontline",
        "telegraphindia.com": "the_telegraph",
    }
    for key, slug in slug_map.items():
        if key in domain:
            return slug
    return domain.replace(".", "_")


# ============================================================
# CDX QUERY DEFINITIONS - tested and working patterns
# ============================================================

# Rediff: /news/1999/MONTH/* - works great with 500+ per month
REDIFF_MONTHS = [
    (f"www.rediff.com/news/1999/{m}/*", "19990101", "19991231", 500)
    for m in ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
]

# Rediff sub-sections
REDIFF_EXTRA = [
    ("www.rediff.com/election/1999/*", "19990101", "19991231", 300),
    ("www.rediff.com/business/1999/*", "19990101", "19991231", 300),
    ("www.rediff.com/sports/1999/*", "19990101", "19991231", 300),
    ("www.rediff.com/cricket/1999/*", "19990101", "19991231", 300),
    ("www.rediff.com/getahead/1999/*", "19990101", "19991231", 200),
]

# Outlook: /YYYYMMDD/*.htm
OUTLOOK_MONTHS = [
    (f"www.outlookindia.com/1999{m:02d}*", "19990101", "19991231", 300)
    for m in range(1, 13)
]

# Tribune: /1999/MM/DD/*
TRIBUNE_MONTHS = [
    (f"www.tribuneindia.com/1999/{m:02d}/*", "19990101", "19991231", 300)
    for m in range(1, 13)
]

# Other domains - try broader patterns
OTHER_QUERIES = [
    # Deccan Herald
    ("www.deccanherald.com/1999*", "19990101", "19991231", 300),
    ("www.deccanherald.com/200001*", "20000101", "20000131", 100),
    # Sify
    ("www.sify.com/1999*", "19990101", "19991231", 200),
    ("sify.com/news/1999*", "19990101", "19991231", 200),
    # Telegraph
    ("www.telegraphindia.com/1999*", "19990101", "19991231", 300),
    ("telegraphindia.com/1999*", "19990101", "19991231", 300),
    # Frontline
    ("www.frontline.in/fl16*", "19990101", "19991231", 200),
    ("www.frontline.in/fl17*", "19990101", "19991231", 200),
    # India Today
    ("www.indiatoday.in/1999*", "19990101", "19991231", 200),
    ("indiatoday.in/1999*", "19990101", "19991231", 200),
    # TOI - try articleshow with smaller time ranges
    ("timesofindia.indiatimes.com/articleshow/*", "19990101", "19990331", 200),
    ("timesofindia.indiatimes.com/articleshow/*", "19990401", "19990630", 200),
    ("timesofindia.indiatimes.com/articleshow/*", "19990701", "19990930", 200),
    ("timesofindia.indiatimes.com/articleshow/*", "19991001", "19991231", 200),
    # HT
    ("www.hindustantimes.com/1999*", "19990101", "19991231", 200),
    ("hindustantimes.com/1999*", "19990101", "19991231", 200),
    # NDTV
    ("www.ndtv.com/1999*", "19990101", "19991231", 200),
    ("ndtv.com/1999*", "19990101", "19991231", 200),
    # IE
    ("www.indianexpress.com/1999*", "19990101", "19991231", 200),
    ("indianexpress.com/1999*", "19990101", "19991231", 200),
    # The Hindu
    ("www.thehindu.com/1999*", "19990101", "19991231", 200),
    ("thehindu.com/1999*", "19990101", "19991231", 200),
]


def main():
    global total_added, total_skipped, total_fetched, total_failed
    logger.info("=" * 60)
    logger.info("MASSIVE 1999 curation - all domains (rate-limited)")
    logger.info(f"Existing URLs: {len(EXISTING_URLS)}")
    logger.info("=" * 60)

    target = 2000
    all_queries = []

    # Phase 1: Rediff (biggest source)
    logger.info("Phase 1: Rediff news (12 months)")
    for pattern, fd, td, limit in REDIFF_MONTHS:
        all_queries.append(("rediff", pattern, fd, td, limit))
    for pattern, fd, td, limit in REDIFF_EXTRA:
        all_queries.append(("rediff", pattern, fd, td, limit))

    # Phase 2: Outlook
    logger.info("Phase 2: Outlook India (12 months)")
    for pattern, fd, td, limit in OUTLOOK_MONTHS:
        all_queries.append(("outlook", pattern, fd, td, limit))

    # Phase 3: Tribune
    logger.info("Phase 3: Tribune India (12 months)")
    for pattern, fd, td, limit in TRIBUNE_MONTHS:
        all_queries.append(("the_tribune", pattern, fd, td, limit))

    # Phase 4: Other domains
    logger.info("Phase 4: Other domains")
    for pattern, fd, td, limit in OTHER_QUERIES:
        slug = get_domain_slug(pattern)
        all_queries.append((slug, pattern, fd, td, limit))

    logger.info(f"Total queries: {len(all_queries)}")

    for i, (default_slug, url_pattern, from_date, to_date, limit) in enumerate(all_queries):
        if total_added >= target:
            logger.info(f"Reached target of {target} articles!")
            break

        logger.info(f"[{i+1}/{len(all_queries)}] CDX: {url_pattern} (limit={limit})")
        results = cdx_query(url_pattern, from_date, to_date, limit)
        if not results:
            logger.info("  No results")
            continue

        # Filter to only .htm/.html URLs or article-like paths
        filtered = []
        for row in results:
            url = row[1]
            if is_article_url(url) and url not in EXISTING_URLS:
                filtered.append(row)

        logger.info(f"  Found {len(results)} URLs, {len(filtered)} after filtering")

        batch_count = 0
        for row in filtered:
            if total_added >= target:
                break
            timestamp = row[0]
            url = row[1]

            slug = get_domain_slug(url) or default_slug
            date = extract_date_from_url(url) or "1999-06-15"

            if fetch_and_enqueue(url, slug, fallback_date=date, timestamp=timestamp):
                batch_count += 1

        logger.info(f"  Batch done: {batch_count} articles added (total: {total_added})")

    logger.info("=" * 60)
    logger.info(f"FINAL: {total_added} added, {total_skipped} dedup, {total_fetched} fetched, {total_failed} failed")
    logger.info("=" * 60)
    print(f"\nTotal articles added: {total_added}")
    print(f"Total skipped (dedup): {total_skipped}")
    print(f"Total fetched: {total_fetched}")
    print(f"Total failed: {total_failed}")


if __name__ == "__main__":
    main()
