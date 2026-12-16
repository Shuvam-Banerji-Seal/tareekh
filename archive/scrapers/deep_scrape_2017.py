"""
Deep 2017 scraper v3: sitemap-first approach + Google News RSS.
Sources: TOI/HT/MC/ET year-sitemaps, Google News RSS for all outlets, section deep crawl.
"""

import sqlite3
import time
import re
import logging
import os
import json
import sys
from datetime import datetime
from urllib.parse import urljoin, quote_plus
from xml.etree import ElementTree
from email.utils import parsedate_to_datetime

import requests
from bs4 import BeautifulSoup
import trafilatura
from trafilatura.metadata import extract_metadata

# ── Logging ──────────────────────────────────────────────────────────────
LOG_DIR = "/home/shuvam/codes/indian_news/data/logs"
os.makedirs(LOG_DIR, exist_ok=True)

logger = logging.getLogger("deep_2017_v3")
logger.setLevel(logging.INFO)
fh = logging.FileHandler(os.path.join(LOG_DIR, "deep_2017.log"), mode="a", encoding="utf-8")
fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
sh = logging.StreamHandler(sys.stdout)
sh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
logger.addHandler(fh)
logger.addHandler(sh)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 1.5
BATCH_SIZE = 50
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

# ── Outlet ID lookup ────────────────────────────────────────────────────
OUTLET_SLUGS = [
    "toi", "the_hindu", "indian_express", "hindustan_times", "economic_times",
    "telegraph", "ndtv", "india_today", "republic", "moneycontrol", "firstpost",
    "the_quint", "the_wire", "scroll", "the_print", "alt_news", "ani",
    "outlook", "frontline", "caravan", "the_tribune", "deccan_herald", "livemint",
]

# ── Helpers ──────────────────────────────────────────────────────────────

def is_2017(date_str):
    return bool(date_str) and date_str.startswith("2017")


def fetch(session, url, timeout=20):
    try:
        r = session.get(url, timeout=timeout, allow_redirects=True)
        if r.status_code == 200:
            return r
    except Exception:
        pass
    return None


def extract_article(html, url):
    """Extract article data from HTML."""
    body = trafilatura.extract(html, include_comments=False, include_tables=True, url=url)
    if not body or len(body) < 500:
        return None

    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta else None
    author = meta.author if meta else None
    date = meta.date if meta else None

    if not date:
        # URL patterns
        m = re.search(r"2017[-/]\d{2}[-/]\d{2}", url)
        if m:
            date = m.group().replace("/", "-")
        else:
            # Meta tags
            soup = BeautifulSoup(html, "lxml")
            for tag in soup.find_all("meta"):
                prop = (tag.get("property", "") or tag.get("name", "")).lower()
                if any(k in prop for k in ["published_time", "datepublished", "publish-date"]):
                    val = tag.get("content", "")
                    if val and re.match(r"\d{4}-\d{2}-\d{2}", val):
                        date = val[:10]
                        break

    return {"body": body, "title": title, "author": author, "date": date}


def insert_batch(conn, articles):
    """Insert a batch of (url, outlet_id, data) tuples. Returns count inserted."""
    count = 0
    for url, oid, data in articles:
        if not data or not is_2017(data["date"]) or len(data["body"]) < 500:
            continue
        try:
            conn.execute(
                """INSERT OR IGNORE INTO articles
                (canonical_url, outlet_id, published_date, published_date_precision,
                 title, author, body_text, source_type, word_count, is_complete,
                 language, article_type)
                VALUES (?, ?, ?, 'exact', ?, ?, ?, 'direct_scrape', ?, 1, 'en', 'news')""",
                (url, oid, data["date"], data["title"], data["author"],
                 data["body"], len(data["body"].split())),
            )
            count += 1
        except sqlite3.IntegrityError:
            pass
    conn.commit()
    return count


def article_exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone() is not None


def get_outlet_ids(conn):
    """Get slug → outlet_id mapping."""
    rows = conn.execute("SELECT slug, outlet_id FROM outlets").fetchall()
    return {slug: oid for slug, oid in rows}


# ── Approach 1: Year-specific Sitemaps ──────────────────────────────────

def approach_sitemaps(conn, session, oid_map):
    """Parse year-specific sitemaps for TOI, HT, MC, ET."""
    total_new = 0

    sitemap_sets = {
        "toi": {
            "oid": oid_map.get("toi", 1),
            "index_url": "https://timesofindia.indiatimes.com/staticsitemap/toi/news/sitemap-index.xml",
            "url_pattern": r"https://timesofindia\.indiatimes\.com/staticsitemap/toi/news/2017-",
        },
        "hindustan_times": {
            "oid": oid_map.get("hindustan_times", 4),
            "index_url": "https://www.hindustantimes.com/sitemap/index.xml",
            "url_pattern": r"https://www\.hindustantimes\.com/sitemap/\w+-2017\.xml",
        },
        "moneycontrol": {
            "oid": oid_map.get("moneycontrol", 19),
            "index_url": "https://www.moneycontrol.com/news/index-sitemap-2017.xml",
            "url_pattern": r"https://www\.moneycontrol\.com/news/sitemap/sitemap-post-2017-",
        },
        "economic_times": {
            "oid": oid_map.get("economic_times", 5),
            "index_url": "https://economictimes.indiatimes.com/etstatic/sitemaps/et/news/sitemap-index.xml",
            "url_pattern": r"https://economictimes\.indiatimes\.com/etstatic/sitemaps/et/news/2017-",
        },
    }

    for slug, cfg in sitemap_sets.items():
        logger.info(f"\n  [sitemap] {slug}")
        oid = cfg["oid"]
        outlet_new = 0

        # Fetch sitemap index
        time.sleep(RATE)
        resp = fetch(session, cfg["index_url"])
        if not resp:
            logger.info(f"    Failed to fetch index")
            continue

        # Extract 2017 sub-sitemap URLs
        sub_urls = re.findall(r"<loc>([^<]+)</loc>", resp.text)
        sub_2017 = [u for u in sub_urls if re.search(cfg["url_pattern"], u)]
        logger.info(f"    {len(sub_2017)} 2017 sub-sitemaps found")

        for sm_url in sub_2017:
            time.sleep(RATE)
            sm_resp = fetch(session, sm_url)
            if not sm_resp:
                continue

            article_urls = re.findall(r"<loc>([^<]+)</loc>", sm_resp.text)
            logger.info(f"    {sm_url.split('/')[-1]}: {len(article_urls)} articles")

            # Filter to URLs not in DB
            new_urls = [u for u in article_urls if not article_exists(conn, u)]
            logger.info(f"      {len(new_urls)} new to fetch")

            for url in new_urls:
                time.sleep(RATE)
                art_resp = fetch(session, url)
                if not art_resp:
                    continue

                data = extract_article(art_resp.text, url)
                if data and is_2017(data["date"]) and len(data["body"]) >= 500:
                    try:
                        conn.execute(
                            """INSERT OR IGNORE INTO articles
                            (canonical_url, outlet_id, published_date, published_date_precision,
                             title, author, body_text, source_type, word_count, is_complete,
                             language, article_type)
                            VALUES (?, ?, ?, 'exact', ?, ?, ?, 'direct_scrape', ?, 1, 'en', 'news')""",
                            (url, oid, data["date"], data["title"], data["author"],
                             data["body"], len(data["body"].split())),
                        )
                        conn.commit()
                        outlet_new += 1
                        total_new += 1
                    except sqlite3.IntegrityError:
                        pass

                if total_new % 100 == 0 and total_new > 0:
                    logger.info(f"    [sitemap] running: +{total_new}")

        logger.info(f"  [sitemap] {slug}: +{outlet_new}")

    return total_new


# ── Approach 2: Google News RSS ─────────────────────────────────────────

GOOGLE_NEWS_QUERIES = [
    ("toi", "site:timesofindia.indiatimes.com"),
    ("the_hindu", "site:thehindu.com"),
    ("indian_express", "site:indianexpress.com"),
    ("hindustan_times", "site:hindustantimes.com"),
    ("economic_times", "site:economictimes.indiatimes.com"),
    ("ndtv", "site:ndtv.com"),
    ("india_today", "site:indiatoday.in"),
    ("moneycontrol", "site:moneycontrol.com"),
    ("firstpost", "site:firstpost.com"),
    ("the_wire", "site:thewire.in"),
    ("scroll", "site:scroll.in"),
    ("the_print", "site:theprint.in"),
    ("the_quint", "site:thequint.com"),
    ("alt_news", "site:altnews.in"),
    ("outlook", "site:outlookindia.com"),
    ("livemint", "site:livemint.com"),
    ("the_tribune", "site:tribuneindia.com"),
    ("deccan_herald", "site:deccanherald.com"),
    ("frontline", "site:frontline.thehindu.com"),
    ("republic", "site:republicworld.com"),
    ("caravan", "site:caravanmagazine.in"),
    ("telegraph", "site:telegraphindia.com"),
    ("ani", "site:aninews.in"),
]

def approach_google_rss(conn, session, oid_map):
    """Fetch 2017 articles via Google News RSS. Decode URLs from RSS, search sites directly."""
    total_new = 0

    for slug, query in GOOGLE_NEWS_QUERIES:
        oid = oid_map.get(slug)
        if not oid:
            continue
        outlet_new = 0

        # Try multiple queries for more coverage
        queries = [
            f"{query} after:2017-01-01 before:2017-06-30",
            f"{query} after:2017-07-01 before:2017-12-31",
        ]

        for q in queries:
            url = f"https://news.google.com/rss/search?q={quote_plus(q)}&hl=en-IN&gl=IN&ceid=IN:en"
            logger.info(f"  [gnews] {slug}: {q[:60]}...")
            time.sleep(RATE)
            resp = fetch(session, url)
            if not resp:
                continue

            try:
                root = ElementTree.fromstring(resp.text)
            except Exception:
                continue

            items = root.findall(".//item")
            logger.info(f"    {len(items)} RSS items")

            for item in items:
                link_el = item.find("link")
                title_el = item.find("title")
                pub_el = item.find("pubDate")

                if link_el is None or not link_el.text:
                    continue

                gnews_url = link_el.text.strip()

                # Decode Google News URL
                real_url = decode_gnews_url(gnews_url)
                if not real_url:
                    continue

                if article_exists(conn, real_url):
                    continue

                # Try fetching the article
                time.sleep(RATE)
                art_resp = fetch(session, real_url)
                if not art_resp:
                    continue

                data = extract_article(art_resp.text, real_url)

                # Use RSS pubDate as fallback
                if data and not is_2017(data["date"]) and pub_el is not None and pub_el.text:
                    try:
                        dt = parsedate_to_datetime(pub_el.text)
                        if dt.year == 2017:
                            data["date"] = dt.strftime("%Y-%m-%d")
                    except Exception:
                        pass

                if data and is_2017(data["date"]) and len(data["body"]) >= 500:
                    try:
                        conn.execute(
                            """INSERT OR IGNORE INTO articles
                            (canonical_url, outlet_id, published_date, published_date_precision,
                             title, author, body_text, source_type, word_count, is_complete,
                             language, article_type)
                            VALUES (?, ?, ?, 'exact', ?, ?, ?, 'direct_scrape', ?, 1, 'en', 'news')""",
                            (real_url, oid, data["date"], data["title"], data["author"],
                             data["body"], len(data["body"].split())),
                        )
                        conn.commit()
                        outlet_new += 1
                        total_new += 1
                    except sqlite3.IntegrityError:
                        pass

        logger.info(f"  [gnews] {slug}: +{outlet_new}")

    return total_new


def decode_gnews_url(gnews_url):
    """Decode Google News RSS article URL to get the real article URL."""
    import base64
    try:
        # Extract encoded part
        parts = gnews_url.split("/")
        encoded = parts[-1].split("?")[0]
        # Add padding
        padding = 4 - len(encoded) % 4
        if padding != 4:
            encoded += "=" * padding
        raw = base64.urlsafe_b64decode(encoded)
        # Find URL in raw bytes
        match = re.search(rb"https?://[^\x00-\x1f\x7f-\xff]+", raw)
        if match:
            url = match.group().decode("utf-8", errors="ignore")
            # Clean up trailing garbage
            url = re.sub(r"[^\w\-\./:~]+$", "", url)
            if len(url) > 20:
                return url
    except Exception:
        pass
    return None


# ── Approach 3: Section deep crawl (for outlets without sitemaps) ──────

SECTION_CONFIGS = [
    {
        "slug": "the_hindu", "base": "https://www.thehindu.com",
        "sections": [
            "/news/national/", "/news/international/", "/opinion/editorial/",
            "/opinion/columns/", "/business/", "/sci-tech/", "/society/",
        ],
        "archive_pattern": "/archive/web/{Y}/{M:02d}/{D:02d}/",
        "link_re": r"/article\d+\.ece",
        "max_pages": 5,
    },
    {
        "slug": "indian_express", "base": "https://indianexpress.com",
        "sections": [
            "/section/india/", "/section/world/", "/section/opinion/",
            "/section/politics/", "/section/explained/",
        ],
        "link_re": r"/article/",
        "max_pages": 5,
    },
    {
        "slug": "ndtv", "base": "https://www.ndtv.com",
        "sections": [
            "/india-news", "/world-news", "/business", "/opinion",
        ],
        "link_re": r"ndtv\.com/.+/\d{5,}",
        "max_pages": 5,
    },
    {
        "slug": "india_today", "base": "https://www.indiatoday.in",
        "sections": ["/india", "/world", "/business", "/opinion"],
        "link_re": r"/story/",
        "max_pages": 5,
    },
    {
        "slug": "the_wire", "base": "https://thewire.in",
        "sections": ["/politics", "/india", "/world", "/economy", "/science"],
        "link_re": r"thewire\.in/\d+",
        "max_pages": 3,
    },
    {
        "slug": "scroll", "base": "https://scroll.in",
        "sections": ["/article/latest"],
        "link_re": r"/article/\d+",
        "max_pages": 5,
    },
    {
        "slug": "the_print", "base": "https://theprint.in",
        "sections": ["/politics", "/india", "/world", "/opinion"],
        "link_re": r"theprint\.in/.+",
        "max_pages": 3,
    },
    {
        "slug": "the_quint", "base": "https://www.thequint.com",
        "sections": ["/news", "/politics", "/business"],
        "link_re": r"thequint\.com/.+",
        "max_pages": 3,
    },
    {
        "slug": "alt_news", "base": "https://www.altnews.in",
        "sections": ["/latest-news", "/english"],
        "link_re": r"altnews\.in/.+",
        "max_pages": 3,
    },
    {
        "slug": "outlook", "base": "https://www.outlookindia.com",
        "sections": ["/national", "/website/story"],
        "link_re": r"outlookindia\.com/.+",
        "max_pages": 3,
    },
    {
        "slug": "frontline", "base": "https://frontline.thehindu.com",
        "sections": ["/the-nation", "/world", "/economy"],
        "link_re": r"frontline\.thehindu\.com/.+",
        "max_pages": 3,
    },
    {
        "slug": "caravan", "base": "https://caravanmagazine.in",
        "sections": ["/politics", "/reportage", "/essay"],
        "link_re": r"caravanmagazine\.in/.+",
        "max_pages": 3,
    },
    {
        "slug": "the_tribune", "base": "https://www.tribuneindia.com",
        "sections": ["/news/nation", "/news/world", "/news/punjab"],
        "link_re": r"tribuneindia\.com/.+",
        "max_pages": 3,
    },
    {
        "slug": "deccan_herald", "base": "https://www.deccanherald.com",
        "sections": ["/national", "/international", "/opinion"],
        "link_re": r"deccanherald\.com/.+",
        "max_pages": 3,
    },
    {
        "slug": "livemint", "base": "https://www.livemint.com",
        "sections": ["/news", "/opinion", "/companies"],
        "link_re": r"livemint\.com/.+",
        "max_pages": 3,
    },
    {
        "slug": "republic", "base": "https://www.republicworld.com",
        "sections": ["/india-news", "/world-news", "/politics"],
        "link_re": r"republicworld\.com/.+",
        "max_pages": 3,
    },
    {
        "slug": "ani", "base": "https://www.aninews.in",
        "sections": ["/national", "/world", "/business"],
        "link_re": r"aninews\.in/.+",
        "max_pages": 3,
    },
    {
        "slug": "telegraph", "base": "https://www.telegraphindia.com",
        "sections": ["/india", "/world", "/business"],
        "link_re": r"telegraphindia\.com/.+",
        "max_pages": 3,
    },
]


def approach_section_crawl(conn, session, oid_map):
    """Deep crawl section pages — follow links many pages deep to find 2017 content."""
    total_new = 0

    for cfg in SECTION_CONFIGS:
        slug = cfg["slug"]
        oid = oid_map.get(slug)
        if not oid:
            continue
        base = cfg["base"]
        link_re = cfg["link_re"]
        outlet_new = 0

        logger.info(f"\n  [section] {slug}")

        for section in cfg["sections"]:
            section_new = 0

            for page in range(1, cfg["max_pages"] + 1):
                if page == 1:
                    page_url = base + section + "/"
                else:
                    page_url = base + section + f"/page/{page}/"

                time.sleep(RATE)
                resp = fetch(session, page_url)
                if not resp:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = set()
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("/"):
                        href = urljoin(base, href)
                    if re.search(link_re, href):
                        links.add(href.split("?")[0].split("#")[0])

                if not links:
                    break

                # Check a sample for 2017 dates
                sample_2017 = 0
                sample_count = 0
                for link in list(links)[:5]:
                    if article_exists(conn, link):
                        continue
                    sample_count += 1
                    time.sleep(RATE)
                    art_resp = fetch(session, link)
                    if not art_resp:
                        continue
                    data = extract_article(art_resp.text, link)
                    if data and is_2017(data["date"]):
                        sample_2017 += 1
                        if len(data["body"]) >= 500:
                            try:
                                conn.execute(
                                    """INSERT OR IGNORE INTO articles
                                    (canonical_url, outlet_id, published_date, published_date_precision,
                                     title, author, body_text, source_type, word_count, is_complete,
                                     language, article_type)
                                    VALUES (?, ?, ?, 'exact', ?, ?, ?, 'direct_scrape', ?, 1, 'en', 'news')""",
                                    (link, oid, data["date"], data["title"], data["author"],
                                     data["body"], len(data["body"].split())),
                                )
                                conn.commit()
                                section_new += 1
                                outlet_new += 1
                                total_new += 1
                            except sqlite3.IntegrityError:
                                pass

                if sample_count > 0 and sample_2017 == 0:
                    # No 2017 articles on this page, skip deeper pages
                    break

            logger.info(f"    {section}: +{section_new}")

        logger.info(f"  [section] {slug}: +{outlet_new}")

    return total_new


# ── Approach 4: Google Search for 2017 articles ─────────────────────────

def approach_google_search(conn, session, oid_map):
    """Use Google search to find 2017 articles from outlets with few results."""
    total_new = 0

    # Check which outlets need more articles
    counts = {}
    for slug in OUTLET_SLUGS:
        oid = oid_map.get(slug)
        if not oid:
            continue
        cnt = conn.execute(
            "SELECT COUNT(*) FROM articles WHERE outlet_id = ? AND published_date LIKE '2017%'",
            (oid,)
        ).fetchone()[0]
        counts[slug] = cnt

    # Focus on outlets with few articles
    weak_outlets = [slug for slug, cnt in counts.items() if cnt < 50]
    logger.info(f"\n  [gsearch] Weak outlets: {weak_outlets}")

    for slug in weak_outlets:
        oid = oid_map.get(slug)
        if not oid:
            continue
        outlet_new = 0

        # Google search with site: filter
        query = f"site:{slug_to_domain(slug)} 2017"
        search_url = f"https://www.google.com/search?q={quote_plus(query)}&num=100&start=0"

        logger.info(f"  [gsearch] {slug}")
        time.sleep(RATE)
        resp = fetch(session, search_url)
        if not resp:
            continue

        soup = BeautifulSoup(resp.text, "lxml")
        links = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "/url?q=" in href:
                real = href.split("/url?q=")[1].split("&")[0]
                if slug_to_domain(slug) in real and "2017" in real:
                    links.add(real)

        logger.info(f"    Found {len(links)} links")

        for link in links:
            if article_exists(conn, link):
                continue
            time.sleep(RATE)
            art_resp = fetch(session, link)
            if not art_resp:
                continue
            data = extract_article(art_resp.text, link)
            if data and is_2017(data["date"]) and len(data["body"]) >= 500:
                try:
                    conn.execute(
                        """INSERT OR IGNORE INTO articles
                        (canonical_url, outlet_id, published_date, published_date_precision,
                         title, author, body_text, source_type, word_count, is_complete,
                         language, article_type)
                        VALUES (?, ?, ?, 'exact', ?, ?, ?, 'direct_scrape', ?, 1, 'en', 'news')""",
                        (link, oid, data["date"], data["title"], data["author"],
                         data["body"], len(data["body"].split())),
                    )
                    conn.commit()
                    outlet_new += 1
                    total_new += 1
                except sqlite3.IntegrityError:
                    pass

        logger.info(f"  [gsearch] {slug}: +{outlet_new}")

    return total_new


def slug_to_domain(slug):
    mapping = {
        "toi": "timesofindia.indiatimes.com",
        "the_hindu": "thehindu.com",
        "indian_express": "indianexpress.com",
        "hindustan_times": "hindustantimes.com",
        "economic_times": "economictimes.indiatimes.com",
        "telegraph": "telegraphindia.com",
        "ndtv": "ndtv.com",
        "india_today": "indiatoday.in",
        "republic": "republicworld.com",
        "moneycontrol": "moneycontrol.com",
        "firstpost": "firstpost.com",
        "the_quint": "thequint.com",
        "the_wire": "thewire.in",
        "scroll": "scroll.in",
        "the_print": "theprint.in",
        "alt_news": "altnews.in",
        "ani": "aninews.in",
        "outlook": "outlookindia.com",
        "frontline": "frontline.thehindu.com",
        "caravan": "caravanmagazine.in",
        "the_tribune": "tribuneindia.com",
        "deccan_herald": "deccanherald.com",
        "livemint": "livemint.com",
    }
    return mapping.get(slug, slug)


# ── Main ────────────────────────────────────────────────────────────────

def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-64000")

    session = requests.Session()
    session.headers.update({
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-IN,en;q=0.9",
    })

    oid_map = get_outlet_ids(conn)

    start = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    logger.info(f"{'=' * 70}")
    logger.info(f"Deep 2017 Scrape v3 — Starting. Existing 2017 articles: {start}")
    logger.info(f"{'=' * 70}")

    # Approach 1: Year-specific Sitemaps (TOI, HT, MC, ET)
    logger.info(f"\n{'=' * 70}")
    logger.info("APPROACH 1: Year-specific Sitemaps (TOI, HT, MC, ET)")
    logger.info(f"{'=' * 70}")
    try:
        n1 = approach_sitemaps(conn, session, oid_map)
        logger.info(f"Approach 1 result: +{n1}")
    except Exception as e:
        logger.error(f"Approach 1 error: {e}")
        import traceback
        traceback.print_exc()

    mid = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    logger.info(f"Running total: {mid} (+{mid - start})")

    # Approach 2: Google News RSS (all outlets)
    logger.info(f"\n{'=' * 70}")
    logger.info("APPROACH 2: Google News RSS (all outlets)")
    logger.info(f"{'=' * 70}")
    try:
        n2 = approach_google_rss(conn, session, oid_map)
        logger.info(f"Approach 2 result: +{n2}")
    except Exception as e:
        logger.error(f"Approach 2 error: {e}")
        import traceback
        traceback.print_exc()

    mid2 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    logger.info(f"Running total: {mid2} (+{mid2 - mid})")

    # Approach 3: Section deep crawl
    logger.info(f"\n{'=' * 70}")
    logger.info("APPROACH 3: Section Deep Crawl")
    logger.info(f"{'=' * 70}")
    try:
        n3 = approach_section_crawl(conn, session, oid_map)
        logger.info(f"Approach 3 result: +{n3}")
    except Exception as e:
        logger.error(f"Approach 3 error: {e}")
        import traceback
        traceback.print_exc()

    mid3 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    logger.info(f"Running total: {mid3} (+{mid3 - mid2})")

    # Approach 4: Google Search for weak outlets
    logger.info(f"\n{'=' * 70}")
    logger.info("APPROACH 4: Google Search for weak outlets")
    logger.info(f"{'=' * 70}")
    try:
        n4 = approach_google_search(conn, session, oid_map)
        logger.info(f"Approach 4 result: +{n4}")
    except Exception as e:
        logger.error(f"Approach 4 error: {e}")

    # Final summary
    final = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    by_outlet = conn.execute(
        """SELECT o.slug, COUNT(*) FROM articles a
        JOIN outlets o ON a.outlet_id = o.outlet_id
        WHERE a.published_date LIKE '2017%'
        GROUP BY o.slug ORDER BY COUNT(*) DESC"""
    ).fetchall()

    logger.info(f"\n{'=' * 70}")
    logger.info("=== DEEP 2017 SCRAPE v3 COMPLETE ===")
    logger.info(f"Started:  {start}")
    logger.info(f"Final:    {final}")
    logger.info(f"Added:    {final - start}")
    logger.info(f"\nBy outlet:")
    for slug, count in by_outlet:
        logger.info(f"  {slug}: {count}")
    logger.info(f"{'=' * 70}")

    conn.close()


if __name__ == "__main__":
    main()
