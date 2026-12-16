"""
Deep scrape of regional Indian language news outlets.
Covers Hindi, Tamil, Telugu, Kannada, Malayalam, Marathi, Gujarati, Bengali, Odia, Punjabi.
Uses RSS feeds + section page crawling + trafilatura extraction.
"""

import sqlite3
import time
import logging
import re
import hashlib
import os
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests
import feedparser
import trafilatura
from trafilatura.metadata import extract_metadata
from bs4 import BeautifulSoup

# ── Logging ──────────────────────────────────────────────────────────────────
LOG_DIR = "/home/shuvam/codes/indian_news/data/logs"
os.makedirs(LOG_DIR, exist_ok=True)
LOG_FILE = os.path.join(LOG_DIR, "regional_deep.log")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, mode="a"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

# ── Constants ────────────────────────────────────────────────────────────────
DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2.0
MIN_BODY_LEN = 300
MAX_SECTION_LINKS = 40
MAX_RSS_ENTRIES = 60
MAX_PAGES_PER_SECTION = 3

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,hi;q=0.8",
}

SKIP_PATTERNS = re.compile(
    r"/(category|tag|page|author|login|register|search|contact|about|privacy|terms|advert|sitemap|wp-content|feed|rss|xml|json|amp)/",
    re.IGNORECASE,
)


# ── Database helpers ─────────────────────────────────────────────────────────
def db_exec(conn, sql, params=(), retries=5):
    """Execute SQL with retry on database locked."""
    for i in range(retries):
        try:
            conn.execute("PRAGMA busy_timeout=120000")
            cur = conn.execute(sql, params)
            conn.commit()
            return cur
        except sqlite3.OperationalError as e:
            if "locked" in str(e).lower() and i < retries - 1:
                time.sleep(2)
            else:
                raise


def get_db():
    conn = sqlite3.connect(DB, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-64000")
    conn.execute("PRAGMA busy_timeout=120000")
    return conn


# Map user-requested slugs to existing slugs if they already exist
SLUG_ALIASES = {
    "nai_dunia": "naidunia",
    "patrika": "rajasthan_patrika",
    "rajasthan_patrika": "rajasthan_patrika",
    "daily_thanthi": "daily_thanthi",
    "andhra_jyothy": "andhra_jyothy",
    "sakshi": "sakshi",
    "prajavani": "prajavani",
    "vijaya_karnataka": "vijaya_karnataka",
    "mathrubhumi": "mathrubhumi",
    "malayala_manorama": "malayala_manorama",
    "gujarat_samachar": "gujarat_samachar",
    "anandabazar": "anandabazar",
    "prabhat_khabar": "prabhat_khabar",
    "amar_ujala": "amar_ujala",
    "dainik_bhaskar": "dainik_bhaskar",
}


def ensure_outlet(conn, name, slug, lang, base_url, rss_url=None):
    slug = SLUG_ALIASES.get(slug, slug)
    for attempt in range(5):
        try:
            row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
            if row:
                oid = row[0]
                if rss_url:
                    try:
                        conn.execute("UPDATE outlets SET rss_url = ? WHERE outlet_id = ? AND rss_url IS NULL", (rss_url, oid))
                        conn.commit()
                    except sqlite3.OperationalError:
                        pass
                return oid
            cur = conn.execute(
                "INSERT INTO outlets (name, slug, type, language, base_url, rss_url) VALUES (?, ?, 'regional', ?, ?, ?)",
                (name, slug, lang, base_url, rss_url),
            )
            conn.commit()
            return cur.lastrowid
        except sqlite3.IntegrityError:
            row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
            return row[0] if row else None
        except sqlite3.OperationalError as e:
            if "locked" in str(e).lower() and attempt < 4:
                time.sleep(3)
            else:
                raise
    return None


def url_exists(conn, url):
    for attempt in range(3):
        try:
            return conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone() is not None
        except sqlite3.OperationalError:
            if attempt < 2:
                time.sleep(2)
            else:
                return False


def insert_article(conn, outlet_id, url, title, author, body_text, pub_date, lang, source_type="rss"):
    if not body_text or len(body_text) < MIN_BODY_LEN:
        return False
    if url_exists(conn, url):
        return False
    if not title or len(title.strip()) < 5:
        return False

    word_count = len(body_text.split())
    content_hash = hashlib.md5((url + (title or "")).encode()).hexdigest()
    now = datetime.now(timezone.utc).isoformat()

    for attempt in range(3):
        try:
            conn.execute(
                """INSERT OR IGNORE INTO articles
                   (canonical_url, content_hash, outlet_id, published_date, title, author,
                    article_type, body_text, source_type, language, word_count, is_complete,
                    collection_date)
                   VALUES (?, ?, ?, ?, ?, ?, 'news', ?, ?, ?, ?, 1, ?)""",
                (url, content_hash, outlet_id, pub_date, title, author,
                 body_text, source_type, lang, word_count, now),
            )
            conn.commit()
            return conn.total_changes > 0
        except sqlite3.IntegrityError:
            return False
        except sqlite3.OperationalError as e:
            if "locked" in str(e).lower() and attempt < 2:
                time.sleep(3)
            else:
                logger.debug(f"Insert error for {url}: {e}")
                return False
    return False


# ── Fetching ─────────────────────────────────────────────────────────────────
def fetch(session, url, timeout=15):
    try:
        resp = session.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code == 200:
            return resp.text
    except Exception:
        pass
    return None


def extract_article(html, url):
    try:
        body = trafilatura.extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url, favor_precision=True,
        )
        if not body or len(body) < MIN_BODY_LEN:
            return None
        meta = extract_metadata(html, default_url=url)
        return {
            "title": (meta.title or "").strip() or None,
            "author": (meta.author or "").strip() or None,
            "date": meta.date or None,
            "body": body,
        }
    except Exception:
        return None


# ── Scraping strategies ──────────────────────────────────────────────────────
def scrape_rss(session, conn, outlet_id, rss_url, lang, max_entries=MAX_RSS_ENTRIES):
    """Parse an RSS/Atom feed and extract articles."""
    new_count = 0
    try:
        feed = feedparser.parse(rss_url)
        if not feed.entries:
            return 0
        for entry in feed.entries[:max_entries]:
            url = entry.get("link", "")
            if not url or url_exists(conn, url):
                continue
            time.sleep(RATE_LIMIT)
            html = fetch(session, url)
            if not html:
                continue
            art = extract_article(html, url)
            if not art:
                continue
            # Use feed metadata if trafilatura missed it
            title = art["title"] or entry.get("title")
            pub_date = art["date"]
            if not pub_date and hasattr(entry, "published_parsed") and entry.published_parsed:
                try:
                    pub_date = datetime(*entry.published_parsed[:6]).date().isoformat()
                except Exception:
                    pass
            if insert_article(conn, outlet_id, url, title, art["author"],
                              art["body"], pub_date, lang, "rss"):
                new_count += 1
                if new_count % 10 == 0:
                    logger.info(f"    RSS +{new_count}")
    except Exception as e:
        logger.debug(f"RSS error ({rss_url}): {e}")
    return new_count


def scrape_section_page(session, conn, outlet_id, page_url, lang):
    """Crawl a section/category page, find article links, extract each."""
    new_count = 0
    try:
        html = fetch(session, page_url)
        if not html:
            return 0
        soup = BeautifulSoup(html, "lxml")
        base = page_url
        links = set()
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not href or href.startswith(("#", "javascript", "mailto", "tel")):
                continue
            if href.startswith("/"):
                href = urljoin(base, href)
            if not href.startswith("http"):
                continue
            if SKIP_PATTERNS.search(href):
                continue
            # Must look like an article (has date/path pattern, long enough)
            if len(href) < 30:
                continue
            links.add(href)

        for url in list(links)[:MAX_SECTION_LINKS]:
            if url_exists(conn, url):
                continue
            time.sleep(RATE_LIMIT)
            art_html = fetch(session, url)
            if not art_html:
                continue
            art = extract_article(art_html, url)
            if not art:
                continue
            if insert_article(conn, outlet_id, url, art["title"], art["author"],
                              art["body"], art["date"], lang, "direct_scrape"):
                new_count += 1
    except Exception as e:
        logger.debug(f"Section error ({page_url}): {e}")
    return new_count


def scrape_section_with_pagination(session, conn, outlet_id, base_url, lang, paginate=True):
    """Scrape a section page and optionally follow pagination."""
    total = scrape_section_page(session, conn, outlet_id, base_url, lang)
    if not paginate:
        return total
    # Try ?page=2, ?page=3, /page/2, etc.
    for p in range(2, MAX_PAGES_PER_SECTION + 1):
        for pattern in [f"{base_url}?page={p}", f"{base_url}page/{p}/"]:
            time.sleep(RATE_LIMIT)
            n = scrape_section_page(session, conn, outlet_id, pattern, lang)
            total += n
            if n == 0:
                break
    return total


def scrape_google_news(session, conn, outlet_id, query, lang, max_entries=50):
    """Scrape via Google News RSS."""
    new_count = 0
    try:
        rss_url = f"https://news.google.com/rss/search?q={query}&hl={lang}&gl=IN&ceid=IN:en"
        feed = feedparser.parse(rss_url)
        if not feed.entries:
            return 0
        for entry in feed.entries[:max_entries]:
            url = entry.get("link", "")
            if not url or url_exists(conn, url):
                continue
            time.sleep(RATE_LIMIT)
            # Follow redirect to get actual URL
            try:
                resp = session.get(url, timeout=10, allow_redirects=True)
                actual_url = resp.url
            except Exception:
                actual_url = url
            if not actual_url or url_exists(conn, actual_url):
                continue
            html = fetch(session, actual_url)
            if not html:
                continue
            art = extract_article(html, actual_url)
            if not art:
                continue
            if insert_article(conn, outlet_id, actual_url, art["title"], art["author"],
                              art["body"], art["date"], lang, "rss"):
                new_count += 1
    except Exception as e:
        logger.debug(f"GNews error ({query}): {e}")
    return new_count


# ── Outlet definitions ───────────────────────────────────────────────────────
OUTLETS = [
    # ── Hindi ────────────────────────────────────────────────────────────────
    {
        "name": "Dainik Bhaskar", "slug": "dainik_bhaskar", "lang": "hi",
        "base_url": "https://www.bhaskar.com",
        "rss_urls": [
            "https://www.bhaskar.com/rss/feed.xml",
            "https://www.bhaskar.com/rss/national.xml",
        ],
        "sections": [
            "https://www.bhaskar.com/national/",
            "https://www.bhaskar.com/rss/feed.xml",
        ],
        "gquery": "site:bhaskar.com",
    },
    {
        "name": "Dainik Jagran", "slug": "dainik_jagran", "lang": "hi",
        "base_url": "https://www.jagran.com",
        "rss_urls": [
            "https://www.jagran.com/rss/news.xml",
            "https://www.jagran.com/rss/national-news.xml",
            "https://www.jagran.com/rss/hindi-news.xml",
        ],
        "sections": [
            "https://www.jagran.com/news/national-news-hindi.html",
            "https://www.jagran.com/news/hindi-news.html",
            "https://www.jagran.com/news/uttar-pradesh.html",
            "https://www.jagran.com/news/madhya-pradesh.html",
        ],
        "gquery": "site:jagran.com",
    },
    {
        "name": "Amar Ujala", "slug": "amar_ujala", "lang": "hi",
        "base_url": "https://www.amarujala.com",
        "rss_urls": [
            "https://www.amarujala.com/rss/national",
        ],
        "sections": [
            "https://www.amarujala.com/national",
            "https://www.amarujala.com/uttar-pradesh",
            "https://www.amarujala.com/uttarakhand",
        ],
        "gquery": "site:amarujala.com",
    },
    {
        "name": "Navbharat Times", "slug": "navbharat_times", "lang": "hi",
        "base_url": "https://navbharattimes.indiatimes.com",
        "rss_urls": [
            "https://navbharattimes.indiatimes.com/rssfeeds/4719161.cms",
        ],
        "sections": [
            "https://navbharattimes.indiatimes.com/nation",
            "https://navbharattimes.indiatimes.com/state",
            "https://navbharattimes.indiatimes.com/city",
        ],
        "gquery": "site:navbharattimes.indiatimes.com",
    },
    {
        "name": "Nai Dunia", "slug": "nai_dunia", "lang": "hi",
        "base_url": "https://www.naidunia.com",
        "rss_urls": [],
        "sections": [
            "https://www.naidunia.com/national",
            "https://www.naidunia.com/state",
            "https://www.naidunia.com/",
        ],
        "gquery": "site:naidunia.com",
    },
    {
        "name": "Patrika", "slug": "patrika", "lang": "hi",
        "base_url": "https://www.patrika.com",
        "rss_urls": [
            "https://www.patrika.com/rss/patrika-news.xml",
        ],
        "sections": [
            "https://www.patrika.com/rajasthan-news/",
            "https://www.patrika.com/india-news/",
            "https://www.patrika.com/city-news/",
        ],
        "gquery": "site:patrika.com",
    },
    {
        "name": "Prabhat Khabar", "slug": "prabhat_khabar", "lang": "hi",
        "base_url": "https://www.prabhatkhabar.com",
        "rss_urls": [
            "https://www.prabhatkhabar.com/rss-feed",
        ],
        "sections": [
            "https://www.prabhatkhabar.com/national",
            "https://www.prabhatkhabar.com/state/jharkhand",
            "https://www.prabhatkhabar.com/state/bihar",
        ],
        "gquery": "site:prabhatkhabar.com",
    },
    {
        "name": "Rajasthan Patrika", "slug": "rajasthan_patrika", "lang": "hi",
        "base_url": "https://www.patrika.com",
        "rss_urls": [],
        "sections": [
            "https://www.patrika.com/rajasthan-news/",
            "https://www.patrika.com/india-news/",
        ],
        "gquery": "site:patrika.com rajasthan",
    },

    # ── Tamil ────────────────────────────────────────────────────────────────
    {
        "name": "Daily Thanthi", "slug": "daily_thanthi", "lang": "ta",
        "base_url": "https://www.dailythanthi.com",
        "rss_urls": [
            "https://www.dailythanthi.com/rss/news.xml",
            "https://www.dailythanthi.com/rss/tamilnadu.xml",
        ],
        "sections": [
            "https://www.dailythanthi.com/news",
            "https://www.dailythanthi.com/tamilnadu",
            "https://www.dailythanthi.com/international",
        ],
        "gquery": "site:dailythanthi.com",
    },
    {
        "name": "Dinamalar", "slug": "dinamalar", "lang": "ta",
        "base_url": "https://www.dinamalar.com",
        "rss_urls": [
            "https://www.dinamalar.com/rss/news_rss.xml",
        ],
        "sections": [
            "https://www.dinamalar.com/news",
            "https://www.dinamalar.com/tamilnadu",
            "https://www.dinamalar.com/india",
        ],
        "gquery": "site:dinamalar.com",
    },
    {
        "name": "Dinakaran", "slug": "dinakaran", "lang": "ta",
        "base_url": "https://www.dinakaran.com",
        "rss_urls": [
            "https://www.dinakaran.com/rss/news.xml",
        ],
        "sections": [
            "https://www.dinakaran.com/News/",
            "https://www.dinakaran.com/News/Tamilnadu/",
            "https://www.dinakaran.com/News/India/",
        ],
        "gquery": "site:dinakaran.com",
    },
    {
        "name": "Tamil Murasudu", "slug": "tamil_murasu", "lang": "ta",
        "base_url": "https://www.tamilmurasu.com",
        "rss_urls": [],
        "sections": [
            "https://www.tamilmurasu.com/",
            "https://www.tamilmurasu.com/news",
        ],
        "gquery": "site:tamilmurasu.com",
    },

    # ── Telugu ───────────────────────────────────────────────────────────────
    {
        "name": "Eenadu", "slug": "eenadu", "lang": "te",
        "base_url": "https://www.eenadu.net",
        "rss_urls": [
            "https://www.eenadu.net/rss/andhra-pradesh.xml",
            "https://www.eenadu.net/rss/telangana.xml",
        ],
        "sections": [
            "https://www.eenadu.net/telugu-news/andhra-pradesh",
            "https://www.eenadu.net/telugu-news/telangana",
            "https://www.eenadu.net/telugu-news/national",
        ],
        "gquery": "site:eenadu.net",
    },
    {
        "name": "Andhra Jyothy", "slug": "andhra_jyothy", "lang": "te",
        "base_url": "https://www.andhrajyothy.com",
        "rss_urls": [],
        "sections": [
            "https://www.andhrajyothy.com/latest-news",
            "https://www.andhrajyothy.com/andhra-pradesh",
            "https://www.andhrajyothy.com/telangana",
        ],
        "gquery": "site:andhrajyothy.com",
    },
    {
        "name": "Sakshi", "slug": "sakshi", "lang": "te",
        "base_url": "https://www.sakshi.com",
        "rss_urls": [
            "https://www.sakshi.com/rss/andhra-pradesh.xml",
        ],
        "sections": [
            "https://www.sakshi.com/news/andhra-pradesh",
            "https://www.sakshi.com/news/telangana",
            "https://www.sakshi.com/news/national",
        ],
        "gquery": "site:sakshi.com",
    },
    {
        "name": "Namasthe Telangana", "slug": "namasthe_telangana", "lang": "te",
        "base_url": "https://www.namasthetelangaana.com",
        "rss_urls": [],
        "sections": [
            "https://www.namasthetelangaana.com/",
            "https://www.namasthetelangaana.com/news",
            "https://www.namasthetelangaana.com/telangana",
        ],
        "gquery": "site:namasthetelangaana.com",
    },

    # ── Kannada ──────────────────────────────────────────────────────────────
    {
        "name": "Prajavani", "slug": "prajavani", "lang": "kn",
        "base_url": "https://www.prajavani.net",
        "rss_urls": [
            "https://www.prajavani.net/rss/karnataka",
        ],
        "sections": [
            "https://www.prajavani.net/karnataka",
            "https://www.prajavani.net/national",
            "https://www.prajavani.net/bengaluru",
        ],
        "gquery": "site:prajavani.net",
    },
    {
        "name": "Kannada Prabha", "slug": "kannada_prabha", "lang": "kn",
        "base_url": "https://www.kannadaprabha.com",
        "rss_urls": [
            "https://www.kannadaprabha.com/rss/karnataka.xml",
        ],
        "sections": [
            "https://www.kannadaprabha.com/karnataka",
            "https://www.kannadaprabha.com/national",
            "https://www.kannadaprabha.com/",
        ],
        "gquery": "site:kannadaprabha.com",
    },
    {
        "name": "Vijaya Karnataka", "slug": "vijaya_karnataka", "lang": "kn",
        "base_url": "https://www.vijaykarnataka.com",
        "rss_urls": [],
        "sections": [
            "https://www.vijaykarnataka.com/karnataka",
            "https://www.vijaykarnataka.com/national",
            "https://www.vijaykarnataka.com/",
        ],
        "gquery": "site:vijaykarnataka.com",
    },

    # ── Malayalam ────────────────────────────────────────────────────────────
    {
        "name": "Mathrubhumi", "slug": "mathrubhumi", "lang": "ml",
        "base_url": "https://www.mathrubhumi.com",
        "rss_urls": [
            "https://www.mathrubhumi.com/rss/news",
        ],
        "sections": [
            "https://www.mathrubhumi.com/news",
            "https://www.mathrubhumi.com/news/kerala",
            "https://www.mathrubhumi.com/news/india",
        ],
        "gquery": "site:mathrubhumi.com",
    },
    {
        "name": "Malayala Manorama", "slug": "malayala_manorama", "lang": "ml",
        "base_url": "https://www.manoramaonline.com",
        "rss_urls": [
            "https://www.manoramaonline.com/rss/news.xml",
        ],
        "sections": [
            "https://www.manoramaonline.com/news/latest-news.html",
            "https://www.manoramaonline.com/news/kerala.html",
            "https://www.manoramaonline.com/news/india.html",
        ],
        "gquery": "site:manoramaonline.com",
    },
    {
        "name": "Madhyamam", "slug": "madhyamam", "lang": "ml",
        "base_url": "https://www.madhyamam.com",
        "rss_urls": [],
        "sections": [
            "https://www.madhyamam.com/kerala",
            "https://www.madhyamam.com/national",
            "https://www.madhyamam.com/",
        ],
        "gquery": "site:madhyamam.com",
    },
    {
        "name": "Mangalam", "slug": "mangalam", "lang": "ml",
        "base_url": "https://www.mangalam.com",
        "rss_urls": [],
        "sections": [
            "https://www.mangalam.com/news",
            "https://www.mangalam.com/kerala",
            "https://www.mangalam.com/",
        ],
        "gquery": "site:mangalam.com",
    },

    # ── Marathi ──────────────────────────────────────────────────────────────
    {
        "name": "Lokmat", "slug": "lokmat", "lang": "mr",
        "base_url": "https://www.lokmat.com",
        "rss_urls": [
            "https://www.lokmat.com/rss/maharashtra.xml",
        ],
        "sections": [
            "https://www.lokmat.com/maharashtra",
            "https://www.lokmat.com/national",
            "https://www.lokmat.com/mumbai",
        ],
        "gquery": "site:lokmat.com",
    },
    {
        "name": "Maharashtra Times", "slug": "maharashtra_times", "lang": "mr",
        "base_url": "https://www.maharashtratimes.com",
        "rss_urls": [
            "https://www.maharashtratimes.com/rssfeeds/4719161.cms",
        ],
        "sections": [
            "https://www.maharashtratimes.com/maharashtra",
            "https://www.maharashtratimes.com/national",
            "https://www.maharashtratimes.com/mumbai",
        ],
        "gquery": "site:maharashtratimes.com",
    },
    {
        "name": "Loksatta", "slug": "loksatta", "lang": "mr",
        "base_url": "https://www.loksatta.com",
        "rss_urls": [],
        "sections": [
            "https://www.loksatta.com/maharashtra",
            "https://www.loksatta.com/national",
            "https://www.loksatta.com/mumbai",
        ],
        "gquery": "site:loksatta.com",
    },
    {
        "name": "Sakal", "slug": "sakal", "lang": "mr",
        "base_url": "https://www.sakal.com",
        "rss_urls": [],
        "sections": [
            "https://www.sakal.com/maharashtra",
            "https://www.sakal.com/national",
            "https://www.sakal.com/pune",
        ],
        "gquery": "site:sakal.com",
    },

    # ── Gujarati ─────────────────────────────────────────────────────────────
    {
        "name": "Gujarat Samachar", "slug": "gujarat_samachar", "lang": "gu",
        "base_url": "https://www.gujaratsamachar.com",
        "rss_urls": [],
        "sections": [
            "https://www.gujaratsamachar.com/national",
            "https://www.gujaratsamachar.com/state",
            "https://www.gujaratsamachar.com/",
        ],
        "gquery": "site:gujaratsamachar.com",
    },
    {
        "name": "Divya Bhaskar", "slug": "divya_bhaskar", "lang": "gu",
        "base_url": "https://www.divyabhaskar.co.in",
        "rss_urls": [
            "https://www.divyabhaskar.co.in/rss/gujarat.xml",
        ],
        "sections": [
            "https://www.divyabhaskar.co.in/gujarat",
            "https://www.divyabhaskar.co.in/national",
            "https://www.divyabhaskar.co.in/",
        ],
        "gquery": "site:divyabhaskar.co.in",
    },
    {
        "name": "Sandesh", "slug": "sandesh", "lang": "gu",
        "base_url": "https://www.sandesh.com",
        "rss_urls": [],
        "sections": [
            "https://www.sandesh.com/gujarat",
            "https://www.sandesh.com/national",
            "https://www.sandesh.com/",
        ],
        "gquery": "site:sandesh.com",
    },

    # ── Bengali ──────────────────────────────────────────────────────────────
    {
        "name": "Anandabazar Patrika", "slug": "anandabazar", "lang": "bn",
        "base_url": "https://www.anandabazar.com",
        "rss_urls": [],
        "sections": [
            "https://www.anandabazar.com/national",
            "https://www.anandabazar.com/state",
            "https://www.anandabazar.com/west-bengal",
        ],
        "gquery": "site:anandabazar.com",
    },
    {
        "name": "Ei Samay", "slug": "ei_samay", "lang": "bn",
        "base_url": "https://eisamay.com",
        "rss_urls": [
            "https://eisamay.com/rss/bengal-news.xml",
        ],
        "sections": [
            "https://eisamay.com/bengal-news",
            "https://eisamay.com/national-news",
            "https://eisamay.com/",
        ],
        "gquery": "site:eisamay.com",
    },
    {
        "name": "Sangbad Pratidin", "slug": "sangbad_pratidin", "lang": "bn",
        "base_url": "https://www.sangbadpratidin.in",
        "rss_urls": [],
        "sections": [
            "https://www.sangbadpratidin.in/national",
            "https://www.sangbadpratidin.in/state",
            "https://www.sangbadpratidin.in/",
        ],
        "gquery": "site:sangbadpratidin.in",
    },

    # ── Odia ─────────────────────────────────────────────────────────────────
    {
        "name": "Sambad", "slug": "sambad", "lang": "or",
        "base_url": "https://www.sambad.in",
        "rss_urls": [],
        "sections": [
            "https://www.sambad.in/state",
            "https://www.sambad.in/national",
            "https://www.sambad.in/",
        ],
        "gquery": "site:sambad.in",
    },
    {
        "name": "Dharitri", "slug": "dharitri", "lang": "or",
        "base_url": "https://www.dharitri.com",
        "rss_urls": [],
        "sections": [
            "https://www.dharitri.com/state",
            "https://www.dharitri.com/national",
            "https://www.dharitri.com/",
        ],
        "gquery": "site:dharitri.com",
    },
    {
        "name": "Samaja", "slug": "samaja", "lang": "or",
        "base_url": "https://www.thesamaja.com",
        "rss_urls": [],
        "sections": [
            "https://www.thesamaja.com/state",
            "https://www.thesamaja.com/national",
            "https://www.thesamaja.com/",
        ],
        "gquery": "site:thesamaja.com",
    },

    # ── Punjabi ──────────────────────────────────────────────────────────────
    {
        "name": "Ajit", "slug": "ajit", "lang": "pa",
        "base_url": "https://www.ajitjalandhar.com",
        "rss_urls": [],
        "sections": [
            "https://www.ajitjalandhar.com/punjab",
            "https://www.ajitjalandhar.com/national",
            "https://www.ajitjalandhar.com/",
        ],
        "gquery": "site:ajitjalandhar.com",
    },
    {
        "name": "Jagbani", "slug": "jagbani", "lang": "pa",
        "base_url": "https://www.jagbani.com",
        "rss_urls": [],
        "sections": [
            "https://www.jagbani.com/punjab",
            "https://www.jagbani.com/national",
            "https://www.jagbani.com/",
        ],
        "gquery": "site:jagbani.com",
    },
]


# ── Main ─────────────────────────────────────────────────────────────────────
def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0
    lang_stats = {}

    logger.info("=" * 70)
    logger.info(f"Starting regional deep scrape at {datetime.now(timezone.utc).isoformat()}")
    logger.info(f"Outlets to scrape: {len(OUTLETS)}")
    logger.info("=" * 70)

    for src in OUTLETS:
        name = src["name"]
        slug = src["slug"]
        lang = src["lang"]
        base_url = src["base_url"]

        outlet_id = ensure_outlet(conn, name, slug, lang, base_url,
                                  src["rss_urls"][0] if src["rss_urls"] else None)
        if not outlet_id:
            logger.warning(f"Could not get outlet_id for {name}")
            continue

        existing = conn.execute(
            "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)
        ).fetchone()[0]
        logger.info(f"\n{'─'*50}")
        logger.info(f"  {name} ({lang}) | outlet_id={outlet_id} | {existing} existing")

        src_new = 0

        # Strategy 1: RSS feeds
        for rss in src.get("rss_urls", []):
            n = scrape_rss(session, conn, outlet_id, rss, lang)
            src_new += n
            logger.info(f"    RSS ({rss.split('/')[-1]}): +{n}")
            time.sleep(RATE_LIMIT)

        # Strategy 2: Section pages
        for sec in src.get("sections", []):
            n = scrape_section_with_pagination(session, conn, outlet_id, sec, lang)
            src_new += n
            logger.info(f"    Section ({sec.split('/')[-2] if '/' in sec else 'root'}): +{n}")
            time.sleep(RATE_LIMIT)

        # Strategy 3: Google News (if section/rss yielded little)
        if src_new < 10:
            gq = src.get("gquery", "")
            if gq:
                n = scrape_google_news(session, conn, outlet_id, gq, lang)
                src_new += n
                logger.info(f"    Google News: +{n}")

        total_new += src_new
        lang_stats[lang] = lang_stats.get(lang, 0) + src_new
        logger.info(f"  >> {name} total: +{src_new}")

    # ── Final summary ────────────────────────────────────────────────────────
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    regional = conn.execute("""
        SELECT o.language, COUNT(*) FROM articles a
        JOIN outlets o ON a.outlet_id = o.outlet_id
        WHERE o.language != 'en'
        GROUP BY o.language ORDER BY COUNT(*) DESC
    """).fetchall()

    logger.info(f"\n{'='*70}")
    logger.info(f"DONE — New articles inserted: {total_new}")
    logger.info(f"Total articles in DB: {total}")
    logger.info(f"\nRegional articles by language:")
    for lang, cnt in regional:
        logger.info(f"  {lang}: {cnt}")
    logger.info(f"\nNew by language this run:")
    for lang, cnt in sorted(lang_stats.items(), key=lambda x: -x[1]):
        logger.info(f"  {lang}: +{cnt}")
    logger.info("=" * 70)

    conn.close()


if __name__ == "__main__":
    main()
