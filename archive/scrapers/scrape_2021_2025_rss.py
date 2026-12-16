"""Scrape 2021-2025 articles from major Indian news RSS feeds."""

import sqlite3
import time
import logging
import re
import gc
from datetime import datetime

import feedparser
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500
YEAR_MIN, YEAR_MAX = 2021, 2025

FEEDS = [
    ("the_wire", "https://thewire.in/feed"),
    ("the_wire_politics", "https://thewire.in/politics/feed"),
    ("the_wire_india", "https://thewire.in/india/feed"),
    ("the_wire_world", "https://thewire.in/world/feed"),
    ("scroll", "https://scroll.in/feed"),
    ("the_print", "https://theprint.in/feed"),
    ("ndtv", "https://feeds.feedburner.com/ndtvnews-top-stories"),
    ("ndtv_india", "https://feeds.feedburner.com/ndtvnews-india-news"),
    ("ndtv_world", "https://feeds.feedburner.com/ndtvnews-world-news"),
    ("the_hindu", "https://www.thehindu.com/feeder/default.rss"),
    ("indian_express", "https://indianexpress.com/feed/"),
    ("indian_express_india", "https://indianexpress.com/section/india/feed/"),
    ("indian_express_world", "https://indianexpress.com/section/world/feed/"),
    ("ht", "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml"),
    ("ht_world", "https://www.hindustantimes.com/feeds/rss/world-news/rssfeed.xml"),
    ("toi", "https://timesofindia.indiatimes.com/rssfeedstopstories.cms"),
    ("toi_india", "https://timesofindia.indiatimes.com/rssfeeds/296589292.cms"),
    ("firstpost", "https://www.firstpost.com/feed"),
    ("india_today", "https://www.indiatoday.in/rss/home"),
    ("alt_news", "https://www.altnews.in/feed/"),
    ("livelaw", "https://www.livelaw.in/rss"),
    ("newsclick", "https://www.newsclick.in/feed"),
    ("the_quint", "https://www.thequint.com/feed"),
    ("newslaundry", "https://www.newslaundry.com/feed"),
    ("caravan", "https://caravanmagazine.in/feed"),
    ("frontline", "https://frontline.in/feed/"),
    ("boom_live", "https://boomlive.in/feed"),
    ("logical_indian", "https://thelogicalindian.com/feed"),
    ("factly", "https://factly.in/feed"),
    ("the_citizen", "https://thecitizen.in/feed"),
    ("countercurrents", "https://countercurrents.org/feed"),
    ("sabrang", "https://sabrangindia.in/feed"),
    ("youth_ki_awaaz", "https://youthkiawaaz.com/feed"),
    ("two_circles", "https://twocircles.net/feed"),
    ("ground_report", "https://groundreport.in/feed"),
    ("the_probe", "https://theprobe.in/feed"),
    ("epw", "https://www.epw.in/rss.xml"),
    ("mainstream", "https://mainstreamweekly.net/feed"),
    ("economic_times", "https://economictimes.indiatimes.com/rssfeedstopstories.cms"),
    ("moneycontrol", "https://www.moneycontrol.com/rss/latestnews.xml"),
    ("livemint", "https://www.livemint.com/rss/news"),
]


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    # Create outlet
    try:
        cur = conn.execute(
            "INSERT OR IGNORE INTO outlets (name, slug, type, language) VALUES (?, ?, 'digital', 'en')",
            (slug.replace("_", " ").title(), slug)
        )
        conn.commit()
        return cur.lastrowid or conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()[0]
    except:
        return None


def article_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def parse_date(entry):
    """Extract published year from feed entry."""
    for attr in ("published_parsed", "updated_parsed"):
        t = getattr(entry, attr, None)
        if t:
            try:
                return datetime(*t[:6])
            except:
                pass
    # Try string date
    for attr in ("published", "updated"):
        s = getattr(entry, attr, None)
        if s:
            try:
                return datetime.fromisoformat(s.replace("Z", "+00:00").replace("+00:00", ""))
            except:
                pass
            # Try common formats
            for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z",
                        "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
                try:
                    return datetime.strptime(s.strip(), fmt)
                except:
                    pass
    return None


def fetch_article(session, url):
    """Fetch URL and extract article content."""
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < MIN_BODY:
            return None
        meta = extract_metadata(resp.text, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
        }
    except Exception as e:
        return None


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    })

    total_inserted = 0
    total_skipped = 0

    for feed_slug, feed_url in FEEDS:
        outlet_slug = feed_slug.split("_")[0] if "_" in feed_slug else feed_slug
        # Map common slugs
        slug_map = {
            "the": "the_wire", "scroll": "scroll", "the": "the_print",
            "ndtv": "ndtv", "the": "the_hindu", "indian": "indian_express",
            "ht": "hindustan_times", "toi": "toi", "firstpost": "firstpost",
            "india": "india_today", "alt": "alt_news", "livelaw": "livelaw",
            "newsclick": "newsclick", "the": "the_quint", "newslaundry": "newslaundry",
            "caravan": "caravan", "frontline": "frontline", "boom": "boom_live",
            "logical": "logical_indian", "factly": "factly", "the": "the_citizen",
            "countercurrents": "countercurrents", "sabrang": "sabrang",
            "youth": "youth_ki_awaaz", "two": "two_circles", "ground": "ground_report",
            "the": "the_probe", "epw": "epw", "mainstream": "mainstream",
            "economic": "economic_times", "moneycontrol": "moneycontrol", "livemint": "livemint",
        }
        # Use the full feed_slug to derive outlet
        parts = feed_slug.split("_")
        if len(parts) >= 2:
            outlet_slug = "_".join(parts[:2]) if parts[0] in ("the", "two", "boom") else parts[0]
        else:
            outlet_slug = parts[0]

        # Better mapping
        if "the_wire" in feed_slug:
            outlet_slug = "the_wire"
        elif "the_print" in feed_slug:
            outlet_slug = "the_print"
        elif "the_hindu" in feed_slug:
            outlet_slug = "the_hindu"
        elif "the_quint" in feed_slug:
            outlet_slug = "the_quint"
        elif "the_citizen" in feed_slug:
            outlet_slug = "the_citizen"
        elif "the_probe" in feed_slug:
            outlet_slug = "the_probe"
        elif "indian_express" in feed_slug:
            outlet_slug = "indian_express"
        elif "ht" in feed_slug:
            outlet_slug = "hindustan_times"
        elif "toi" in feed_slug:
            outlet_slug = "toi"
        elif "ndtv" in feed_slug:
            outlet_slug = "ndtv"
        elif "india_today" in feed_slug:
            outlet_slug = "india_today"
        elif "alt_news" in feed_slug:
            outlet_slug = "alt_news"
        elif "two_circles" in feed_slug:
            outlet_slug = "two_circles"
        elif "youth_ki_awaaz" in feed_slug:
            outlet_slug = "youth_ki_awaaz"
        elif "boom_live" in feed_slug:
            outlet_slug = "boom_live"
        elif "logical_indian" in feed_slug:
            outlet_slug = "logical_indian"
        elif "ground_report" in feed_slug:
            outlet_slug = "ground_report"
        elif "economic_times" in feed_slug:
            outlet_slug = "economic_times"

        logger.info(f"=== {feed_slug} ({feed_url}) ===")
        try:
            feed = feedparser.parse(feed_url)
        except Exception as e:
            logger.warning(f"Feed parse error: {e}")
            continue

        if not feed.entries:
            logger.info(f"  No entries")
            continue

        outlet_id = get_outlet_id(conn, outlet_slug)
        feed_inserted = 0

        for entry in feed.entries:
            # Check date
            pub_date = parse_date(entry)
            if pub_date and (pub_date.year < YEAR_MIN or pub_date.year > YEAR_MAX):
                total_skipped += 1
                continue

            # Get URL
            url = getattr(entry, "link", None)
            if not url:
                continue

            # Check duplicate
            if article_exists(conn, url):
                total_skipped += 1
                continue

            # Fetch article
            time.sleep(RATE_LIMIT)
            result = fetch_article(session, url)
            if not result:
                total_skipped += 1
                continue

            # Insert
            try:
                date_str = pub_date.strftime("%Y-%m-%d") if pub_date else result.get("date")
                conn.execute(
                    "INSERT OR IGNORE INTO articles (canonical_url, outlet_id, published_date, published_date_precision, title, author, body_text, word_count, source_type, is_complete) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (url, outlet_id, date_str, "day" if date_str else None,
                     result.get("title"), result.get("author"), result["body_text"],
                     len(result["body_text"].split()), "rss", 1)
                )
                conn.commit()
                feed_inserted += 1
                total_inserted += 1
            except Exception as e:
                logger.debug(f"Insert error: {e}")
                total_skipped += 1

        logger.info(f"  {feed_slug}: {feed_inserted} inserted from {len(feed.entries)} entries")
        gc.collect()

    logger.info(f"\nDONE: {total_inserted} inserted, {total_skipped} skipped")
    conn.close()


if __name__ == "__main__":
    main()
