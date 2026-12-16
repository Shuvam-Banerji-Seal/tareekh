#!/usr/bin/env python3
"""Deep scrape TOI and The Hindu 2011-2017 via Wayback Machine CDX API.

Uses section-specific CDX queries to maximize coverage beyond existing data.
Fetches from Wayback, extracts with trafilatura, deduplicates, queues to shards.
"""

import json
import os
import re
import sqlite3
import sys
import time
import logging
from collections import defaultdict
from datetime import datetime
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
import trafilatura

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

# ── Config ──────────────────────────────────────────────────────────────────

DB_PATH = "data/news.db"
LOG_DIR = "data/logs"
LOG_FILE = os.path.join(LOG_DIR, "toi_hindu_2011_2017.log")

CDX_RATE = 5.0          # seconds between CDX queries
FETCH_RATE = 1.5        # seconds between Wayback fetches
MIN_BODY = 100          # minimum body length in chars
MAX_CDX = 5000          # max results per CDX query (raise limit)
MAX_RETRIES = 2

TOI_SHARD = 100
HINDU_SHARD = 101

YEARS = list(range(2011, 2018))

TOI_SECTIONS = [
    "timesofindia.indiatimes.com/news/*",
    "timesofindia.indiatimes.com/india/*",
    "timesofindia.indiatimes.com/world/*",
    "timesofindia.indiatimes.com/business/*",
    "timesofindia.indiatimes.com/sports/*",
    "timesofindia.indiatimes.com/opinion/*",
    "timesofindia.indiatimes.com/city/*",
]

HINDU_SECTIONS = [
    "www.thehindu.com/news/*",
    "www.thehindu.com/news/national/*",
    "www.thehindu.com/news/international/*",
    "www.thehindu.com/opinion/*",
    "www.thehindu.com/business/*",
    "www.thehindu.com/sport/*",
    "www.thehindu.com/sci-tech/*",
    "www.thehindu.com/cities/*",
    "www.thehindu.com/todays-paper/*",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# ── Logging ─────────────────────────────────────────────────────────────────

os.makedirs(LOG_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)

# ── DB helpers ──────────────────────────────────────────────────────────────

def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def url_in_db(conn, url):
    return conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? LIMIT 1", (url,)
    ).fetchone() is not None


# ── CDX API ─────────────────────────────────────────────────────────────────

def cdx_query(session, url_pattern, from_date, to_date):
    """Query CDX API for a specific URL pattern and date range. No collapse - dedup in Python."""
    cdx_url = "https://web.archive.org/cdx/search/cdx"
    params = {
        "url": url_pattern,
        "output": "json",
        "from": from_date,
        "to": to_date,
        "filter": "statuscode:200",
        "limit": 5000,
        "fl": "original,timestamp",
    }
    time.sleep(CDX_RATE)
    for attempt in range(MAX_RETRIES):
        try:
            resp = session.get(cdx_url, params=params, timeout=180)
            if resp.status_code == 200:
                text = resp.text.strip()
                if not text or text == "[]":
                    return []
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    logger.warning(f"CDX JSON decode failed for {url_pattern}")
                    return []
                if data and len(data) > 1:
                    return data[1:]  # skip header
                return []
            elif resp.status_code == 429:
                wait = 60 * (attempt + 1)
                logger.warning(f"CDX 429 for {url_pattern}, waiting {wait}s")
                time.sleep(wait)
            elif resp.status_code == 504:
                logger.warning(f"CDX 504 for {url_pattern}, retrying...")
                time.sleep(30)
            else:
                logger.warning(f"CDX {resp.status_code} for {url_pattern}")
                return []
        except Exception as e:
            logger.warning(f"CDX error for {url_pattern}: {e}")
            time.sleep(15)
    return []


# ── URL filtering ───────────────────────────────────────────────────────────

def is_toi_article(url):
    """Check if TOI URL is an article (not homepage/category/tag)."""
    path = urlparse(url).path.lower()
    if path.count("/") < 2:
        return False
    skip = ["/tag/", "/topic/", "/author/", "/page/", "/search", "/login",
            "/register", "/subscribe", "/about", "/contact", "/privacy",
            "/terms", "/rss", "/feed", "/wp-admin", "/static/", "/css/",
            "/js/", "/images/", "/img/", "/photo/", "/gallery/",
            "/cmslistofbanks", "/listsofbank", "/pan-card", "/itr-filing",
            "/epf", "/travel", "/entertainment/", "/hindi/", "/telugu/",
            "/tamil/", "/marathi/", "/kannada/", "/malayalam/", "/bengali/",
            "/gujarati/", "/punjabi/", "/odia/", "/assamese/",
            "/urdu/", "/sindhi/", "/konkani/", "/maithili/",
            "/dogri/", "/kashmiri/", "/santhali/", "/bodo/",
            "/manipuri/", "/nepali/", "/sanskrit/", "/tulu/",
            "articleshowlistofbanks", "articleshowlistofpans",
        ]
    if any(s in path for s in skip):
        return False
    # Must contain articleshow or a date-like pattern
    if "/articleshow/" in path:
        return True
    # Some TOI articles don't use articleshow
    if re.search(r"/\d{4}/", path):
        return True
    return False


def is_hindu_article(url):
    """Check if Hindu URL is an article."""
    path = urlparse(url).path.lower()
    if path.count("/") < 2:
        return False
    skip = ["/tag/", "/topic/", "/author/", "/page/", "/search", "/login",
            "/register", "/subscribe", "/about", "/contact", "/privacy",
            "/terms", "/rss", "/feed", "/wp-admin", "/static/", "/css/",
            "/js/", "/images/", "/img/", "/photo/", "/gallery/",
            "/archive/", "/feeder/"]
    if any(s in path for s in skip):
        return False
    if "/article" in path:
        return True
    if re.search(r"/\d{4}/", path):
        return True
    return False


# ── Extraction ──────────────────────────────────────────────────────────────

def fetch_wayback(session, original_url, timestamp):
    """Fetch page from Wayback Machine. Tries exact timestamp, then year-level."""
    # Try exact timestamp first
    wb_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
    time.sleep(FETCH_RATE)
    for attempt in range(MAX_RETRIES):
        try:
            resp = session.get(wb_url, timeout=30, allow_redirects=True)
            if resp.status_code == 200:
                # Verify it's actual content, not a "not captured" page
                if len(resp.text) > 1000:
                    return resp.text
            if resp.status_code in (403, 404, 410):
                break
        except Exception:
            time.sleep(2 ** attempt)

    # Fallback: try with just the year prefix
    if timestamp and len(timestamp) >= 4:
        year_prefix = timestamp[:4]
        wb_url2 = f"https://web.archive.org/web/{year_prefix}/{original_url}"
        time.sleep(FETCH_RATE)
        try:
            resp = session.get(wb_url2, timeout=30, allow_redirects=True)
            if resp.status_code == 200 and len(resp.text) > 1000:
                return resp.text
        except Exception:
            pass

    return None


def extract_article(html, url, outlet_slug):
    """Extract article content from HTML using trafilatura."""
    body = trafilatura.extract(
        html, include_comments=False, include_tables=True,
        include_links=False, url=url,
    )
    if not body or len(body) < MIN_BODY:
        return None

    meta = trafilatura.extract(html, output_format="json", url=url,
                                include_comments=False)
    title = None
    author = None
    date = None
    if meta:
        try:
            m = json.loads(meta)
            title = m.get("title")
            author = m.get("author")
            date = m.get("date")
        except (json.JSONDecodeError, TypeError):
            pass

    soup = BeautifulSoup(html, "lxml")
    if not title:
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        elif soup.title:
            title = soup.title.get_text(strip=True)

    if not author:
        for name in ["author", "article:author", "byline"]:
            m = soup.find("meta", attrs={"name": name}) or soup.find("meta", property=name)
            if m and m.get("content"):
                author = m["content"].strip()
                break

    if not date:
        for prop in ["article:published_time", "datePublished", "publish-date",
                      "article:published_date", "sailthru.date"]:
            m = soup.find("meta", property=prop) or soup.find("meta", attrs={"name": prop})
            if m and m.get("content"):
                date = m["content"][:10]
                break

    # Try time element
    if not date:
        time_el = soup.find("time", attrs={"datetime": True})
        if time_el:
            date = time_el["datetime"][:10]

    # Detect section from URL
    section = None
    path = urlparse(url).path.lower()
    if outlet_slug == "toi":
        for sec in ["/india", "/world", "/business", "/sports", "/opinion",
                     "/city", "/entertainment", "/tech", "/environment",
                     "/education", "/lifestyle", "/health", "/religion"]:
            if sec in path:
                section = sec.lstrip("/")
                break
    else:
        for sec in ["/national", "/international", "/opinion", "/editorial",
                     "/business", "/sport", "/sci-tech", "/society",
                     "/entertainment", "/education", "/health", "/cities"]:
            if sec in path:
                section = sec.lstrip("/")
                break

    article_type = "news"
    if "/opinion" in path or "/editorial" in path or "/column" in path:
        article_type = "opinion"

    return {
        "title": title,
        "author": author,
        "body_text": body,
        "published_date": date,
        "section": section,
        "article_type": article_type,
        "word_count": len(body.split()),
    }


# ── Main ────────────────────────────────────────────────────────────────────

def main():
    logger.info("=" * 70)
    logger.info("TOI + Hindu Deep Scrape 2011-2017 via Wayback CDX")
    logger.info("=" * 70)

    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    stats = {
        "toi": defaultdict(lambda: {"cdx": 0, "fetched": 0, "new": 0, "dup": 0, "short": 0}),
        "hindu": defaultdict(lambda: {"cdx": 0, "fetched": 0, "new": 0, "dup": 0, "short": 0}),
    }

    # Load already-queued URLs from shard files to avoid re-fetching
    queued_urls = set()
    for shard_file in ["shard_100.jsonl", "shard_101.jsonl"]:
        shard_path = os.path.join("data/queue_shards", shard_file)
        if os.path.exists(shard_path):
            with open(shard_path, "r") as f:
                for line in f:
                    try:
                        a = json.loads(line.strip())
                        queued_urls.add(a.get("canonical_url", ""))
                    except:
                        pass
    logger.info(f"Already queued URLs: {len(queued_urls)}")

    for year in YEARS:
        from_date = f"{year}0101"
        to_date = f"{year}1231"
        year_label = str(year)

        # ── TOI ──
        logger.info(f"\n{'─'*50}")
        logger.info(f"TOI {year}: Collecting CDX URLs...")

        toi_urls_this_year = {}  # url -> best_timestamp
        for section in TOI_SECTIONS:
            try:
                entries = cdx_query(session, section, from_date, to_date)
                before = len(toi_urls_this_year)
                for entry in entries:
                    url, ts = entry[0], entry[1]
                    if is_toi_article(url):
                        if url not in toi_urls_this_year or ts < toi_urls_this_year[url]:
                            toi_urls_this_year[url] = ts
                logger.info(f"  {section}: {len(entries)} CDX rows, +{len(toi_urls_this_year)-before} new unique")
            except Exception as e:
                logger.warning(f"  CDX error for {section}: {e}")

        stats["toi"][year_label]["cdx"] = len(toi_urls_this_year)
        logger.info(f"TOI {year}: {len(toi_urls_this_year)} unique article URLs")

        for i, (url, ts) in enumerate(toi_urls_this_year.items()):
            try:
                if url in queued_urls:
                    stats["toi"][year_label]["dup"] += 1
                    continue
                # Check DB (fast, indexed)
                if url_in_db(conn, url):
                    stats["toi"][year_label]["dup"] += 1
                    queued_urls.add(url)
                    continue

                html = fetch_wayback(session, url, ts)
                if not html:
                    continue
                stats["toi"][year_label]["fetched"] += 1

                article = extract_article(html, url, "toi")
                if not article:
                    stats["toi"][year_label]["short"] += 1
                    continue

                article["canonical_url"] = url
                article["outlet_slug"] = "toi"
                article["source_type"] = "wayback"
                enqueue_to_shard(article, TOI_SHARD)

                stats["toi"][year_label]["new"] += 1
                queued_urls.add(url)

                if stats["toi"][year_label]["new"] % 25 == 0:
                    logger.info(f"  TOI {year}: +{stats['toi'][year_label]['new']} new "
                                f"(fetched={stats['toi'][year_label]['fetched']}, "
                                f"dup={stats['toi'][year_label]['dup']}, "
                                f"processed={i+1}/{len(toi_urls_this_year)})")
            except Exception as e:
                logger.warning(f"  Error processing {url}: {e}")
                continue

        logger.info(f"TOI {year} DONE: new={stats['toi'][year_label]['new']}, "
                     f"fetched={stats['toi'][year_label]['fetched']}, "
                     f"dup={stats['toi'][year_label]['dup']}")

        # ── Hindu ──
        logger.info(f"\n{'─'*50}")
        logger.info(f"Hindu {year}: Collecting CDX URLs...")

        hindu_urls_this_year = {}  # url -> best_timestamp
        for section in HINDU_SECTIONS:
            try:
                entries = cdx_query(session, section, from_date, to_date)
                before = len(hindu_urls_this_year)
                for entry in entries:
                    url, ts = entry[0], entry[1]
                    if is_hindu_article(url):
                        if url not in hindu_urls_this_year or ts < hindu_urls_this_year[url]:
                            hindu_urls_this_year[url] = ts
                logger.info(f"  {section}: {len(entries)} CDX rows, +{len(hindu_urls_this_year)-before} new unique")
            except Exception as e:
                logger.warning(f"  CDX error for {section}: {e}")

        stats["hindu"][year_label]["cdx"] = len(hindu_urls_this_year)
        logger.info(f"Hindu {year}: {len(hindu_urls_this_year)} unique article URLs")

        for i, (url, ts) in enumerate(hindu_urls_this_year.items()):
            try:
                if url in queued_urls:
                    stats["hindu"][year_label]["dup"] += 1
                    continue
                if url_in_db(conn, url):
                    stats["hindu"][year_label]["dup"] += 1
                    queued_urls.add(url)
                    continue

                html = fetch_wayback(session, url, ts)
                if not html:
                    continue
                stats["hindu"][year_label]["fetched"] += 1

                article = extract_article(html, url, "the_hindu")
                if not article:
                    stats["hindu"][year_label]["short"] += 1
                    continue

                article["canonical_url"] = url
                article["outlet_slug"] = "the_hindu"
                article["source_type"] = "wayback"
                enqueue_to_shard(article, HINDU_SHARD)

                stats["hindu"][year_label]["new"] += 1
                queued_urls.add(url)

                if stats["hindu"][year_label]["new"] % 25 == 0:
                    logger.info(f"  Hindu {year}: +{stats['hindu'][year_label]['new']} new "
                                f"(fetched={stats['hindu'][year_label]['fetched']}, "
                                f"dup={stats['hindu'][year_label]['dup']}, "
                                f"processed={i+1}/{len(hindu_urls_this_year)})")
            except Exception as e:
                logger.warning(f"  Error processing {url}: {e}")
                continue

        logger.info(f"Hindu {year} DONE: new={stats['hindu'][year_label]['new']}, "
                     f"fetched={stats['hindu'][year_label]['fetched']}, "
                     f"dup={stats['hindu'][year_label]['dup']}")

        # Year summary
        logger.info(f"\n{'='*50}")
        logger.info(f"YEAR {year} SUMMARY:")
        logger.info(f"  TOI:   cdx={stats['toi'][year_label]['cdx']}, "
                     f"new={stats['toi'][year_label]['new']}, "
                     f"dup={stats['toi'][year_label]['dup']}")
        logger.info(f"  Hindu: cdx={stats['hindu'][year_label]['cdx']}, "
                     f"new={stats['hindu'][year_label]['new']}, "
                     f"dup={stats['hindu'][year_label]['dup']}")
        logger.info(f"{'='*50}")

    # Final summary
    logger.info("\n" + "=" * 70)
    logger.info("FINAL SUMMARY")
    logger.info("=" * 70)

    total_toi = 0
    total_hindu = 0

    logger.info(f"\n{'Year':<8} {'TOI CDX':<10} {'TOI New':<10} {'Hindu CDX':<12} {'Hindu New':<10}")
    logger.info("-" * 52)
    for year in YEARS:
        y = str(year)
        t_cdx = stats["toi"][y]["cdx"]
        t_new = stats["toi"][y]["new"]
        h_cdx = stats["hindu"][y]["cdx"]
        h_new = stats["hindu"][y]["new"]
        total_toi += t_new
        total_hindu += h_new
        logger.info(f"{year:<8} {t_cdx:<10} {t_new:<10} {h_cdx:<12} {h_new:<10}")

    logger.info("-" * 52)
    logger.info(f"{'TOTAL':<8} {'':<10} {total_toi:<10} {'':<12} {total_hindu:<10}")
    logger.info(f"\nTotal new articles queued: {total_toi + total_hindu}")
    logger.info(f"  TOI: {total_toi}")
    logger.info(f"  Hindu: {total_hindu}")

    # DB counts
    toi_db = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = 1").fetchone()[0]
    hindu_db = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = 2").fetchone()[0]
    logger.info(f"\nCurrent DB counts:")
    logger.info(f"  TOI: {toi_db}")
    logger.info(f"  Hindu: {hindu_db}")

    conn.close()
    logger.info("Done.")


if __name__ == "__main__":
    main()
