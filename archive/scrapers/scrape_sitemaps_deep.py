"""Scrape article URLs from sitemap XML files of major Indian news outlets."""

import sqlite3
import re
import time
import logging
import xml.etree.ElementTree as ET
from datetime import datetime

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2.0
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Domains and their outlet slugs
DOMAINS = {
    "thehindu.com": "the_hindu",
    "ndtv.com": "ndtv",
    "thewire.in": "the_wire",
    "scroll.in": "scroll",
    "theprint.in": "the_print",
    "firstpost.com": "firstpost",
    "indiatoday.in": "india_today",
    "altnews.in": "alt_news",
    "newslaundry.com": "newslaundry",
    "caravanmagazine.in": "caravan",
    "frontline.in": "frontline",
    "barandbench.com": "bar_and_bench",
    "livelaw.in": "livelaw",
    "article-14.com": "article_14",
    "the-ken.com": "the_ken",
    "boomlive.in": "boomlive",
    "thelogicalindian.com": "logical_indian",
    "thenewsminute.com": "news_minute",
    "newsclick.in": "newsclick",
    "thecitizen.in": "the_citizen",
    "countercurrents.org": "countercurrents",
    "sabrangindia.in": "sabrang",
    "groundreport.in": "ground_report",
    "theprobe.in": "the_probe",
    "youthkiawaaz.com": "youth_ki_awaaz",
    "twocircles.net": "two_circles",
    "factordaily.com": "factor_daily",
    "epw.in": "epw",
    "mainstreamweekly.net": "mainstream",
    "economictimes.indiatimes.com": "economic_times",
    "moneycontrol.com": "moneycontrol",
    "livemint.com": "livemint",
    "hindustantimes.com": "hindustan_times",
    "indianexpress.com": "indian_express",
    "timesofindia.indiatimes.com": "toi",
}

SITEMAP_PATHS = [
    "/sitemap.xml",
    "/sitemap_index.xml",
    "/news-sitemap.xml",
    "/sitemap-news.xml",
    "/post-sitemap.xml",
    "/sitemap-posts.xml",
    "/sitemap-pages.xml",
    "/sitemap-news.xml",
    "/news-sitemap-index.xml",
]

# Year-specific sitemap paths
YEAR_PATHS = [
    "/sitemap-{year}.xml",
    "/news-sitemap-{year}.xml",
    "/sitemap-news-{year}.xml",
    "/post-sitemap-{year}.xml",
]

# Paths to skip (not articles)
SKIP_PATTERNS = [
    "/category/", "/tag/", "/author/", "/page/", "/search",
    "/about", "/contact", "/privacy", "/terms", "/disclaimer",
    "/advertise", "/careers", "/jobs", "/login", "/signup",
    "/subscribe", "/newsletter", "/rss", "/feed",
    "/wp-content/", "/wp-includes/", "/wp-admin/",
    "/static/", "/assets/", "/images/", "/css/", "/js/",
]


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language) VALUES (?, ?, 'digital', 'en')", (slug, slug))
    conn.commit()
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def article_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def fetch_url(session, url, timeout=15):
    try:
        resp = session.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code == 200:
            return resp
    except:
        pass
    return None


def parse_sitemap_xml(xml_text):
    """Parse sitemap XML and extract URLs."""
    urls = []
    try:
        # Handle namespaces
        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
              "news": "http://www.google.com/schemas/sitemap-news/0.9"}
        root = ET.fromstring(xml_text)

        # Check if it's a sitemap index (contains <sitemap> elements)
        for sitemap in root.findall(".//sm:sitemap/sm:loc", ns):
            urls.append(("sitemap", sitemap.text.strip()))
        for sitemap in root.findall(".//sitemap/loc"):
            urls.append(("sitemap", sitemap.text.strip()))

        # Check for URL elements
        for url_elem in root.findall(".//sm:url/sm:loc", ns):
            loc = url_elem.text.strip()
            # Check for news:news element
            news = url_elem.find(".//news:news", ns)
            if news is not None:
                urls.append(("article", loc))
            else:
                urls.append(("url", loc))

        for url_elem in root.findall(".//url/loc"):
            loc = url_elem.text.strip()
            urls.append(("url", loc))

    except ET.ParseError:
        # Try regex fallback for malformed XML
        for match in re.finditer(r"<loc>\s*(https?://[^<]+)\s*</loc>", xml_text):
            url = match.group(1).strip()
            if "/sitemap" in url.lower():
                urls.append(("sitemap", url))
            else:
                urls.append(("url", url))

    return urls


def is_article_url(url):
    """Check if URL looks like an article (not a section/homepage)."""
    url_lower = url.lower()
    for pattern in SKIP_PATTERNS:
        if pattern in url_lower:
            return False
    # Must have some path beyond domain
    parts = url.split("/")
    if len(parts) < 5:
        return False
    # Should have some numeric or slug-like component
    path = "/".join(parts[3:])
    if len(path) < 10:
        return False
    return True


def extract_article(session, url):
    """Fetch URL and extract article content."""
    time.sleep(RATE_LIMIT)
    resp = fetch_url(session, url)
    if not resp:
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


def insert_article(conn, outlet_id, url, data):
    """Insert article into database."""
    try:
        conn.execute("""
            INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, title, author, body_text, published_date,
             word_count, source_type, is_complete, collection_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, ?)
        """, (url, outlet_id, data.get("title"), data.get("author"),
              data["body_text"], data.get("date"), data.get("word_count"),
              datetime.utcnow().isoformat()))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_domain_sitemaps(session, conn, domain, outlet_id):
    """Scrape all sitemaps for a domain."""
    stats = {"sitemaps": 0, "urls": 0, "inserted": 0, "skipped": 0}
    base_url = f"https://{domain}"

    # Try common sitemap paths
    all_sitemap_urls = []
    for path in SITEMAP_PATHS:
        url = f"{base_url}{path}"
        resp = fetch_url(session, url, timeout=10)
        if resp and resp.status_code == 200 and len(resp.text) > 100:
            all_sitemap_urls.append(url)
            stats["sitemaps"] += 1

    # Try year-specific sitemaps
    for year in range(2000, 2027):
        for path_template in YEAR_PATHS:
            path = path_template.format(year=year)
            url = f"{base_url}{path}"
            # Only try if we haven't found too many already
            if len(all_sitemap_urls) > 50:
                break
            resp = fetch_url(session, url, timeout=5)
            if resp and resp.status_code == 200 and len(resp.text) > 100:
                all_sitemap_urls.append(url)
                stats["sitemaps"] += 1

    if not all_sitemap_urls:
        return stats

    # Process each sitemap
    article_urls = []
    for sitemap_url in all_sitemap_urls:
        resp = fetch_url(session, sitemap_url, timeout=15)
        if not resp:
            continue

        entries = parse_sitemap_xml(resp.text)
        for entry_type, entry_url in entries:
            if entry_type == "sitemap":
                # It's a sitemap index - fetch the sub-sitemap
                sub_resp = fetch_url(session, entry_url, timeout=15)
                if sub_resp:
                    sub_entries = parse_sitemap_xml(sub_resp.text)
                    for st, su in sub_entries:
                        if st != "sitemap" and is_article_url(su):
                            article_urls.append(su)
            elif is_article_url(entry_url):
                article_urls.append(entry_url)

    # Deduplicate
    article_urls = list(set(article_urls))
    stats["urls"] = len(article_urls)

    # Process articles
    for url in article_urls:
        if article_exists(conn, url):
            stats["skipped"] += 1
            continue

        data = extract_article(session, url)
        if data:
            if insert_article(conn, outlet_id, url, data):
                stats["inserted"] += 1

    return stats


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_stats = {"sitemaps": 0, "urls": 0, "inserted": 0, "skipped": 0}
    processed = 0

    for domain, slug in DOMAINS.items():
        outlet_id = get_outlet_id(conn, slug)
        if not outlet_id:
            continue

        logger.info(f"=== {domain} ({slug}) ===")
        stats = scrape_domain_sitemaps(session, conn, domain, outlet_id)

        total_stats["sitemaps"] += stats["sitemaps"]
        total_stats["urls"] += stats["urls"]
        total_stats["inserted"] += stats["inserted"]
        total_stats["skipped"] += stats["skipped"]
        processed += 1

        logger.info(f"  Sitemaps: {stats['sitemaps']}, URLs: {stats['urls']}, "
                    f"Inserted: {stats['inserted']}, Skipped: {stats['skipped']}")

        if processed % 5 == 0:
            total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
            logger.info(f"  Total articles: {total}")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_stats['inserted']} new articles, {total} total in DB")

    conn.close()


if __name__ == "__main__":
    main()
