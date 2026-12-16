"""Deep scrape DNA India, The Pioneer, Business Standard (1996-2017) via Wayback Machine CDX.
Aggressive backoff for rate limiting. Runs unattended, self-recovers."""

import sys
import time
import json
import re
import logging
import sqlite3
import random
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

LOG_DIR = "data/logs"
LOG_FILE = f"{LOG_DIR}/dna_pioneer_bs_deep.log"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)
fh = logging.FileHandler(LOG_FILE, mode="a", encoding="utf-8")
fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
logger.addHandler(fh)

DB_PATH = "data/news.db"
CDX_BASE = "https://web.archive.org/cdx/search/cdx"
CDX_RATE = 8
FETCH_RATE = 3
MIN_BODY = 100
CDX_LIMIT = 50

OUTLETS = [
    {
        "slug": "dailypioneer",
        "domain": "www.dailypioneer.com",
        "shard_id": 21,
        "years": range(1996, 2018),
    },
    {
        "slug": "business_standard",
        "domain": "www.business-standard.com",
        "shard_id": 22,
        "years": range(1996, 2018),
    },
    {
        "slug": "dna_india",
        "domain": "www.dnaindia.com",
        "shard_id": 20,
        "years": range(1996, 2018),
    },
]

SKIP_PATTERNS = [
    "/index.html", "/index.htm", "/sitemap", "/about", "/contact",
    "/privacy", "/terms", "/rss", "/feed", "/tag/", "/category/",
    "/author/", "/page/", ".css", ".js", ".jpg", ".png", ".gif",
    ".ico", ".xml", ".txt", "/search", "/login", "/signup",
    "/subscribe", "/advert", "/ads/", "/promo", ".pdf", ".zip",
    "/video/", "/gallery/", "/photo/", "/liveblog/",
]

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"


def get_session():
    s = requests.Session()
    s.headers.update({
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })
    return s


def is_article_url(url):
    url_lower = url.lower()
    for pattern in SKIP_PATTERNS:
        if pattern in url_lower:
            return False
    path = url.split("//")[-1].split("/", 1)[-1] if "/" in url.split("//")[-1] else ""
    if not path or path in ("", "index.html", "index.htm"):
        return False
    if len(path) > 20:
        return True
    if re.search(r"\d{4}[-/]\d{2}[-/]\d{2}", url):
        return True
    if re.search(r"/\d{5,}", url):
        return True
    return False


def fetch_with_retry(session, url, max_retries=5):
    for attempt in range(max_retries):
        try:
            resp = session.get(url, timeout=60)
            if resp.status_code == 200:
                return resp
            elif resp.status_code in (503, 429, 504):
                wait = min(30 * (attempt + 1) + random.uniform(0, 10), 120)
                logger.warning(f"  HTTP {resp.status_code}, backoff {wait:.0f}s (attempt {attempt+1})")
                time.sleep(wait)
                continue
            elif resp.status_code == 429:
                wait = min(60 * (attempt + 1), 300)
                logger.warning(f"  Rate limited, backoff {wait:.0f}s")
                time.sleep(wait)
                continue
            else:
                return None
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
            wait = min(60 * (attempt + 1) + random.uniform(0, 15), 300)
            logger.warning(f"  Connection error, backoff {wait:.0f}s: {e.__class__.__name__}")
            time.sleep(wait)
        except Exception as e:
            logger.debug(f"  Fetch error: {e}")
            time.sleep(5)
    return None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < MIN_BODY:
        return None

    meta = extract_metadata(html, default_url=url)

    result = {
        "body_text": body,
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "date": meta.date if meta else None,
        "word_count": len(body.split()),
    }

    if not result["date"]:
        m = re.search(r"(\d{4})[-/](\d{2})[-/]\d{2}", url)
        if m:
            result["date"] = f"{m.group(1)}-{m.group(2)}-01"

    return result


def article_exists_in_db(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ? LIMIT 1", (url,)).fetchone()
    return row is not None


def get_existing_counts(conn, slug):
    row = conn.execute("""
        SELECT COUNT(*) FROM articles a
        JOIN outlets o ON a.outlet_id = o.outlet_id
        WHERE o.slug = ?
    """, (slug,)).fetchone()
    return row[0] if row else 0


def fetch_cdx_all(session, domain, year):
    """Fetch CDX with pagination and aggressive backoff."""
    all_entries = []
    resume_key = None

    for page in range(15):
        cdx_url = (
            f"{CDX_BASE}?url={domain}/*"
            f"&from={year}0101&to={year}1231"
            f"&output=json&fl=timestamp,original,statuscode"
            f"&filter=statuscode:200"
            f"&limit={CDX_LIMIT}&collapse=urlkey"
        )
        if resume_key:
            cdx_url += f"&resumeKey={resume_key}"

        for attempt in range(5):
            try:
                resp = session.get(cdx_url, timeout=120)
                if resp.status_code == 200:
                    data = resp.json()
                    if len(data) < 2:
                        return all_entries
                    rows = data[1:]
                    all_entries.extend(rows)
                    if len(rows) >= CDX_LIMIT:
                        resume_key = rows[-1][0]
                        time.sleep(CDX_RATE + random.uniform(0, 3))
                        break
                    else:
                        return all_entries
                elif resp.status_code in (503, 504, 429):
                    wait = min(30 * (attempt + 1) + random.uniform(0, 15), 180)
                    logger.warning(f"  CDX HTTP {resp.status_code} page={page}, backoff {wait:.0f}s")
                    time.sleep(wait)
                    continue
                else:
                    logger.warning(f"  CDX HTTP {resp.status_code} page={page}")
                    return all_entries
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
                wait = min(60 * (attempt + 1) + random.uniform(0, 20), 300)
                logger.warning(f"  CDX connection error page={page}, backoff {wait:.0f}s")
                time.sleep(wait)
            except Exception as e:
                logger.warning(f"  CDX error page={page}: {e}")
                time.sleep(10)
        else:
            logger.warning(f"  CDX exhausted retries page={page}, moving on")
            break

        time.sleep(CDX_RATE + random.uniform(0, 3))

    return all_entries


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-64000")

    session = get_session()

    stats = {}
    grand_total = 0

    for outlet in OUTLETS:
        slug = outlet["slug"]
        domain = outlet["domain"]
        shard_id = outlet["shard_id"]
        outlet_stats = {y: {"cdx": 0, "fetched": 0, "extracted": 0, "queued": 0} for y in outlet["years"]}
        existing = get_existing_counts(conn, slug)
        logger.info(f"\n{'='*60}")
        logger.info(f"OUTLET: {slug} ({domain}) — existing: {existing}")
        logger.info(f"{'='*60}")

        for year in outlet["years"]:
            wait = CDX_RATE + random.uniform(0, 3)
            time.sleep(wait)

            entries = fetch_cdx_all(session, domain, year)

            if not entries:
                continue

            article_urls = []
            seen = set()
            for entry in entries:
                if len(entry) >= 2 and is_article_url(entry[1]) and entry[1] not in seen:
                    article_urls.append(entry)
                    seen.add(entry[1])

            outlet_stats[year]["cdx"] = len(article_urls)
            if article_urls:
                logger.info(f"  {year}: {len(article_urls)} article candidates")

            for entry in article_urls:
                timestamp = entry[0]
                original_url = entry[1]

                if article_exists_in_db(conn, original_url):
                    outlet_stats[year]["fetched"] += 1
                    continue

                wb_url = f"https://web.archive.org/web/{timestamp}id_/{original_url}"
                time.sleep(FETCH_RATE + random.uniform(0, 1))
                resp = fetch_with_retry(session, wb_url, max_retries=4)
                if not resp:
                    continue

                outlet_stats[year]["fetched"] += 1

                article_data = extract_article(resp.text, original_url)
                if not article_data:
                    continue

                outlet_stats[year]["extracted"] += 1

                date_str = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"
                pub_date = article_data.get("date") or date_str

                article = {
                    "canonical_url": original_url,
                    "title": article_data.get("title", ""),
                    "body_text": article_data.get("body_text", ""),
                    "published_date": pub_date,
                    "outlet_slug": slug,
                    "source_type": "wayback",
                }

                enqueue_to_shard(article, shard_id)
                outlet_stats[year]["queued"] += 1
                grand_total += 1

                if grand_total % 5 == 0:
                    title = (article_data.get("title") or "untitled")[:50]
                    logger.info(f"  [{grand_total}] {slug}/{year}: {title}")

            q = outlet_stats[year]["queued"]
            if q > 0:
                logger.info(
                    f"  {year}: cdx={outlet_stats[year]['cdx']} "
                    f"extracted={outlet_stats[year]['extracted']} queued={q}"
                )

        total_q = sum(s["queued"] for s in outlet_stats.values())
        logger.info(f"  {slug} TOTAL: +{total_q} queued")
        stats[slug] = outlet_stats

    # Summary
    logger.info(f"\n{'='*70}")
    logger.info(f"SCRAPER COMPLETE — total queued: {grand_total}")
    logger.info(f"{'='*70}")

    header = f"{'Outlet':<20} {'Year':<6} {'CDX':<8} {'Extracted':<12} {'Queued':<8}"
    logger.info(f"\n{header}")
    logger.info("-" * 54)

    for slug, outlet_stats in stats.items():
        for year in sorted(outlet_stats.keys()):
            s = outlet_stats[year]
            if s["cdx"] > 0:
                logger.info(
                    f"  {slug:<18} {year:<6} {s['cdx']:<8} "
                    f"{s['extracted']:<12} {s['queued']:<8}"
                )
        total_q = sum(s["queued"] for s in outlet_stats.values())
        logger.info(f"  {slug:<18} TOTAL{'':>13}{total_q:<8}")

    logger.info(f"\nGRAND TOTAL QUEUED: {grand_total}")
    conn.close()


if __name__ == "__main__":
    main()
