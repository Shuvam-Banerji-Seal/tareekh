#!/usr/bin/env python3
"""
Scrape historical Indian news articles (1996-2010) from the Wayback Machine CDX API.
Targets major Indian news outlets, extracts text with trafilatura, stores in news.db.
"""

import json
import logging
import os
import re
import sqlite3
import sys
import time
from datetime import datetime
from hashlib import md5
from urllib.parse import urljoin, urlparse

import requests
import trafilatura

# --- Config ---
DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
LOG_PATH = "/home/shuvam/codes/indian_news/data/logs/wayback_deep.log"
CDX_API = "https://web.archive.org/cdx/search/cdx"
DATE_FROM = "19960101"
DATE_TO = "20101231"
CDX_LIMIT = 5000  # per domain-year chunk
REQUEST_DELAY = 3.0  # seconds between requests
MIN_BODY_LEN = 200
MAX_FAILURES_PER_DOMAIN = 50  # consecutive failures before moving on
CDX_TIMEOUT = 180  # seconds for CDX requests

# Domain -> outlet_id mapping
DOMAIN_OUTLET_MAP = {
    "timesofindia.indiatimes.com": 1,
    "www.timesofindia.indiatimes.com": 1,
    "www.thehindu.com": 2,
    "thehindu.com": 2,
    "www.thehindu.co.in": 2,
    "thehindu.co.in": 2,
    "indianexpress.com": 3,
    "www.indianexpress.com": 3,
    "www.hindustantimes.com": 4,
    "hindustantimes.com": 4,
    "www.ndtv.com": 7,
    "ndtv.com": 7,
    "www.indiatoday.in": 8,
    "indiatoday.in": 8,
    "www.firstpost.com": 20,
    "firstpost.com": 20,
    "rediff.com": 111,
    "www.rediff.com": 111,
    "deccanherald.com": 113,
    "www.deccanherald.com": 113,
    "www.tribuneindia.com": 176,
    "tribuneindia.com": 176,
    "www.thestatesman.com": 124,
    "thestatesman.com": 124,
    "www.telegraphindia.com": 125,
    "telegraphindia.com": 125,
    "newindianexpress.com": 118,
    "www.newindianexpress.com": 118,
    "outlookindia.com": 188,
    "www.outlookindia.com": 188,
}

# Domains to query with prefix matching
CDX_DOMAINS = [
    "www.timesofindia.indiatimes.com",
    "www.thehindu.com",
    "www.indianexpress.com",
    "www.hindustantimes.com",
    "www.ndtv.com",
    "www.rediff.com",
    "www.outlookindia.com",
    "www.indiatoday.in",
    "www.tribuneindia.com",
    "www.deccanherald.com",
    "www.thestatesman.com",
    "www.telegraphindia.com",
    "www.newindianexpress.com",
    "www.firstpost.com",
]

# Patterns to skip (non-article URLs)
SKIP_PATTERNS = [
    r'\.(css|js|jpg|jpeg|png|gif|svg|ico|xml|json|txt|pdf|zip|swf|mp3|mp4|avi|wmv|flv)$',
    r'/ad[sz]?/', r'/ads/', r'/advert/', r'/banner/', r'/popup/',
    r'/css/', r'/js/', r'/images/', r'/img/', r'/static/', r'/assets/',
    r'/favicon', r'/robots\.txt', r'/sitemap',
    r'/rss/', r'/feed/', r'/atom/',
    r'/login', r'/register', r'/signup', r'/auth',
    r'/search\?', r'/query\?', r'/tag/', r'/tags/',
    r'/print/', r'/printer/', r'/email/', r'/share/',
    r'\?', r'#',  # skip query strings and fragments (except for known patterns)
    r'/gallery/', r'/photo/', r'/video/', r'/multimedia/',
    r'/poll/', r'/quiz/', r'/survey/',
    r'/sitemap_', r'/category/', r'/page/',
]

# Positive article URL patterns (per domain family)
ARTICLE_PATTERNS = {
    "timesofindia.indiatimes.com": [
        r'/articleshow/\d+\.cms',
        r'/\d{4}/\d{2}/\d{2}/.*',
        r'/news/.*',
        r'/india/.*',
        r'/world/.*',
        r'/sports/.*',
        r'/business/.*',
    ],
    "thehindu.com": [
        r'/\d{4}/\d{2}/\d{2}/stories/.*',
        r'/news/.*',
        r'/opinion/.*',
        r'/sport/.*',
        r'/business/.*',
        r'/sci-tech/.*',
        r'/features/.*',
    ],
    "indianexpress.com": [
        r'/article/.*',
        r'/news/.*',
        r'/opinion/.*',
        r'/express-network/.*',
        r'/editorials/.*',
        r'/editorial/.*',
    ],
    "hindustantimes.com": [
        r'/storypage\.aspx.*',
        r'/news/.*',
        r'/india-news/.*',
        r'/world-news/.*',
        r'/sports/.*',
        r'/business/.*',
    ],
    "ndtv.com": [
        r'/news/.*',
        r'/india-news/.*',
        r'/world-news/.*',
        r'/sports/.*',
        r'/business/.*',
        r'/cities/.*',
        r'/\d{4}/\d{2}/\d{2}/.*',
    ],
    "rediff.com": [
        r'/news/.*',
        r'/movies/.*',
        r'/sports/.*',
        r'/business/.*',
        r'/column/.*',
        r'/getahead/.*',
    ],
    "outlookindia.com": [
        r'/national/.*',
        r'/india/.*',
        r'/world/.*',
        r'/business/.*',
        r'/sports/.*',
        r'/new-islam/.*',
    ],
    "indiatoday.in": [
        r'/story/.*',
        r'/news/.*',
        r'/india/.*',
        r'/world/.*',
        r'/sports/.*',
        r'/business/.*',
    ],
    "tribuneindia.com": [
        r'/news/.*',
        r'/nation/.*',
        r'/world/.*',
        r'/sports/.*',
        r'/business/.*',
    ],
    "deccanherald.com": [
        r'/content/.*',
        r'/news/.*',
        r'/nation/.*',
        r'/world/.*',
        r'/sports/.*',
        r'/business/.*',
    ],
    "thestatesman.com": [
        r'/news/.*',
        r'/nation/.*',
        r'/world/.*',
        r'/sports/.*',
        r'/business/.*',
        r'/editorial/.*',
        r'/opinion/.*',
    ],
    "telegraphindia.com": [
        r'/news/.*',
        r'/nation/.*',
        r'/world/.*',
        r'/sports/.*',
        r'/business/.*',
    ],
    "newindianexpress.com": [
        r'/news/.*',
        r'/nation/.*',
        r'/world/.*',
        r'/sports/.*',
        r'/business/.*',
    ],
    "firstpost.com": [
        r'/news/.*',
        r'/politics/.*',
        r'/india/.*',
        r'/world/.*',
        r'/sports/.*',
        r'/business/.*',
    ],
}


# --- Logging ---
os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH, mode="a"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("wayback_historical")

session = requests.Session()
session.headers.update({
    "User-Agent": "indian-news-research-bot/1.0 (academic research; contact: none)"
})


def get_existing_urls(conn: sqlite3.Connection) -> set:
    """Load all existing canonical_urls to avoid duplicates."""
    cur = conn.execute(
        "SELECT canonical_url FROM articles WHERE canonical_url IS NOT NULL"
    )
    return {row[0] for row in cur.fetchall()}


def resolve_outlet_id(url: str) -> int | None:
    """Resolve outlet_id from a URL's domain."""
    parsed = urlparse(url)
    host = parsed.netloc.lower().strip(".")
    if host in DOMAIN_OUTLET_MAP:
        return DOMAIN_OUTLET_MAP[host]
    if host.startswith("www."):
        stripped = host[4:]
        if stripped in DOMAIN_OUTLET_MAP:
            return DOMAIN_OUTLET_MAP[stripped]
    for domain, oid in DOMAIN_OUTLET_MAP.items():
        if domain in host or host in domain:
            return oid
    return None


def is_article_url(url: str, domain: str) -> bool:
    """Check if a URL looks like an article page based on patterns."""
    parsed = urlparse(url)
    path = parsed.path.lower()
    
    # Skip static assets and non-article pages
    for pattern in SKIP_PATTERNS:
        if re.search(pattern, path, re.IGNORECASE):
            return False
    
    # Must have a meaningful path (not just /)
    if len(path) < 5:
        return False
    
    # Check positive patterns for this domain
    base_domain = domain.replace("www.", "")
    patterns = ARTICLE_PATTERNS.get(base_domain, [])
    if patterns:
        for pattern in patterns:
            if re.search(pattern, path, re.IGNORECASE):
                return True
        return False  # No positive pattern matched
    
    # Generic: paths with 3+ segments and no file extension
    segments = [s for s in path.split("/") if s]
    if len(segments) >= 2:
        return True
    
    return False


def fetch_cdx_for_domain(domain: str, session: requests.Session) -> list[dict]:
    """Fetch CDX index for a domain, broken into yearly chunks to avoid timeouts."""
    all_records = []
    
    # Break into 2-year chunks to avoid CDX timeouts
    year_ranges = [
        ("19960101", "19971231"),
        ("19980101", "19991231"),
        ("20000101", "20011231"),
        ("20020101", "20031231"),
        ("20040101", "20051231"),
        ("20060101", "20071231"),
        ("20080101", "20091231"),
        ("20100101", "20101231"),
    ]
    
    for from_date, to_date in year_ranges:
        params = {
            "url": domain,
            "matchType": "prefix",
            "output": "json",
            "from": from_date,
            "to": to_date,
            "filter": "statuscode:200",
            "fl": "timestamp,original,mimetype",
            "limit": CDX_LIMIT,
        }
        try:
            resp = session.get(CDX_API, params=params, timeout=CDX_TIMEOUT)
            if resp.status_code == 504 or resp.status_code == 502:
                log.warning(f"  CDX timeout for {domain} ({from_date}-{to_date}), skipping chunk")
                continue
            resp.raise_for_status()
            rows = resp.json()
            if not rows or len(rows) < 2:
                continue
            header = rows[0]
            for row in rows[1:]:
                rec = dict(zip(header, row))
                original = rec.get("original", "")
                # Filter: must be HTML and look like an article
                mt = rec.get("mimetype", "")
                if "text/html" not in mt:
                    continue
                if not is_article_url(original, domain):
                    continue
                all_records.append(rec)
            log.info(f"  CDX chunk {from_date}-{to_date}: {len(rows)-1} raw, kept {len([r for r in rows[1:] if 'text/html' in dict(zip(header, r)).get('mimetype', '')])} HTML")
        except requests.exceptions.Timeout:
            log.warning(f"  CDX timeout for {domain} ({from_date}-{to_date})")
            continue
        except Exception as e:
            log.error(f"  CDX error for {domain} ({from_date}-{to_date}): {e}")
            continue
        
        time.sleep(2)  # Small delay between CDX chunks
    
    # Deduplicate by original URL (keep first occurrence)
    seen = set()
    unique = []
    for rec in all_records:
        url = rec.get("original", "")
        if url not in seen:
            seen.add(url)
            unique.append(rec)
    
    return unique


def build_wayback_url(timestamp: str, original: str) -> str:
    """Build the Wayback Machine raw content URL."""
    return f"https://web.archive.org/web/{timestamp}id_/{original}"


def extract_date_from_url(url: str, timestamp: str) -> str | None:
    """Try to extract a published date from URL patterns or timestamp."""
    # Try URL patterns: /2005/03/15/ or /2005/03/ or similar
    m = re.search(r'/(\d{4})/(\d{2})/(\d{2})', url)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1996 <= y <= 2010 and 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    m = re.search(r'/(\d{4})/(\d{2})/', url)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if 1996 <= y <= 2010 and 1 <= mo <= 12:
            return f"{y:04d}-{mo:02d}-01"
    # Fall back to wayback timestamp
    if timestamp and len(timestamp) >= 8:
        try:
            y = int(timestamp[:4])
            mo = int(timestamp[4:6])
            d = int(timestamp[6:8])
            if 1996 <= y <= 2010 and 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{y:04d}-{mo:02d}-{d:02d}"
        except ValueError:
            pass
    return None


def fetch_and_extract(wayback_url: str, session: requests.Session) -> dict | None:
    """Fetch a wayback snapshot and extract article text."""
    try:
        resp = session.get(wayback_url, timeout=90)
        if resp.status_code != 200:
            return None
        html = resp.text
        if len(html) < 500:
            return None

        # Use trafilatura for extraction
        text = trafilatura.extract(
            html,
            include_comments=False,
            include_tables=False,
            no_fallback=False,
            favor_recall=True,
        )
        if not text or len(text) < MIN_BODY_LEN:
            return None

        # Extract title
        title = None
        meta_title = re.search(
            r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)',
            html, re.IGNORECASE
        )
        if meta_title:
            title = meta_title.group(1).strip()
        if not title:
            title_tag = re.search(r"<title[^>]*>([^<]+)</title>", html, re.IGNORECASE)
            if title_tag:
                title = title_tag.group(1).strip()
        if not title:
            lines = text.strip().split("\n")
            title = lines[0][:200] if lines else "Untitled"
        
        # Clean title (remove wayback/toolbar artifacts and site suffixes)
        title = re.sub(r'\s*\|.*Wayback Machine.*', '', title)
        title = re.sub(r'\s*-\s*The Times of India.*', '', title)
        title = re.sub(r'\s*-\s*The Hindu.*', '', title)
        title = re.sub(r'\s*\|\s*NDTV\.com.*', '', title)
        title = re.sub(r'\s*-\s*Hindustan Times.*', '', title)
        title = re.sub(r'\s*-\s*Indian Express.*', '', title)
        title = re.sub(r'\s*-\s*Rediff.*', '', title)
        title = re.sub(r'\s*-\s*Deccan Herald.*', '', title)
        title = re.sub(r'\s*-\s*The Tribune.*', '', title)
        title = re.sub(r'\s*-\s*The Statesman.*', '', title)
        title = re.sub(r'\s*-\s*The Telegraph.*', '', title)
        title = re.sub(r'\s*-\s*Outlook India.*', '', title)
        title = re.sub(r'\s*-\s*India Today.*', '', title)
        title = re.sub(r'\s*-\s*Firstpost.*', '', title)
        title = re.sub(r'\s*-\s*New Indian Express.*', '', title)
        title = title.strip()[:500]

        if not title:
            title = "Untitled"

        return {
            "title": title,
            "body_text": text,
            "word_count": len(text.split()),
        }
    except requests.exceptions.Timeout:
        return None
    except Exception as e:
        log.debug(f"Fetch/extract error: {e}")
        return None


def canonicalize_url(original: str) -> str:
    """Clean a URL to its canonical form."""
    parsed = urlparse(original)
    url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    if parsed.query:
        url += f"?{parsed.query}"
    url = url.rstrip("/")
    # Remove wayback prefix if present
    m = re.match(r'https?://web\.archive\.org/web/\d+/(.*)', url)
    if m:
        url = m.group(1)
        if not url.startswith("http"):
            url = "http://" + url
    # Normalize scheme to http
    url = re.sub(r'^https://', 'http://', url)
    return url


def insert_article(
    conn: sqlite3.Connection,
    canonical_url: str,
    title: str,
    body_text: str,
    published_date: str | None,
    outlet_id: int,
    wayback_timestamp: str,
    original_url: str,
    word_count: int,
) -> bool:
    """Insert an article into the database. Returns True if inserted."""
    content_hash = md5(body_text.encode("utf-8")).hexdigest()
    now = datetime.utcnow().isoformat()
    date_precision = "day"

    try:
        cur = conn.execute(
            """INSERT OR IGNORE INTO articles
            (canonical_url, content_hash, outlet_id, published_date,
             published_date_precision, title, body_text, source_type,
             collection_date, wayback_timestamp, language, word_count,
             is_complete)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'wayback', ?, ?, 'en', ?, 1)""",
            (
                canonical_url,
                content_hash,
                outlet_id,
                published_date,
                date_precision,
                title,
                body_text,
                now,
                wayback_timestamp,
                word_count,
            ),
        )
        conn.commit()
        return cur.rowcount > 0
    except sqlite3.IntegrityError:
        return False
    except Exception as e:
        log.error(f"DB insert error: {e}")
        return False


def main():
    log.info("=" * 60)
    log.info("Starting Wayback Machine historical scrape (1996-2010)")
    log.info("=" * 60)

    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=60000")

    existing_urls = get_existing_urls(conn)
    log.info(f"Loaded {len(existing_urls)} existing URLs for dedup")

    total_inserted = 0
    total_skipped_dup = 0
    total_errors = 0

    for domain_idx, domain in enumerate(CDX_DOMAINS, 1):
        log.info(f"\n--- [{domain_idx}/{len(CDX_DOMAINS)}] Domain: {domain} ---")

        records = fetch_cdx_for_domain(domain, session)
        log.info(f"  CDX returned {len(records)} article-like HTML snapshots")

        if not records:
            continue

        domain_inserted = 0
        domain_dup = 0
        domain_errors = 0
        consecutive_failures = 0

        for rec_idx, rec in enumerate(records, 1):
            timestamp = rec.get("timestamp", "")
            original = rec.get("original", "")

            if not timestamp or not original:
                continue

            canonical_url = canonicalize_url(original)
            outlet_id = resolve_outlet_id(original)

            if not outlet_id:
                log.debug(f"  No outlet mapping for: {original}")
                continue

            # Skip if already in DB
            if canonical_url in existing_urls:
                domain_dup += 1
                continue

            # Build wayback raw URL and fetch
            wayback_url = build_wayback_url(timestamp, original)

            time.sleep(REQUEST_DELAY)
            result = fetch_and_extract(wayback_url, session)

            if not result:
                consecutive_failures += 1
                domain_errors += 1
                if consecutive_failures >= MAX_FAILURES_PER_DOMAIN:
                    log.warning(
                        f"  {consecutive_failures} consecutive failures, moving on"
                    )
                    break
                continue

            consecutive_failures = 0

            published_date = extract_date_from_url(original, timestamp)

            try:
                inserted = insert_article(
                    conn,
                    canonical_url,
                    result["title"],
                    result["body_text"],
                    published_date,
                    outlet_id,
                    timestamp,
                    original,
                    result["word_count"],
                )
                if inserted:
                    domain_inserted += 1
                    total_inserted += 1
                    existing_urls.add(canonical_url)
                    if domain_inserted % 25 == 0:
                        log.info(
                            f"  [{domain}] Inserted {domain_inserted} so far "
                            f"(total: {total_inserted})"
                        )
                else:
                    domain_dup += 1
                    total_skipped_dup += 1
            except Exception as e:
                log.error(f"  Insert error for {canonical_url}: {e}")
                domain_errors += 1
                total_errors += 1

            if rec_idx % 100 == 0:
                log.info(
                    f"  [{domain}] Processed {rec_idx}/{len(records)}, "
                    f"inserted={domain_inserted}, dup={domain_dup}, err={domain_errors}"
                )

        total_skipped_dup += domain_dup
        total_errors += domain_errors

        log.info(
            f"  [{domain}] DONE: inserted={domain_inserted}, dup={domain_dup}, "
            f"err={domain_errors}"
        )

    conn.close()

    log.info("\n" + "=" * 60)
    log.info("SCRAPE COMPLETE")
    log.info(f"  Total inserted: {total_inserted}")
    log.info(f"  Total skipped (dup): {total_skipped_dup}")
    log.info(f"  Total errors: {total_errors}")
    log.info("=" * 60)

    # Print summary
    print(f"\n{'='*60}")
    print(f"WAYBACK SCRAPE COMPLETE")
    print(f"  Total articles inserted: {total_inserted}")
    print(f"  Total duplicates skipped: {total_skipped_dup}")
    print(f"  Total errors: {total_errors}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
