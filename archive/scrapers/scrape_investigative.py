"""Scrape investigative journalism and fact-checking sites for high-quality articles."""

import sqlite3
import time
import logging
import re
import gc
import feedparser
import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2.0
MIN_BODY = 500

SOURCES = [
    {"name": "Alt News", "slug": "alt_news", "type": "digital", "city": "Ahmedabad",
     "feeds": ["https://www.altnews.in/feed/", "https://www.altnews.in/hindi/feed/"],
     "sections": ["https://www.altnews.in/latest-news/"]},
    {"name": "Boom Live", "slug": "boom_live", "type": "digital", "city": "Mumbai",
     "feeds": ["https://www.boomlive.in/feed", "https://www.boomlive.in/feed/"],
     "sections": ["https://www.boomlive.in/fact-check"]},
    {"name": "The Wire", "slug": "the_wire", "type": "digital", "city": "Delhi",
     "feeds": ["https://thewire.in/feed", "https://thewire.in/south-asia/feed",
               "https://thewire.in/politics/feed", "https://thewire.in/external-affairs/feed",
               "https://thewire.in/science/feed", "https://thewire.in/health/feed",
               "https://thewire.in/education/feed", "https://thewire.in/environment/feed"],
     "sections": []},
    {"name": "Scroll", "slug": "scroll", "type": "digital", "city": "Delhi",
     "feeds": ["https://scroll.in/feed", "https://scroll.in/article/feed"],
     "sections": []},
    {"name": "Caravan", "slug": "caravan", "type": "magazine", "city": "Delhi",
     "feeds": ["https://caravanmagazine.in/feed", "https://caravanmagazine.in/rss.xml"],
     "sections": ["https://caravanmagazine.in/politics", "https://caravanmagazine.in/reportage"]},
    {"name": "Frontline", "slug": "frontline", "type": "magazine", "city": "Chennai",
     "feeds": ["https://frontline.in/feed/", "https://frontline.in/feed"],
     "sections": ["https://frontline.in/the-nation/", "https://frontline.in/cover-story/"]},
    {"name": "The Reporters' Collective", "slug": "reporters_collective", "type": "digital", "city": "Delhi",
     "feeds": ["https://reporters-collective.in/feed"],
     "sections": []},
    {"name": "Article 14", "slug": "article_14", "type": "digital", "city": "Delhi",
     "feeds": ["https://article-14.com/feed"],
     "sections": ["https://article-14.com/section/law"]},
    {"name": "The Ken", "slug": "the_ken", "type": "digital", "city": "Bangalore",
     "feeds": ["https://the-ken.com/feed/"],
     "sections": []},
    {"name": "Factor Daily", "slug": "factor_daily", "type": "digital", "city": "Bangalore",
     "feeds": ["https://factordaily.com/feed/"],
     "sections": []},
    {"name": "Newslaundry", "slug": "newslaundry", "type": "digital", "city": "Delhi",
     "feeds": ["https://www.newslaundry.com/feed", "https://www.newslaundry.com/feed/"],
     "sections": ["https://www.newslaundry.com/latest"]},
    {"name": "The News Minute", "slug": "the_news_minute", "type": "digital", "city": "Hyderabad",
     "feeds": ["https://www.thenewsminute.com/feed", "https://www.thenewsminute.com/feed/"],
     "sections": []},
    {"name": "The Lallantop", "slug": "the_lallantop", "type": "digital", "city": "Delhi",
     "feeds": ["https://www.thelallantop.com/feed"],
     "sections": []},
    {"name": "Youth Ki Awaaz", "slug": "youth_ki_awaaz", "type": "digital", "city": "Delhi",
     "feeds": ["https://www.youthkiawaaz.com/feed/"],
     "sections": []},
    {"name": "Two Circles", "slug": "two_circles", "type": "digital", "city": "Delhi",
     "feeds": ["https://twocircles.net/feed/"],
     "sections": []},
    {"name": "Ground Report", "slug": "ground_report", "type": "digital", "city": "Delhi",
     "feeds": ["https://groundreport.in/feed/"],
     "sections": []},
    {"name": "The Probe", "slug": "the_probe", "type": "digital", "city": "Delhi",
     "feeds": ["https://theprobe.in/feed/"],
     "sections": []},
    {"name": "India Resists", "slug": "india_resists", "type": "digital", "city": "Delhi",
     "feeds": ["https://indiaresists.com/feed/"],
     "sections": []},
    {"name": "The Leaflet", "slug": "the_leaflet", "type": "digital", "city": "Delhi",
     "feeds": ["https://theleaflet.in/feed/"],
     "sections": []},
    {"name": "LiveLaw", "slug": "livelaw", "type": "digital", "city": "Kochi",
     "feeds": ["https://www.livelaw.in/feed", "https://www.livelaw.in/feed/"],
     "sections": ["https://www.livelaw.in/newsupdates"]},
    {"name": "Bar and Bench", "slug": "bar_and_bench", "type": "digital", "city": "Delhi",
     "feeds": ["https://www.barandbench.com/feed/"],
     "sections": []},
    {"name": "Sabrang India", "slug": "sabrang_india", "type": "digital", "city": "Mumbai",
     "feeds": ["https://sabrangindia.in/feed"],
     "sections": []},
    {"name": "The Citizen", "slug": "the_citizen", "type": "digital", "city": "Delhi",
     "feeds": ["https://thecitizen.in/feed/"],
     "sections": []},
    {"name": "Mainstream Weekly", "slug": "mainstream_weekly", "type": "magazine", "city": "Delhi",
     "feeds": ["https://mainstreamweekly.net/feed"],
     "sections": []},
    {"name": "EPW", "slug": "epw", "type": "academic", "city": "Mumbai",
     "feeds": ["https://www.epw.in/rss.xml", "https://www.epw.in/feed"],
     "sections": ["https://www.epw.in/journal/2024/"]},
    {"name": "Satyaagrah", "slug": "satyaagrah", "type": "digital", "city": "Delhi",
     "feeds": ["https://www.satyaagrah.com/feed"],
     "sections": []},
]

HEADERS = {
    "User-Agent": "IndianNewsResearch/1.0 (Academic research on Indian media)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-16000")
    return conn


def get_outlet_id(conn, name, slug, outlet_type="digital", city="Delhi"):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    conn.execute(
        "INSERT OR IGNORE INTO outlets (name, slug, type, city) VALUES (?, ?, ?, ?)",
        (name, slug, outlet_type, city)
    )
    conn.commit()
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, outlet_id)
    ).fetchone()
    return row is not None


def fetch_article(session, url):
    try:
        resp = session.get(url, timeout=30, allow_redirects=True)
        if resp.status_code != 200:
            return None

        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < MIN_BODY:
            return None

        meta = extract_metadata(html, default_url=url)

        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
            "word_count": len(body.split()),
        }
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
        return None


def insert_article(conn, outlet_id, url, data):
    if url_exists(conn, url, outlet_id):
        return False

    try:
        conn.execute("""
            INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, title, author, body_text, published_date,
             word_count, article_type, source_type, is_complete, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'news', 'rss', 1, 'en')
        """, (url, outlet_id, data.get("title"), data.get("author"),
              data.get("body_text"), data.get("date"), data.get("word_count")))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_rss_feed(session, conn, outlet_id, feed_url):
    stats = {"found": 0, "new": 0}
    try:
        feed = feedparser.parse(feed_url)
        if not feed.entries:
            return stats

        for entry in feed.entries:
            url = entry.get("link")
            if not url:
                continue

            stats["found"] += 1
            time.sleep(RATE_LIMIT)

            data = fetch_article(session, url)
            if not data:
                continue

            if insert_article(conn, outlet_id, url, data):
                stats["new"] += 1

    except Exception as e:
        logger.debug(f"Feed error {feed_url}: {e}")

    return stats


def scrape_section_page(session, conn, outlet_id, section_url, max_pages=50):
    """Scrape paginated section pages for article links."""
    from bs4 import BeautifulSoup
    from urllib.parse import urljoin

    stats = {"found": 0, "new": 0}
    page_url = section_url

    for page_num in range(max_pages):
        try:
            time.sleep(RATE_LIMIT)
            resp = session.get(page_url, timeout=30)
            if resp.status_code != 200:
                break

            soup = BeautifulSoup(resp.text, "lxml")
            base = f"{resp.url.split('/')[0]}//{resp.url.split('/')[2]}"

            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if not href or href.startswith("#") or href.startswith("javascript"):
                    continue
                full = urljoin(base, href)
                if section_url.split("/")[2] in full and len(full) > len(section_url):
                    links.append(full)

            links = list(dict.fromkeys(links))  # dedupe preserving order
            if not links:
                break

            for link in links:
                stats["found"] += 1
                time.sleep(RATE_LIMIT)
                data = fetch_article(session, link)
                if data and insert_article(conn, outlet_id, link, data):
                    stats["new"] += 1

            # Try next page
            next_link = None
            for a in soup.find_all("a", href=True):
                text = a.get_text(strip=True).lower()
                if "next" in text or ">>" in text or text == "2":
                    next_link = urljoin(base, a["href"])
                    break

            if not next_link or next_link == page_url:
                break
            page_url = next_link

        except Exception as e:
            logger.debug(f"Section error {page_url}: {e}")
            break

    return stats


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_stats = {"sources": 0, "articles": 0, "feeds": 0}

    for src in SOURCES:
        outlet_id = get_outlet_id(conn, src["name"], src["slug"], src.get("type", "digital"), src.get("city", "Delhi"))
        if not outlet_id:
            logger.warning(f"Could not create outlet for {src['name']}")
            continue

        logger.info(f"\n=== {src['name']} (outlet_id={outlet_id}) ===")
        src_stats = {"found": 0, "new": 0}

        # RSS feeds
        for feed_url in src.get("feeds", []):
            logger.info(f"  RSS: {feed_url}")
            feed_stats = scrape_rss_feed(session, conn, outlet_id, feed_url)
            src_stats["found"] += feed_stats["found"]
            src_stats["new"] += feed_stats["new"]
            total_stats["feeds"] += 1

        # Section pages
        for section_url in src.get("sections", []):
            logger.info(f"  Section: {section_url}")
            section_stats = scrape_section_page(session, conn, outlet_id, section_url)
            src_stats["found"] += section_stats["found"]
            src_stats["new"] += section_stats["new"]

        total_stats["sources"] += 1
        total_stats["articles"] += src_stats["new"]

        if src_stats["new"] > 0:
            logger.info(f"  {src['name']}: {src_stats['new']} new articles")
        else:
            logger.info(f"  {src['name']}: no new articles (found {src_stats['found']})")

        gc.collect()

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    body500 = conn.execute("SELECT COUNT(*) FROM articles WHERE LENGTH(body_text) >= 500").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_stats['sources']} sources, {total_stats['articles']} new articles")
    logger.info(f"Total articles: {total}, body >= 500: {body500}")

    conn.close()


if __name__ == "__main__":
    main()
