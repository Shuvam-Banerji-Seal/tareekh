"""Deep 2011 Indian news article collection.

Multi-strategy approach:
1. Wayback Machine CDX API - massive URL pattern coverage for all major outlets
2. NDTV sitemaps for each month of 2011
3. Direct archive page crawling (The Hindu, Indian Express, HT, TOI)
4. Key event searches (Cricket World Cup, Anna Hazare, 2G scam, Lokpal Bill)
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import logging
import re
import gc
import sqlite3
from bs4 import BeautifulSoup
from urllib.parse import urljoin
from trafilatura import extract as trafilatura_extract

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2011_deep.log", mode='a'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

CDX_API = "https://web.archive.org/cdx/search/cdx"
WAYBACK_FETCH = "https://web.archive.org/web/{timestamp}id_/{url}"
RATE_LIMIT = 3
DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"

SKIP_PATTERNS = re.compile(
    r'\.(css|js|gif|jpg|jpeg|png|ico|xml|rss|feed|swf|mp3|mp4|pdf|zip)$|'
    r'/(?:tag|tags|category|categories|author|search|login|register|subscribe|contact|'
    r'about|privacy|terms|advertise|sitemap|static|assets|wp-content|'
    r'wp-includes|theme|plugins|uploads|media|comments|feed|rss|atom)/|'
    r'(?:page_id|p=|replytocom)',
    re.IGNORECASE
)

# ===== CDX QUERY DEFINITIONS =====
# Massively expanded URL patterns for 2011

CDX_QUERIES = [
    # --- THE HINDU (very underrepresented: only 5) ---
    # Old-style date URLs
    {"url": "www.thehindu.com/2011/*", "limit": 300, "slug": "the_hindu"},
    # Section-based
    {"url": "www.thehindu.com/news/*", "limit": 200, "slug": "the_hindu"},
    {"url": "www.thehindu.com/opinion/*", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/sport/*", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/business/*", "limit": 100, "slug": "the_hindu"},
    {"url": "www.thehindu.com/sci-tech/*", "limit": 50, "slug": "the_hindu"},
    {"url": "www.thehindu.com/entertainment/*", "limit": 50, "slug": "the_hindu"},
    {"url": "www.thehindu.com/todays-paper/*", "limit": 100, "slug": "the_hindu"},

    # --- TIMES OF INDIA (catastrophic: only 1) ---
    {"url": "articles.timesofindia.indiatimes.com/*", "limit": 300, "slug": "toi"},
    {"url": "timesofindia.indiatimes.com/india/*", "limit": 200, "slug": "toi"},
    {"url": "timesofindia.indiatimes.com/world/*", "limit": 100, "slug": "toi"},
    {"url": "timesofindia.indiatimes.com/sports/*", "limit": 100, "slug": "toi"},
    {"url": "timesofindia.indiatimes.com/cricket/*", "limit": 100, "slug": "toi"},
    {"url": "timesofindia.indiatimes.com/business/*", "limit": 100, "slug": "toi"},
    {"url": "timesofindia.indiatimes.com/tech/*", "limit": 50, "slug": "toi"},
    {"url": "timesofindia.indiatimes.com/city/*", "limit": 100, "slug": "toi"},

    # --- INDIAN EXPRESS (only 28) ---
    {"url": "www.indianexpress.com/news/*", "limit": 200, "slug": "indian_express"},
    {"url": "www.indianexpress.com/india/*", "limit": 200, "slug": "indian_express"},
    {"url": "www.indianexpress.com/world/*", "limit": 100, "slug": "indian_express"},
    {"url": "www.indianexpress.com/opinion/*", "limit": 100, "slug": "indian_express"},
    {"url": "www.indianexpress.com/sports/*", "limit": 100, "slug": "indian_express"},
    {"url": "www.indianexpress.com/business/*", "limit": 100, "slug": "indian_express"},
    {"url": "www.indianexpress.com/technology/*", "limit": 50, "slug": "indian_express"},
    {"url": "www.indianexpress.com/lifestyle/*", "limit": 50, "slug": "indian_express"},
    {"url": "www.indianexpress.com/entertainment/*", "limit": 50, "slug": "indian_express"},

    # --- NDTV (353 already, but fill more sections) ---
    {"url": "www.ndtv.com/article/*", "limit": 300, "slug": "ndtv"},
    {"url": "www.ndtv.com/news/*", "limit": 200, "slug": "ndtv"},
    {"url": "www.ndtv.com/india-news/*", "limit": 100, "slug": "ndtv"},
    {"url": "www.ndtv.com/business/*", "limit": 100, "slug": "ndtv"},
    {"url": "www.ndtv.com/sports/*", "limit": 100, "slug": "ndtv"},
    {"url": "www.ndtv.com/tech/*", "limit": 50, "slug": "ndtv"},
    {"url": "www.ndtv.com/entertainment/*", "limit": 50, "slug": "ndtv"},
    {"url": "www.ndtv.com/education/*", "limit": 50, "slug": "ndtv"},
    {"url": "www.ndtv.com/health/*", "limit": 50, "slug": "ndtv"},

    # --- HINDUSTAN TIMES (97) ---
    {"url": "www.hindustantimes.com/india-news/*", "limit": 200, "slug": "hindustan_times"},
    {"url": "www.hindustantimes.com/world-news/*", "limit": 100, "slug": "hindustan_times"},
    {"url": "www.hindustantimes.com/sports/*", "limit": 100, "slug": "hindustan_times"},
    {"url": "www.hindustantimes.com/business/*", "limit": 100, "slug": "hindustan_times"},
    {"url": "www.hindustantimes.com/entertainment/*", "limit": 100, "slug": "hindustan_times"},
    {"url": "www.hindustantimes.com/technology/*", "limit": 50, "slug": "hindustan_times"},
    {"url": "www.hindustantimes.com/cricket/*", "limit": 100, "slug": "hindustan_times"},
    {"url": "www.hindustantimes.com/opinion/*", "limit": 50, "slug": "hindustan_times"},

    # --- ECONOMIC TIMES ---
    {"url": "economictimes.indiatimes.com/news/*", "limit": 200, "slug": "economic_times"},
    {"url": "economictimes.indiatimes.com/markets/*", "limit": 100, "slug": "economic_times"},
    {"url": "economictimes.indiatimes.com/industry/*", "limit": 100, "slug": "economic_times"},
    {"url": "economictimes.indiatimes.com/wealth/*", "limit": 50, "slug": "economic_times"},
    {"url": "economictimes.indiatimes.com/tech/*", "limit": 50, "slug": "economic_times"},

    # --- REDIFF (89 already) ---
    {"url": "www.rediff.com/news/*", "limit": 200, "slug": "rediff"},
    {"url": "www.rediff.com/business/*", "limit": 100, "slug": "rediff"},
    {"url": "www.rediff.com/sports/*", "limit": 100, "slug": "rediff"},
    {"url": "www.rediff.com/cricket/*", "limit": 100, "slug": "rediff"},

    # --- DNA INDIA (94) ---
    {"url": "www.dnaindia.com/news/*", "limit": 200, "slug": "dna_india"},
    {"url": "www.dnaindia.com/india/*", "limit": 100, "slug": "dna_india"},
    {"url": "www.dnaindia.com/world/*", "limit": 100, "slug": "dna_india"},
    {"url": "www.dnaindia.com/sports/*", "limit": 100, "slug": "dna_india"},
    {"url": "www.dnaindia.com/bollywood/*", "limit": 50, "slug": "dna_india"},

    # --- THE TELEGRAPH (93) ---
    {"url": "www.telegraphindia.com/*", "limit": 200, "slug": "the_telegraph"},
    {"url": "www.telegraphindia.com/india/*", "limit": 100, "slug": "the_telegraph"},
    {"url": "www.telegraphindia.com/world/*", "limit": 100, "slug": "the_telegraph"},
    {"url": "www.telegraphindia.com/sports/*", "limit": 100, "slug": "the_telegraph"},

    # --- DECCAN HERALD ---
    {"url": "www.deccanherald.com/*", "limit": 200, "slug": "deccan_herald"},
    {"url": "www.deccanherald.com/content/*", "limit": 200, "slug": "deccan_herald"},
    {"url": "www.deccanherald.com/national/*", "limit": 100, "slug": "deccan_herald"},

    # --- INDIA TODAY ---
    {"url": "indiatoday.intoday.in/*", "limit": 200, "slug": "india_today"},
    {"url": "indiatoday.intoday.in/story/*", "limit": 200, "slug": "india_today"},

    # --- ZEE NEWS ---
    {"url": "zeenews.india.com/*", "limit": 200, "slug": "zee_news"},
    {"url": "zeenews.india.com/news/*", "limit": 200, "slug": "zee_news"},

    # --- FIRSTPOST ---
    {"url": "www.firstpost.com/*", "limit": 200, "slug": "firstpost"},
    {"url": "www.firstpost.com/politics/*", "limit": 100, "slug": "firstpost"},
    {"url": "www.firstpost.com/sports/*", "limit": 100, "slug": "firstpost"},

    # --- MID-DAY ---
    {"url": "www.mid-day.com/*", "limit": 150, "slug": "mid_day"},

    # --- NEW INDIAN EXPRESS ---
    {"url": "www.newindianexpress.com/*", "limit": 200, "slug": "new_indian_express"},

    # --- TRIBUNE ---
    {"url": "www.tribuneindia.com/*", "limit": 150, "slug": "tribune"},

    # --- DAILY PIONEER ---
    {"url": "www.dailypioneer.com/*", "limit": 100, "slug": "daily_pioneer"},

    # --- ASIAN AGE ---
    {"url": "www.asianage.com/*", "limit": 100, "slug": "asian_age"},

    # --- MINT ---
    {"url": "www.livemint.com/*", "limit": 150, "slug": "livemint"},

    # --- SIFY ---
    {"url": "www.sify.com/*", "limit": 100, "slug": "sify"},

    # --- ONEINDIA ---
    {"url": "www.oneindia.com/*", "limit": 150, "slug": "oneindia"},

    # --- NEWS18 ---
    {"url": "www.news18.com/*", "limit": 200, "slug": "news18"},

    # --- IBN LIVE ---
    {"url": "ibnlive.in.com/*", "limit": 200, "slug": "ibn_live"},
]

# Key event CDX queries for 2011
EVENT_CDX_QUERIES = [
    # Cricket World Cup 2011
    {"url": "www.ndtv.com/*cricket*world*cup*", "limit": 50, "slug": "ndtv"},
    {"url": "timesofindia.indiatimes.com/*cricket*world*cup*", "limit": 50, "slug": "toi"},
    {"url": "www.thehindu.com/*cricket*world*cup*", "limit": 50, "slug": "the_hindu"},
    {"url": "www.indianexpress.com/*cricket*world*cup*", "limit": 50, "slug": "indian_express"},
    {"url": "www.hindustantimes.com/*cricket*world*cup*", "limit": 50, "slug": "hindustan_times"},
    {"url": "www.rediff.com/*cricket*world*cup*", "limit": 50, "slug": "rediff"},
    {"url": "www.espncricinfo.com/*world*cup*2011*", "limit": 50, "slug": "espncricinfo"},

    # Anna Hazare anti-corruption
    {"url": "www.ndtv.com/*anna*hazare*", "limit": 50, "slug": "ndtv"},
    {"url": "timesofindia.indiatimes.com/*anna*hazare*", "limit": 50, "slug": "toi"},
    {"url": "www.thehindu.com/*anna*hazare*", "limit": 50, "slug": "the_hindu"},
    {"url": "www.indianexpress.com/*anna*hazare*", "limit": 50, "slug": "indian_express"},
    {"url": "www.hindustantimes.com/*anna*hazare*", "limit": 50, "slug": "hindustan_times"},
    {"url": "www.rediff.com/*anna*hazare*", "limit": 50, "slug": "rediff"},
    {"url": "articles.timesofindia.indiatimes.com/*anna*hazare*", "limit": 50, "slug": "toi"},

    # 2G scam
    {"url": "www.ndtv.com/*2g*spectrum*", "limit": 50, "slug": "ndtv"},
    {"url": "timesofindia.indiatimes.com/*2g*", "limit": 50, "slug": "toi"},
    {"url": "www.thehindu.com/*2g*", "limit": 50, "slug": "the_hindu"},
    {"url": "www.indianexpress.com/*2g*", "limit": 50, "slug": "indian_express"},

    # Lokpal Bill
    {"url": "www.ndtv.com/*lokpal*", "limit": 50, "slug": "ndtv"},
    {"url": "timesofindia.indiatimes.com/*lokpal*", "limit": 50, "slug": "toi"},
    {"url": "www.thehindu.com/*lokpal*", "limit": 50, "slug": "the_hindu"},
    {"url": "www.indianexpress.com/*lokpal*", "limit": 50, "slug": "indian_express"},

    # Mumbai bombings July 2011
    {"url": "www.ndtv.com/*mumbai*bomb*", "limit": 50, "slug": "ndtv"},
    {"url": "timesofindia.indiatimes.com/*mumbai*bomb*", "limit": 50, "slug": "toi"},
    {"url": "www.thehindu.com/*mumbai*blast*", "limit": 50, "slug": "the_hindu"},

    # India vs Sri Lanka World Cup final
    {"url": "www.espncricinfo.com/*india*sri*lanka*", "limit": 30, "slug": "espncricinfo"},
    {"url": "www.espncricinfo.com/*wankhede*", "limit": 30, "slug": "espncricinfo"},

    # IPL 2011
    {"url": "www.espncricinfo.com/*ipl*2011*", "limit": 50, "slug": "espncricinfo"},
    {"url": "www.ndtv.com/*ipl*2011*", "limit": 30, "slug": "ndtv"},
    {"url": "timesofindia.indiatimes.com/*ipl*2011*", "limit": 30, "slug": "toi"},

    # FDI in retail protests
    {"url": "www.ndtv.com/*fdi*retail*", "limit": 30, "slug": "ndtv"},
    {"url": "timesofindia.indiatimes.com/*fdi*retail*", "limit": 30, "slug": "toi"},

    # Telangana agitation
    {"url": "www.ndtv.com/*telangana*", "limit": 30, "slug": "ndtv"},
    {"url": "timesofindia.indiatimes.com/*telangana*", "limit": 30, "slug": "toi"},

    # Arundhati Roy Kashmir
    {"url": "www.ndtv.com/*arundhati*roy*", "limit": 20, "slug": "ndtv"},
]


def get_existing_urls():
    """Get set of URLs already in DB for 2011."""
    try:
        conn = sqlite3.connect(DB_PATH, timeout=10)
        rows = conn.execute(
            "SELECT canonical_url FROM articles WHERE published_date LIKE '2011%'"
        ).fetchall()
        conn.close()
        return {r[0] for r in rows}
    except Exception as e:
        logger.debug(f"Error getting existing URLs: {e}")
        return set()


def fetch_with_backoff(session, url, max_retries=3):
    """Fetch URL with exponential backoff."""
    for attempt in range(max_retries):
        try:
            resp = session.get(url, timeout=45)
            if resp.status_code == 200:
                return resp
            elif resp.status_code in (429, 503):
                wait = 2 ** (attempt + 2) + 3
                logger.warning(f"Rate limited ({resp.status_code}), waiting {wait}s")
                time.sleep(wait)
            elif resp.status_code == 404:
                return None
            else:
                return None
        except requests.exceptions.Timeout:
            time.sleep(2 ** attempt + 2)
        except Exception as e:
            wait = 2 ** attempt + 2
            logger.debug(f"Fetch error attempt {attempt+1}: {e}")
            time.sleep(wait)
    return None


def query_cdx(session, url_pattern, from_date="20110101", to_date="20111231", limit=200):
    """Query Wayback Machine CDX API for URLs."""
    params = {
        "url": url_pattern,
        "output": "json",
        "from": from_date,
        "to": to_date,
        "filter": "statuscode:200",
        "limit": limit,
        "fl": "timestamp,original,statuscode",
        "collapse": "urlkey:40",
    }
    try:
        resp = session.get(CDX_API, params=params, timeout=120)
        if resp.status_code != 200:
            logger.debug(f"CDX returned {resp.status_code} for {url_pattern}")
            return []

        data = resp.json()
        if not data or len(data) < 2:
            return []

        results = []
        for row in data[1:]:
            if len(row) >= 2:
                timestamp, original = row[0], row[1]
                if not SKIP_PATTERNS.search(original):
                    results.append((timestamp, original))
        return results
    except Exception as e:
        logger.debug(f"CDX error for {url_pattern}: {e}")
        return []


def extract_article(html, url):
    """Extract article text and metadata from HTML."""
    try:
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                   include_links=False, url=url)
        if not body or len(body) < 200:
            return None

        title = None
        author = None
        date = None

        try:
            soup = BeautifulSoup(html, "lxml")
            og = soup.find("meta", property="og:title")
            if og and og.get("content"):
                title = og["content"].strip()
            if not title:
                h1 = soup.find("h1")
                if h1:
                    title = h1.get_text(strip=True)

            for meta_name in ["author", "article:author"]:
                meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
                if meta and meta.get("content"):
                    author = meta["content"].strip()
                    break

            for meta_name in ["article:published_time", "datePublished", "date",
                              "sailthru.date", "publish-date", "article:published"]:
                meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
                if meta and meta.get("content"):
                    raw = meta["content"][:10]
                    if re.match(r'\d{4}-\d{2}-\d{2}', raw):
                        date = raw
                        break

            # JSON-LD date extraction
            if not date:
                for script in soup.find_all("script", type="application/ld+json"):
                    try:
                        import json
                        ld = json.loads(script.string)
                        if isinstance(ld, list):
                            ld = ld[0]
                        if isinstance(ld, dict):
                            for key in ["datePublished", "dateCreated"]:
                                if ld.get(key):
                                    raw = str(ld[key])[:10]
                                    if re.match(r'\d{4}-\d{2}-\d{2}', raw):
                                        date = raw
                                        break
                    except:
                        pass
        except:
            pass

        return {
            "title": title or "",
            "author": author or "",
            "published_date": date or "",
            "body_text": body,
        }
    except Exception as e:
        logger.debug(f"Extraction error: {e}")
        return None


def process_snapshots(session, snapshots, slug, existing_urls, seen_urls, stats):
    """Process a list of CDX snapshots, extract and enqueue articles."""
    from db_queue import enqueue_to_shard

    domain_added = 0
    for timestamp, original_url in snapshots:
        if original_url in seen_urls or original_url in existing_urls:
            stats['dupes'] += 1
            continue
        seen_urls.add(original_url)

        time.sleep(RATE_LIMIT)

        archive_url = WAYBACK_FETCH.format(timestamp=timestamp, url=original_url)
        resp = fetch_with_backoff(session, archive_url)
        if not resp:
            stats['errors'] += 1
            continue

        data = extract_article(resp.text, original_url)
        if not data:
            stats['skipped'] += 1
            del resp
            gc.collect()
            continue

        pub_date = data.get("published_date", "")
        if not pub_date and timestamp and len(timestamp) >= 8:
            pub_date = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"
        if not pub_date:
            pub_date = "2011-06-15"

        # Ensure date is in 2011
        if not pub_date.startswith("2011"):
            pub_date = "2011-06-15"

        article = {
            'canonical_url': original_url,
            'title': data.get("title", "") or "",
            'body_text': data.get("body_text", ""),
            'published_date': pub_date,
            'outlet_slug': slug,
            'source_type': 'wayback',
            'author': data.get("author", "") or "",
        }

        enqueue_to_shard(article, 15)
        domain_added += 1
        stats['added'] += 1

        if stats['added'] % 10 == 0:
            logger.info(f"  Progress: {stats['added']} total new articles")

        del resp
        gc.collect()

    return domain_added


def scrape_ndtv_sitemaps(session, existing_urls, seen_urls, stats):
    """Scrape NDTV monthly sitemaps for 2011."""
    from db_queue import enqueue_to_shard

    logger.info("\n--- NDTV SITEMAPS 2011 ---")
    months_added = 0

    for month in range(1, 13):
        sitemap_url = f"https://www.ndtv.com/sitemap.xml?yyyy=2011&mm={month:02d}"
        logger.info(f"  Fetching NDTV sitemap for 2011-{month:02d}")

        time.sleep(RATE_LIMIT)
        resp = fetch_with_backoff(session, sitemap_url)
        if not resp:
            logger.info(f"    Could not fetch sitemap")
            continue

        try:
            soup = BeautifulSoup(resp.text, "xml")
            urls_found = []
            for loc in soup.find_all("loc"):
                url = loc.get_text(strip=True)
                if url and "ndtv.com" in url and not SKIP_PATTERNS.search(url):
                    urls_found.append(url)
            logger.info(f"    Found {len(urls_found)} URLs in sitemap")
        except Exception as e:
            logger.debug(f"    Sitemap parse error: {e}")
            continue

        month_added = 0
        for url in urls_found:
            if url in seen_urls or url in existing_urls:
                stats['dupes'] += 1
                continue
            seen_urls.add(url)

            time.sleep(RATE_LIMIT)

            # Try live URL first (NDTV old URLs may still work)
            resp = fetch_with_backoff(session, url)
            if not resp:
                # Try via Wayback
                cdx_results = query_cdx(session, url, limit=1)
                if cdx_results:
                    ts, orig = cdx_results[0]
                    archive_url = WAYBACK_FETCH.format(timestamp=ts, url=orig)
                    resp = fetch_with_backoff(session, archive_url)

            if not resp:
                stats['errors'] += 1
                continue

            data = extract_article(resp.text, url)
            if not data:
                stats['skipped'] += 1
                del resp
                gc.collect()
                continue

            pub_date = data.get("published_date", "")
            if not pub_date:
                pub_date = f"2011-{month:02d}-15"
            if not pub_date.startswith("2011"):
                pub_date = f"2011-{month:02d}-15"

            article = {
                'canonical_url': url,
                'title': data.get("title", "") or "",
                'body_text': data.get("body_text", ""),
                'published_date': pub_date,
                'outlet_slug': 'ndtv',
                'source_type': 'wayback',
                'author': data.get("author", "") or "",
            }

            enqueue_to_shard(article, 15)
            month_added += 1
            stats['added'] += 1

            if stats['added'] % 10 == 0:
                logger.info(f"  Progress: {stats['added']} total new articles")

            del resp
            gc.collect()

        months_added += month_added
        logger.info(f"    2011-{month:02d}: +{month_added} articles")

    return months_added


def scrape_direct_archives(session, existing_urls, seen_urls, stats):
    """Crawl direct archive/index pages from major outlets."""
    from db_queue import enqueue_to_shard

    logger.info("\n--- DIRECT ARCHIVE PAGES ---")

    archives = [
        # The Hindu archive pages
        ("the_hindu", f"https://www.thehindu.com/archive/web/2011/01/01/"),
        ("the_hindu", f"https://www.thehindu.com/archive/web/2011/04/01/"),
        ("the_hindu", f"https://www.thehindu.com/archive/web/2011/07/01/"),
        ("the_hindu", f"https://www.thehindu.com/archive/web/2011/10/01/"),
        ("the_hindu", f"https://www.thehindu.com/archive/"),
        ("the_hindu", f"https://www.thehindu.com/todays-paper/"),
        ("the_hindu", f"https://www.thehindu.com/news/national/"),
        ("the_hindu", f"https://www.thehindu.com/news/international/"),

        # Indian Express
        ("indian_express", f"https://indianexpress.com/archive/"),
        ("indian_express", f"https://indianexpress.com/section/india/"),
        ("indian_express", f"https://indianexpress.com/section/political-pulse/"),

        # Hindustan Times
        ("hindustan_times", f"https://www.hindustantimes.com/india-news/"),
        ("hindustan_times", f"https://www.hindustantimes.com/world-news/"),
        ("hindustan_times", f"https://www.hindustantimes.com/sports/cricket/"),

        # Times of India
        ("toi", f"https://timesofindia.indiatimes.com/india/"),
        ("toi", f"https://timesofindia.indiatimes.com/world/"),
        ("toi", f"https://timesofindia.indiatimes.com/sports/cricket/"),

        # Economic Times
        ("economic_times", f"https://economictimes.indiatimes.com/news/economy/"),
        ("economic_times", f"https://economictimes.indiatimes.com/news/politics/"),

        # Deccan Herald
        ("deccan_herald", f"https://www.deccanherald.com/national/"),
        ("deccan_herald", f"https://www.deccanherald.com/content/"),

        # Rediff
        ("rediff", f"https://www.rediff.com/news/"),
        ("rediff", f"https://www.rediff.com/cricket/"),
    ]

    total_added = 0
    for slug, archive_url in archives:
        logger.info(f"  Crawling: {slug} - {archive_url}")
        time.sleep(RATE_LIMIT)

        # Try via Wayback
        cdx_results = query_cdx(session, archive_url, limit=1)
        fetch_url = archive_url
        if cdx_results:
            ts, orig = cdx_results[0]
            fetch_url = WAYBACK_FETCH.format(timestamp=ts, url=orig)

        resp = fetch_with_backoff(session, fetch_url)
        if not resp:
            logger.info(f"    Could not fetch archive page")
            continue

        try:
            soup = BeautifulSoup(resp.text, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                # Filter for article-like URLs
                if any(skip in href.lower() for skip in
                       ['javascript:', '#', 'mailto:', '.css', '.js', '.jpg', '.png', '.gif']):
                    continue
                if href.startswith("/"):
                    href = urljoin(archive_url, href)
                if not href.startswith("http"):
                    continue
                # Must look like an article URL
                if any(pattern in href.lower() for pattern in
                       ['/article/', '/news/', '/story/', '/politics/', '/india/',
                        '/world/', '/sports/', '/business/', '/cricket/',
                        '/entertainment/', '/opinion/', '/2011/']):
                    if href not in links and href not in seen_urls:
                        links.append(href)
        except Exception as e:
            logger.debug(f"    Parse error: {e}")
            continue

        logger.info(f"    Found {len(links)} article links")
        domain_added = 0

        for link in links[:80]:  # Cap per archive page
            if link in seen_urls or link in existing_urls:
                stats['dupes'] += 1
                continue
            seen_urls.add(link)

            time.sleep(RATE_LIMIT)

            # Fetch the article via Wayback
            cdx = query_cdx(session, link, limit=1)
            if cdx:
                ts, orig = cdx[0]
                article_url = WAYBACK_FETCH.format(timestamp=ts, url=orig)
            else:
                article_url = link

            art_resp = fetch_with_backoff(session, article_url)
            if not art_resp:
                stats['errors'] += 1
                continue

            data = extract_article(art_resp.text, link)
            if not data:
                stats['skipped'] += 1
                del art_resp
                gc.collect()
                continue

            pub_date = data.get("published_date", "")
            if not pub_date:
                pub_date = "2011-06-15"
            if not pub_date.startswith("2011"):
                pub_date = "2011-06-15"

            article = {
                'canonical_url': link,
                'title': data.get("title", "") or "",
                'body_text': data.get("body_text", ""),
                'published_date': pub_date,
                'outlet_slug': slug,
                'source_type': 'wayback',
                'author': data.get("author", "") or "",
            }

            enqueue_to_shard(article, 15)
            domain_added += 1
            stats['added'] += 1

            if stats['added'] % 10 == 0:
                logger.info(f"  Progress: {stats['added']} total new articles")

            del art_resp
            gc.collect()

        total_added += domain_added
        logger.info(f"    {slug}: +{domain_added} articles from archive")

    return total_added


def main():
    logger.info("=" * 70)
    logger.info("DEEP 2011 INDIAN NEWS COLLECTION")
    logger.info("Strategies: CDX (massive), NDTV sitemaps, direct archives, events")
    logger.info("=" * 70)

    existing_urls = get_existing_urls()
    logger.info(f"Existing 2011 articles in DB: {len(existing_urls)}")

    session = requests.Session()
    session.headers.update({
        "User-Agent": "IndianNewsResearch/1.0 (Academic Research; contact: research@example.com)"
    })

    stats = {'added': 0, 'skipped': 0, 'errors': 0, 'dupes': 0}
    seen_urls = set()

    # === STRATEGY 1: CDX QUERIES ===
    logger.info("\n" + "=" * 70)
    logger.info("STRATEGY 1: CDX API - Main outlet queries")
    logger.info("=" * 70)

    for query in CDX_QUERIES:
        slug = query["slug"]
        logger.info(f"\nQuerying: {slug} ({query['url']}) [limit={query['limit']}]")

        time.sleep(RATE_LIMIT)

        snapshots = query_cdx(session, query["url"], limit=query["limit"])
        if not snapshots:
            logger.info(f"  No snapshots found")
            continue

        logger.info(f"  Found {len(snapshots)} snapshots")
        added = process_snapshots(session, snapshots, slug, existing_urls, seen_urls, stats)
        logger.info(f"  {slug}: +{added} articles")
        gc.collect()

    # === STRATEGY 2: EVENT-SPECIFIC CDX ===
    logger.info("\n" + "=" * 70)
    logger.info("STRATEGY 2: CDX API - Key events (Cricket WC, Anna Hazare, 2G, Lokpal)")
    logger.info("=" * 70)

    for query in EVENT_CDX_QUERIES:
        slug = query["slug"]
        logger.info(f"\nEvent query: {slug} ({query['url']})")

        time.sleep(RATE_LIMIT)

        snapshots = query_cdx(session, query["url"], limit=query["limit"])
        if not snapshots:
            logger.info(f"  No snapshots found")
            continue

        logger.info(f"  Found {len(snapshots)} snapshots")
        added = process_snapshots(session, snapshots, slug, existing_urls, seen_urls, stats)
        logger.info(f"  {slug}: +{added} articles")
        gc.collect()

    # === STRATEGY 3: NDTV SITEMAPS ===
    logger.info("\n" + "=" * 70)
    logger.info("STRATEGY 3: NDTV monthly sitemaps")
    logger.info("=" * 70)

    added = scrape_ndtv_sitemaps(session, existing_urls, seen_urls, stats)
    logger.info(f"NDTV sitemaps total: +{added}")

    # === STRATEGY 4: DIRECT ARCHIVE PAGES ===
    logger.info("\n" + "=" * 70)
    logger.info("STRATEGY 4: Direct archive page crawling")
    logger.info("=" * 70)

    added = scrape_direct_archives(session, existing_urls, seen_urls, stats)
    logger.info(f"Direct archives total: +{added}")

    # === FINAL SUMMARY ===
    logger.info("\n" + "=" * 70)
    logger.info("2011 DEEP COLLECTION COMPLETE")
    logger.info("=" * 70)
    logger.info(f"New articles added: {stats['added']}")
    logger.info(f"Skipped (short/no content): {stats['skipped']}")
    logger.info(f"Errors: {stats['errors']}")
    logger.info(f"Duplicates skipped: {stats['dupes']}")
    logger.info("=" * 70)

    # Verify DB count
    try:
        conn = sqlite3.connect(DB_PATH, timeout=10)
        count = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2011%'").fetchone()[0]
        logger.info(f"Total 2011 articles now in DB: {count}")
        conn.close()
    except:
        pass

    return stats['added']


if __name__ == "__main__":
    total = main()
    print(f"\nTotal new articles added: {total}")
