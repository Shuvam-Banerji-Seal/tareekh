#!/usr/bin/env python3
"""Deep scrape for Indian news articles 2021-2025 from all major outlets.

Strategy priority:
  1. Google News RSS with site: filter (best for historical content per year)
  2. RSS feeds (recent articles, fast dedup)
  3. Sitemap parsing (comprehensive, year-based)
  4. Section/archive pages with pagination (fill gaps)
"""

import sqlite3
import time
import re
import json
import hashlib
import logging
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, quote_plus

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from bs4 import BeautifulSoup
import feedparser
import trafilatura

# ── Config ────────────────────────────────────────────────────────────────────

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
LOG_PATH = "/home/shuvam/codes/indian_news/data/logs/deep_2021_2025.log"
RATE_LIMIT = 1.5
MIN_BODY_LEN = 500
YEAR_MIN, YEAR_MAX = 2021, 2025

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:118.0) Gecko/20100101 Firefox/118.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

# ── Logging ───────────────────────────────────────────────────────────────────

Path(LOG_PATH).parent.mkdir(parents=True, exist_ok=True)
# Clear old log
open(LOG_PATH, "w").close()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH, mode="a"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("deep_scrape")

# ── Session with retries ─────────────────────────────────────────────────────

def make_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    retry = Retry(total=2, backoff_factor=0.5, status_forcelist=[429, 500, 502, 503, 504])
    adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10)
    s.mount("http://", adapter)
    s.mount("https://", adapter)
    return s

session = make_session()

# ── Database helpers ──────────────────────────────────────────────────────────

def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=60000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def compute_hash(text):
    return hashlib.sha256(" ".join(text.lower().split()).encode()).hexdigest()


def url_in_db(conn, url):
    """Quick check if URL already exists in DB."""
    try:
        row = conn.execute(
            "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
        ).fetchone()
        return row is not None
    except sqlite3.OperationalError:
        return False


def hash_in_db(conn, h):
    try:
        row = conn.execute("SELECT 1 FROM articles WHERE content_hash = ?", (h,)).fetchone()
        return row is not None
    except sqlite3.OperationalError:
        return False


def insert_article(conn, url, outlet_id, title, author, pub_date, body, section=None, source_type="direct_scrape"):
    """Insert article. Returns True if inserted."""
    if not url or not outlet_id or not body or len(body) < MIN_BODY_LEN:
        return False

    if url_in_db(conn, url):
        return False

    content_hash = compute_hash(body)
    if hash_in_db(conn, content_hash):
        return False

    word_count = len(body.split())
    pub_prec = "day" if pub_date and len(pub_date) >= 10 else "year" if pub_date else None

    for attempt in range(5):
        try:
            conn.execute(
                """INSERT OR IGNORE INTO articles 
                (canonical_url, content_hash, outlet_id, published_date, published_date_precision,
                 title, author, section, article_type, body_text, source_type, 
                 collection_date, language, word_count, is_complete)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (url, content_hash, outlet_id, pub_date, pub_prec,
                 title, author, section, "news", body, source_type,
                 datetime.now().isoformat(), "en", word_count, 1),
            )
            conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False
        except sqlite3.OperationalError as e:
            if "locked" in str(e):
                time.sleep(1)
                continue
            raise
    return False


def in_range(d):
    if not d:
        return True
    try:
        return YEAR_MIN <= int(d[:4]) <= YEAR_MAX
    except (ValueError, IndexError):
        return True


# ── Article extraction ────────────────────────────────────────────────────────

def extract_article(url, timeout=12):
    """Fetch and extract article. Returns dict or None."""
    try:
        resp = session.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        if len(html) < 500:
            return None

        result = {}
        # trafilatura JSON
        meta_json = trafilatura.extract(
            html, output_format="json", url=url,
            include_comments=False, include_tables=True, include_links=False,
        )
        if meta_json:
            try:
                meta = json.loads(meta_json)
                result["title"] = meta.get("title")
                result["author"] = meta.get("author")
                result["date"] = meta.get("date")
                result["text"] = meta.get("text")
            except (json.JSONDecodeError, TypeError):
                pass

        if not result.get("text") or len(result["text"]) < MIN_BODY_LEN:
            text = trafilatura.extract(
                html, include_comments=False, include_tables=True,
                include_links=False, url=url,
            )
            if text and len(text) >= MIN_BODY_LEN:
                result["text"] = text

        if not result.get("text") or len(result["text"]) < MIN_BODY_LEN:
            return None

        if not result.get("title"):
            soup = BeautifulSoup(html, "lxml")
            og = soup.find("meta", property="og:title")
            if og and og.get("content"):
                result["title"] = og["content"].strip()
            else:
                h1 = soup.find("h1")
                if h1:
                    result["title"] = h1.get_text(strip=True)

        if not result.get("author"):
            soup = BeautifulSoup(html, "lxml")
            for attr in [{"name": "author"}, {"property": "article:author"}]:
                meta = soup.find("meta", attrs=attr)
                if meta and meta.get("content"):
                    result["author"] = meta["content"].strip()[:200]
                    break

        if not result.get("date"):
            soup = BeautifulSoup(html, "lxml")
            for attr in [{"property": "article:published_time"}, {"name": "datePublished"}]:
                meta = soup.find("meta", attrs=attr)
                if meta and meta.get("content"):
                    result["date"] = meta["content"][:10]
                    break

        return result
    except Exception:
        return None


# ── Outlet definitions ────────────────────────────────────────────────────────

OUTLETS = {
    "toi":           {"id": 1,   "domain": "timesofindia.indiatimes.com"},
    "the_hindu":     {"id": 2,   "domain": "thehindu.com"},
    "indian_express": {"id": 3,  "domain": "indianexpress.com"},
    "hindustan_times": {"id": 4, "domain": "hindustantimes.com"},
    "economic_times": {"id": 5,  "domain": "economictimes.indiatimes.com"},
    "telegraph":     {"id": 6,   "domain": "telegraphindia.com"},
    "ndtv":          {"id": 7,   "domain": "ndtv.com"},
    "india_today":   {"id": 8,   "domain": "indiatoday.in"},
    "republic":      {"id": 9,   "domain": "republicworld.com"},
    "aaj_tak":       {"id": 11,  "domain": "aajtak.in"},
    "abp_news":      {"id": 12,  "domain": "abplive.in"},
    "the_wire":      {"id": 13,  "domain": "thewire.in"},
    "scroll":        {"id": 14,  "domain": "scroll.in"},
    "the_print":     {"id": 15,  "domain": "theprint.in"},
    "alt_news":      {"id": 16,  "domain": "altnews.in"},
    "ani":           {"id": 18,  "domain": "aninews.in"},
    "moneycontrol":  {"id": 19,  "domain": "moneycontrol.com"},
    "firstpost":     {"id": 20,  "domain": "firstpost.com"},
    "the_quint":     {"id": 21,  "domain": "thequint.com"},
    "dainik_bhaskar": {"id": 42, "domain": "bhaskar.com"},
    "deccan_herald": {"id": 113, "domain": "deccanherald.com"},
    "tribune":       {"id": 176, "domain": "tribuneindia.com"},
    "livemint":      {"id": 141, "domain": "livemint.com"},
    "outlook":       {"id": 188, "domain": "outlookindia.com"},
    "frontline":     {"id": 133, "domain": "frontline.in"},
    "caravan":       {"id": 138, "domain": "caravanmagazine.in"},
}

RSS_FEEDS = {
    "toi": [
        "https://timesofindia.indiatimes.com/rssfeedstopstories.cms",
        "https://timesofindia.indiatimes.com/rssfeeds/296589292.cms",
        "https://timesofindia.indiatimes.com/rssfeeds/296589293.cms",
        "https://timesofindia.indiatimes.com/rssfeeds/1898055.cms",
    ],
    "the_hindu": [
        "https://www.thehindu.com/feeder/default.rss",
    ],
    "indian_express": [
        "https://indianexpress.com/feed/",
        "https://indianexpress.com/section/india/feed/",
        "https://indianexpress.com/section/world/feed/",
        "https://indianexpress.com/section/opinion/feed/",
    ],
    "hindustan_times": [
        "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml",
        "https://www.hindustantimes.com/feeds/rss/world-news/rssfeed.xml",
        "https://www.hindustantimes.com/feeds/rss/opinion/rssfeed.xml",
    ],
    "economic_times": [
        "https://economictimes.indiatimes.com/rssfeedstopstories.cms",
        "https://economictimes.indiatimes.com/rssfeeds/1715249553.cms",
    ],
    "ndtv": [
        "https://feeds.feedburner.com/ndtvnews-top-stories",
        "https://feeds.feedburner.com/ndtvnews-india-news",
        "https://feeds.feedburner.com/ndtvnews-world-news",
        "https://feeds.feedburner.com/ndtvnews-latest-news",
    ],
    "india_today": [
        "https://www.indiatoday.in/rss/home",
        "https://www.indiatoday.in/rss/1206514",
    ],
    "the_wire": [
        "https://thewire.in/feed",
        "https://thewire.in/politics/feed",
        "https://thewire.in/india/feed",
        "https://thewire.in/world/feed",
        "https://thewire.in/economy/feed",
    ],
    "scroll": [
        "https://scroll.in/feed",
    ],
    "the_print": [
        "https://theprint.in/feed",
    ],
    "alt_news": [
        "https://www.altnews.in/feed/",
        "https://www.altnews.in/category/fact-check/feed/",
    ],
    "ani": [
        "https://www.aninews.in/feed/",
    ],
    "moneycontrol": [
        "https://www.moneycontrol.com/rss/latestnews.xml",
        "https://www.moneycontrol.com/rss/marketnews.xml",
    ],
    "firstpost": [
        "https://www.firstpost.com/feed",
    ],
    "the_quint": [
        "https://www.thequint.com/feed",
    ],
    "livemint": [
        "https://www.livemint.com/rss/news",
        "https://www.livemint.com/rss/politics",
        "https://www.livemint.com/rss/opinion",
    ],
    "outlook": [
        "https://www.outlookindia.com/rss/main.xml",
        "https://www.outlookindia.com/national/rss.xml",
    ],
    "frontline": [
        "https://frontline.in/feed/",
    ],
    "caravan": [
        "https://caravanmagazine.in/feed",
    ],
    "tribune": [
        "https://www.tribuneindia.com/rss/feed",
    ],
    "deccan_herald": [
        "https://www.deccanherald.com/rss",
        "https://www.deccanherald.com/rss/india",
        "https://www.deccanherald.com/rss/world",
    ],
    "republic": [
        "https://www.republicworld.com/feeds/news/rss.xml",
    ],
    "aaj_tak": [
        "https://www.aajtak.in/rss/home",
    ],
    "abp_news": [
        "https://www.abplive.com/feed",
    ],
    "dainik_bhaskar": [
        "https://www.bhaskar.com/rss/home",
    ],
}

SITEMAPS = {
    "toi": "https://timesofindia.indiatimes.com/sitemap/toi-sitemap-{year}.xml",
    "the_hindu": "https://www.thehindu.com/sitemap/sitemap-{year}.xml",
    "hindustan_times": "https://www.hindustantimes.com/sitemap/{year}/sitemap.xml",
    "ndtv": "https://www.ndtv.com/sitemap/sitemap-news-{year}.xml",
    "deccan_herald": "https://www.deccanherald.com/sitemap/sitemap-{year}.xml",
}

SECTION_PAGES = {
    "toi": {
        "base": "https://timesofindia.indiatimes.com",
        "sections": ["/india", "/world", "/business", "/opinion"],
        "link_re": re.compile(r"articleshow/\d+\.cms"),
    },
    "the_hindu": {
        "base": "https://www.thehindu.com",
        "sections": ["/news/national/", "/news/international/", "/opinion/", "/editorial/", "/business/"],
        "link_re": re.compile(r"/article\d+\.ece"),
    },
    "indian_express": {
        "base": "https://indianexpress.com",
        "sections": ["/section/india/", "/section/world/", "/section/opinion/", "/section/politics/", "/section/explained/"],
        "link_re": re.compile(r"/article/"),
    },
    "hindustan_times": {
        "base": "https://www.hindustantimes.com",
        "sections": ["/india-news", "/world-news", "/opinion", "/business", "/cities"],
        "link_re": re.compile(r"/story-"),
    },
    "economic_times": {
        "base": "https://economictimes.indiatimes.com",
        "sections": ["/news/economy", "/industry", "/markets", "/news", "/opinion", "/tech"],
        "link_re": re.compile(r"articleshow/\d+\.cms"),
    },
    "ndtv": {
        "base": "https://www.ndtv.com",
        "sections": ["/india", "/world-news", "/business", "/opinion"],
        "link_re": re.compile(r"ndtv\.com/.+/\w+-\d+"),
    },
    "india_today": {
        "base": "https://www.indiatoday.in",
        "sections": ["/india", "/world", "/business", "/opinion"],
        "link_re": re.compile(r"/story/"),
    },
    "the_wire": {
        "base": "https://thewire.in",
        "sections": ["/politics", "/india", "/world", "/economy", "/science"],
        "link_re": re.compile(r"/(politics|india|world|economy|science|media|gender)/"),
    },
    "scroll": {
        "base": "https://scroll.in",
        "sections": ["/latest", "/article", "/politics", "/world", "/business"],
        "link_re": re.compile(r"/article/\d+/"),
    },
    "the_print": {
        "base": "https://theprint.in",
        "sections": ["/india", "/politics", "/world", "/opinion", "/economy"],
        "link_re": re.compile(r"theprint\.in/.+/\d+/"),
    },
    "moneycontrol": {
        "base": "https://www.moneycontrol.com",
        "sections": ["/news/business/", "/news/economy/", "/news/markets/"],
        "link_re": re.compile(r"/news/.+/\w+\.html"),
    },
    "firstpost": {
        "base": "https://www.firstpost.com",
        "sections": ["/category/india", "/category/world", "/category/politics", "/category/business"],
        "link_re": re.compile(r"firstpost\.com/.+/\w+\.html"),
    },
    "the_quint": {
        "base": "https://www.thequint.com",
        "sections": ["/news/india", "/news/politics", "/news/world"],
        "link_re": re.compile(r"/news/.+/.+"),
    },
    "livemint": {
        "base": "https://www.livemint.com",
        "sections": ["/news", "/politics", "/opinion", "/companies", "/markets"],
        "link_re": re.compile(r"livemint\.com/.+/\w+"),
    },
    "outlook": {
        "base": "https://www.outlookindia.com",
        "sections": ["/national", "/world", "/business"],
        "link_re": re.compile(r"outlookindia\.com/.+/.+"),
    },
    "alt_news": {
        "base": "https://www.altnews.in",
        "sections": ["/category/fact-check/", "/latest-news/"],
        "link_re": re.compile(r"altnews\.in/.+/"),
    },
    "republic": {
        "base": "https://www.republicworld.com",
        "sections": ["/india-news", "/world-news", "/politics"],
        "link_re": re.compile(r"republicworld\.com/.+/.+/.+"),
    },
    "aaj_tak": {
        "base": "https://www.aajtak.in",
        "sections": ["/india", "/world", "/business"],
        "link_re": re.compile(r"aajtak\.in/.+/story/"),
    },
    "abp_news": {
        "base": "https://www.abplive.com",
        "sections": ["/news/india", "/news/world", "/news/business"],
        "link_re": re.compile(r"abplive\.in/news/"),
    },
    "deccan_herald": {
        "base": "https://www.deccanherald.com",
        "sections": ["/india", "/world", "/opinion", "/business"],
        "link_re": re.compile(r"deccanherald\.com/.+/.+"),
    },
    "tribune": {
        "base": "https://www.tribuneindia.com",
        "sections": ["/national", "/world", "/editorials"],
        "link_re": re.compile(r"tribuneindia\.com/.+/.+"),
    },
    "telegraph": {
        "base": "https://www.telegraphindia.com",
        "sections": ["/india", "/world"],
        "link_re": re.compile(r"telegraphindia\.com/.+/.+"),
    },
    "frontline": {
        "base": "https://frontline.in",
        "sections": ["/the-nation/", "/world/", "/opinion/"],
        "link_re": re.compile(r"frontline\.in/.+/"),
    },
    "caravan": {
        "base": "https://caravanmagazine.in",
        "sections": ["/politics", "/reportage", "/criticism"],
        "link_re": re.compile(r"caravanmagazine\.in/.+/.+"),
    },
}


# ── Stats ─────────────────────────────────────────────────────────────────────

class Stats:
    def __init__(self, name):
        self.name = name
        self.found = 0
        self.inserted = 0
        self.duplicate = 0
        self.error = 0
        self.t0 = time.time()

    def log(self):
        elapsed = int(time.time() - self.t0)
        logger.info(f"[{self.name}] found={self.found} new={self.inserted} dup={self.duplicate} err={self.error} ({elapsed}s)")


# ── Approach 1: Google News RSS ──────────────────────────────────────────────

def scrape_google_news(conn):
    """Use Google News RSS with site: filter for each outlet per quarter-year."""
    logger.info("=" * 60)
    logger.info("APPROACH 1: GOOGLE NEWS RSS (site: filter)")
    logger.info("=" * 60)

    total = Stats("GNews Total")

    for slug, info in OUTLETS.items():
        oid = info["id"]
        domain = info["domain"]
        stats = Stats(f"GNews {slug}")
        logger.info(f"[GNews] {slug} (site:{domain})")

        for year in range(YEAR_MIN, YEAR_MAX + 1):
            quarters = [
                (f"{year}-01-01", f"{year}-03-31"),
                (f"{year}-04-01", f"{year}-06-30"),
                (f"{year}-07-01", f"{year}-09-30"),
                (f"{year}-10-01", f"{year}-12-31"),
            ]
            for qs, qe in quarters:
                query = f"site:{domain} after:{qs} before:{qe}"
                gurl = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=en-IN&gl=IN&ceid=IN:en"

                try:
                    time.sleep(RATE_LIMIT)
                    resp = session.get(gurl, timeout=15)
                    if resp.status_code != 200:
                        continue

                    feed = feedparser.parse(resp.text)
                    entries = feed.entries
                    if not entries:
                        continue

                    for entry in entries:
                        link = entry.get("link", "").split("?")[0].strip()
                        if not link:
                            continue

                        # Resolve Google News redirect
                        if "news.google.com" in link:
                            src = None
                            if hasattr(entry, "source") and hasattr(entry.source, "href"):
                                src = entry.source.href
                            if src and domain in src:
                                link = src
                            else:
                                continue

                        if domain not in link:
                            continue

                        stats.found += 1
                        if url_in_db(conn, link):
                            stats.duplicate += 1
                            continue

                        # Extract article
                        ext = extract_article(link)
                        if not ext:
                            stats.error += 1
                            continue

                        pub = ext.get("date", qs)
                        if not in_range(pub):
                            continue

                        ok = insert_article(
                            conn, link, oid,
                            title=ext.get("title"),
                            author=ext.get("author"),
                            pub_date=pub,
                            body=ext.get("text"),
                            source_type="newsapi",
                        )
                        if ok:
                            stats.inserted += 1
                            if stats.inserted % 20 == 0:
                                logger.info(f"  [{slug}] {stats.inserted} new articles")

                except Exception as e:
                    logger.debug(f"[GNews] {slug} {qs}: {e}")

        stats.log()
        total.found += stats.found
        total.inserted += stats.inserted
        total.duplicate += stats.duplicate
        total.error += stats.error

    total.log()
    return total


# ── Approach 2: RSS Feeds ────────────────────────────────────────────────────

def scrape_rss(conn):
    """Process RSS feeds - fast path: skip URLs already in DB."""
    logger.info("=" * 60)
    logger.info("APPROACH 2: RSS FEEDS")
    logger.info("=" * 60)

    total = Stats("RSS Total")

    for slug, feeds in RSS_FEEDS.items():
        if slug not in OUTLETS:
            continue
        oid = OUTLETS[slug]["id"]
        stats = Stats(f"RSS {slug}")

        for feed_url in feeds:
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(feed_url, timeout=12)
                if resp.status_code != 200:
                    continue

                feed = feedparser.parse(resp.text)
                if not feed.entries:
                    continue

                for entry in feed.entries:
                    link = entry.get("link", "").split("?")[0].split("#")[0].strip()
                    if not link:
                        continue

                    stats.found += 1
                    if url_in_db(conn, link):
                        stats.duplicate += 1
                        continue

                    # Parse date from RSS entry
                    pub = ""
                    if hasattr(entry, "published_parsed") and entry.published_parsed:
                        try:
                            pub = time.strftime("%Y-%m-%d", entry.published_parsed)
                        except Exception:
                            pass
                    if not pub and entry.get("published"):
                        pub = entry["published"][:10]

                    if pub and not in_range(pub):
                        continue

                    # Try full extraction
                    ext = extract_article(link)
                    if ext:
                        ok = insert_article(
                            conn, link, oid,
                            title=ext.get("title"),
                            author=ext.get("author"),
                            pub_date=ext.get("date", pub),
                            body=ext.get("text"),
                            source_type="rss",
                        )
                        if ok:
                            stats.inserted += 1
                        else:
                            stats.duplicate += 1
                    else:
                        # Fallback: RSS summary
                        content = ""
                        if hasattr(entry, "content") and entry.content:
                            content = entry.content[0].value
                        elif hasattr(entry, "summary"):
                            content = entry.summary
                        if content:
                            soup = BeautifulSoup(content, "lxml")
                            content = soup.get_text(" ", strip=True)
                        if content and len(content) >= MIN_BODY_LEN:
                            ok = insert_article(
                                conn, link, oid,
                                title=entry.get("title"),
                                pub_date=pub,
                                body=content,
                                source_type="rss",
                            )
                            if ok:
                                stats.inserted += 1

                    if stats.inserted % 20 == 0 and stats.inserted > 0:
                        logger.info(f"  [{slug}] {stats.inserted} new articles")

            except Exception as e:
                logger.debug(f"[RSS] {slug} {feed_url}: {e}")

        stats.log()
        total.found += stats.found
        total.inserted += stats.inserted
        total.duplicate += stats.duplicate
        total.error += stats.error

    total.log()
    return total


# ── Approach 3: Sitemaps ─────────────────────────────────────────────────────

def scrape_sitemaps(conn):
    """Parse year-based sitemaps."""
    logger.info("=" * 60)
    logger.info("APPROACH 3: SITEMAPS")
    logger.info("=" * 60)

    total = Stats("Sitemap Total")

    for slug, url_tmpl in SITEMAPS.items():
        if slug not in OUTLETS:
            continue
        oid = OUTLETS[slug]["id"]
        stats = Stats(f"Sitemap {slug}")
        logger.info(f"[Sitemap] {slug}")

        for year in range(YEAR_MIN, YEAR_MAX + 1):
            sm_url = url_tmpl.format(year=year)
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(sm_url, timeout=30)
                if resp.status_code != 200:
                    continue

                try:
                    root = ET.fromstring(resp.text)
                except ET.ParseError:
                    # Try as sitemap index
                    try:
                        soup = BeautifulSoup(resp.text, "lxml")
                        sub_urls = [loc.text for loc in soup.find_all("loc") if loc.text]
                        for sub_url in sub_urls[:30]:
                            try:
                                time.sleep(1)
                                sub_resp = session.get(sub_url, timeout=20)
                                if sub_resp.status_code == 200:
                                    sub_root = ET.fromstring(sub_resp.text)
                                    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
                                    for loc in sub_root.findall(".//sm:url/sm:loc", ns):
                                        if loc.text:
                                            u = loc.text.strip()
                                            if url_in_db(conn, u):
                                                stats.duplicate += 1
                                                continue
                                            stats.found += 1
                                            ext = extract_article(u)
                                            if ext:
                                                ok = insert_article(
                                                    conn, u, oid,
                                                    title=ext.get("title"),
                                                    author=ext.get("author"),
                                                    pub_date=ext.get("date"),
                                                    body=ext.get("text"),
                                                    source_type="direct_scrape",
                                                )
                                                if ok:
                                                    stats.inserted += 1
                            except Exception:
                                pass
                        continue
                    except Exception:
                        continue

                ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
                urls = []
                for url_elem in root.findall(".//sm:url", ns):
                    loc = url_elem.find("sm:loc", ns)
                    if loc is not None and loc.text:
                        urls.append(loc.text.strip())

                logger.info(f"  [{slug}] {year}: {len(urls)} URLs")
                for u in urls:
                    if url_in_db(conn, u):
                        stats.duplicate += 1
                        continue
                    stats.found += 1
                    ext = extract_article(u)
                    if ext:
                        pub = ext.get("date", "")
                        if not in_range(pub):
                            continue
                        ok = insert_article(
                            conn, u, oid,
                            title=ext.get("title"),
                            author=ext.get("author"),
                            pub_date=pub,
                            body=ext.get("text"),
                            source_type="direct_scrape",
                        )
                        if ok:
                            stats.inserted += 1
                            if stats.inserted % 20 == 0:
                                logger.info(f"    [{slug}] {stats.inserted} new")

            except Exception as e:
                logger.debug(f"[Sitemap] {slug} {year}: {e}")

        stats.log()
        total.found += stats.found
        total.inserted += stats.inserted
        total.duplicate += stats.duplicate
        total.error += stats.error

    total.log()
    return total


# ── Approach 4: Section pages ────────────────────────────────────────────────

def scrape_sections(conn):
    """Scrape section pages with pagination."""
    logger.info("=" * 60)
    logger.info("APPROACH 4: SECTION PAGES")
    logger.info("=" * 60)

    total = Stats("Section Total")

    for slug, cfg in SECTION_PAGES.items():
        if slug not in OUTLETS:
            continue
        oid = OUTLETS[slug]["id"]
        base = cfg["base"]
        link_re = cfg["link_re"]
        stats = Stats(f"Section {slug}")

        for section_path in cfg["sections"]:
            max_pages = 80
            stale_count = 0

            for page in range(1, max_pages + 1):
                if page == 1:
                    url = base + section_path
                else:
                    url = base + section_path + (f"?page={page}" if "?" not in section_path else f"&page={page}")

                try:
                    time.sleep(RATE_LIMIT)
                    resp = session.get(url, timeout=15)
                    if resp.status_code != 200:
                        break

                    soup = BeautifulSoup(resp.text, "lxml")
                    links = set()
                    for a in soup.find_all("a", href=True):
                        href = a["href"]
                        if not href or href.startswith("#") or href.startswith("javascript"):
                            continue
                        full = urljoin(base, href)
                        if link_re.search(full):
                            links.add(full.split("?")[0].split("#")[0])

                    if not links:
                        break

                    page_new = 0
                    for link in links:
                        stats.found += 1
                        if url_in_db(conn, link):
                            stats.duplicate += 1
                            continue

                        ext = extract_article(link)
                        if not ext:
                            stats.error += 1
                            continue

                        pub = ext.get("date", "")
                        if pub and not in_range(pub):
                            continue

                        ok = insert_article(
                            conn, link, oid,
                            title=ext.get("title"),
                            author=ext.get("author"),
                            pub_date=pub,
                            body=ext.get("text"),
                            section=section_path.strip("/"),
                            source_type="direct_scrape",
                        )
                        if ok:
                            stats.inserted += 1
                            page_new += 1

                    if page_new == 0:
                        stale_count += 1
                        if stale_count >= 3:
                            break
                    else:
                        stale_count = 0

                    if stats.inserted % 20 == 0 and stats.inserted > 0:
                        logger.info(f"  [{slug}] {stats.inserted} new articles")

                except Exception as e:
                    logger.debug(f"[Section] {slug} {url}: {e}")
                    break

        stats.log()
        total.found += stats.found
        total.inserted += stats.inserted
        total.duplicate += stats.duplicate
        total.error += stats.error

    total.log()
    return total


# ── Main ──────────────────────────────────────────────────────────────────────

def show_counts(conn):
    rows = conn.execute("""
        SELECT strftime('%Y', published_date) as year, COUNT(*) as cnt
        FROM articles
        WHERE published_date >= '2021-01-01' AND published_date < '2026-01-01'
        GROUP BY year ORDER BY year
    """).fetchall()
    total = 0
    for r in rows:
        logger.info(f"  {r['year']}: {r['cnt']}")
        total += r["cnt"]
    logger.info(f"  TOTAL: {total}")
    return total


def main():
    logger.info("=" * 70)
    logger.info("DEEP SCRAPE 2021-2025 - Starting at %s", datetime.now().isoformat())
    logger.info("=" * 70)

    conn = get_db()
    initial = show_counts(conn)
    grand = 0

    try:
        # Google News RSS - best for historical content
        s1 = scrape_google_news(conn)
        grand += s1.inserted
        logger.info(f"--- After Google News: {grand} new articles ---")
        show_counts(conn)

        # RSS feeds
        s2 = scrape_rss(conn)
        grand += s2.inserted
        logger.info(f"--- After RSS: {grand} new articles ---")
        show_counts(conn)

        # Sitemaps
        s3 = scrape_sitemaps(conn)
        grand += s3.inserted
        logger.info(f"--- After Sitemaps: {grand} new articles ---")
        show_counts(conn)

        # Section pages
        s4 = scrape_sections(conn)
        grand += s4.inserted
        logger.info(f"--- After Sections: {grand} new articles ---")
        show_counts(conn)

    except KeyboardInterrupt:
        logger.info("Interrupted!")
    except Exception as e:
        logger.error(f"Fatal: {e}", exc_info=True)
    finally:
        final = show_counts(conn)
        logger.info("=" * 70)
        logger.info(f"FINAL: Started={initial} Now={final} Net={final - initial}")
        logger.info("=" * 70)
        conn.close()


if __name__ == "__main__":
    main()
