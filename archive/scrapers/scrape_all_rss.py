"""Scrape RSS feeds from all major Indian news outlets."""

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
RATE_LIMIT = 2.0
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}

FEED_PATHS = ["/feed", "/rss", "/feed.xml", "/rss.xml", "/atom.xml",
              "/feeds/posts/default", "/feed/rss", "/feed/atom", "/index.xml"]

OUTLETS = [
    # (domain, outlet_slug, outlet_id, extra_feed_urls)
    ("thehindu.com", "the_hindu", 2, [
        "https://www.thehindu.com/feeder/default.rss",
        "https://www.thehindu.com/news/feeder/default.rss",
        "https://www.thehindu.com/opinion/feeder/default.rss",
        "https://www.thehindu.com/business/feeder/default.rss",
        "https://www.thehindu.com/sport/feeder/default.rss",
    ]),
    ("ndtv.com", "ndtv", 7, [
        "https://feeds.feedburner.com/ndtvnews-top-stories",
        "https://feeds.feedburner.com/ndtvnews-latest",
        "https://feeds.feedburner.com/ndtvnews-india-news",
        "https://feeds.feedburner.com/ndtvnews-world-news",
        "https://feeds.feedburner.com/News18-India",
    ]),
    ("thewire.in", "the_wire", 13, []),
    ("scroll.in", "scroll", 14, []),
    ("theprint.in", "the_print", 15, []),
    ("firstpost.com", "firstpost", 20, [
        "https://www.firstpost.com/feed",
        "https://www.firstpost.com/category/india/feed",
        "https://www.firstpost.com/category/world/feed",
    ]),
    ("indiatoday.in", "india_today", 8, [
        "https://www.indiatoday.in/rss/home",
        "https://www.indiatoday.in/rss/india",
        "https://www.indiatoday.in/rss/world",
    ]),
    ("altnews.in", "alt_news", 16, [
        "https://www.altnews.in/feed/",
    ]),
    ("newslaundry.com", "newslaundry", 137, []),
    ("caravanmagazine.in", "caravan", 138, []),
    ("frontline.in", "frontline", 133, [
        "https://frontline.thehindu.com/feed/",
    ]),
    ("barandbench.com", "bar_and_bench", None, []),
    ("livelaw.in", "livelaw", None, []),
    ("article-14.com", "article14", 64, []),
    ("the-ken.com", "the_ken", None, []),
    ("boomlive.in", "boom_live", 180, []),
    ("thelogicalindian.com", "logical_indian", 62, []),
    ("thenewsminute.com", "the_news_minute", None, []),
    ("newsclick.in", "newsclick", 61, []),
    ("thecitizen.in", "the_citizen", 136, []),
    ("countercurrents.org", "countercurrents", 134, []),
    ("sabrangindia.in", "sabrang_india", None, []),
    ("groundreport.in", "ground_report", None, []),
    ("theprobe.in", "the_probe", None, []),
    ("youthkiawaaz.com", "youth_ki_awaaz", None, []),
    ("twocircles.net", "two_circles", 140, []),
    ("factordaily.com", "factor_daily", 154, []),
    ("epw.in", "epw", None, []),
    ("mainstreamweekly.net", "mainstream_weekly", None, []),
    ("economictimes.indiatimes.com", "economic_times", 5, []),
    ("moneycontrol.com", "moneycontrol", 19, [
        "https://www.moneycontrol.com/rss/business.xml",
        "https://www.moneycontrol.com/rss/market.xml",
        "https://www.moneycontrol.com/rss/news.xml",
    ]),
    ("livemint.com", "livemint", 141, []),
    ("hindustantimes.com", "hindustan_times", 4, [
        "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml",
        "https://www.hindustantimes.com/feeds/rss/world-news/rssfeed.xml",
        "https://www.hindustantimes.com/feeds/rss/business/rssfeed.xml",
    ]),
    ("indianexpress.com", "indian_express", 3, [
        "https://indianexpress.com/feed/",
        "https://indianexpress.com/section/india/feed/",
        "https://indianexpress.com/section/world/feed/",
        "https://indianexpress.com/section/opinion/feed/",
    ]),
    ("timesofindia.indiatimes.com", "toi", 1, [
        "https://timesofindia.indiatimes.com/rssfeedstopstories.cms",
        "https://timesofindia.indiatimes.com/rssfeeds/1898055.cms",
        "https://timesofindia.indiatimes.com/rssfeeds/-2128936835.cms",
        "https://timesofindia.indiatimes.com/rssfeeds/296589292.cms",
        "https://timesofindia.indiatimes.com/rssfeeds/54829575.cms",
    ]),
    # Additional outlets
    ("thequint.com", "the_quint", 21, []),
    ("indiaspend.com", "india_spend", 128, []),
    ("thebetterindia.com", "better_india", 127, []),
    ("feminisminindia.com", "feminism_india", 126, []),
    ("medianama.com", "medianama", 155, []),
    ("thehoot.org", "the_hoot", 156, []),
    ("moneylife.in", "moneylife", 148, []),
    ("cnbctv18.com", "cnbc_tv18", 151, []),
    ("financialexpress.com", "financial_express", 152, []),
    ("inc42.com", "inc42", 153, []),
    ("databaaz.com", "data_baaz", 129, []),
    ("science.thewire.in", "wire_science", 130, []),
    ("urdu.thewire.in", "wire_urdu", 131, []),
    ("kashmirobserver.net", "kashmir_observer", 132, []),
    ("eastmojo.com", "east_mojo", 139, []),
    ("tribuneindia.com", "tribune", 116, []),
    ("dnaindia.com", "dna_india", 117, []),
    ("newindpress.com", "new_indian_express", 118, []),
    ("news18.com", "news18", 119, []),
    ("zeenews.india.com", "zee_news", 120, []),
    ("oneindia.com", "oneindia", 122, []),
    ("mid-day.com", "mid_day", 123, []),
    ("thestatesman.com", "the_statesman", 124, []),
    ("telegraphindia.com", "the_telegraph", 125, []),
    ("deccanherald.com", "deccan_herald", 113, []),
    ("rediff.com", "rediff", 111, []),
    ("sify.com", "sify", 112, []),
    ("kafila.online", "kafila", 48, []),
    # Wire services
    ("aninews.in", "ani", 18, []),
    ("ptinews.com", "pti", 17, []),
    ("ians.in", "ians", 135, []),
    ("uniindia.com", "uni", 150, []),
    # Regional
    ("punjabkesari.in", "punjab_kesari", 181, []),
    ("amarujala.com", "amar_ujala", 177, []),
]


def fetch(session, url, timeout=15):
    try:
        return session.get(url, timeout=timeout, allow_redirects=True)
    except Exception as e:
        logger.debug(f"Fetch error: {e}")
        return None


def extract_article(session, url):
    time.sleep(RATE_LIMIT)
    resp = fetch(session, url)
    if not resp or resp.status_code != 200:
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
        "word_count": len(body.split()),
    }


def insert_article(conn, url, outlet_id, data):
    # Check duplicate
    if conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone():
        return False
    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
                published_date, word_count, source_type, collection_date, is_complete)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'rss', ?, 1)
        """, (url, outlet_id, data.get("title"), data.get("author"),
              data["body_text"], data.get("date"), data.get("word_count"),
              datetime.utcnow().isoformat()))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def ensure_outlet(conn, slug, domain):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    try:
        cur = conn.execute(
            "INSERT OR IGNORE INTO outlets (name, slug, base_url, type, language) VALUES (?, ?, ?, 'digital', 'en')",
            (slug.replace("_", " ").title(), slug, f"https://www.{domain}"))
        conn.commit()
        return cur.lastrowid or conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()[0]
    except:
        return None


def try_feeds(session, base_url, extra_urls):
    """Try multiple feed paths and return parsed entries."""
    all_entries = []
    seen_urls = set()

    # Try standard feed paths
    for path in FEED_PATHS:
        url = f"https://www.{base_url}{path}" if not base_url.startswith("http") else f"{base_url}{path}"
        if "http" not in path:
            url = f"https://www.{base_url}{path}"
        else:
            url = path if base_url in path else f"https://www.{base_url}{path}"

        time.sleep(0.5)
        resp = fetch(session, url)
        if resp and resp.status_code == 200 and len(resp.text) > 100:
            feed = feedparser.parse(resp.text)
            if feed.entries:
                for entry in feed.entries:
                    link = getattr(entry, "link", None)
                    if link and link not in seen_urls:
                        seen_urls.add(link)
                        all_entries.append(entry)
                logger.info(f"  Feed {url}: {len(feed.entries)} entries")

    # Try extra URLs
    for url in extra_urls:
        time.sleep(0.5)
        resp = fetch(session, url)
        if resp and resp.status_code == 200 and len(resp.text) > 100:
            feed = feedparser.parse(resp.text)
            if feed.entries:
                for entry in feed.entries:
                    link = getattr(entry, "link", None)
                    if link and link not in seen_urls:
                        seen_urls.add(link)
                        all_entries.append(entry)
                logger.info(f"  Feed {url}: {len(feed.entries)} entries")

    return all_entries


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_inserted = 0

    for domain, slug, outlet_id, extra_urls in OUTLETS:
        logger.info(f"\n=== {slug} ({domain}) ===")

        if outlet_id is None:
            outlet_id = ensure_outlet(conn, slug, domain)
            if outlet_id is None:
                logger.warning(f"  No outlet_id for {slug}, skipping")
                continue
            logger.info(f"  Created outlet_id: {outlet_id}")

        entries = try_feeds(session, domain, extra_urls)
        logger.info(f"  Total unique entries: {len(entries)}")

        inserted = 0
        for entry in entries:
            link = getattr(entry, "link", None)
            if not link:
                continue

            data = extract_article(session, link)
            if data and insert_article(conn, link, outlet_id, data):
                inserted += 1
                if inserted % 20 == 0:
                    logger.info(f"  Progress: {inserted} new articles")

        total_inserted += inserted
        logger.info(f"  {slug} done: +{inserted} new, {total_inserted} total")

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_outlet = conn.execute("""
        SELECT o.slug, COUNT(*) FROM articles a LEFT JOIN outlets o ON a.outlet_id = o.outlet_id
        GROUP BY o.slug ORDER BY COUNT(*) DESC LIMIT 20
    """).fetchall()

    conn.close()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_inserted} new articles inserted")
    logger.info(f"Total articles in DB: {total}")
    logger.info("Top outlets:")
    for slug, cnt in by_outlet:
        logger.info(f"  {slug}: {cnt}")


if __name__ == "__main__":
    main()
