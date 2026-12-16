"""NDTV deep scraper - RSS feeds + section page pagination."""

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
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

RSS_FEEDS = [
    "https://feeds.feedburner.com/ndtvnews-top-stories",
    "https://feeds.feedburner.com/ndtvnews-latest",
    "https://feeds.feedburner.com/ndtvnews-india-news",
    "https://feeds.feedburner.com/ndtvnews-world-news",
    "https://feeds.feedburner.com/ndtvnews-business",
    "https://feeds.feedburner.com/ndtvnews-sports",
    "https://feeds.feedburner.com/ndtvnews-science",
    "https://feeds.feedburner.com/ndtvnews-offbeat",
    "https://feeds.feedburner.com/ndtvnews-opinion",
    "https://feeds.feedburner.com/ndtvnews-movies",
]

SECTIONS = [
    "india-news", "world-news", "business", "science", "sports",
    "opinion", "cities", "offbeat", "education", "health", "movies",
]

BASE = "https://www.ndtv.com"


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", ("ndtv",)).fetchone()
    if row:
        return row[0]
    conn.execute(
        "INSERT INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, ?, ?, ?)",
        ("NDTV", "ndtv", "tv", "en", BASE),
    )
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", ("ndtv",)).fetchone()[0]


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, outlet_id)
    ).fetchone()
    return row is not None


def insert_article(conn, outlet_id, url, title, author, body_text, published_date, word_count):
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
               published_date, published_date_precision, word_count, is_complete, source_type,
               language, article_type, collection_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))""",
            (url, outlet_id, title, author, body_text, published_date,
             "day" if published_date else None, word_count, 1, "direct_scrape", "en", "news"),
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def extract_article(session, url):
    """Fetch URL and extract full article."""
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text

        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < MIN_BODY:
            return None

        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta and meta.title else None
        author = meta.author if meta and meta.author else None
        date = meta.date if meta and meta.date else None

        # Try NDTV-specific author extraction
        if not author:
            import re as re2
            m = re2.search(r'"author"\s*:\s*"([^"]+)"', html)
            if m:
                author = m.group(1)

        # Try NDTV-specific date extraction
        if not date:
            m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', html)
            if m:
                date = m.group(1)[:10]

        if not title:
            m = re.search(r'<title>([^<]+)</title>', html)
            if m:
                title = m.group(1).strip()

        word_count = len(body.split())
        return {"title": title, "author": author, "body_text": body, "date": date, "word_count": word_count}
    except Exception as e:
        logger.debug(f"Extract error for {url}: {e}")
        return None


def scrape_rss(conn, session, outlet_id):
    """Scrape NDTV RSS feeds."""
    new = 0
    for feed_url in RSS_FEEDS:
        feed_name = feed_url.split("/")[-1]
        try:
            feed = feedparser.parse(feed_url)
            entries = feed.entries
            logger.info(f"RSS {feed_name}: {len(entries)} entries")

            for entry in entries:
                url = entry.get("link", "")
                if not url or "ndtv.com" not in url:
                    continue
                if url_exists(conn, url, outlet_id):
                    continue

                # Try RSS content first
                body = None
                if hasattr(entry, "content") and entry.content:
                    body = entry.content[0].get("value", "")

                if body and len(body) >= MIN_BODY:
                    title = entry.get("title", "")
                    author = entry.get("author", "")
                    date = ""
                    if hasattr(entry, "published_parsed") and entry.published_parsed:
                        import datetime
                        try:
                            dt = datetime.datetime(*entry.published_parsed[:6])
                            date = dt.strftime("%Y-%m-%d")
                        except:
                            pass
                    word_count = len(body.split())
                    if insert_article(conn, outlet_id, url, title, author, body, date, word_count):
                        new += 1
                        if new % 10 == 0:
                            logger.info(f"  +{new} from RSS so far")
                else:
                    time.sleep(RATE_LIMIT)
                    data = extract_article(session, url)
                    if data:
                        if insert_article(conn, outlet_id, url, data["title"], data["author"],
                                          data["body_text"], data["date"], data["word_count"]):
                            new += 1
                            if new % 10 == 0:
                                logger.info(f"  +{new} from RSS so far")

        except Exception as e:
            logger.warning(f"RSS {feed_name} error: {e}")

    logger.info(f"RSS total: +{new}")
    return new


def scrape_sections(conn, session, outlet_id):
    """Scrape NDTV section pages."""
    new = 0
    for section in SECTIONS:
        for page in range(1, 301):
            url = f"{BASE}/{section}/page-{page}"
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    break

                # Find article links
                links = re.findall(r'href="(https://www\.ndtv\.com/[^"]*-\d{5,})"', resp.text)
                if not links:
                    # Try relative links
                    links = re.findall(r'href="(/' + re.escape(section) + r'/[^"]*-\d{5,})"', resp.text)
                    links = [BASE + l for l in links]

                if not links:
                    break

                unique_links = list(dict.fromkeys(links))  # dedupe preserving order
                page_new = 0

                for link in unique_links:
                    if url_exists(conn, link, outlet_id):
                        continue
                    time.sleep(RATE_LIMIT)
                    data = extract_article(session, link)
                    if data:
                        if insert_article(conn, outlet_id, link, data["title"], data["author"],
                                          data["body_text"], data["date"], data["word_count"]):
                            page_new += 1
                            new += 1

                logger.info(f"[{section}] p{page}: +{page_new} ({new} total)")
                if page_new == 0 and page > 3:
                    break

            except Exception as e:
                logger.warning(f"[{section}] p{page} error: {e}")
                break

    logger.info(f"Sections total: +{new}")
    return new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    before = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"NDTV before: {before}")

    session = requests.Session()
    session.headers.update(HEADERS)

    rss_new = scrape_rss(conn, session, outlet_id)
    sec_new = scrape_sections(conn, session, outlet_id)

    after = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"NDTV done: +{after - before} new. Total: {after}")
    conn.close()


if __name__ == "__main__":
    main()
