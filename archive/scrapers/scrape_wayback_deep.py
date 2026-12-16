"""Scrape historical Indian news articles from Wayback Machine (1996-2010).

Uses the CDX API to find archived snapshots, fetches them, and extracts
full article text with trafilatura. Targets 15 major Indian news domains.
"""

import sqlite3
import re
import time
import json
import logging
import gc
import sys

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
RATE_LIMIT = 3
MAX_RETRIES = 3
CDX_BASE = "https://web.archive.org/cdx/search/cdx"

DOMAINS = [
    {"domain": "timesofindia.indiatimes.com", "slug": "toi", "name": "Times of India", "type": "print", "years": range(1998, 2011)},
    {"domain": "www.thehindu.com", "slug": "the_hindu", "name": "The Hindu", "type": "print", "years": range(1998, 2011)},
    {"domain": "indianexpress.com", "slug": "indian_express", "name": "Indian Express", "type": "print", "years": range(1998, 2011)},
    {"domain": "www.hindustantimes.com", "slug": "hindustan_times", "name": "Hindustan Times", "type": "print", "years": range(2000, 2011)},
    {"domain": "www.ndtv.com", "slug": "ndtv", "name": "NDTV", "type": "tv", "years": range(2000, 2011)},
    {"domain": "www.rediff.com", "slug": "rediff", "name": "Rediff", "type": "digital", "years": range(2000, 2010)},
    {"domain": "www.sify.com", "slug": "sify", "name": "Sify", "type": "digital", "years": range(2000, 2010)},
    {"domain": "www.dnaindia.com", "slug": "dna_india", "name": "DNA India", "type": "print", "years": range(2005, 2011)},
    {"domain": "www.deccanherald.com", "slug": "deccan_herald", "name": "Deccan Herald", "type": "print", "years": range(2000, 2011)},
    {"domain": "www.telegraphindia.com", "slug": "the_telegraph", "name": "The Telegraph", "type": "print", "years": range(2000, 2011)},
    {"domain": "www.tribuneindia.com", "slug": "the_tribune", "name": "The Tribune", "type": "print", "years": range(2000, 2011)},
    {"domain": "www.outlookindia.com", "slug": "outlook", "name": "Outlook", "type": "magazine", "years": range(2000, 2011)},
    {"domain": "frontline.thehindu.com", "slug": "frontline", "name": "Frontline", "type": "magazine", "years": range(2000, 2011)},
    {"domain": "www.tehelka.com", "slug": "tehelka", "name": "Tehelka", "type": "magazine", "years": range(2003, 2011)},
    {"domain": "www.indiatoday.in", "slug": "india_today", "name": "India Today", "type": "magazine", "years": range(2000, 2011)},
]

SKIP_PATTERNS = [
    "/index.html", "/index.htm", "/sitemap", "/about", "/contact",
    "/privacy", "/terms", "/rss", "/feed", "/tag/", "/category/",
    "/author/", "/page/", ".css", ".js", ".jpg", ".png", ".gif",
    ".ico", ".xml", ".txt", "/search", "/login", "/signup",
    "/subscribe", "/advert", "/ads/", "/promo",
]


def get_session():
    s = requests.Session()
    s.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Media Analysis Project; +https://example.org/research)",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })
    return s


def is_article_url(url):
    url_lower = url.lower()
    for pattern in SKIP_PATTERNS:
        if pattern in url_lower:
            return False
    # Must have a path beyond just domain
    path = url.split("//")[-1].split("/", 1)[-1] if "/" in url.split("//")[-1] else ""
    if not path or path in ("", "index.html", "index.htm"):
        return False
    # Long paths with hyphens are usually articles
    if len(path) > 20:
        return True
    # Date patterns in URL
    if re.search(r"\d{4}[-/]\d{2}[-/]\d{2}", url):
        return True
    # Numeric article IDs
    if re.search(r"/\d{5,}", url):
        return True
    return False


def fetch_with_retry(session, url, retries=MAX_RETRIES):
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=45)
            if resp.status_code == 200:
                return resp
            elif resp.status_code in (503, 429):
                wait = 2 ** (attempt + 2)
                logger.warning(f"HTTP {resp.status_code}, waiting {wait}s...")
                time.sleep(wait)
                continue
            else:
                return None
        except requests.exceptions.Timeout:
            time.sleep(2)
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
            time.sleep(2)
    return None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < 500:
        return None

    meta = extract_metadata(html, default_url=url)

    result = {
        "body_text": body,
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "date": meta.date if meta else None,
        "word_count": len(body.split()),
    }

    # Extract date from URL if not in metadata
    if not result["date"]:
        m = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", url)
        if m:
            result["date"] = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    return result


def get_outlet_id(conn, slug, name, outlet_type):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    try:
        cur = conn.execute(
            "INSERT INTO outlets (name, slug, type, language) VALUES (?, ?, ?, 'en')",
            (name, slug, outlet_type)
        )
        conn.commit()
        return cur.lastrowid
    except:
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
        return row[0] if row else None


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-16000")

    session = get_session()
    total_new = 0
    total_errors = 0
    total_skipped = 0

    for site in DOMAINS:
        domain = site["domain"]
        slug = site["slug"]
        name = site["name"]
        outlet_type = site["type"]

        outlet_id = get_outlet_id(conn, slug, name, outlet_type)
        if not outlet_id:
            logger.error(f"No outlet_id for {slug}")
            continue

        existing = conn.execute(
            "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)
        ).fetchone()[0]
        logger.info(f"\n=== {name} ({domain}) - existing: {existing} ===")

        site_new = 0

        for year in site["years"]:
            # CDX query
            cdx_url = (
                f"{CDX_BASE}?url={domain}/*"
                f"&from={year}0101&to={year}1231"
                f"&output=json&fl=timestamp,original,statuscode,mimetype"
                f"&filter=statuscode:200&filter=mimetype:text/html"
                f"&limit=200&collapse=urlkey"
            )

            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(cdx_url, timeout=60)
                if resp.status_code != 200:
                    logger.debug(f"  CDX {resp.status_code} for {year}")
                    continue
                data = resp.json()
                if len(data) < 2:
                    continue
                entries = data[1:]
            except Exception as e:
                logger.debug(f"  CDX error: {e}")
                continue

            # Filter for article URLs
            articles = [e for e in entries if is_article_url(e[1]) if len(e) >= 2]
            if not articles:
                continue

            year_new = 0
            year_errors = 0

            for entry in articles:
                timestamp = entry[0]
                original_url = entry[1]

                # Skip duplicates
                if conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (original_url,)).fetchone():
                    total_skipped += 1
                    continue

                # Fetch from Wayback
                wb_url = f"https://web.archive.org/web/{timestamp}id_/{original_url}"
                time.sleep(RATE_LIMIT)
                resp = fetch_with_retry(session, wb_url)
                if not resp:
                    year_errors += 1
                    total_errors += 1
                    continue

                # Extract article
                article = extract_article(resp.text, original_url)
                if not article:
                    year_errors += 1
                    continue

                # Date from timestamp
                date_str = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"

                try:
                    conn.execute("""
                        INSERT INTO articles (canonical_url, outlet_id, published_date,
                            published_date_precision, title, author, body_text, source_type,
                            language, word_count, is_complete)
                        VALUES (?, ?, ?, 'day', ?, ?, ?, 'wayback', 'en', ?, 1)
                    """, (original_url, outlet_id, article.get("date") or date_str,
                          article.get("title"), article.get("author"),
                          article.get("body_text"), article.get("word_count")))
                    conn.commit()
                    year_new += 1
                    total_new += 1
                    site_new += 1

                    if total_new % 10 == 0:
                        title = article.get("title", "untitled")[:60]
                        logger.info(f"  [{total_new} total] {date_str}: {title}")

                except Exception as e:
                    logger.debug(f"  Insert error: {e}")
                    year_errors += 1

                gc.collect()

            if year_new > 0:
                logger.info(f"  {year}: +{year_new} new, {year_errors} errors, {len(articles)} candidates")

        logger.info(f"  {name} total: +{site_new} new articles")
        gc.collect()

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_year = conn.execute("""
        SELECT SUBSTR(published_date, 1, 4) as year, COUNT(*)
        FROM articles WHERE year BETWEEN '1996' AND '2010'
        GROUP BY year ORDER BY year
    """).fetchall()

    conn.close()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  New articles: {total_new}")
    logger.info(f"  Errors: {total_errors}")
    logger.info(f"  Skipped (dup): {total_skipped}")
    logger.info(f"  Total in DB: {total}")
    logger.info(f"\nPre-2010 coverage:")
    for year, cnt in by_year:
        logger.info(f"    {year}: {cnt}")


if __name__ == "__main__":
    main()
