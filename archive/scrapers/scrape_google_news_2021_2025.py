"""Scrape Google News RSS for 2021-2025 Indian news articles."""

import sqlite3
import time
import logging
import re

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0",
}

# Google News RSS queries
GOOGLE_NEWS_QUERIES = [
    "Indian politics",
    "India government",
    "Indian elections",
    "BJP India",
    "Congress India",
    "India parliament",
    "India supreme court",
    "India economy",
    "India foreign policy",
    "India Kashmir",
    "India Pakistan",
    "India China",
    "Indian media",
    "India farm laws",
    "India CAA",
    "India COVID",
    "India vaccination",
    "India GDP",
    "India budget",
    "Indian states",
    "India corruption",
    "India judiciary",
    "India environment",
    "India climate",
    "India tech",
    "India startups",
]


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def parse_date(date_str):
    if not date_str:
        return None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", date_str)
    if m:
        return m.group(0)
    return None


def is_in_range(date_str):
    if not date_str:
        return False
    try:
        year = int(date_str[:4])
        return 2021 <= year <= 2025
    except:
        return False


def article_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def find_or_create_outlet(conn, domain, url):
    """Find outlet by domain or create new one."""
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (domain,)).fetchone()
    if row:
        return row[0]

    # Try partial match
    row = conn.execute("SELECT outlet_id FROM outlets WHERE base_url LIKE ?", (f"%{domain}%",)).fetchone()
    if row:
        return row[0]

    # Create new outlet
    conn.execute("""
        INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url)
        VALUES (?, ?, 'digital', 'en', ?)
    """, (domain.replace(".com", "").replace(".in", "").replace(".org", "").title(),
          domain.split(".")[0], f"https://{domain}"))
    conn.commit()

    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (domain.split(".")[0],)).fetchone()
    return row[0] if row else None


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = get_session()

    total_new = 0

    for query in GOOGLE_NEWS_QUERIES:
        encoded_query = query.replace(" ", "%20")
        feed_url = f"https://news.google.com/rss/search?q={encoded_query}%20when:2021-2025&hl=en-IN&gl=IN&ceid=IN:en"

        logger.info(f"\n=== Query: {query} ===")

        try:
            feed = feedparser.parse(feed_url)
        except Exception as e:
            logger.debug(f"  Feed error: {e}")
            continue

        new_count = 0
        for entry in feed.entries:
            url = entry.get("link", "")
            if not url or article_exists(conn, url):
                continue

            # Extract domain from URL
            m = re.search(r"https?://([^/]+)", url)
            if not m:
                continue
            domain = m.group(1).replace("www.", "")

            # Skip non-Indian domains
            skip_domains = ["cnn.com", "bbc.com", "nytimes.com", "washingtonpost.com",
                           "theguardian.com", "reuters.com", "ap.org", "aljazeera.com",
                           "google.com", "youtube.com", "facebook.com", "twitter.com"]
            if any(d in domain for d in skip_domains):
                continue

            outlet_id = find_or_create_outlet(conn, domain, url)
            if not outlet_id:
                continue

            time.sleep(RATE_LIMIT)

            try:
                resp = session.get(url, timeout=30, allow_redirects=True)
                if resp.status_code != 200:
                    continue

                body = trafilatura_extract(resp.text, include_comments=False,
                                           include_tables=True, url=url)
                if not body or len(body) < MIN_BODY:
                    continue

                meta = extract_metadata(resp.text, default_url=url)
                date_str = None
                if meta and meta.date:
                    date_str = parse_date(meta.date)
                if not date_str:
                    published = entry.get("published", "") or entry.get("updated", "")
                    date_str = parse_date(published)

                if date_str and not is_in_range(date_str):
                    continue

                title = (meta.title if meta else None) or entry.get("title")
                author = meta.author if meta else None

                conn.execute("""
                    INSERT OR IGNORE INTO articles
                    (canonical_url, outlet_id, published_date, title, author,
                     body_text, word_count, is_complete, source_type, language, article_type)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'rss', 'en', 'news')
                """, (url, outlet_id, date_str, title, author, body, len(body.split())))
                conn.commit()
                new_count += 1
                total_new += 1

                if new_count % 10 == 0:
                    logger.info(f"  +{new_count} new from '{query}'")

            except Exception as e:
                logger.debug(f"  Error: {e}")

        logger.info(f"  Result: +{new_count} new")

    logger.info(f"\nDONE: {total_new} total new articles from Google News")
    conn.close()


if __name__ == "__main__":
    main()
