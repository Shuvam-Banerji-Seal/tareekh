"""Scrape 2021-2025 articles from major Indian news outlets via RSS and archive pages."""

import sqlite3
import time
import logging
import re
from datetime import datetime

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
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
}

# RSS feeds for each outlet
RSS_FEEDS = {
    "thewire.in": {"slug": "the_wire", "feeds": [
        "https://thewire.in/feed",
        "https://thewire.in/politics/feed",
        "https://thewire.in/india/feed",
        "https://thewire.in/world/feed",
        "https://thewire.in/science/feed",
        "https://thewire.in/culture/feed",
        "https://thewire.in/economy/feed",
    ]},
    "scroll.in": {"slug": "scroll", "feeds": [
        "https://scroll.in/feed",
        "https://scroll.in/topic/politics/feed",
        "https://scroll.in/topic/india/feed",
    ]},
    "theprint.in": {"slug": "the_print", "feeds": [
        "https://theprint.in/feed",
        "https://theprint.in/politics/feed",
        "https://theprint.in/india/feed",
    ]},
    "altnews.in": {"slug": "alt_news", "feeds": [
        "https://www.altnews.in/feed/",
    ]},
    "ndtv.com": {"slug": "ndtv", "feeds": [
        "https://feeds.feedburner.com/ndtvnews-top-stories",
        "https://feeds.feedburner.com/ndtvnews-latest",
        "https://feeds.feedburner.com/ndtvindia-latest",
        "https://feeds.feedburner.com/ndtvnews-world",
    ]},
    "thehindu.com": {"slug": "the_hindu", "feeds": [
        "https://www.thehindu.com/feeder/default.rss",
        "https://www.thehindu.com/news/feeder/default.rss",
        "https://www.thehindu.com/opinion/feeder/default.rss",
    ]},
    "indianexpress.com": {"slug": "indian_express", "feeds": [
        "https://indianexpress.com/feed/",
        "https://indianexpress.com/section/india/feed/",
        "https://indianexpress.com/section/world/feed/",
        "https://indianexpress.com/section/opinion/feed/",
    ]},
    "hindustantimes.com": {"slug": "hindustan_times", "feeds": [
        "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml",
        "https://www.hindustantimes.com/feeds/rss/world-news/rssfeed.xml",
        "https://www.hindustantimes.com/feeds/rss/opinion/rssfeed.xml",
    ]},
    "timesofindia.indiatimes.com": {"slug": "toi", "feeds": [
        "https://timesofindia.indiatimes.com/rssfeedstopstories.cms",
        "https://timesofindia.indiatimes.com/rssfeeds/296589292.cms",
        "https://timesofindia.indiatimes.com/rssfeeds/-2128936835.cms",
    ]},
    "firstpost.com": {"slug": "firstpost", "feeds": [
        "https://www.firstpost.com/feed",
    ]},
    "thequint.com": {"slug": "the_quint", "feeds": [
        "https://www.thequint.com/feed",
        "https://www.thequint.com/news-politics/feed",
    ]},
    "indiatoday.in": {"slug": "india_today", "feeds": [
        "https://www.indiatoday.in/rss/home",
        "https://www.indiatoday.in/rss/india",
        "https://www.indiatoday.in/rss/world",
    ]},
    "newsclick.in": {"slug": "newsclick", "feeds": [
        "https://www.newsclick.in/feed",
    ]},
    "livelaw.in": {"slug": "livewire", "feeds": [
        "https://www.livelaw.in/feed",
    ]},
    "newslaundry.com": {"slug": "newslaundry", "feeds": [
        "https://www.newslaundry.com/feed",
    ]},
    "caravanmagazine.in": {"slug": "caravan", "feeds": [
        "https://caravanmagazine.in/feed",
    ]},
    "frontline.in": {"slug": "frontline", "feeds": [
        "https://frontline.in/feed/",
    ]},
    "business-standard.com": {"slug": "business_standard", "feeds": [
        "https://www.business-standard.com/rss/home_page_top_stories.rss",
        "https://www.business-standard.com/rss/economy.rss",
    ]},
    "livemint.com": {"slug": "livemint", "feeds": [
        "https://www.livemint.com/rss/news",
        "https://www.livemint.com/rss/markets",
    ]},
    "countercurrents.org": {"slug": "countercurrents", "feeds": [
        "https://countercurrents.org/feed",
    ]},
}


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch_url(session, url, retries=2):
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=30, allow_redirects=True)
            if resp.status_code == 200:
                return resp
        except Exception as e:
            logger.debug(f"Fetch error {url}: {e}")
            time.sleep(1)
    return None


def parse_date(date_str):
    """Parse various date formats to ISO date."""
    if not date_str:
        return None
    # Try common formats
    for fmt in ["%Y-%m-%d", "%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z",
                "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z", "%B %d, %Y",
                "%d %B %Y", "%d-%m-%Y", "%m/%d/%Y"]:
        try:
            dt = datetime.strptime(date_str.strip(), fmt)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    # Try extracting just the year-month-day
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", date_str)
    if m:
        return m.group(0)
    return None


def is_in_range(date_str):
    """Check if date is in 2021-2025 range."""
    if not date_str:
        return False
    year = int(date_str[:4]) if len(date_str) >= 4 else 0
    return 2021 <= year <= 2025


def article_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def extract_article(session, url):
    """Fetch and extract full article."""
    resp = fetch_url(session, url)
    if not resp:
        return None

    html = resp.text

    # Extract body text
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < MIN_BODY:
        return None

    # Extract metadata
    meta = extract_metadata(html, default_url=url)

    return {
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "date": meta.date if meta else None,
        "body_text": body,
        "word_count": len(body.split()),
    }


def insert_article(conn, outlet_id, url, data):
    """Insert article into database."""
    try:
        conn.execute("""
            INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, published_date, title, author, body_text,
             word_count, is_complete, source_type, language, article_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'rss', 'en', 'news')
        """, (
            url, outlet_id, data.get("date"), data.get("title"),
            data.get("author"), data.get("body_text"), data.get("word_count"),
        ))
        conn.commit()
        return conn.total_changes > 0
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_rss_feed(session, conn, feed_url, outlet_id, stats):
    """Scrape a single RSS feed for 2021-2025 articles."""
    try:
        feed = feedparser.parse(feed_url)
    except Exception as e:
        logger.debug(f"Feed parse error {feed_url}: {e}")
        return

    for entry in feed.entries:
        url = entry.get("link", "")
        if not url or article_exists(conn, url):
            continue

        # Check date from feed entry
        published = entry.get("published", "") or entry.get("updated", "")
        date_str = parse_date(published)

        # If no date in feed, we'll check after fetching
        if date_str and not is_in_range(date_str):
            stats["skipped_date"] += 1
            continue

        time.sleep(RATE_LIMIT)

        data = extract_article(session, url)
        if not data:
            stats["failed"] += 1
            continue

        # Check date from extracted article
        article_date = data.get("date") or date_str
        if article_date and not is_in_range(article_date):
            stats["skipped_date"] += 1
            continue

        data["date"] = article_date
        if insert_article(conn, outlet_id, url, data):
            stats["new"] += 1
            if stats["new"] % 20 == 0:
                logger.info(f"  +{stats['new']} new (total: {stats['failed']} failed, {stats['skipped_date']} out of range)")
        else:
            stats["dup"] += 1


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = get_session()

    total_new = 0
    total_failed = 0

    for domain, info in RSS_FEEDS.items():
        slug = info["slug"]
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
        if not row:
            # Create outlet
            conn.execute("""
                INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url)
                VALUES (?, ?, 'digital', 'en', ?)
            """, (slug.replace("_", " ").title(), slug, f"https://{domain}"))
            conn.commit()
            row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
            if not row:
                logger.warning(f"Could not find/create outlet for {slug}")
                continue

        outlet_id = row[0]
        existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]

        stats = {"new": 0, "failed": 0, "skipped_date": 0, "dup": 0}
        logger.info(f"\n=== {domain} ({slug}) - existing: {existing} ===")

        for feed_url in info["feeds"]:
            logger.info(f"  Feed: {feed_url}")
            scrape_rss_feed(session, conn, feed_url, outlet_id, stats)

        logger.info(f"  Result: +{stats['new']} new, {stats['failed']} failed, {stats['skipped_date']} out of range, {stats['dup']} dup")
        total_new += stats["new"]
        total_failed += stats["failed"]

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_year = conn.execute("""
        SELECT SUBSTR(published_date, 1, 4) as year, COUNT(*)
        FROM articles WHERE year BETWEEN '2021' AND '2025'
        GROUP BY year ORDER BY year
    """).fetchall()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: +{total_new} new articles, {total_failed} failed")
    logger.info(f"Total articles: {total}")
    logger.info("2021-2025 coverage:")
    for year, cnt in by_year:
        logger.info(f"  {year}: {cnt}")

    conn.close()


if __name__ == "__main__":
    main()
