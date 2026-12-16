"""Scrape Indian election news articles via Google News RSS."""

import sqlite3
import time
import logging
import urllib.parse
import feedparser
import requests
from trafilatura import fetch_url, extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 3
GOOGLE_NEWS_RSS = "https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"

LOK_SABHA_QUERIES = [
    "India Lok Sabha elections 2024",
    "India Lok Sabha elections 2019",
    "India Lok Sabha elections 2014",
    "India Lok Sabha elections 2009",
    "India Lok Sabha elections 2004",
]

STATE_ELECTION_QUERIES = [f"India state elections {y}" for y in range(2000, 2024)]

STATES = [
    "Karnataka", "Tamil Nadu", "West Bengal", "Uttar Pradesh", "Maharashtra",
    "Gujarat", "Rajasthan", "Madhya Pradesh", "Bihar", "Punjab", "Kerala",
    "Telangana", "Andhra Pradesh", "Odisha", "Assam", "Jharkhand",
    "Chhattisgarh", "Haryana", "Delhi"
]

STATE_QUERIES = [f"{state} elections {y}" for state in STATES for y in range(2000, 2025)]

ALL_QUERIES = LOK_SABHA_QUERIES + STATE_ELECTION_QUERIES + STATE_QUERIES


def get_outlet_id(conn, url):
    """Determine outlet_id from URL."""
    domain = urllib.parse.urlparse(url).netloc.lower()
    # Try exact match on base_url
    row = conn.execute("SELECT outlet_id FROM outlets WHERE base_url LIKE ?", (f"%{domain}%",)).fetchone()
    if row:
        return row[0]
    # Try partial domain match
    for row in conn.execute("SELECT outlet_id, base_url FROM outlets").fetchall():
        if row[1] and domain in row[1].lower():
            return row[0]
    return None


def url_exists(conn, url):
    """Check if article URL already exists."""
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def extract_article(url):
    """Fetch and extract article content."""
    try:
        html = fetch_url(url)
        if not html:
            return None
        result = extract(html, url=url, output_format='json', include_links=True)
        if not result:
            return None
        import json
        data = json.loads(result)
        body = data.get('text', '')
        if len(body) < 500:
            return None
        return {
            'title': data.get('title', ''),
            'author': data.get('author', ''),
            'body_text': body,
            'published_date': data.get('date', ''),
            'canonical_url': url,
        }
    except Exception as e:
        logger.debug(f"Extract failed for {url}: {e}")
        return None


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")

    total_inserted = 0
    total_queries = len(ALL_QUERIES)

    for qi, query in enumerate(ALL_QUERIES):
        encoded = urllib.parse.quote(query)
        rss_url = GOOGLE_NEWS_RSS.format(query=encoded)
        logger.info(f"[{qi+1}/{total_queries}] Query: {query}")

        try:
            feed = feedparser.parse(rss_url)
        except Exception as e:
            logger.warning(f"Feed parse error: {e}")
            continue

        if not feed.entries:
            logger.info(f"  No entries")
            continue

        inserted = 0
        for entry in feed.entries:
            link = entry.get('link', '')
            if not link or url_exists(conn, link):
                continue

            time.sleep(RATE_LIMIT)
            article = extract_article(link)
            if not article:
                continue

            outlet_id = get_outlet_id(conn, link)
            if not outlet_id:
                # Skip articles we can't attribute to an outlet
                continue

            title = article.get('title', entry.get('title', ''))
            author = article.get('author', '')
            published = article.get('published_date', entry.get('published', ''))
            body = article['body_text']

            try:
                conn.execute(
                    "INSERT INTO articles (canonical_url, title, author, body_text, published_date, outlet_id, source_type, language, word_count, is_complete) VALUES (?, ?, ?, ?, ?, ?, 'rss', 'en', ?, 1)",
                    (link, title, author, body, published, outlet_id, len(body.split()))
                )
                conn.commit()
                inserted += 1
                total_inserted += 1
            except Exception as e:
                logger.debug(f"Insert failed: {e}")

        logger.info(f"  Entries: {len(feed.entries)}, Inserted: {inserted}")
        if (qi + 1) % 10 == 0:
            logger.info(f"  PROGRESS: {total_inserted} total inserted after {qi+1} queries")

    logger.info(f"DONE: {total_inserted} articles inserted total")
    conn.close()


if __name__ == "__main__":
    main()
