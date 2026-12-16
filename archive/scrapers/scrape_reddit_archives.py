"""Scrape historical Indian news articles linked from Reddit.

Uses Reddit's JSON API to find old submissions linking to Indian news domains,
then fetches the actual articles for full text extraction.
"""

import sqlite3
import re
import time
import logging
import json
from datetime import datetime
from urllib.parse import urlparse

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"

REDDIT_UA = "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0"
REDDIT_RATE = 2.0  # seconds between Reddit requests
ARTICLE_RATE = 2.0  # seconds between article fetches
MIN_BODY_LEN = 500

SUBREDDITS = [
    "india",
    "IndianNews",
    "indianews",
    "IndiaSpeaks",
    "unitedstatesofindia",
    "IndianHistory",
    "IndianPolitics",
]

NEWS_DOMAINS = [
    "thehindu.com", "indianexpress.com", "hindustantimes.com",
    "timesofindia.indiatimes.com", "ndtv.com", "scroll.in",
    "thewire.in", "theprint.in", "firstpost.com", "news18.com",
    "economictimes.indiatimes.com", "livemint.com", "moneycontrol.com",
    "thequint.com", "altnews.in", "telegraphindia.com",
    "outlookindia.com", "deccanherald.com", "tribuneindia.com",
    "newindianexpress.com", "asianage.com", "freepressjournal.in",
    "mumbaimirror.com", "dnaindia.com", "tehelka.com",
    "frontline.in", "caravanmagazine.in", "openthemagazine.com",
    "rediff.com", "sify.com", "oneindia.com",
    "zeenews.india.com", "republicworld.com", "abplive.in",
    "aajtak.intoday.in", "indiatoday.in",
]

OUTLET_MAP = {
    "thehindu.com": 2, "indianexpress.com": 3, "hindustantimes.com": 4,
    "timesofindia.indiatimes.com": 1, "ndtv.com": 31, "scroll.in": 14,
    "thewire.in": 13, "theprint.in": 15, "firstpost.com": 20,
    "economictimes.indiatimes.com": 5, "livemint.com": 22,
    "moneycontrol.com": 19, "thequint.com": 21, "altnews.in": 16,
    "telegraphindia.com": 7,
}

OUTLET_NAMES = {
    1: "Times of India", 2: "The Hindu", 3: "Indian Express",
    4: "Hindustan Times", 5: "Economic Times", 7: "The Telegraph",
    13: "The Wire", 14: "Scroll", 15: "The Print",
    16: "Alt News", 19: "Moneycontrol", 20: "Firstpost",
    21: "The Quint", 22: "Livemint", 31: "NDTV",
}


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


def get_outlet_id(url):
    domain = urlparse(url).netloc.lower().replace("www.", "")
    for known_domain, outlet_id in OUTLET_MAP.items():
        if known_domain in domain:
            return outlet_id
    return None


def is_news_url(url):
    domain = urlparse(url).netloc.lower()
    return any(nd in domain for nd in NEWS_DOMAINS)


def fetch_article(session, url):
    try:
        resp = session.get(url, timeout=30, allow_redirects=True)
        if resp.status_code != 200:
            return None

        html = resp.text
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
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
        return None


def insert_article(conn, url, article_data, outlet_id):
    try:
        cursor = conn.execute("""
            INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, published_date, title, author, body_text,
             word_count, source_type, is_complete, article_type, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'reddit_archive', 1, 'news', 'en')
        """, (
            url, outlet_id,
            article_data.get("date"),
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


def fetch_reddit_json(session, url, retries=3):
    for attempt in range(retries):
        time.sleep(REDDIT_RATE)
        try:
            resp = session.get(url, timeout=30, headers={"User-Agent": REDDIT_UA})
            if resp.status_code == 200:
                return resp.json()
            elif resp.status_code == 429:
                wait = int(resp.headers.get("Retry-After", 60))
                logger.warning(f"Rate limited, waiting {wait}s")
                time.sleep(wait)
            else:
                logger.warning(f"HTTP {resp.status_code} for {url}")
        except Exception as e:
            logger.warning(f"Attempt {attempt+1} failed: {e}")
            time.sleep(2 ** attempt)
    return None


def scrape_subreddit(session, conn, subreddit, search_queries):
    """Scrape a subreddit for Indian news links."""
    stats = {"found": 0, "new": 0, "fetched": 0, "failed": 0}

    for query in search_queries:
        logger.info(f"  r/{subreddit}: searching '{query}'")

        url = f"https://www.reddit.com/r/{subreddit}/search.json?q={query}&sort=new&t=all&limit=100&restrict_sr=on"
        data = fetch_reddit_json(session, url)

        if not data or "data" not in data:
            logger.warning(f"  No data from r/{subreddit} for '{query}'")
            continue

        children = data["data"].get("children", [])
        after = data["data"].get("after")

        while children:
            for child in children:
                submission = child.get("data", {})
                article_url = submission.get("url", "")
                title = submission.get("title", "")
                created = submission.get("created_utc", 0)
                score = submission.get("score", 0)

                if not article_url or not is_news_url(article_url):
                    continue

                stats["found"] += 1

                norm_url = normalize_url(article_url)
                if url_exists(conn, norm_url):
                    continue

                outlet_id = get_outlet_id(norm_url)
                if not outlet_id:
                    # Try to determine outlet from URL
                    domain = urlparse(norm_url).netloc.lower().replace("www.", "")
                    logger.debug(f"Unknown outlet: {domain}")
                    continue

                time.sleep(ARTICLE_RATE)
                article_data = fetch_article(session, norm_url)

                if not article_data:
                    stats["failed"] += 1
                    continue

                stats["fetched"] += 1

                if insert_article(conn, norm_url, article_data, outlet_id):
                    stats["new"] += 1
                    logger.info(f"    +1 {article_data.get('title', '')[:60]}")

            # Pagination
            if not after:
                break

            time.sleep(REDDIT_RATE)
            next_url = f"https://www.reddit.com/r/{subreddit}/search.json?q={query}&sort=new&t=all&limit=100&restrict_sr=on&after={after}"
            data = fetch_reddit_json(session, next_url)

            if not data or "data" not in data:
                break

            children = data["data"].get("children", [])
            after = data["data"].get("after")

            if stats["found"] % 50 == 0:
                logger.info(f"  r/{subreddit}: {stats['found']} found, {stats['new']} new, {stats['fetched']} fetched")

    return stats


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update({"User-Agent": REDDIT_UA})

    # Search queries for Indian news
    search_queries = [
        "site:thehindu.com",
        "site:indianexpress.com",
        "site:ndtv.com",
        "site:scroll.in",
        "site:thewire.in",
        "site:theprint.in",
        "site:hindustantimes.com",
        "site:timesofindia.indiatimes.com",
        "site:firstpost.com",
        "site:thequint.com",
        "site:altnews.in",
        "site:economictimes.indiatimes.com",
        "site:livemint.com",
        "site:telegraphindia.com",
        "site:outlookindia.com",
        "site:deccanherald.com",
        "site:tribuneindia.com",
        "site:newindianexpress.com",
        "site:frontline.in",
        "site:caravanmagazine.in",
        "site:openthemagazine.com",
        "site:rediff.com",
        "site:zeenews.india.com",
        "site:republicworld.com",
        "site:abplive.in",
        "site:aajtak.intoday.in",
        "site:indiatoday.in",
    ]

    # Focus on historical (2010-2020) by adding year terms
    year_queries = []
    for year in range(2010, 2021):
        year_queries.append(f"site:thehindu.com {year}")
        year_queries.append(f"site:ndtv.com {year}")
        year_queries.append(f"site:indianexpress.com {year}")
        year_queries.append(f"site:scroll.in {year}")
        year_queries.append(f"site:thewire.in {year}")
        year_queries.append(f"site:hindustantimes.com {year}")

    all_queries = search_queries + year_queries

    total_stats = {"found": 0, "new": 0, "fetched": 0, "failed": 0}

    for subreddit in SUBREDDITS:
        logger.info(f"\n=== r/{subreddit} ===")
        try:
            stats = scrape_subreddit(session, conn, subreddit, all_queries)
            for key in total_stats:
                total_stats[key] += stats[key]
            logger.info(f"r/{subreddit}: {stats}")
        except Exception as e:
            logger.error(f"r/{subreddit} failed: {e}")

    # Final stats
    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Total articles in DB: {total_articles}")
    logger.info(f"  This run: {total_stats}")

    conn.close()


if __name__ == "__main__":
    main()
