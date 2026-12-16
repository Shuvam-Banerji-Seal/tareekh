"""Deep RSS scraper for Indian news outlets."""

import sqlite3
import re
import time
import logging
from datetime import datetime
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

try:
    import feedparser
except ImportError:
    import subprocess
    subprocess.run(["pip", "install", "feedparser"], capture_output=True)
    import feedparser

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2.0
MIN_BODY_LEN = 500

HEADERS = {"User-Agent": "IndianNewsResearch/1.0 (Academic Research)"}

RSS_FEEDS = [
    {"name": "The Wire", "slug": "the_wire", "feeds": [
        "https://thewire.in/feed",
        "https://thewire.in/politics/feed",
        "https://thewire.in/india/feed",
        "https://thewire.in/world/feed",
        "https://thewire.in/science/feed",
    ]},
    {"name": "Scroll", "slug": "scroll", "feeds": [
        "https://scroll.in/feed",
        "https://scroll.in/article/feed",
    ]},
    {"name": "The Quint", "slug": "the_quint", "feeds": [
        "https://www.thequint.com/feed",
        "https://www.thequint.com/news/feed",
        "https://www.thequint.com/politics/feed",
    ]},
    {"name": "NDTV", "slug": "ndtv", "feeds": [
        "https://feeds.feedburner.com/ndtvnews-top-stories",
        "https://feeds.feedburner.com/ndtvnews-latest",
        "https://feeds.feedburner.com/ndtvnews-india-news",
        "https://feeds.feedburner.com/ndtvnews-world-news",
    ]},
    {"name": "India Today", "slug": "india_today", "feeds": [
        "https://www.indiatoday.in/rss/home",
        "https://www.indiatoday.in/rss/india",
        "https://www.indiatoday.in/rss/world",
    ]},
    {"name": "Hindustan Times", "slug": "hindustan_times", "feeds": [
        "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml",
        "https://www.hindustantimes.com/feeds/rss/world-news/rssfeed.xml",
    ]},
    {"name": "Indian Express", "slug": "indian_express", "feeds": [
        "https://indianexpress.com/feed/",
        "https://indianexpress.com/section/india/feed/",
        "https://indianexpress.com/section/opinion/feed/",
    ]},
    {"name": "The Hindu", "slug": "the_hindu", "feeds": [
        "https://www.thehindu.com/news/feeder/default.rss",
        "https://www.thehindu.com/opinion/feeder/default.rss",
    ]},
    {"name": "Times of India", "slug": "toi", "feeds": [
        "https://timesofindia.indiatimes.com/rssfeedstopstories.cms",
        "https://timesofindia.indiatimes.com/rssfeeds/296589292.cms",
        "https://timesofindia.indiatimes.com/rssfeeds/-2128936835.cms",
    ]},
    {"name": "Economic Times", "slug": "economic_times", "feeds": [
        "https://economictimes.indiatimes.com/rssfeedstopstories.cms",
        "https://economictimes.indiatimes.com/rssfeeds/1977021501.cms",
    ]},
    {"name": "Moneycontrol", "slug": "moneycontrol", "feeds": [
        "https://www.moneycontrol.com/rss/latestnews.xml",
        "https://www.moneycontrol.com/rss/business.xml",
    ]},
    {"name": "Firstpost", "slug": "firstpost", "feeds": [
        "https://www.firstpost.com/feed",
        "https://www.firstpost.com/india/feed",
        "https://www.firstpost.com/world/feed",
    ]},
    {"name": "Alt News", "slug": "alt_news", "feeds": [
        "https://www.altnews.in/feed/",
    ]},
    {"name": "The Print", "slug": "the_print", "feeds": [
        "https://theprint.in/feed/",
        "https://theprint.in/india/feed/",
        "https://theprint.in/politics/feed/",
    ]},
    {"name": "News18", "slug": "news18", "feeds": [
        "https://www.news18.com/rss/india.xml",
        "https://www.news18.com/rss/world.xml",
        "https://www.news18.com/rss/politics.xml",
    ]},
    {"name": "Deccan Herald", "slug": "deccan_herald", "feeds": [
        "https://www.deccanherald.com/rss/india.rss",
        "https://www.deccanherald.com/rss/opinion.rss",
    ]},
    {"name": "The Tribune", "slug": "tribune", "feeds": [
        "https://www.tribuneindia.com/rss/feed/india",
        "https://www.tribuneindia.com/rss/feed/editorial",
    ]},
    {"name": "Frontline", "slug": "frontline", "feeds": [
        "https://frontline.thehindu.com/feeder/default.rss",
    ]},
    {"name": "Countercurrents", "slug": "countercurrents", "feeds": [
        "https://countercurrents.org/feed",
    ]},
    {"name": "The Citizen", "slug": "the_citizen", "feeds": [
        "https://www.thecitizen.in/feed/",
    ]},
    {"name": "Newslaundry", "slug": "newslaundry", "feeds": [
        "https://www.newslaundry.com/feed",
    ]},
    {"name": "Caravan", "slug": "caravan", "feeds": [
        "https://caravanmagazine.in/feed",
    ]},
    {"name": "Two Circles", "slug": "two_circles", "feeds": [
        "https://twocircles.net/en/feed/",
    ]},
    {"name": "LiveMint", "slug": "livemint", "feeds": [
        "https://www.livemint.com/rss/news",
        "https://www.livemint.com/rss/politics",
    ]},
    {"name": "Business Standard", "slug": "business_standard", "feeds": [
        "https://www.business-standard.com/rss/home_page_top_headlines.rss",
        "https://www.business-standard.com/rss/latest.rss",
    ]},
]


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def ensure_outlet(conn, name, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    if row:
        return row[0]
    try:
        cur = conn.execute("INSERT INTO outlets (name,slug,type,language) VALUES (?,?,'digital','en')", (name, slug))
        conn.commit()
        return cur.lastrowid
    except:
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
        return row[0] if row else None


def fetch_article_text(session, url):
    """Fetch full article text from URL."""
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, timeout=30, allow_redirects=True)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < MIN_BODY_LEN:
            return None
        meta = extract_metadata(resp.text, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date[:10] if meta and meta.date else None,
            "word_count": len(body.split()),
        }
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
        return None


def insert_article(conn, data, outlet_id, url, rss_title=None, rss_date=None):
    """Insert article if not duplicate and body is complete."""
    if conn.execute("SELECT 1 FROM articles WHERE canonical_url=?", (url,)).fetchone():
        return False
    try:
        title = data.get("title") or rss_title
        author = data.get("author")
        date = data.get("date") or rss_date
        conn.execute("""INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
            published_date, word_count, source_type, is_complete, quality_score)
            VALUES (?,?,?,?,?,?,?,'rss',1,0.7)""",
            (url, outlet_id, title, author, data["body_text"], date, data["word_count"]))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_rss_feed(conn, session, feed_url, outlet_id):
    """Parse RSS feed and fetch full articles."""
    time.sleep(RATE_LIMIT)
    try:
        feed = feedparser.parse(feed_url)
    except Exception as e:
        logger.debug(f"RSS parse error {feed_url}: {e}")
        return 0

    new_count = 0
    for entry in feed.entries:
        url = entry.get("link")
        if not url:
            continue

        rss_title = entry.get("title", "")
        rss_date = None
        if hasattr(entry, "published_parsed") and entry.published_parsed:
            try:
                rss_date = time.strftime("%Y-%m-%d", entry.published_parsed)
            except:
                pass

        article = fetch_article_text(session, url)
        if article and insert_article(conn, article, outlet_id, url, rss_title, rss_date):
            new_count += 1

    return new_count


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    session = get_session()
    total_new = 0

    for source in RSS_FEEDS:
        outlet_id = ensure_outlet(conn, source["name"], source["slug"])
        if not outlet_id:
            continue

        source_new = 0
        for feed_url in source["feeds"]:
            logger.info(f"[{source['slug']}] RSS: {feed_url}")
            try:
                count = scrape_rss_feed(conn, session, feed_url, outlet_id)
                source_new += count
            except Exception as e:
                logger.error(f"[{source['slug']}] RSS failed: {e}")

        total_new += source_new
        logger.info(f"[{source['slug']}] Done: {source_new} new articles")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}\nDONE: {total_new} new from RSS. Total in DB: {total}")
    conn.close()


if __name__ == "__main__":
    main()
