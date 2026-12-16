"""Optimized scraper for The Quint (thequint.com)."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
import feedparser
from trafilatura import extract as trafi_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
OUTLET_SLUG = "the_quint"
BASE_URL = "https://www.thequint.com"
RATE = 2

SECTIONS = [
    "news", "politics", "opinion", "business", "technology",
    "health", "entertainment", "sports", "india", "world",
    "education", "science", "fact-check",
]

RSS_FEEDS = [
    "/feed",
    "/news/feed",
    "/politics/feed",
    "/opinion/feed",
    "/business/feed",
    "/technology/feed",
    "/health/feed",
    "/entertainment/feed",
    "/sports/feed",
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (OUTLET_SLUG,)).fetchone()
    if row:
        return row[0]
    conn.execute(
        "INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?,?,?,?,?)",
        ("The Quint", OUTLET_SLUG, "digital", "en", BASE_URL),
    )
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (OUTLET_SLUG,)).fetchone()[0]


def article_exists(conn, url):
    return conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?",
        (url, OUTLET_ID),
    ).fetchone() is not None


def insert_article(conn, url, title, author, body, date_str, section):
    if not body or len(body) < 500:
        return False
    if article_exists(conn, url):
        return False
    wc = len(body.split())
    conn.execute(
        """INSERT OR IGNORE INTO articles
        (canonical_url, outlet_id, published_date, title, author, body_text,
         article_type, source_type, word_count, is_complete, quality_score)
        VALUES (?,?,?,?,?,?,?,?,?,1,0.7)""",
        (url, OUTLET_ID, date_str, title, author, body, "news", "direct_scrape", wc),
    )
    conn.commit()
    return True


def fetch_article(session, url):
    try:
        r = session.get(url, timeout=20)
        if r.status_code != 200:
            return None
        html = r.text
        body = trafi_extract(html, include_comments=False, include_tables=True, url=url)
        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta and meta.title else None
        author = meta.author if meta and meta.author else None
        date_str = meta.date if meta and meta.date else None
        return {"title": title, "author": author, "body": body, "date": date_str}
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
        return None


def parse_date(ts):
    if not ts:
        return None
    try:
        if isinstance(ts, (int, float)) and ts > 1e12:
            ts = ts / 1000
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    except:
        return None


def scrape_api(conn, session, stats):
    offset = 0
    limit = 20
    max_offset = 10000

    while offset < max_offset:
        try:
            time.sleep(RATE)
            r = session.get(
                f"{BASE_URL}/api/stories?offset={offset}&limit={limit}",
                timeout=20,
            )
            if r.status_code != 200:
                logger.warning(f"API returned {r.status_code} at offset {offset}")
                break

            data = r.json()
            if not isinstance(data, list) or len(data) == 0:
                break

            for story in data:
                slug = story.get("slug", "")
                if not slug:
                    continue

                url = f"{BASE_URL}/{slug}"
                if article_exists(conn, url):
                    stats["dup"] += 1
                    continue

                api_title = story.get("headline", "")
                api_author = story.get("author-name", "")
                api_section = ""
                sections = story.get("sections", [])
                if sections:
                    api_section = sections[0].get("name", "")
                published_at = story.get("published-at", story.get("updated-at"))
                api_date = parse_date(published_at)

                time.sleep(RATE)
                article = fetch_article(session, url)
                if not article or not article.get("body"):
                    stats["failed"] += 1
                    continue

                title = article["title"] or api_title
                author = article["author"] or api_author
                body = article["body"]
                date_str = article["date"] or api_date

                if insert_article(conn, url, title, author, body, date_str, api_section):
                    stats["new"] += 1
                    if stats["new"] % 10 == 0:
                        logger.info(f"  +{stats['new']} new (offset {offset})")
                else:
                    stats["dup"] += 1

            offset += limit

        except Exception as e:
            logger.warning(f"API error at offset {offset}: {e}")
            offset += limit

    return stats


def scrape_rss(conn, session, stats):
    for feed_url in RSS_FEEDS:
        full_url = f"{BASE_URL}{feed_url}"
        try:
            time.sleep(RATE)
            feed = feedparser.parse(full_url)
            if not feed.entries:
                continue

            for entry in feed.entries:
                url = entry.get("link", "")
                if not url or article_exists(conn, url):
                    stats["dup"] += 1
                    continue

                api_title = entry.get("title", "")
                api_author = entry.get("author", "")
                published = entry.get("published_parsed")
                api_date = None
                if published:
                    try:
                        api_date = datetime(*published[:6]).strftime("%Y-%m-%d")
                    except:
                        pass

                time.sleep(RATE)
                article = fetch_article(session, url)
                if not article or not article.get("body"):
                    stats["failed"] += 1
                    continue

                title = article["title"] or api_title
                author = article["author"] or api_author
                body = article["body"]
                date_str = article["date"] or api_date

                if insert_article(conn, url, title, author, body, date_str, ""):
                    stats["new"] += 1
                    if stats["new"] % 10 == 0:
                        logger.info(f"  RSS +{stats['new']} new")
                else:
                    stats["dup"] += 1

        except Exception as e:
            logger.debug(f"RSS error {feed_url}: {e}")

    return stats


def scrape_sections(conn, session, stats):
    for section in SECTIONS:
        page = 1
        while page <= 100:
            url = f"{BASE_URL}/{section}?page={page}"
            try:
                time.sleep(RATE)
                r = session.get(url, timeout=20)
                if r.status_code != 200:
                    break

                links = re.findall(r'href="(https://www\.thequint\.com/[^"]+)"', r.text)
                if not links:
                    break

                found = 0
                for link in links:
                    if "/api/" in link or "/static/" in link:
                        continue
                    if article_exists(conn, link):
                        stats["dup"] += 1
                        continue

                    time.sleep(RATE)
                    article = fetch_article(session, link)
                    if not article or not article.get("body"):
                        stats["failed"] += 1
                        continue

                    if insert_article(conn, link, article["title"], article["author"], article["body"], article["date"], section):
                        stats["new"] += 1
                        found += 1
                        if stats["new"] % 10 == 0:
                            logger.info(f"  [{section}] p{page}: +{stats['new']} new")
                    else:
                        stats["dup"] += 1

                if found == 0 and page > 3:
                    break

            except Exception as e:
                logger.debug(f"Section error {section} p{page}: {e}")
                break

            page += 1

    return stats


def main():
    global OUTLET_ID
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    OUTLET_ID = get_outlet_id(conn)
    session = requests.Session()
    session.headers["User-Agent"] = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"

    stats = {"new": 0, "dup": 0, "failed": 0}

    logger.info("=== Scraping The Quint API ===")
    stats = scrape_api(conn, session, stats)

    logger.info("=== Scraping RSS feeds ===")
    stats = scrape_rss(conn, session, stats)

    logger.info("=== Scraping section pages ===")
    stats = scrape_sections(conn, session, stats)

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (OUTLET_ID,)).fetchone()[0]
    logger.info(f"DONE: +{stats['new']} new, {stats['dup']} dup, {stats['failed']} failed. Total Quint: {total}")
    conn.close()


if __name__ == "__main__":
    main()
