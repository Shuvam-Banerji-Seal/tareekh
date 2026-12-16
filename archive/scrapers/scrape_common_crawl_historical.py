"""Scrape historical Indian news from Common Crawl index.

Uses Common Crawl's CDX API to find old Indian news articles from 2010-2020,
then fetches them from the Common Crawl WARC files.
"""

import sqlite3
import re
import time
import logging
import gzip
import io
from datetime import datetime
from urllib.parse import urlparse

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
CDX_API = "https://index.commoncrawl.org"
RATE_LIMIT = 1.5
MIN_BODY_LEN = 500

# Common Crawl crawls to search (2010-2020)
CC_CRAWLS = [
    "CC-MAIN-2024-10", "CC-MAIN-2023-50", "CC-MAIN-2023-40", "CC-MAIN-2023-23",
    "CC-MAIN-2023-14", "CC-MAIN-2023-06", "CC-MAIN-2022-49", "CC-MAIN-2022-40",
    "CC-MAIN-2022-33", "CC-MAIN-2022-27", "CC-MAIN-2022-21", "CC-MAIN-2022-05",
    "CC-MAIN-2021-43", "CC-MAIN-2021-39", "CC-MAIN-2021-31", "CC-MAIN-2021-25",
    "CC-MAIN-2021-17", "CC-MAIN-2021-10", "CC-MAIN-2021-04", "CC-MAIN-2020-50",
    "CC-MAIN-2020-45", "CC-MAIN-2020-40", "CC-MAIN-2020-34", "CC-MAIN-2020-29",
    "CC-MAIN-2020-24", "CC-MAIN-2020-16", "CC-MAIN-2020-10", "CC-MAIN-2020-05",
    "CC-MAIN-2019-47", "CC-MAIN-2019-43", "CC-MAIN-2019-39", "CC-MAIN-2019-35",
    "CC-MAIN-2019-30", "CC-MAIN-2019-26", "CC-MAIN-2019-22", "CC-MAIN-2019-18",
    "CC-MAIN-2019-13", "CC-MAIN-2019-09", "CC-MAIN-2019-04", "CC-MAIN-2018-51",
    "CC-MAIN-2018-47", "CC-MAIN-2018-43", "CC-MAIN-2018-39", "CC-MAIN-2018-34",
    "CC-MAIN-2018-30", "CC-MAIN-2018-26", "CC-MAIN-2018-22", "CC-MAIN-2018-17",
    "CC-MAIN-2018-13", "CC-MAIN-2018-09", "CC-MAIN-2018-05", "CC-MAIN-2017-51",
    "CC-MAIN-2017-47", "CC-MAIN-2017-43", "CC-MAIN-2017-39", "CC-MAIN-2017-34",
    "CC-MAIN-2017-30", "CC-MAIN-2017-26", "CC-MAIN-2017-22", "CC-MAIN-2017-17",
    "CC-MAIN-2017-13", "CC-MAIN-2017-09", "CC-MAIN-2017-04", "CC-MAIN-2016-50",
    "CC-MAIN-2016-44", "CC-MAIN-2016-40", "CC-MAIN-2016-36", "CC-MAIN-2016-30",
    "CC-MAIN-2016-26", "CC-MAIN-2016-22", "CC-MAIN-2016-18", "CC-MAIN-2016-07",
    "CC-MAIN-2015-48", "CC-MAIN-2015-40", "CC-MAIN-2015-35", "CC-MAIN-2015-32",
    "CC-MAIN-2015-27", "CC-MAIN-2015-22", "CC-MAIN-2015-18", "CC-MAIN-2015-14",
    "CC-MAIN-2015-11", "CC-MAIN-2015-06", "CC-MAIN-2014-52", "CC-MAIN-2014-49",
    "CC-MAIN-2014-42", "CC-MAIN-2014-41", "CC-MAIN-2014-35", "CC-MAIN-2014-23",
    "CC-MAIN-2014-15", "CC-MAIN-2014-10", "CC-MAIN-2014-06", "CC-MAIN-2013-48",
    "CC-MAIN-2013-20", "CC-MAIN-2013-12", "CC-MAIN-2013-04", "CC-MAIN-2012-08",
    "CC-MAIN-2012-01", "CC-MAIN-2011-06", "CC-MAIN-2010-09",
]

# Indian news domains to search
NEWS_DOMAINS = [
    ("thehindu.com", 2, "/news/", "/opinion/", "/editorial/", "/business/", "/sport/"),
    ("ndtv.com", 31, "/india-news/", "/world-news/", "/business/", "/science/", "/sports/"),
    ("indianexpress.com", 3, "/article/india/", "/article/opinion/", "/article/explained/"),
    ("hindustantimes.com", 4, "/india-news/", "/world-news/", "/opinion/", "/business/"),
    ("timesofindia.indiatimes.com", 1, "/india/", "/world/", "/business/", "/sports/", "/opinion/"),
    ("scroll.in", 14, "/article/", "/news/", "/politics/", "/business/", "/tech/"),
    ("theprint.in", 15, "/india/", "/politics/", "/economy/", "/opinion/", "/world/"),
    ("firstpost.com", 20, "/india/", "/world/", "/business/", "/sports/", "/science/"),
    ("thequint.com", 21, "/news/", "/politics/", "/opinion/", "/business/"),
    ("altnews.in", 16, "/", "/hindi/"),
    ("moneycontrol.com", 19, "/news/business/", "/news/economy/", "/news/markets/"),
    ("livemint.com", 22, "/news/", "/opinion/", "/politics/", "/companies/"),
    ("economictimes.indiatimes.com", 5, "/economy/", "/industry/", "/markets/", "/news/"),
    ("telegraphindia.com", 7, "/india/", "/world/", "/business/", "/opinion/"),
    ("outlookindia.com", None, "/national/", "/business/", "/world/"),
    ("frontline.in", None, "/politics/", "/economy/", "/society/"),
    ("deccanherald.com", None, "/national/", "/business/", "/world/"),
    ("tribuneindia.com", None, "/news/", "/business/", "/world/"),
    ("newindianexpress.com", None, "/national/", "/business/", "/world/"),
    ("asianage.com", None, "/india/", "/world/", "/business/"),
]


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def url_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    return row is not None


def normalize_url(url):
    parsed = urlparse(url)
    domain = parsed.netloc.lower().replace("www.", "")
    path = parsed.path.rstrip("/")
    return f"https://{domain}{path}"


def search_cc_index(session, domain, path_prefix, crawl, limit=100):
    """Search Common Crawl CDX API for URLs."""
    url = f"{CDX_API}/{crawl}-index"
    params = {
        "url": f"{domain}{path_prefix}*",
        "output": "json",
        "limit": limit,
        "filter": "statuscode:200",
        "filter": "mimetype:text/html",
    }

    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, params=params, timeout=30)
        if resp.status_code == 200:
            results = []
            for line in resp.text.strip().split("\n"):
                if not line:
                    continue
                try:
                    import json
                    entry = json.loads(line)
                    results.append({
                        "url": entry.get("url", ""),
                        "timestamp": entry.get("timestamp", ""),
                        "digest": entry.get("digest", ""),
                    })
                except:
                    continue
            return results
        else:
            logger.debug(f"CDX API returned {resp.status_code}")
            return []
    except Exception as e:
        logger.debug(f"CDX search error: {e}")
        return []


def fetch_from_cc(session, url, timestamp):
    """Fetch article content from Common Crawl."""
    # Try to fetch from Common Crawl's web archive
    cc_url = f"https://web.archive.org/web/{timestamp}/{url}"

    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(cc_url, timeout=30, allow_redirects=True)
        if resp.status_code == 200:
            return resp.text
    except Exception as e:
        logger.debug(f"CC fetch error: {e}")

    return None


def extract_article(html, url):
    """Extract article data from HTML."""
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=url)
    if not body or len(body) < MIN_BODY_LEN:
        return None

    meta = extract_metadata(html, default_url=url)
    return {
        "body_text": body,
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "date": meta.date if meta else None,
        "word_count": len(body.split()),
    }


def insert_article(conn, url, article_data, outlet_id, timestamp=None):
    try:
        # Parse timestamp to date if available
        date_str = article_data.get("date")
        if not date_str and timestamp:
            try:
                date_str = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"
            except:
                pass

        cursor = conn.execute("""
            INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, published_date, title, author, body_text,
             word_count, source_type, is_complete, article_type, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'common_crawl', 1, 'news', 'en')
        """, (
            url, outlet_id, date_str,
            article_data.get("title"),
            article_data.get("author"),
            article_data.get("body_text"),
            article_data.get("word_count"),
        ))
        conn.commit()
        return cursor.rowcount > 0
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0",
    })

    total_stats = {"found": 0, "new": 0, "fetched": 0, "failed": 0}

    for domain, outlet_id, *paths in NEWS_DOMAINS:
        logger.info(f"\n=== {domain} (outlet_id={outlet_id}) ===")

        for path in paths:
            for crawl in CC_CRAWLS[:10]:  # Start with recent crawls
                logger.info(f"  {crawl}: searching {domain}{path}")

                results = search_cc_index(session, domain, path, crawl, limit=50)

                for entry in results:
                    url = entry.get("url", "")
                    timestamp = entry.get("timestamp", "")

                    if not url:
                        continue

                    norm_url = normalize_url(url)
                    if url_exists(conn, norm_url):
                        continue

                    total_stats["found"] += 1

                    # Try to fetch from Common Crawl
                    html = fetch_from_cc(session, norm_url, timestamp)
                    if not html:
                        total_stats["failed"] += 1
                        continue

                    article_data = extract_article(html, norm_url)
                    if not article_data:
                        total_stats["failed"] += 1
                        continue

                    total_stats["fetched"] += 1

                    if insert_article(conn, norm_url, article_data, outlet_id, timestamp):
                        total_stats["new"] += 1
                        logger.info(f"    +1 {article_data.get('title', '')[:60]}")

                if total_stats["found"] % 100 == 0:
                    logger.info(f"  Progress: {total_stats['found']} found, {total_stats['new']} new")

    # Final stats
    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Total articles in DB: {total_articles}")
    logger.info(f"  This run: {total_stats}")

    conn.close()


if __name__ == "__main__":
    main()
