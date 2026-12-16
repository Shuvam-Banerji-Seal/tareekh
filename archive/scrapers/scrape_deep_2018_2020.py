"""Deep scraper for 2018-2020 Indian news articles.

Uses 4 strategies:
1. Google News RSS with site-specific queries for each outlet+year+quarter
2. Sitemap parsing filtered for 2018-2020 URLs
3. Section/archive pages with date-based pagination
4. RSS feed archives (Wayback Machine snapshots of RSS feeds)
"""

import sqlite3
import time
import logging
import re
import os
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from urllib.parse import quote, urljoin, urlparse
from hashlib import md5

import requests
import feedparser
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

LOG_DIR = "/home/shuvam/codes/indian_news/data/logs"
os.makedirs(LOG_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(f"{LOG_DIR}/deep_2018_2020.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2.0
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# outlet_id, domain, base_url
OUTLETS = [
    (1, "timesofindia.indiatimes.com", "https://timesofindia.indiatimes.com"),
    (2, "thehindu.com", "https://www.thehindu.com"),
    (3, "indianexpress.com", "https://indianexpress.com"),
    (4, "hindustantimes.com", "https://www.hindustantimes.com"),
    (5, "economictimes.indiatimes.com", "https://economictimes.indiatimes.com"),
    (7, "ndtv.com", "https://www.ndtv.com"),
    (8, "indiatoday.in", "https://www.indiatoday.in"),
    (9, "republicworld.com", "https://www.republicworld.com"),
    (13, "thewire.in", "https://thewire.in"),
    (14, "scroll.in", "https://scroll.in"),
    (15, "theprint.in", "https://theprint.in"),
    (16, "altnews.in", "https://www.altnews.in"),
    (18, "aninews.in", "https://www.aninews.in"),
    (19, "moneycontrol.com", "https://www.moneycontrol.com"),
    (20, "firstpost.com", "https://www.firstpost.com"),
    (21, "thequint.com", "https://www.thequint.com"),
    (42, "bhaskar.com", "https://www.bhaskar.com"),
    (113, "deccanherald.com", "https://deccanherald.com"),
    (116, "tribuneindia.com", "https://tribuneindia.com"),
    (133, "frontline.in", "https://frontline.in"),
    (138, "caravanmagazine.in", "https://caravanmagazine.in"),
    (141, "livemint.com", "https://www.livemint.com"),
    (176, "tribuneindia.com", "https://www.tribuneindia.com"),
    (188, "outlookindia.com", "https://outlookindia.com"),
]

YEARS = ["2018", "2019", "2020"]
QUARTERS = {
    "Q1": ("01-01", "03-31"),
    "Q2": ("04-01", "06-30"),
    "Q3": ("07-01", "09-30"),
    "Q4": ("10-01", "12-31"),
}

SITEMAP_PATHS = [
    "/sitemap.xml",
    "/sitemap_index.xml",
    "/news-sitemap.xml",
    "/sitemap-news.xml",
    "/post-sitemap.xml",
    "/sitemap-posts.xml",
    "/news-sitemap-index.xml",
    "/sitemap-news-index.xml",
]

SKIP_PATTERNS = [
    "/category/", "/tag/", "/author/", "/page/", "/search",
    "/about", "/contact", "/privacy", "/terms", "/disclaimer",
    "/advertise", "/careers", "/jobs", "/login", "/signup",
    "/subscribe", "/newsletter", "/rss", "/feed",
    "/wp-content/", "/wp-includes/", "/wp-admin/",
    "/static/", "/assets/", "/images/", "/css/", "/js/",
    "/video/", "/photo/", "/gallery/", "/podcast/",
]


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-64000")
    return conn


def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def fetch_url(session, url, timeout=15):
    try:
        resp = session.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code == 200:
            return resp
    except Exception:
        pass
    return None


def extract_article(session, url):
    """Fetch and extract article content with trafilatura."""
    time.sleep(RATE_LIMIT)
    resp = fetch_url(session, url, timeout=20)
    if not resp:
        return None

    html = resp.text
    body = trafilatura_extract(
        html, include_comments=False, include_tables=True,
        include_links=False, url=url
    )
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


def insert_article(conn, outlet_id, url, data, source_type="direct_scrape"):
    """Insert article into DB, returns True if inserted."""
    if url_exists(conn, url):
        return False

    pub_date = data.get("date")
    # Validate date is in range
    if pub_date:
        if not pub_date.startswith(("2018", "2019", "2020")):
            return False

    try:
        conn.execute("""
            INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, title, author, body_text, published_date,
             published_date_precision, article_type, source_type, language,
             word_count, is_complete, collection_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            url, outlet_id, data.get("title"), data.get("author"),
            data["body_text"], pub_date, "day", "news", source_type,
            "en", data.get("word_count"), 1, datetime.utcnow().isoformat(),
        ))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def resolve_google_url(session, gn_url):
    """Resolve Google News redirect to actual URL."""
    try:
        resp = session.get(gn_url, timeout=12, allow_redirects=True, stream=True)
        resp.close()
        final = resp.url
        if "news.google.com" in final:
            return None
        return final
    except Exception:
        return None


# ─── STRATEGY 1: Google News RSS ────────────────────────────────────────────

def scrape_google_news(session, conn):
    """Search Google News RSS for each outlet+year combination."""
    total_inserted = 0

    # General India news queries per year
    general_queries = []
    for year in YEARS:
        general_queries.extend([
            f"India politics {year}",
            f"India economy {year}",
            f"India Supreme Court {year}",
            f"BJP Congress {year}",
            f"India parliament {year}",
            f"India elections {year}",
            f"India policy {year}",
            f"India government {year}",
            f"India Modi {year}",
            f"India opposition {year}",
        ])

    # Outlet-specific queries
    outlet_queries = []
    for outlet_id, domain, base_url in OUTLETS:
        for year in YEARS:
            outlet_queries.append((outlet_id, domain, f"site:{domain} {year}"))
            # Additional targeted queries
            outlet_queries.append((outlet_id, domain, f"site:{domain} India {year}"))

    # Process general queries (no specific outlet)
    for query in general_queries:
        rss_url = f"https://news.google.com/rss/search?q={quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            time.sleep(RATE_LIMIT)
            feed = feedparser.parse(rss_url)
            if not feed.entries:
                continue

            for entry in feed.entries:
                link = entry.get("link", "")
                if not link:
                    continue

                actual_url = resolve_google_url(session, link)
                if not actual_url:
                    actual_url = link

                # Must be from a known outlet
                matched_outlet = None
                for oid, domain, _ in OUTLETS:
                    if domain in actual_url:
                        matched_outlet = oid
                        break
                if not matched_outlet:
                    continue

                if url_exists(conn, actual_url):
                    continue

                data = extract_article(session, actual_url)
                if not data:
                    continue

                if insert_article(conn, matched_outlet, actual_url, data, "rss"):
                    total_inserted += 1
                    if total_inserted % 10 == 0:
                        logger.info(f"  [Google General] +{total_inserted} inserted")

        except Exception as e:
            logger.debug(f"Google News error: {query}: {e}")

    # Process outlet-specific queries
    for outlet_id, domain, query in outlet_queries:
        rss_url = f"https://news.google.com/rss/search?q={quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            time.sleep(RATE_LIMIT)
            feed = feedparser.parse(rss_url)
            if not feed.entries:
                continue

            for entry in feed.entries:
                link = entry.get("link", "")
                if not link:
                    continue

                actual_url = resolve_google_url(session, link)
                if not actual_url:
                    actual_url = link

                if domain not in actual_url:
                    continue
                if url_exists(conn, actual_url):
                    continue

                data = extract_article(session, actual_url)
                if not data:
                    continue

                if insert_article(conn, outlet_id, actual_url, data, "rss"):
                    total_inserted += 1
                    if total_inserted % 10 == 0:
                        logger.info(f"  [Google Outlet] +{total_inserted} inserted")

        except Exception as e:
            logger.debug(f"Google News error: {query}: {e}")

    logger.info(f"  Google News RSS total: +{total_inserted}")
    return total_inserted


# ─── STRATEGY 2: Sitemap Parsing ────────────────────────────────────────────

def parse_sitemap_xml(xml_text):
    """Parse sitemap XML, return list of (type, url) tuples."""
    urls = []
    try:
        ns = {
            "sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
            "news": "http://www.google.com/schemas/sitemap-news/0.9",
        }
        root = ET.fromstring(xml_text)

        for sitemap in root.findall(".//sm:sitemap/sm:loc", ns):
            urls.append(("sitemap", sitemap.text.strip()))
        for sitemap in root.findall(".//sitemap/loc"):
            if sitemap.text:
                urls.append(("sitemap", sitemap.text.strip()))

        for url_elem in root.findall(".//sm:url/sm:loc", ns):
            loc = url_elem.text.strip() if url_elem.text else ""
            if loc:
                urls.append(("url", loc))

        for url_elem in root.findall(".//url/loc"):
            if url_elem.text:
                urls.append(("url", url_elem.text.strip()))

    except ET.ParseError:
        for match in re.finditer(r"<loc>\s*(https?://[^<]+)\s*</loc>", xml_text):
            url = match.group(1).strip()
            if "/sitemap" in url.lower():
                urls.append(("sitemap", url))
            else:
                urls.append(("url", url))

    return urls


def is_article_url(url):
    """Check if URL looks like an article."""
    url_lower = url.lower()
    for pattern in SKIP_PATTERNS:
        if pattern in url_lower:
            return False
    parts = url.split("/")
    if len(parts) < 5:
        return False
    path = "/".join(parts[3:])
    if len(path) < 10:
        return False
    return True


def has_2018_2020_date(url):
    """Check if URL contains 2018-2020 date indicators."""
    return bool(re.search(r"20(1[89]|20)", url))


def scrape_sitemaps(session, conn):
    """Parse sitemaps for 2018-2020 article URLs."""
    total_inserted = 0

    for outlet_id, domain, base_url in OUTLETS:
        article_urls = []

        # Try standard sitemap paths
        for path in SITEMAP_PATHS:
            sitemap_url = f"{base_url}{path}"
            resp = fetch_url(session, sitemap_url, timeout=10)
            if not resp or resp.status_code != 200:
                continue
            if len(resp.text) < 100:
                continue

            entries = parse_sitemap_xml(resp.text)
            for entry_type, entry_url in entries:
                if entry_type == "sitemap":
                    # Fetch sub-sitemap
                    sub_resp = fetch_url(session, entry_url, timeout=10)
                    if sub_resp and sub_resp.status_code == 200:
                        sub_entries = parse_sitemap_xml(sub_resp.text)
                        for st, su in sub_entries:
                            if st != "sitemap" and is_article_url(su) and has_2018_2020_date(su):
                                article_urls.append(su)
                elif entry_type == "url" and is_article_url(entry_url) and has_2018_2020_date(entry_url):
                    article_urls.append(entry_url)

        # Try year-specific sitemaps
        for year in YEARS:
            for tmpl in ["/sitemap-{y}.xml", "/news-sitemap-{y}.xml",
                         "/sitemap-news-{y}.xml", "/post-sitemap-{y}.xml",
                         "/sitemap-{y}-posts.xml"]:
                url = f"{base_url}{tmpl.format(y=year)}"
                resp = fetch_url(session, url, timeout=8)
                if resp and resp.status_code == 200 and len(resp.text) > 100:
                    entries = parse_sitemap_xml(resp.text)
                    for et, eu in entries:
                        if et == "sitemap":
                            sub_resp = fetch_url(session, eu, timeout=10)
                            if sub_resp and sub_resp.status_code == 200:
                                for st, su in parse_sitemap_xml(sub_resp.text):
                                    if st != "sitemap" and is_article_url(su):
                                        article_urls.append(su)
                        elif is_article_url(eu):
                            article_urls.append(eu)

        # Deduplicate
        article_urls = list(set(article_urls))
        outlet_inserted = 0

        for url in article_urls:
            if url_exists(conn, url):
                continue

            data = extract_article(session, url)
            if not data:
                continue

            if insert_article(conn, outlet_id, url, data, "direct_scrape"):
                outlet_inserted += 1
                total_inserted += 1

        if outlet_inserted > 0:
            logger.info(f"  Sitemap {domain}: +{outlet_inserted}")

    logger.info(f"  Sitemaps total: +{total_inserted}")
    return total_inserted


# ─── STRATEGY 3: Section/Archive Pages ──────────────────────────────────────

# Per-outlet section archive URL patterns
SECTION_CONFIGS = {
    1: {  # TOI
        "domain": "timesofindia.indiatimes.com",
        "sections": [
            "https://timesofindia.indiatimes.com/india",
            "https://timesofindia.indiatimes.com/world",
            "https://timesofindia.indiatimes.com/business",
            "https://timesofindia.indiatimes.com/opinion",
        ],
        "archive_pattern": "{base}/{year}/{month:02d}/{section}/",
        "page_pattern": "{base}/{section}/page/{page}",
    },
    2: {  # The Hindu
        "domain": "thehindu.com",
        "sections": [
            "https://www.thehindu.com/news/national/",
            "https://www.thehindu.com/news/international/",
            "https://www.thehindu.com/opinion/",
            "https://www.thehindu.com/business/",
        ],
        "archive_pattern": None,
        "page_pattern": "{base}?page={page}",
    },
    3: {  # Indian Express
        "domain": "indianexpress.com",
        "sections": [
            "https://indianexpress.com/section/india/",
            "https://indianexpress.com/section/world/",
            "https://indianexpress.com/section/opinion/",
            "https://indianexpress.com/section/explained/",
        ],
        "archive_pattern": None,
        "page_pattern": "{base}/page/{page}/",
    },
    4: {  # HT
        "domain": "hindustantimes.com",
        "sections": [
            "https://www.hindustantimes.com/india-news/",
            "https://www.hindustantimes.com/world-news/",
            "https://www.hindustantimes.com/opinion/",
        ],
        "archive_pattern": None,
        "page_pattern": "{base}/page-{page}",
    },
    7: {  # NDTV
        "domain": "ndtv.com",
        "sections": [
            "https://www.ndtv.com/india-news",
            "https://www.ndtv.com/world-news",
            "https://www.ndtv.com/business",
            "https://www.ndtv.com/opinion",
        ],
        "archive_pattern": None,
        "page_pattern": "{base}/page-{page}",
    },
    8: {  # India Today
        "domain": "indiatoday.in",
        "sections": [
            "https://www.indiatoday.in/india",
            "https://www.indiatoday.in/world",
            "https://www.indiatoday.in/business",
        ],
        "archive_pattern": None,
        "page_pattern": "{base}/page/{page}",
    },
    13: {  # The Wire
        "domain": "thewire.in",
        "sections": [
            "https://thewire.in/politics",
            "https://thewire.in/government",
            "https://thewire.in/india",
            "https://thewire.in/economy",
            "https://thewire.in/world",
            "https://thewire.in/science",
            "https://thewire.in/culture",
        ],
        "archive_pattern": "{base}/{section}/{year}/{month:02d}",
        "page_pattern": "{base}/{section}/page/{page}",
    },
    14: {  # Scroll
        "domain": "scroll.in",
        "sections": [
            "https://scroll.in/politics",
            "https://scroll.in/india",
            "https://scroll.in/world",
            "https://scroll.in/business-and-economy",
            "https://scroll.in/culture",
        ],
        "archive_pattern": None,
        "page_pattern": "{base}/page/{page}",
    },
    15: {  # The Print
        "domain": "theprint.in",
        "sections": [
            "https://theprint.in/national/",
            "https://theprint.in/politics/",
            "https://theprint.in/opinion/",
            "https://theprint.in/economy/",
            "https://theprint.in/explained/",
        ],
        "archive_pattern": None,
        "page_pattern": "{base}page/{page}/",
    },
    16: {  # Alt News
        "domain": "altnews.in",
        "sections": [
            "https://www.altnews.in/fact-check/",
            "https://www.altnews.in/analysis/",
        ],
        "archive_pattern": None,
        "page_pattern": "{base}page/{page}/",
    },
    20: {  # Firstpost
        "domain": "firstpost.com",
        "sections": [
            "https://www.firstpost.com/india",
            "https://www.firstpost.com/world",
            "https://www.firstpost.com/politics",
            "https://www.firstpost.com/business",
        ],
        "archive_pattern": None,
        "page_pattern": "{base}/page/{page}",
    },
    21: {  # The Quint
        "domain": "thequint.com",
        "sections": [
            "https://www.thequint.com/news/india",
            "https://www.thequint.com/news/politics",
            "https://www.thequint.com/news/world",
        ],
        "archive_pattern": None,
        "page_pattern": "{base}/page/{page}",
    },
    113: {  # Deccan Herald
        "domain": "deccanherald.com",
        "sections": [
            "https://deccanherald.com/india",
            "https://deccanherald.com/world",
            "https://deccanherald.com/opinion",
        ],
        "archive_pattern": None,
        "page_pattern": "{base}/page/{page}",
    },
    141: {  # Livemint
        "domain": "livemint.com",
        "sections": [
            "https://www.livemint.com/news/india",
            "https://www.livemint.com/news/world",
            "https://www.livemint.com/opinion",
        ],
        "archive_pattern": None,
        "page_pattern": "{base}/page/{page}",
    },
    188: {  # Outlook
        "domain": "outlookindia.com",
        "sections": [
            "https://outlookindia.com/national",
            "https://outlookindia.com/world",
            "https://outlookindia.com/business",
        ],
        "archive_pattern": None,
        "page_pattern": "{base}/page/{page}",
    },
}


def scrape_section_archives(session, conn):
    """Scrape article links from section/archive pages."""
    total_inserted = 0

    for outlet_id, config in SECTION_CONFIGS.items():
        domain = config["domain"]
        outlet_inserted = 0

        for section_url in config["sections"]:
            section_slug = section_url.rstrip("/").split("/")[-1]

            # Try date-based archive pages if available
            if config.get("archive_pattern"):
                for year in YEARS:
                    for month in range(1, 13):
                        archive_url = config["archive_pattern"].format(
                            base=f"https://{domain}",
                            section=section_slug,
                            year=year,
                            month=month,
                        )
                        try:
                            time.sleep(RATE_LIMIT)
                            resp = session.get(archive_url, timeout=12, allow_redirects=True)
                            if resp.status_code != 200:
                                continue

                            soup = BeautifulSoup(resp.text, "lxml")
                            links = extract_article_links(soup, f"https://{domain}")

                            for link in links[:30]:
                                if url_exists(conn, link):
                                    continue
                                data = extract_article(session, link)
                                if not data:
                                    continue
                                if insert_article(conn, outlet_id, link, data, "direct_scrape"):
                                    outlet_inserted += 1
                                    total_inserted += 1

                        except Exception as e:
                            logger.debug(f"Archive error {archive_url}: {e}")

            # Try paginated section pages
            for page in range(1, 30):
                if config.get("page_pattern"):
                    page_url = config["page_pattern"].format(
                        base=section_url,
                        page=page,
                    )
                else:
                    page_url = f"{section_url}page/{page}/" if page > 1 else section_url

                try:
                    time.sleep(RATE_LIMIT)
                    resp = session.get(page_url, timeout=12, allow_redirects=True)
                    if resp.status_code != 200:
                        break

                    soup = BeautifulSoup(resp.text, "lxml")
                    links = extract_article_links(soup, f"https://{domain}")

                    found_any = False
                    for link in links[:40]:
                        if url_exists(conn, link):
                            continue
                        data = extract_article(session, link)
                        if not data:
                            continue
                        # Check date
                        pub_date = data.get("date", "")
                        if pub_date and not pub_date.startswith(("2018", "2019", "2020")):
                            continue
                        if insert_article(conn, outlet_id, link, data, "direct_scrape"):
                            outlet_inserted += 1
                            total_inserted += 1
                            found_any = True

                    if not found_any and page > 5:
                        break

                except Exception as e:
                    logger.debug(f"Section page error {page_url}: {e}")
                    break

        if outlet_inserted > 0:
            logger.info(f"  Sections {domain}: +{outlet_inserted}")

    logger.info(f"  Section archives total: +{total_inserted}")
    return total_inserted


def extract_article_links(soup, base_domain):
    """Extract article-like links from a page."""
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href.startswith("http"):
            href = urljoin(base_domain, href)
        if base_domain not in href:
            continue
        if len(href) < 40:
            continue
        if any(p in href.lower() for p in SKIP_PATTERNS):
            continue
        if href not in links:
            links.append(href)
    return links


# ─── STRATEGY 4: Wayback Machine RSS Archives ───────────────────────────────

def scrape_wayback_rss(session, conn):
    """Use Wayback Machine to get historical RSS feed snapshots."""
    total_inserted = 0

    rss_feeds = {
        2: "https://www.thehindu.com/feeder/default.rss",
        3: "https://indianexpress.com/feed/",
        4: "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml",
        7: "https://feeds.feedburner.com/ndtvnews-top-stories",
        13: "https://thewire.in/feed",
        14: "https://scroll.in/feed",
        15: "https://theprint.in/feed/",
        16: "https://www.altnews.in/feed/",
        8: "https://www.indiatoday.in/rss/home",
    }

    for outlet_id, rss_url in rss_feeds.items():
        outlet_inserted = 0

        for year in YEARS:
            # Query Wayback Machine CDX API for snapshots
            cdx_url = (
                f"https://web.archive.org/cdx/search/cdx?"
                f"url={rss_url}&output=json&from={year}0101&to={year}1231"
                f"&limit=20&filter=statuscode:200"
            )
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(cdx_url, timeout=15)
                if resp.status_code != 200:
                    continue

                snapshots = resp.json()
                if len(snapshots) < 2:
                    continue

                # Skip header row
                for snapshot in snapshots[1:]:
                    timestamp = snapshot[1]
                    original_url = snapshot[2]
                    wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"

                    time.sleep(RATE_LIMIT)
                    rss_resp = session.get(wayback_url, timeout=20)
                    if rss_resp.status_code != 200:
                        continue

                    feed = feedparser.parse(rss_resp.text)
                    for entry in feed.entries:
                        link = entry.get("link", "")
                        if not link:
                            continue

                        if url_exists(conn, link):
                            continue

                        data = extract_article(session, link)
                        if not data:
                            continue

                        if insert_article(conn, outlet_id, link, data, "wayback"):
                            outlet_inserted += 1
                            total_inserted += 1

            except Exception as e:
                logger.debug(f"Wayback RSS error {rss_url} {year}: {e}")

        if outlet_inserted > 0:
            logger.info(f"  Wayback RSS outlet {outlet_id}: +{outlet_inserted}")

    logger.info(f"  Wayback RSS total: +{total_inserted}")
    return total_inserted


# ─── Main ───────────────────────────────────────────────────────────────────

def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    # Initial counts
    c2018 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2018%'").fetchone()[0]
    c2019 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2019%'").fetchone()[0]
    c2020 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2020%'").fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]

    logger.info("=" * 70)
    logger.info("DEEP SCRAPER 2018-2020 starting")
    logger.info(f"  2018: {c2018}, 2019: {c2019}, 2020: {c2020}")
    logger.info(f"  Total: {total}")
    logger.info("=" * 70)

    grand_total = 0

    # Strategy 1: Google News RSS
    logger.info("\n── Strategy 1: Google News RSS ──")
    try:
        n = scrape_google_news(session, conn)
        grand_total += n
        logger.info(f"  Google News done: +{n}")
    except Exception as e:
        logger.error(f"  Google News failed: {e}")

    # Strategy 2: Sitemap Parsing
    logger.info("\n── Strategy 2: Sitemap Parsing ──")
    try:
        n = scrape_sitemaps(session, conn)
        grand_total += n
        logger.info(f"  Sitemaps done: +{n}")
    except Exception as e:
        logger.error(f"  Sitemaps failed: {e}")

    # Strategy 3: Section/Archive Pages
    logger.info("\n── Strategy 3: Section/Archive Pages ──")
    try:
        n = scrape_section_archives(session, conn)
        grand_total += n
        logger.info(f"  Sections done: +{n}")
    except Exception as e:
        logger.error(f"  Sections failed: {e}")

    # Strategy 4: Wayback Machine RSS
    logger.info("\n── Strategy 4: Wayback Machine RSS ──")
    try:
        n = scrape_wayback_rss(session, conn)
        grand_total += n
        logger.info(f"  Wayback done: +{n}")
    except Exception as e:
        logger.error(f"  Wayback failed: {e}")

    # Final stats
    c2018 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2018%'").fetchone()[0]
    c2019 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2019%'").fetchone()[0]
    c2020 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2020%'").fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]

    logger.info("\n" + "=" * 70)
    logger.info("SCRAPER COMPLETE")
    logger.info(f"  New articles inserted: {grand_total}")
    logger.info(f"  2018: {c2018}, 2019: {c2019}, 2020: {c2020}")
    logger.info(f"  Total in DB: {total}")
    logger.info("=" * 70)

    conn.close()


if __name__ == "__main__":
    main()
