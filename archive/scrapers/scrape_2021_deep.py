"""Scrape 2021 articles from major Indian news outlets."""

import sqlite3
import time
import logging
import re
import feedparser
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
YEAR = "2021"

GOOGLE_NEWS_QUERIES = [
    "India 2021 COVID second wave",
    "India 2021 farmers protest",
    "India 2021 elections",
    "India 2021 Pegasus spyware",
    "India 2021 economy GDP",
    "India 2021 Supreme Court",
    "India 2021 parliament monsoon session",
    "BJP Congress 2021 India",
    "India 2021 Taliban Afghanistan",
    "India 2021 China border Ladakh",
    "India 2021 vaccination drive",
    "India 2021 oxygen crisis",
    "India 2021 West Bengal elections",
    "India 2021 Kerala elections",
    "India 2021 Tamil Nadu elections",
    "India 2021 Assam elections",
    "India 2021 farm laws repeal",
    "India 2021 IT rules",
    "India 2021 digital personal data",
    "site:thewire.in 2021",
    "site:scroll.in 2021",
    "site:theprint.in 2021",
    "site:ndtv.com 2021",
    "site:thehindu.com 2021",
    "site:indianexpress.com 2021",
    "site:hindustantimes.com 2021",
    "site:firstpost.com 2021",
    "site:indiatoday.in 2021",
]

ARCHIVE_URLS = [
    # Wire
    "https://thewire.in/category/politics/page/{n}",
    "https://thewire.in/category/india/page/{n}",
    "https://thewire.in/category/world/page/{n}",
    "https://thewire.in/category/economy/page/{n}",
    # Scroll
    "https://scroll.in/category/politics/page/{n}",
    "https://scroll.in/category/india/page/{n}",
    "https://scroll.in/category/world/page/{n}",
    # The Print
    "https://theprint.in/category/national/page/{n}",
    "https://theprint.in/category/politics/page/{n}",
    "https://theprint.in/category/opinion/page/{n}",
    # NDTV
    "https://www.ndtv.com/india-news/page-{n}",
    "https://www.ndtv.com/world-news/page-{n}",
    # Alt News
    "https://www.altnews.in/page/{n}",
    # Firstpost
    "https://www.firstpost.com/category/india/page/{n}",
    # India Today
    "https://www.indiatoday.in/india/page/{n}",
    "https://www.indiatoday.in/world/page/{n}",
]

RSS_FEEDS = [
    "https://thewire.in/feed",
    "https://scroll.in/feed",
    "https://theprint.in/feed",
    "https://www.altnews.in/feed/",
    "https://www.newsclick.in/feed",
    "https://www.firstpost.com/feed",
    "https://www.indiatoday.in/rss/home",
    "https://feeds.feedburner.com/ndtvnews-top-stories",
    "https://www.thehindu.com/feeder/default.rss",
    "https://indianexpress.com/feed/",
    "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml",
    "https://timesofindia.indiatimes.com/rssfeedstopstories.cms",
    "https://www.livemint.com/rss/news",
    "https://www.moneycontrol.com/rss/news.xml",
]


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def fetch_article(session, url):
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True, url=url)
        meta = extract_metadata(resp.text, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
        }
    except Exception:
        return None


def is_2021(date_str):
    if not date_str:
        return False
    return date_str.startswith("2021") or date_str.startswith("21")


def guess_outlet(url):
    url = url.lower()
    if "thewire.in" in url: return "the_wire"
    if "scroll.in" in url: return "scroll"
    if "theprint.in" in url: return "the_print"
    if "ndtv.com" in url: return "ndtv"
    if "thehindu.com" in url: return "the_hindu"
    if "indianexpress.com" in url: return "indian_express"
    if "hindustantimes.com" in url: return "hindustan_times"
    if "timesofindia" in url: return "toi"
    if "firstpost.com" in url: return "firstpost"
    if "indiatoday.in" in url: return "india_today"
    if "altnews.in" in url: return "alt_news"
    if "newsclick.in" in url: return "newsclick"
    if "livemint.com" in url: return "livemint"
    if "moneycontrol.com" in url: return "moneycontrol"
    if "economic.times" in url: return "economic_times"
    return None


def insert_article(conn, url, data, outlet_slug=None):
    if url_exists(conn, url):
        return False
    body = data.get("body_text", "")
    if not body or len(body) < 500:
        return False
    date = data.get("date", "")
    if not is_2021(date):
        return False
    slug = outlet_slug or guess_outlet(url)
    outlet_id = get_outlet_id(conn, slug) if slug else None
    if not outlet_id:
        outlet_id = get_outlet_id(conn, "news_aggregate") or 23
    title = data.get("title", "")
    if not title:
        return False
    try:
        conn.execute(
            "INSERT OR IGNORE INTO articles (canonical_url, outlet_id, published_date, title, author, body_text, word_count, is_complete, source_type) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'direct_scrape')",
            (url, outlet_id, date, title, data.get("author"), body, len(body.split()))
        )
        conn.commit()
        return True
    except Exception:
        return False


def scrape_google_news(session, conn):
    inserted = 0
    for query in GOOGLE_NEWS_QUERIES:
        rss_url = f"https://news.google.com/rss/search?q={requests.utils.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            time.sleep(RATE_LIMIT)
            feed = feedparser.parse(rss_url)
            for entry in feed.entries[:30]:
                link = entry.get("link", "")
                if not link:
                    continue
                # Follow redirect
                try:
                    time.sleep(RATE_LIMIT)
                    resp = session.get(link, timeout=10, allow_redirects=True)
                    final_url = resp.url
                except Exception:
                    final_url = link
                if url_exists(conn, final_url):
                    continue
                data = fetch_article(session, final_url)
                if data and insert_article(conn, final_url, data):
                    inserted += 1
                    if inserted % 10 == 0:
                        logger.info(f"Google News: {inserted} articles inserted")
        except Exception as e:
            logger.debug(f"Google News error for {query}: {e}")
    return inserted


def scrape_archives(session, conn):
    inserted = 0
    for url_template in ARCHIVE_URLS:
        for n in range(1, 50):
            url = url_template.format(n=n)
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    break
                # Extract links
                links = re.findall(r'href="(https?://[^"]+)"', resp.text)
                article_links = [l for l in links if re.search(r'/\d{4}/\d{2}/', l) or re.search(r'/article/', l)]
                if not article_links:
                    break
                for link in article_links[:20]:
                    if url_exists(conn, link):
                        continue
                    data = fetch_article(session, link)
                    if data and insert_article(conn, link, data):
                        inserted += 1
                        if inserted % 10 == 0:
                            logger.info(f"Archives: {inserted} articles inserted")
            except Exception as e:
                logger.debug(f"Archive error {url}: {e}")
                break
    return inserted


def scrape_rss(session, conn):
    inserted = 0
    for feed_url in RSS_FEEDS:
        try:
            time.sleep(RATE_LIMIT)
            feed = feedparser.parse(feed_url)
            for entry in feed.entries[:50]:
                link = entry.get("link", "")
                if not link or url_exists(conn, link):
                    continue
                data = fetch_article(session, link)
                if data and insert_article(conn, link, data):
                    inserted += 1
                    if inserted % 10 == 0:
                        logger.info(f"RSS: {inserted} articles inserted")
        except Exception as e:
            logger.debug(f"RSS error {feed_url}: {e}")
    return inserted


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total = 0

    logger.info("=== Method 1: Google News RSS ===")
    total += scrape_google_news(session, conn)
    logger.info(f"Google News done: {total} total")

    logger.info("=== Method 2: Archive pages ===")
    total += scrape_archives(session, conn)
    logger.info(f"Archives done: {total} total")

    logger.info("=== Method 3: RSS feeds ===")
    total += scrape_rss(session, conn)
    logger.info(f"RSS done: {total} total")

    # Final count
    count_2021 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2021%'").fetchone()[0]
    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\nDONE: Inserted {total} new 2021 articles. Total 2021: {count_2021}. DB total: {total_articles}")

    conn.close()


if __name__ == "__main__":
    main()
