"""Continue 2011 deep collection - remaining strategies (2-4)."""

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

EVENT_CDX_QUERIES = [
    # Cricket World Cup 2011
    {"url": "www.espncricinfo.com/*world*cup*2011*", "limit": 50, "slug": "espncricinfo"},
    {"url": "www.espncricinfo.com/*india*sri*lanka*", "limit": 30, "slug": "espncricinfo"},
    {"url": "www.espncricinfo.com/*wankhede*", "limit": 30, "slug": "espncricinfo"},
    {"url": "www.espncricinfo.com/*ipl*2011*", "limit": 50, "slug": "espncricinfo"},
    {"url": "www.espncricinfo.com/*cricket*world*cup*", "limit": 50, "slug": "espncricinfo"},

    # Anna Hazare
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

    # FDI in retail
    {"url": "www.ndtv.com/*fdi*retail*", "limit": 30, "slug": "ndtv"},
    {"url": "timesofindia.indiatimes.com/*fdi*retail*", "limit": 30, "slug": "toi"},

    # Telangana
    {"url": "www.ndtv.com/*telangana*", "limit": 30, "slug": "ndtv"},
    {"url": "timesofindia.indiatimes.com/*telangana*", "limit": 30, "slug": "toi"},

    # Additional outlet sections for Indian Express (only 29 in DB)
    {"url": "indianexpress.com/*", "limit": 300, "slug": "indian_express"},

    # Deccan Herald
    {"url": "www.deccanherald.com/*", "limit": 200, "slug": "deccan_herald"},
    {"url": "www.deccanherald.com/content/*", "limit": 200, "slug": "deccan_herald"},

    # India Today
    {"url": "indiatoday.intoday.in/*", "limit": 200, "slug": "india_today"},
    {"url": "indiatoday.intoday.in/story/*", "limit": 200, "slug": "india_today"},

    # Zee News
    {"url": "zeenews.india.com/*", "limit": 200, "slug": "zee_news"},

    # Firstpost
    {"url": "www.firstpost.com/*", "limit": 200, "slug": "firstpost"},

    # New Indian Express
    {"url": "www.newindianexpress.com/*", "limit": 200, "slug": "new_indian_express"},

    # Tribune
    {"url": "www.tribuneindia.com/*", "limit": 150, "slug": "tribune"},

    # Asian Age
    {"url": "www.asianage.com/*", "limit": 100, "slug": "asian_age"},

    # Livemint
    {"url": "www.livemint.com/*", "limit": 150, "slug": "livemint"},

    # OneIndia
    {"url": "www.oneindia.com/*", "limit": 150, "slug": "oneindia"},

    # News18
    {"url": "www.news18.com/*", "limit": 200, "slug": "news18"},

    # IBN Live
    {"url": "ibnlive.in.com/*", "limit": 200, "slug": "ibn_live"},

    # Sify
    {"url": "www.sify.com/*", "limit": 100, "slug": "sify"},

    # Mid-Day
    {"url": "www.mid-day.com/*", "limit": 150, "slug": "mid_day"},

    # Daily Pioneer
    {"url": "www.dailypioneer.com/*", "limit": 100, "slug": "daily_pioneer"},

    # NDTV cricket specific
    {"url": "sports.ndtv.com/*", "limit": 200, "slug": "ndtv"},
    {"url": "sports.ndtv.com/cricket/*", "limit": 200, "slug": "ndtv"},

    # TOI articles domain (different format)
    {"url": "articles.timesofindia.indiatimes.com/*", "limit": 300, "slug": "toi"},

    # HT without www
    {"url": "hindustantimes.com/*", "limit": 200, "slug": "hindustan_times"},
]


def get_existing_urls():
    try:
        conn = sqlite3.connect(DB_PATH, timeout=10)
        rows = conn.execute(
            "SELECT canonical_url FROM articles WHERE published_date LIKE '2011%'"
        ).fetchall()
        conn.close()
        return {r[0] for r in rows}
    except:
        return set()


def fetch_with_backoff(session, url, max_retries=3):
    for attempt in range(max_retries):
        try:
            resp = session.get(url, timeout=45)
            if resp.status_code == 200:
                return resp
            elif resp.status_code in (429, 503):
                time.sleep(2 ** (attempt + 2) + 3)
            else:
                return None
        except:
            time.sleep(2 ** attempt + 2)
    return None


def query_cdx(session, url_pattern, limit=200):
    params = {
        "url": url_pattern,
        "output": "json",
        "from": "20110101",
        "to": "20111231",
        "filter": "statuscode:200",
        "limit": limit,
        "fl": "timestamp,original,statuscode",
        "collapse": "urlkey:40",
    }
    try:
        resp = session.get(CDX_API, params=params, timeout=120)
        if resp.status_code != 200:
            return []
        data = resp.json()
        if not data or len(data) < 2:
            return []
        results = []
        for row in data[1:]:
            if len(row) >= 2:
                ts, orig = row[0], row[1]
                if not SKIP_PATTERNS.search(orig):
                    results.append((ts, orig))
        return results
    except:
        return []


def extract_article(html, url):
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
            for mn in ["author", "article:author"]:
                m = soup.find("meta", attrs={"name": mn}) or soup.find("meta", property=mn)
                if m and m.get("content"):
                    author = m["content"].strip()
                    break
            for mn in ["article:published_time", "datePublished", "date"]:
                m = soup.find("meta", property=mn) or soup.find("meta", attrs={"name": mn})
                if m and m.get("content"):
                    raw = m["content"][:10]
                    if re.match(r'\d{4}-\d{2}-\d{2}', raw):
                        date = raw
                        break
        except:
            pass
        return {"title": title or "", "author": author or "", "published_date": date or "", "body_text": body}
    except:
        return None


def process_snapshots(session, snapshots, slug, existing_urls, seen_urls, stats):
    from db_queue import enqueue_to_shard
    added = 0
    for ts, orig_url in snapshots:
        if orig_url in seen_urls or orig_url in existing_urls:
            stats['dupes'] += 1
            continue
        seen_urls.add(orig_url)
        time.sleep(RATE_LIMIT)
        archive_url = WAYBACK_FETCH.format(timestamp=ts, url=orig_url)
        resp = fetch_with_backoff(session, archive_url)
        if not resp:
            stats['errors'] += 1
            continue
        data = extract_article(resp.text, orig_url)
        if not data:
            stats['skipped'] += 1
            del resp; gc.collect()
            continue
        pub_date = data.get("published_date", "")
        if not pub_date and ts and len(ts) >= 8:
            pub_date = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
        if not pub_date or not pub_date.startswith("2011"):
            pub_date = "2011-06-15"
        article = {
            'canonical_url': orig_url, 'title': data["title"], 'body_text': data["body_text"],
            'published_date': pub_date, 'outlet_slug': slug, 'source_type': 'wayback',
            'author': data["author"],
        }
        enqueue_to_shard(article, 15)
        added += 1
        stats['added'] += 1
        if stats['added'] % 10 == 0:
            logger.info(f"  Progress: {stats['added']} total new articles")
        del resp; gc.collect()
    return added


def scrape_ndtv_sitemaps(session, existing_urls, seen_urls, stats):
    from db_queue import enqueue_to_shard
    logger.info("\n--- NDTV SITEMAPS 2011 ---")
    total = 0
    for month in range(1, 13):
        url = f"https://www.ndtv.com/sitemap.xml?yyyy=2011&mm={month:02d}"
        logger.info(f"  Fetching NDTV sitemap 2011-{month:02d}")
        time.sleep(RATE_LIMIT)
        resp = fetch_with_backoff(session, url)
        if not resp:
            logger.info(f"    Could not fetch")
            continue
        try:
            soup = BeautifulSoup(resp.text, "xml")
            urls = [loc.get_text(strip=True) for loc in soup.find_all("loc")
                    if loc.get_text(strip=True) and "ndtv.com" in loc.get_text(strip=True)
                    and not SKIP_PATTERNS.search(loc.get_text(strip=True))]
            logger.info(f"    Found {len(urls)} URLs")
        except Exception as e:
            logger.debug(f"    Parse error: {e}")
            continue

        month_added = 0
        for u in urls:
            if u in seen_urls or u in existing_urls:
                stats['dupes'] += 1; continue
            seen_urls.add(u)
            time.sleep(RATE_LIMIT)
            art_resp = fetch_with_backoff(session, u)
            if not art_resp:
                cdx = query_cdx(session, u, limit=1)
                if cdx:
                    t, o = cdx[0]
                    art_resp = fetch_with_backoff(session, WAYBACK_FETCH.format(timestamp=t, url=o))
            if not art_resp:
                stats['errors'] += 1; continue
            data = extract_article(art_resp.text, u)
            if not data:
                stats['skipped'] += 1; del art_resp; gc.collect(); continue
            pd = data.get("published_date", "")
            if not pd or not pd.startswith("2011"):
                pd = f"2011-{month:02d}-15"
            article = {
                'canonical_url': u, 'title': data["title"], 'body_text': data["body_text"],
                'published_date': pd, 'outlet_slug': 'ndtv', 'source_type': 'wayback',
                'author': data["author"],
            }
            enqueue_to_shard(article, 15)
            month_added += 1; stats['added'] += 1
            if stats['added'] % 10 == 0:
                logger.info(f"  Progress: {stats['added']} total new articles")
            del art_resp; gc.collect()
        total += month_added
        logger.info(f"    2011-{month:02d}: +{month_added}")
    return total


def scrape_direct_archives(session, existing_urls, seen_urls, stats):
    from db_queue import enqueue_to_shard
    logger.info("\n--- DIRECT ARCHIVE PAGES ---")
    archives = [
        ("the_hindu", "https://www.thehindu.com/archive/web/2011/01/01/"),
        ("the_hindu", "https://www.thehindu.com/archive/web/2011/04/01/"),
        ("the_hindu", "https://www.thehindu.com/archive/web/2011/07/01/"),
        ("the_hindu", "https://www.thehindu.com/archive/web/2011/10/01/"),
        ("the_hindu", "https://www.thehindu.com/news/national/"),
        ("the_hindu", "https://www.thehindu.com/news/international/"),
        ("indian_express", "https://indianexpress.com/archive/"),
        ("indian_express", "https://indianexpress.com/section/india/"),
        ("hindustan_times", "https://www.hindustantimes.com/india-news/"),
        ("hindustan_times", "https://www.hindustantimes.com/sports/cricket/"),
        ("toi", "https://timesofindia.indiatimes.com/india/"),
        ("toi", "https://timesofindia.indiatimes.com/sports/cricket/"),
        ("economic_times", "https://economictimes.indiatimes.com/news/economy/"),
        ("deccan_herald", "https://www.deccanherald.com/national/"),
        ("rediff", "https://www.rediff.com/news/"),
        ("rediff", "https://www.rediff.com/cricket/"),
    ]
    total = 0
    for slug, aurl in archives:
        logger.info(f"  Crawling: {slug} - {aurl}")
        time.sleep(RATE_LIMIT)
        cdx = query_cdx(session, aurl, limit=1)
        fetch_url = aurl
        if cdx:
            t, o = cdx[0]
            fetch_url = WAYBACK_FETCH.format(timestamp=t, url=o)
        resp = fetch_with_backoff(session, fetch_url)
        if not resp:
            logger.info(f"    Could not fetch"); continue
        try:
            soup = BeautifulSoup(resp.text, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if any(s in href.lower() for s in ['javascript:', '#', 'mailto:', '.css', '.js', '.jpg']):
                    continue
                if href.startswith("/"):
                    href = urljoin(aurl, href)
                if not href.startswith("http"):
                    continue
                if any(p in href.lower() for p in ['/article/', '/news/', '/story/', '/politics/', '/india/',
                        '/world/', '/sports/', '/business/', '/cricket/', '/entertainment/', '/opinion/', '/2011/']):
                    if href not in links and href not in seen_urls:
                        links.append(href)
        except:
            continue
        logger.info(f"    Found {len(links)} links")
        added = 0
        for link in links[:60]:
            if link in seen_urls or link in existing_urls:
                stats['dupes'] += 1; continue
            seen_urls.add(link)
            time.sleep(RATE_LIMIT)
            cdx2 = query_cdx(session, link, limit=1)
            if cdx2:
                t2, o2 = cdx2[0]
                art_url = WAYBACK_FETCH.format(timestamp=t2, url=o2)
            else:
                art_url = link
            art_resp = fetch_with_backoff(session, art_url)
            if not art_resp:
                stats['errors'] += 1; continue
            data = extract_article(art_resp.text, link)
            if not data:
                stats['skipped'] += 1; del art_resp; gc.collect(); continue
            pd = data.get("published_date", "")
            if not pd or not pd.startswith("2011"):
                pd = "2011-06-15"
            article = {
                'canonical_url': link, 'title': data["title"], 'body_text': data["body_text"],
                'published_date': pd, 'outlet_slug': slug, 'source_type': 'wayback',
                'author': data["author"],
            }
            enqueue_to_shard(article, 15)
            added += 1; stats['added'] += 1
            if stats['added'] % 10 == 0:
                logger.info(f"  Progress: {stats['added']} total new articles")
            del art_resp; gc.collect()
        total += added
        logger.info(f"    {slug}: +{added}")
    return total


def main():
    logger.info("=" * 70)
    logger.info("2011 DEEP COLLECTION - CONTINUATION (Strategies 2-4)")
    logger.info("=" * 70)

    existing = get_existing_urls()
    logger.info(f"Existing 2011 articles: {len(existing)}")

    session = requests.Session()
    session.headers.update({"User-Agent": "IndianNewsResearch/1.0 (Academic Research)"})
    stats = {'added': 0, 'skipped': 0, 'errors': 0, 'dupes': 0}
    seen = set()

    # Strategy 2: Event CDX + additional outlets
    logger.info("\n--- STRATEGY 2: Events + additional outlets ---")
    for q in EVENT_CDX_QUERIES:
        logger.info(f"Query: {q['slug']} ({q['url']})")
        time.sleep(RATE_LIMIT)
        snaps = query_cdx(session, q["url"], limit=q["limit"])
        if not snaps:
            logger.info(f"  No snapshots"); continue
        logger.info(f"  Found {len(snaps)} snapshots")
        a = process_snapshots(session, snaps, q["slug"], existing, seen, stats)
        logger.info(f"  +{a}")
        gc.collect()

    # Strategy 3: NDTV sitemaps
    a = scrape_ndtv_sitemaps(session, existing, seen, stats)
    logger.info(f"NDTV sitemaps: +{a}")

    # Strategy 4: Direct archives
    a = scrape_direct_archives(session, existing, seen, stats)
    logger.info(f"Direct archives: +{a}")

    logger.info("\n" + "=" * 70)
    logger.info("CONTINUATION COMPLETE")
    logger.info(f"New articles added: {stats['added']}")
    logger.info(f"Skipped: {stats['skipped']}, Errors: {stats['errors']}, Dupes: {stats['dupes']}")
    logger.info("=" * 70)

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
    print(f"\nTotal new articles added this run: {total}")
