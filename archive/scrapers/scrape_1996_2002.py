"""Scrape 1996-2002 Indian news articles from the Wayback Machine CDX API."""

import sqlite3
import requests
import time
import logging
import re
import gc

from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
CDX_API = "https://web.archive.org/cdx/search/cdx"
WAYBACK_FETCH = "https://web.archive.org/web/{timestamp}id_/{url}"
RATE_LIMIT = 3
MAX_RETRIES = 4

DOMAINS = [
    ("timesofindia.indiatimes.com", "toi", "/news/"),
    ("thehindu.com", "the_hindu", "/"),
    ("indianexpress.com", "indian_express", "/"),
    ("hindustantimes.com", "hindustan_times", "/"),
    ("ndtv.com", "ndtv", "/"),
    ("rediff.com", "rediff", "/news/"),
    ("sify.com", "sify", "/news/"),
    ("dnaindia.com", "dna_india", "/"),
    ("deccanherald.com", "deccan_herald", "/"),
    ("telegraphindia.com", "telegraph", "/"),
    ("tribuneindia.com", "tribune", "/"),
    ("outlookindia.com", "outlook", "/"),
    ("frontline.in", "frontline", "/"),
    ("tehelka.com", "tehelka", "/"),
    ("indiatoday.in", "india_today", "/"),
    ("indiatoday.intoday.in", "india_today_intoday", "/"),
]

YEARS = list(range(1996, 2003))

ARTICLE_PATTERNS = re.compile(
    r'/(?:news|article|story|opinion|editorial|interview|feature|columns?|'
    r'india|world|politics|business|sport|cricket|national|international|'
    r'gallery|video|analysis|editorial|column)/.*\d{3,}',
    re.IGNORECASE
)

SKIP_PATTERNS = re.compile(
    r'/(?:tag|category|author|search|login|register|subscribe|contact|'
    r'about|privacy|terms|advertise|sitemap|rss|feed|xml|css|js|'
    r'image|photo|gallery|video|static|assets|wp-content|wp-includes|'
    r'theme|plugins|uploads|media)/',
    re.IGNORECASE
)


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def get_or_create_outlet(conn, slug, domain):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    try:
        cur = conn.execute(
            "INSERT OR IGNORE INTO outlets (name, slug, type, base_url) VALUES (?, ?, 'archive', ?)",
            (slug.replace("_", " ").title(), slug, f"https://{domain}")
        )
        conn.commit()
        return cur.lastrowid
    except:
        return conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()[0]


def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def fetch_with_backoff(session, url, max_retries=MAX_RETRIES):
    for attempt in range(max_retries):
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code == 200:
                return resp
            elif resp.status_code in (429, 503):
                wait = 2 ** (attempt + 2)
                logger.warning(f"Rate limited ({resp.status_code}), waiting {wait}s")
                time.sleep(wait)
            else:
                return None
        except Exception as e:
            wait = 2 ** attempt
            logger.debug(f"Fetch error attempt {attempt+1}: {e}")
            time.sleep(wait)
    return None


def is_article_url(url, domain):
    if SKIP_PATTERNS.search(url):
        return False
    path = url.split(domain, 1)[-1] if domain in url else url
    if len(path) < 10:
        return False
    if ARTICLE_PATTERNS.search(path):
        return True
    if re.search(r'/\d{4}/\d{2}/\d{2}/', path):
        return True
    if re.search(r'/\d{6,}', path):
        return True
    return False


def query_cdx(session, domain, year, limit=50):
    """Query CDX API for archived snapshots."""
    params = {
        "url": f"{domain}/*",
        "output": "json",
        "from": f"{year}0101",
        "to": f"{year}1231",
        "filter": "statuscode:200",
        "limit": limit,
        "fl": "timestamp,original,statuscode",
        "collapse": "urlkey:50",
    }
    try:
        resp = fetch_with_backoff(session, CDX_API, max_retries=2)
        if not resp:
            params["limit"] = 20
            resp = session.get(CDX_API, params=params, timeout=60)
        else:
            resp = session.get(CDX_API, params=params, timeout=60)

        if resp.status_code != 200:
            logger.debug(f"CDX returned {resp.status_code} for {domain}/{year}")
            return []

        data = resp.json()
        if not data or len(data) < 2:
            return []

        results = []
        for row in data[1:]:
            if len(row) >= 2:
                timestamp, original = row[0], row[1]
                if is_article_url(original, domain):
                    results.append((timestamp, original))
        return results

    except Exception as e:
        logger.debug(f"CDX error for {domain}/{year}: {e}")
        return []


def extract_article(html, url):
    """Extract article content from HTML."""
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < 500:
        return None

    title = None
    author = None
    date = None

    import re as _re
    from bs4 import BeautifulSoup
    try:
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        if not title:
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(strip=True)

        for meta_name in ["author", "article:author"]:
            meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if meta and meta.get("content"):
                author = meta["content"].strip()
                break

        for meta_name in ["article:published_time", "datePublished", "date"]:
            meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
            if meta and meta.get("content"):
                date = meta["content"][:10]
                break
    except:
        pass

    return {
        "title": title,
        "author": author,
        "published_date": date,
        "body_text": body,
    }


def insert_article(conn, outlet_id, url, data):
    """Insert an article into the database."""
    if url_exists(conn, url):
        return False

    word_count = len(data["body_text"].split())
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author, published_date,
               published_date_precision, article_type, body_text, source_type, word_count,
               is_complete, language)
               VALUES (?, ?, ?, ?, ?, 'day', 'news', ?, 'wayback', ?, 1, 'en')""",
            (url, outlet_id, data["title"], data["author"], data["published_date"],
             data["body_text"], word_count)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Research; contact: research@example.com)"
    })

    total_inserted = 0
    total_skipped = 0
    total_errors = 0

    for domain, slug, path_prefix in DOMAINS:
        outlet_id = get_or_create_outlet(conn, slug, domain)
        logger.info(f"\n=== {slug} ({domain}) ===")

        for year in YEARS:
            logger.info(f"  Year {year}...")
            time.sleep(RATE_LIMIT)

            snapshots = query_cdx(session, domain, year)
            if not snapshots:
                logger.info(f"    No snapshots found")
                continue

            logger.info(f"    Found {len(snapshots)} snapshots")

            inserted = 0
            for timestamp, original_url in snapshots:
                time.sleep(RATE_LIMIT)

                archive_url = WAYBACK_FETCH.format(timestamp=timestamp, url=original_url)

                resp = fetch_with_backoff(session, archive_url)
                if not resp:
                    total_errors += 1
                    continue

                data = extract_article(resp.text, original_url)
                if not data:
                    total_skipped += 1
                    continue

                if insert_article(conn, outlet_id, original_url, data):
                    inserted += 1
                    total_inserted += 1
                else:
                    total_skipped += 1

                del resp
                gc.collect()

            logger.info(f"    Inserted: {inserted}")
            time.sleep(RATE_LIMIT)

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_year = conn.execute(
        "SELECT SUBSTR(published_date,1,4), COUNT(*) FROM articles WHERE SUBSTR(published_date,1,4) BETWEEN '1996' AND '2002' GROUP BY 1 ORDER BY 1"
    ).fetchall()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Inserted: {total_inserted}")
    logger.info(f"  Skipped: {total_skipped}")
    logger.info(f"  Errors: {total_errors}")
    logger.info(f"  Total articles in DB: {total}")
    logger.info(f"  1996-2002 by year: {by_year}")

    conn.close()


if __name__ == "__main__":
    main()
