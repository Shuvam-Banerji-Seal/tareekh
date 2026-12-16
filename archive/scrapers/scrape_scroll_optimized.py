"""Optimized Scroll scraper - Google News RSS + direct pages + RSS feeds."""

import sqlite3
import time
import logging
import re
import gc

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Google News RSS queries for Scroll
GN_QUERIES = [
    "site:scroll.in",
    "site:scroll.in politics",
    "site:scroll.in india",
    "site:scroll.in world",
    "site:scroll.in culture",
    "site:scroll.in film",
    "site:scroll.in music",
    "site:scroll.in books",
    "site:scroll.in business",
    "site:scroll.in elections",
    "site:scroll.in bjp",
    "site:scroll.in congress",
    "site:scroll.in modi",
    "site:scroll.in parliament",
    "site:scroll.in supreme court",
    "site:scroll.in delhi",
    "site:scroll.in mumbai",
    "site:scroll.in bengal",
    "site:scroll.in karnataka",
    "site:scroll.in tamil nadu",
    "site:scroll.in kerala",
    "site:scroll.in hyderabad",
    "site:scroll.in chennai",
    "site:scroll.in kolkata",
    "site:scroll.in bangalore",
    "site:scroll.in economy",
    "site:scroll.in technology",
    "site:scroll.in cricket",
    "site:scroll.in environment",
    "site:scroll.in health",
]

# Direct Scroll pages
DIRECT_PAGES = [
    "https://scroll.in/latest",
    "https://scroll.in/tag/politics",
    "https://scroll.in/tag/india",
    "https://scroll.in/tag/world",
    "https://scroll.in/tag/culture",
    "https://scroll.in/tag/film",
    "https://scroll.in/tag/music",
    "https://scroll.in/tag/books",
    "https://scroll.in/tag/business",
    "https://scroll.in/tag/economy",
    "https://scroll.in/tag/elections",
    "https://scroll.in/tag/government",
    "https://scroll.in/tag/supreme-court",
    "https://scroll.in/tag/congress",
    "https://scroll.in/tag/bjp",
    "https://scroll.in/tag/modi",
    "https://scroll.in/tag/parliament",
    "https://scroll.in/tag/delhi",
    "https://scroll.in/tag/mumbai",
    "https://scroll.in/tag/bangalore",
    "https://scroll.in/tag/chennai",
    "https://scroll.in/tag/kolkata",
    "https://scroll.in/tag/hyderabad",
]

RSS_FEEDS = [
    "https://scroll.in/feed",
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug='scroll'").fetchone()
    return row[0] if row else None


def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url=?", (url,)).fetchone()
    return row is not None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=url)
    if not body or len(body) < 500:
        return None
    meta = extract_metadata(html, default_url=url)
    return {
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "date": meta.date if meta else None,
        "body_text": body,
        "word_count": len(body.split()),
    }


def insert_article(conn, outlet_id, url, data):
    if url_exists(conn, url):
        return False
    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, title, author, published_date,
                body_text, word_count, source_type, is_complete, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, 'en')
        """, (url, outlet_id, data.get("title"), data.get("author"),
              data.get("date"), data["body_text"], data.get("word_count")))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def resolve_google_news_url(session, gn_url):
    """Follow Google News redirect to get the actual article URL."""
    try:
        resp = session.get(gn_url, timeout=15, allow_redirects=True)
        # The final URL should be the actual article
        if 'scroll.in/article/' in resp.url:
            return resp.url
        # Check if the HTML contains a redirect
        match = re.search(r'https://scroll\.in/article/\d+/[a-z0-9-]+', resp.text)
        if match:
            return match.group(0)
    except:
        pass
    return None


def scrape_google_news(conn, session, outlet_id):
    total = 0
    seen_urls = set()

    for query in GN_QUERIES:
        logger.info(f"GN: {query}")
        try:
            url = f"https://news.google.com/rss/search?q={requests.utils.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
            resp = session.get(url, timeout=15)
            feed = feedparser.parse(resp.text)
            logger.info(f"  {len(feed.entries)} entries")

            for entry in feed.entries:
                gn_link = entry.get("link")
                if not gn_link:
                    continue

                # Try to resolve the Google News URL
                actual_url = resolve_google_news_url(session, gn_link)
                if not actual_url or actual_url in seen_urls or url_exists(conn, actual_url):
                    seen_urls.add(actual_url if actual_url else gn_link)
                    continue
                seen_urls.add(actual_url)

                time.sleep(RATE_LIMIT)
                try:
                    resp2 = session.get(actual_url, timeout=20)
                    data = extract_article(resp2.text, actual_url)
                    if data and data.get("body_text") and len(data["body_text"]) >= 500:
                        if insert_article(conn, outlet_id, actual_url, data):
                            total += 1
                            logger.info(f"  +1: {data.get('title', '')[:60]}")
                except Exception as e:
                    logger.debug(f"  Error: {e}")

            del feed
            gc.collect()
        except Exception as e:
            logger.warning(f"GN error: {e}")

    return total


def scrape_direct(conn, session, outlet_id):
    total = 0
    seen_urls = set()

    for page_url in DIRECT_PAGES:
        logger.info(f"Direct: {page_url}")
        try:
            resp = session.get(page_url, timeout=20)
            if resp.status_code != 200:
                continue
            urls = re.findall(r'https://scroll\.in/article/\d+/[a-z0-9-]+', resp.text)
            urls = list(dict.fromkeys(urls))
            logger.info(f"  {len(urls)} URLs")

            for url in urls:
                if url in seen_urls or url_exists(conn, url):
                    seen_urls.add(url)
                    continue
                seen_urls.add(url)

                time.sleep(RATE_LIMIT)
                try:
                    resp2 = session.get(url, timeout=20)
                    data = extract_article(resp2.text, url)
                    if data and data.get("body_text") and len(data["body_text"]) >= 500:
                        if insert_article(conn, outlet_id, url, data):
                            total += 1
                            logger.info(f"  +1: {data.get('title', '')[:60]}")
                except Exception as e:
                    logger.debug(f"  Error: {e}")
        except Exception as e:
            logger.warning(f"Direct error: {e}")

    return total


def scrape_rss(conn, session, outlet_id):
    total = 0
    for feed_url in RSS_FEEDS:
        logger.info(f"RSS: {feed_url}")
        try:
            resp = session.get(feed_url, timeout=30)
            feed = feedparser.parse(resp.text)
            for entry in feed.entries:
                link = entry.get("link")
                if not link or url_exists(conn, link):
                    continue
                body = None
                if hasattr(entry, 'content') and entry.content:
                    body = entry.content[0].get('value', '')
                    if len(body) < 500:
                        body = None
                if not body:
                    time.sleep(RATE_LIMIT)
                    try:
                        resp2 = session.get(link, timeout=20)
                        data = extract_article(resp2.text, link)
                    except:
                        continue
                else:
                    title = entry.get("title")
                    author = entry.get("author")
                    date = None
                    if hasattr(entry, 'published_parsed') and entry.published_parsed:
                        try:
                            from datetime import datetime
                            date = datetime(*entry.published_parsed[:6]).strftime("%Y-%m-%d")
                        except:
                            pass
                    data = {"title": title, "author": author, "date": date,
                            "body_text": body, "word_count": len(body.split())}
                if data and data.get("body_text") and len(data["body_text"]) >= 500:
                    if insert_article(conn, outlet_id, link, data):
                        total += 1
                        logger.info(f"  RSS +1: {data.get('title', '')[:60]}")
            del feed
            gc.collect()
        except Exception as e:
            logger.warning(f"RSS error {feed_url}: {e}")
    return total


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    if not outlet_id:
        logger.error("Scroll outlet not found in DB")
        conn.close()
        return

    session = requests.Session()
    session.headers.update(HEADERS)

    logger.info(f"Starting Scroll scraper (outlet_id={outlet_id})")
    before = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]

    rss_new = scrape_rss(conn, session, outlet_id)
    logger.info(f"RSS done: +{rss_new}")

    gn_new = scrape_google_news(conn, session, outlet_id)
    logger.info(f"Google News done: +{gn_new}")

    direct_new = scrape_direct(conn, session, outlet_id)
    logger.info(f"Direct done: +{direct_new}")

    after = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"TOTAL: {before} -> {after} (+{after - before} new)")
    conn.close()


if __name__ == "__main__":
    main()
