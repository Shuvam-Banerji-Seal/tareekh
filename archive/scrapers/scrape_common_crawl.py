"""Scrape historical Indian news articles from Common Crawl index.

Uses the Common Crawl Index API to find old articles from Indian news domains,
then fetches them from the live web and extracts full article content.
"""

import json
import logging
import re
import sqlite3
import time
from datetime import datetime

import requests
import trafilatura

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("data/logs/common_crawl.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
RATE_LIMIT = 3  # seconds between requests

# Domain to outlet_id mapping
DOMAIN_OUTLETS = {
    "thehindu.com": 2,
    "www.thehindu.com": 2,
    "indianexpress.com": 3,
    "www.indianexpress.com": 3,
    "ndtv.com": 7,
    "www.ndtv.com": 7,
    "hindustantimes.com": 4,
    "www.hindustantimes.com": 4,
    "timesofindia.indiatimes.com": 1,
    "economictimes.indiatimes.com": 5,
    "thewire.in": 13,
    "scroll.in": 14,
    "theprint.in": 15,
    "firstpost.com": 20,
    "www.firstpost.com": 20,
    "thequint.com": 21,
    "www.thequint.com": 21,
    "livemint.com": 22,
    "www.livemint.com": 22,
    "moneycontrol.com": 19,
    "www.moneycontrol.com": 19,
    "altnews.in": 16,
    "www.altnews.in": 16,
}

# CC crawls to search (year -> crawl name)
CC_CRAWLS = {
    2008: "CC-MAIN-2008-2009",
    2009: "CC-MAIN-2009-2010",
    2010: "CC-MAIN-2010-2011",
    2011: "CC-MAIN-2011-2012",
    2012: "CC-MAIN-2012-2013",
    2013: "CC-MAIN-2013-2014",
    2014: "CC-MAIN-2014-2015",
    2015: "CC-MAIN-2015-2016",
    2016: "CC-MAIN-2016-2017",
    2017: "CC-MAIN-2017-2018",
    2018: "CC-MAIN-2018-2019",
    2019: "CC-MAIN-2019-2020",
    2020: "CC-MAIN-2020-2021",
}

# URL patterns that indicate article pages (not homepages, sections, etc.)
ARTICLE_PATTERNS = [
    r"/article/",
    r"/articleshow/",
    r"/article-\d+",
    r"/\d{4}/\d{2}/\d{2}/",
    r"/story/",
    r"/news/",
    r"/\d+\.cms$",
    r"/\d+/$",
]


def is_article_url(url):
    """Check if URL looks like an article page, not a section/homepage."""
    if not url:
        return False
    # Skip non-article URLs
    skip_patterns = [
        r"/tag/", r"/category/", r"/author/", r"/page/",
        r"/search", r"/login", r"/signup", r"/contact",
        r"/about", r"/privacy", r"/terms", r"/advertise",
        r"/rss", r"/feed", r"/sitemap", r"/robots.txt",
        r"\.(jpg|png|gif|css|js|ico|svg|woff|ttf)$",
        r"/video/", r"/gallery/", r"/podcast/",
    ]
    for pat in skip_patterns:
        if re.search(pat, url, re.IGNORECASE):
            return False
    # Must match at least one article pattern
    for pat in ARTICLE_PATTERNS:
        if re.search(pat, url):
            return True
    return False


def get_outlet_id(url):
    """Get outlet_id from URL domain."""
    for domain, outlet_id in DOMAIN_OUTLETS.items():
        if domain in url:
            return outlet_id
    return None


def url_exists(conn, url):
    """Check if URL already exists in database."""
    cur = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    )
    return cur.fetchone() is not None


def fetch_url(session, url, retries=2):
    """Fetch URL with retries and rate limiting."""
    for attempt in range(retries + 1):
        try:
            time.sleep(RATE_LIMIT)
            resp = session.get(url, timeout=30, allow_redirects=True)
            if resp.status_code == 200:
                return resp
            elif resp.status_code == 429:
                wait = int(resp.headers.get("Retry-After", 60))
                logger.warning(f"Rate limited, waiting {wait}s")
                time.sleep(wait)
            else:
                logger.debug(f"HTTP {resp.status_code} for {url}")
                return None
        except Exception as e:
            if attempt < retries:
                time.sleep(5)
            else:
                logger.debug(f"Failed to fetch {url}: {e}")
                return None
    return None


def extract_article(html, url):
    """Extract article content from HTML using trafilatura."""
    try:
        result = trafilatura.extract(
            html,
            include_comments=False,
            include_tables=True,
            include_links=False,
            url=url,
            output_format="json",
            with_metadata=True,
        )
        if not result:
            return None

        data = json.loads(result)
        body_text = data.get("text", "").strip()
        if len(body_text) < 500:
            return None

        return {
            "title": data.get("title", ""),
            "author": data.get("author", ""),
            "published_date": data.get("date", ""),
            "body_text": body_text,
            "word_count": len(body_text.split()),
            "language": data.get("language", "en"),
        }
    except Exception as e:
        logger.debug(f"Extraction failed for {url}: {e}")
        return None


def insert_article(conn, url, outlet_id, article):
    """Insert article into database."""
    try:
        content_hash = str(hash(article["body_text"]))
        conn.execute(
            """INSERT INTO articles
            (canonical_url, content_hash, outlet_id, published_date, title,
             author, body_text, source_type, collection_date, word_count,
             is_complete, quality_score)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)""",
            (
                url,
                content_hash,
                outlet_id,
                article["published_date"],
                article["title"],
                article["author"],
                article["body_text"],
                "common_crawl",
                datetime.now().isoformat(),
                article["word_count"],
                min(1.0, article["word_count"] / 1000),
            ),
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    except Exception as e:
        logger.debug(f"Insert failed for {url}: {e}")
        conn.rollback()
        return False


def search_cc_index(session, domain, year, max_urls=500):
    """Search Common Crawl index for URLs from a domain."""
    crawl = CC_CRAWLS.get(year)
    if not crawl:
        return []

    api_url = f"https://index.commoncrawl.org/{crawl}-index"
    params = {"url": f"{domain}/*", "output": "json", "limit": max_urls}

    urls = []
    try:
        time.sleep(2)
        resp = session.get(api_url, params=params, timeout=60)
        if resp.status_code != 200:
            logger.debug(f"CC API returned {resp.status_code} for {domain} {year}")
            return []

        for line in resp.text.strip().split("\n"):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                url = record.get("url", "")
                if is_article_url(url):
                    urls.append(url)
            except json.JSONDecodeError:
                continue
    except Exception as e:
        logger.debug(f"CC search failed for {domain} {year}: {e}")

    return urls


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update({
        "User-Agent": "IndianNewsDB/1.0 (Academic Research; contact: admin@example.com)",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })

    total_inserted = 0
    total_skipped = 0
    total_failed = 0

    for domain, outlet_id in DOMAIN_OUTLETS.items():
        logger.info(f"\n=== {domain} (outlet_id={outlet_id}) ===")

        for year in range(2008, 2021):
            urls = search_cc_index(session, domain, year)
            if not urls:
                continue

            logger.info(f"  {year}: Found {len(urls)} candidate URLs")
            inserted = 0

            for url in urls:
                # Normalize URL
                url = url.replace("http://", "https://")
                if not url.startswith("https://"):
                    url = "https://" + url

                # Skip if already in DB
                if url_exists(conn, url):
                    total_skipped += 1
                    continue

                # Fetch and extract
                resp = fetch_url(session, url)
                if not resp:
                    total_failed += 1
                    continue

                article = extract_article(resp.text, url)
                if not article:
                    total_failed += 1
                    continue

                # Insert
                if insert_article(conn, url, outlet_id, article):
                    inserted += 1
                    total_inserted += 1
                    if total_inserted % 10 == 0:
                        logger.info(
                            f"  Progress: {total_inserted} inserted, "
                            f"{total_skipped} skipped, {total_failed} failed"
                        )
                else:
                    total_skipped += 1

            if inserted > 0:
                logger.info(f"  {year}: Inserted {inserted} articles")

    # Final summary
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Inserted this run: {total_inserted}")
    logger.info(f"  Skipped (existing/failed): {total_skipped + total_failed}")
    logger.info(f"  Total articles in DB: {total}")

    conn.close()


if __name__ == "__main__":
    main()
