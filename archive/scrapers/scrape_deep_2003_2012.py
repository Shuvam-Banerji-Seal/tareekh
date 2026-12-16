#!/usr/bin/env python3
"""
Deep scraper for Indian news articles from 2003-2012.
Uses Wayback Machine CDX API to find and extract archived articles.

Strategy: Query CDX API per-domain with narrow URL path prefixes to avoid timeouts.
Then fetch the archived pages and extract content with trafilatura.
"""

import sqlite3
import hashlib
import json
import logging
import os
import re
import sys
import time
from datetime import datetime
from urllib.parse import urlparse

import requests
import trafilatura

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
LOG_PATH = "/home/shuvam/codes/indian_news/data/logs/deep_2003_2012.log"

YEAR_START = 2003
YEAR_END = 2012

WAYBACK_RATE = 3.0
CDX_TIMEOUT = 180
PAGE_TIMEOUT = 40
MIN_BODY = 200
MAX_URL_LEN = 600
BATCH_SIZE = 200  # CDX limit per query

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Skip patterns
SKIP = re.compile(
    r'/(topic|trending|photos?|videos?|live-tv|podcast|sitemap|rss|static|css|js|images?'
    r'|login|signup|register|subscribe|advertise|about|contact|privacy|terms|feedback'
    r'|careers|robots\.txt|favicon|404|error|tag|category|author|page|search|print|amp'
    r'|gallery|photo-gallery|video|\.xml$|\.json$|\.txt$)',
    re.IGNORECASE
)

# ── Logging ────────────────────────────────────────────────────────────────────
os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH, mode="a"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("deep2003")

# ── Database ───────────────────────────────────────────────────────────────────
def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-64000")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.row_factory = sqlite3.Row
    return conn


def exists(conn, url):
    r = conn.execute("SELECT 1 FROM articles WHERE canonical_url=? LIMIT 1", (url,))
    return r.fetchone() is not None


def insert(conn, url, outlet_id, title, body, date, ts=None, src="wayback"):
    try:
        ch = hashlib.sha256((title + body[:500]).encode()).hexdigest()[:64]
        wc = len(body.split())
        conn.execute(
            """INSERT INTO articles
            (canonical_url,content_hash,outlet_id,published_date,published_date_precision,
             title,body_text,article_type,source_type,collection_date,wayback_timestamp,
             language,word_count,is_complete,quality_score)
            VALUES (?,?,?,?,'day',?,?,?,?,'news',?,?,?,?,?)""",
            (url, ch, outlet_id, date, title, body, "news", src,
             datetime.utcnow().isoformat(), ts, "en", wc, 1 if wc >= 100 else 0,
             min(1.0, max(0.1, wc / 500)))
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        conn.rollback()
        return False
    except Exception as e:
        conn.rollback()
        if "locked" in str(e).lower():
            time.sleep(1)
            try:
                conn.commit()
                return True
            except:
                pass
        return False


# ── Extraction ─────────────────────────────────────────────────────────────────
def get_body(html, url=""):
    if not html or len(html) < 500:
        return None
    return trafilatura.extract(
        html, include_comments=False, include_tables=True,
        no_fallback=False, favor_precision=True, url=url
    )


def get_title(html, url=""):
    if not html:
        return None
    try:
        meta = trafilatura.extract(html, output_format="json", include_comments=False, url=url)
        if meta:
            d = json.loads(meta)
            t = d.get("title", "")
            if t and len(t) > 10:
                return t.strip()[:500]
    except:
        pass
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    if m:
        t = re.sub(r"\s+", " ", m.group(1)).strip()
        if len(t) > 10:
            return t[:500]
    return None


def get_date(html, url, ts=None):
    """Extract date: URL > HTML meta > Wayback timestamp."""
    # From URL
    m = re.search(r"/(\d{4})/(\d{2})/(\d{2})/", url)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if YEAR_START <= y <= YEAR_END and 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"

    # From HTML
    if html:
        for pat in [
            r'<meta[^>]+property=["\']article:published_time["\'][^>]+content=["\']([^"\']+)',
            r'<meta[^>]+name=["\']pubdate["\'][^>]+content=["\']([^"\']+)',
            r'<meta[^>]+name=["\']date["\'][^>]+content=["\']([^"\']+)',
            r'<time[^>]+datetime=["\']([^"\']+)',
        ]:
            m = re.search(pat, html, re.I)
            if m:
                ds = m.group(1).strip()
                for fmt in ["%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d",
                            "%B %d, %Y", "%d %B %Y", "%b %d, %Y"]:
                    try:
                        dt = datetime.strptime(ds[:len(fmt)+5], fmt)
                        if YEAR_START <= dt.year <= YEAR_END:
                            return dt.strftime("%Y-%m-%d")
                    except ValueError:
                        continue

    # From Wayback timestamp
    if ts and len(ts) >= 8:
        try:
            y, mo, d = int(ts[:4]), int(ts[4:6]), int(ts[6:8])
            if YEAR_START <= y <= YEAR_END:
                return f"{y:04d}-{mo:02d}-{d:02d}"
        except:
            pass

    return None


def good_url(url):
    if len(url) > MAX_URL_LEN:
        return False
    if SKIP.search(url):
        return False
    parts = [p for p in urlparse(url).path.split("/") if p]
    return len(parts) >= 2


# ── CDX API ────────────────────────────────────────────────────────────────────
def cdx_query(pattern, from_dt, to_dt, limit=BATCH_SIZE):
    """Query CDX API. Returns list of (original_url, timestamp, wayback_url)."""
    url = (
        f"https://web.archive.org/cdx/search/cdx"
        f"?url={pattern}&output=json&fl=original,timestamp"
        f"&from={from_dt}&to={to_dt}"
        f"&filter=statuscode:200&filter=mimetype:text/html"
        f"&collapse=urlkey&limit={limit}"
    )
    for attempt in range(3):
        try:
            r = requests.get(url, timeout=CDX_TIMEOUT, headers=HEADERS)
            if r.status_code in (503, 504):
                time.sleep(10 * (attempt + 1))
                continue
            r.raise_for_status()
            data = r.json()
            if len(data) <= 1:
                return []
            out = []
            for row in data[1:]:
                orig, ts = row[0], row[1]
                wb = f"https://web.archive.org/web/{ts}id_/{orig}"
                out.append((orig, ts, wb))
            return out
        except Exception as e:
            if attempt < 2:
                time.sleep(5 * (attempt + 1))
            else:
                log.warning(f"  CDX failed after 3 attempts: {pattern}: {e}")
                return []
    return []


def fetch_wayback(wb_url):
    for attempt in range(2):
        try:
            r = requests.get(wb_url, timeout=PAGE_TIMEOUT, headers=HEADERS)
            if r.status_code == 200:
                html = r.text
                html = re.sub(r'<!-- BEGIN WAYBACK TOOLBAR INSERT -->.*?<!-- END WAYBACK TOOLBAR INSERT -->', '', html, flags=re.S)
                return html
            return None
        except:
            if attempt == 0:
                time.sleep(2)
    return None


# ── Outlet CDX query definitions ────────────────────────────────────────────────
# Each entry: (outlet_id, name, cdx_patterns)
# Patterns are URL prefixes to query in CDX
OUTLETS = [
    (1, "Times of India", [
        "timesofindia.indiatimes.com/articleshow/*",
        "timesofindia.indiatimes.com/india/*",
        "timesofindia.indiatimes.com/world/*",
        "timesofindia.indiatimes.com/city/*",
        "timesofindia.indiatimes.com/politics/*",
    ]),
    (2, "The Hindu", [
        "www.thehindu.com/*/article*",
        "www.thehindu.com/news/*",
        "www.thehindu.com/opinion/*",
        "www.thehindu.com/features/*",
        "www.thehindu.com/sport/*",
        "thehindu.com/*/article*",
    ]),
    (3, "Indian Express", [
        "www.indianexpress.com/article/*",
        "www.indianexpress.com/news/*",
        "indianexpress.com/article/*",
        "indianexpress.com/news/*",
    ]),
    (4, "Hindustan Times", [
        "www.hindustantimes.com/news/*",
        "www.hindustantimes.com/india-news/*",
        "www.hindustantimes.com/world-news/*",
        "www.hindustantimes.com/opinion/*",
        "hindustantimes.com/news/*",
    ]),
    (7, "NDTV", [
        "www.ndtv.com/india-news/*",
        "www.ndtv.com/news/*",
        "www.ndtv.com/india/*",
        "ndtv.com/india-news/*",
    ]),
    (111, "Rediff", [
        "www.rediff.com/news/*",
        "www.rediff.com/report/*",
        "www.rediff.com/column/*",
        "rediff.com/news/*",
        "rediff.com/report/*",
    ]),
    (188, "Outlook India", [
        "www.outlookindia.com/national/*",
        "www.outlookindia.com/newswire/*",
        "www.outlookindia.com/website/story/*",
        "outlookindia.com/national/*",
        "outlookindia.com/newswire/*",
    ]),
    (8, "India Today", [
        "www.indiatoday.in/news/*",
        "www.indiatoday.in/india/*",
        "indiatoday.in/news/*",
        "indiatoday.in/india/*",
        "indiatoday.intoday.in/*",
    ]),
    (176, "The Tribune", [
        "www.tribuneindia.com/news/*",
        "tribuneindia.com/news/*",
    ]),
    (113, "Deccan Herald", [
        "www.deccanherald.com/content/*",
        "www.deccanherald.com/news/*",
        "deccanherald.com/content/*",
        "deccanherald.com/news/*",
    ]),
    (125, "The Telegraph", [
        "www.telegraphindia.com/*/story/*",
        "www.telegraphindia.com/india/*",
        "www.telegraphindia.com/world/*",
        "telegraphindia.com/*/story/*",
    ]),
    (20, "Firstpost", [
        "www.firstpost.com/news/*",
        "www.firstpost.com/politics/*",
        "www.firstpost.com/india/*",
        "firstpost.com/news/*",
        "firstpost.com/politics/*",
    ]),
    (141, "LiveMint", [
        "www.livemint.com/news/*",
        "www.livemint.com/politics/*",
        "livemint.com/news/*",
    ]),
    (5, "Economic Times", [
        "economictimes.indiatimes.com/news/*",
        "economictimes.indiatimes.com/politics/*",
        "economictimes.indiatimes.com/articleshow/*",
    ]),
    (19, "Moneycontrol", [
        "www.moneycontrol.com/news/*",
        "moneycontrol.com/news/*",
    ]),
]


def main():
    log.info("=" * 70)
    log.info(f"Deep scrape: {YEAR_START}-{YEAR_END}")
    log.info("=" * 70)

    conn = get_db()
    initial = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE published_date>=? AND published_date<=?",
        (f"{YEAR_START}-01-01", f"{YEAR_END}-12-31")
    ).fetchone()[0]
    log.info(f"Initial count: {initial}")

    total_new = 0
    total_dup = 0
    total_short = 0
    total_err = 0

    for outlet_id, name, patterns in OUTLETS:
        log.info(f"\n{'─'*50}")
        log.info(f"[{name}] (id={outlet_id})")
        log.info(f"{'─'*50}")

        inserted = 0
        dup = 0
        short = 0
        err = 0

        for pattern in patterns:
            # Query year by year to keep CDX fast
            for year in range(YEAR_START, YEAR_END + 1):
                from_dt = f"{year}0101"
                to_dt = f"{year}1231"

                results = cdx_query(pattern, from_dt, to_dt)
                time.sleep(WAYBACK_RATE)

                if not results:
                    continue

                log.info(f"  {pattern.split('/')[-2]}/{year}: {len(results)} URLs")

                for orig_url, ts, wb_url in results:
                    if not good_url(orig_url):
                        continue
                    if exists(conn, orig_url):
                        dup += 1
                        continue

                    time.sleep(WAYBACK_RATE)
                    html = fetch_wayback(wb_url)
                    if not html:
                        err += 1
                        continue

                    body = get_body(html, orig_url)
                    if not body or len(body) < MIN_BODY:
                        short += 1
                        continue

                    title = get_title(html, orig_url)
                    if not title:
                        path = urlparse(orig_url).path.strip("/")[:80]
                        title = f"{name}: {path}" if path else f"Article from {name}"

                    date = get_date(html, orig_url, ts)
                    if not date:
                        date = f"{year}-06-15"

                    if insert(conn, orig_url, outlet_id, title, body, date, ts):
                        inserted += 1
                        if inserted % 10 == 0:
                            log.info(f"    [{name}] +{inserted} articles")
                    else:
                        dup += 1

        total_new += inserted
        total_dup += dup
        total_short += short
        total_err += err
        log.info(f"  [{name}] Done: +{inserted} new, {dup} dup, {short} short, {err} err")

    # Final summary
    final = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE published_date>=? AND published_date<=?",
        (f"{YEAR_START}-01-01", f"{YEAR_END}-12-31")
    ).fetchone()[0]

    breakdown = conn.execute(
        """SELECT o.name, COUNT(*) as cnt
        FROM articles a JOIN outlets o ON a.outlet_id=o.outlet_id
        WHERE a.published_date>=? AND a.published_date<=?
        GROUP BY a.outlet_id ORDER BY cnt DESC""",
        (f"{YEAR_START}-01-01", f"{YEAR_END}-12-31")
    ).fetchall()

    log.info("\n" + "=" * 70)
    log.info("COMPLETE")
    log.info("=" * 70)
    log.info(f"Initial:  {initial}")
    log.info(f"Final:    {final}")
    log.info(f"New:      {final - initial}")
    log.info(f"Inserted: {total_new}")
    log.info(f"Dup:      {total_dup}")
    log.info(f"Short:    {total_short}")
    log.info(f"Errors:   {total_err}")
    log.info("")
    for row in breakdown:
        log.info(f"  {row[0]:30s} {row[1]:6d}")

    conn.close()
    return final - initial


if __name__ == "__main__":
    main()
