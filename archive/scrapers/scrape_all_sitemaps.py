"""Scrape article URLs from sitemap XML files of major Indian news outlets."""

import sqlite3
import re
import time
import logging
import xml.etree.ElementTree as ET
from urllib.parse import urljoin

import requests
import feedparser
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

OUTLETS = [
    "timesofindia.indiatimes.com", "thehindu.com", "indianexpress.com",
    "hindustantimes.com", "ndtv.com", "thewire.in", "scroll.in",
    "theprint.in", "firstpost.com", "indiatoday.in",
    "economictimes.indiatimes.com", "moneycontrol.com", "livemint.com",
    "altnews.in", "newslaundry.com", "caravanmagazine.in", "frontline.in",
    "barandbench.com", "livelaw.in", "article-14.com", "the-ken.com",
    "boomlive.in", "thelogicalindian.com", "thenewsminute.com",
    "newsclick.in", "thecitizen.in", "countercurrents.org",
    "sabrangindia.in", "groundreport.in", "theprobe.in",
    "youthkiawaaz.com", "twocircles.net", "factordaily.com",
    "epw.in", "mainstreamweekly.net",
]

SITEMAP_PATHS = [
    "/sitemap.xml", "/sitemap_index.xml", "/sitemap-index.xml",
    "/news-sitemap.xml", "/sitemap-news.xml", "/post-sitemap.xml",
    "/sitemap-posts.xml", "/sitemap-pages.xml",
    "/wp-sitemap.xml", "/wp-sitemap-posts-post.xml",
]

SKIP_PATTERNS = re.compile(
    r"/(tag|category|author|page|about|contact|privacy|terms|login|signup|subscribe|"
    r"advertise|disclaimer|feedback|rss|feed|sitemap|wp-|cdn-cgi|static|assets|images|"
    r"css|js|fonts|favicon|robots|ads|analytics|tracking)/|"
    r"\.(css|js|png|jpg|jpeg|gif|svg|ico|woff|ttf|xml|json|txt)$",
    re.IGNORECASE,
)

ARTICLE_PATTERNS = re.compile(
    r"/(article|news|story|post|opinion|editorial|blog|feature|interview|analysis|"
    r"india|world|politics|business|sports|science|technology|entertainment|"
    r"national|international|economy|health|education|environment|"
    r"fact-check|investigation|explainer|review)/",
    re.IGNORECASE,
)


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def get_or_create_outlet(conn, domain):
    slug = domain.replace("www.", "").split(".")[0].replace("-", "_")
    row = conn.execute("SELECT outlet_id FROM outlets WHERE base_url LIKE ?", (f"%{domain}%",)).fetchone()
    if row:
        return row[0]
    try:
        cur = conn.execute(
            "INSERT OR IGNORE INTO outlets (name, slug, type, base_url) VALUES (?, ?, 'digital', ?)",
            (domain, slug, f"https://{domain}")
        )
        conn.commit()
        return cur.lastrowid
    except:
        return None


def article_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def fetch(session, url, timeout=30):
    try:
        resp = session.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code == 200:
            return resp
    except:
        pass
    return None


def parse_sitemap_urls(xml_text):
    """Extract URLs from sitemap XML."""
    urls = []
    try:
        root = ET.fromstring(xml_text)
        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
              "news": "http://www.google.com/schemas/sitemap-news/0.9"}

        # Check if it's a sitemap index
        for sitemap in root.findall(".//sm:sitemap", ns):
            loc = sitemap.find("sm:loc", ns)
            if loc is not None and loc.text:
                urls.append(("sitemap", loc.text.strip()))

        # Regular URL entries
        for url_elem in root.findall(".//sm:url", ns):
            loc = url_elem.find("sm:loc", ns)
            if loc is not None and loc.text:
                url = loc.text.strip()
                # Check for news:news tag
                news = url_elem.find("news:news", ns)
                if news is not None:
                    urls.append(("news_article", url))
                else:
                    urls.append(("url", url))
    except ET.ParseError:
        pass
    return urls


def is_article_url(url):
    """Filter for likely article URLs."""
    if SKIP_PATTERNS.search(url):
        return False
    # Must have a path with at least 2 segments
    path = url.split("//")[-1].split("/", 1)[-1] if "/" in url.split("//")[-1] else ""
    if not path or path.count("/") < 1:
        return False
    # Must end with something that looks like an article slug
    if not re.search(r"/[a-z0-9][\w\-]{10,}", url, re.IGNORECASE):
        return False
    return True


def insert_article(conn, outlet_id, url, body_text, title, author, date, word_count):
    try:
        conn.execute("""
            INSERT OR IGNORE INTO articles
            (canonical_url, outlet_id, title, author, body_text, published_date,
             word_count, is_complete, source_type, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'direct_scrape', 'en')
        """, (url, outlet_id, title, author, body_text, date, word_count))
        conn.commit()
        return conn.total_changes > 0
    except:
        return False


def scrape_sitemaps_for_outlet(session, domain, conn):
    """Scrape all sitemaps for a given outlet."""
    outlet_id = get_or_create_outlet(conn, domain)
    if not outlet_id:
        return 0

    base_url = f"https://{domain}"
    all_urls = []
    sitemaps_to_process = []

    # Try initial sitemap paths
    for path in SITEMAP_PATHS:
        url = f"{base_url}{path}"
        resp = fetch(session, url, timeout=15)
        if resp:
            entries = parse_sitemap_urls(resp.text)
            if entries:
                logger.info(f"  {domain}: Found sitemap at {path} with {len(entries)} entries")
                for entry_type, entry_url in entries:
                    if entry_type == "sitemap":
                        sitemaps_to_process.append(entry_url)
                    else:
                        all_urls.append(entry_url)
        time.sleep(0.5)

    # Also try robots.txt for sitemap references
    robots_resp = fetch(session, f"{base_url}/robots.txt", timeout=10)
    if robots_resp:
        for line in robots_resp.text.splitlines():
            if line.lower().startswith("sitemap:"):
                sm_url = line.split(":", 1)[1].strip()
                if sm_url not in [s for _, s in []]:
                    sitemaps_to_process.append(sm_url)

    # Process sitemap indexes
    for sm_url in sitemaps_to_process[:20]:  # Limit to prevent infinite recursion
        resp = fetch(session, sm_url, timeout=15)
        if resp:
            entries = parse_sitemap_urls(resp.text)
            for entry_type, entry_url in entries:
                if entry_type == "sitemap" and len(sitemaps_to_process) < 30:
                    sitemaps_to_process.append(entry_url)
                else:
                    all_urls.append(entry_url)
        time.sleep(0.5)

    # Filter for article URLs
    article_urls = [u for u in all_urls if is_article_url(u)]
    article_urls = list(dict.fromkeys(article_urls))  # Dedupe preserving order
    logger.info(f"  {domain}: {len(article_urls)} article URLs found")

    inserted = 0
    for url in article_urls[:2000]:  # Cap per outlet
        if article_exists(conn, url):
            continue

        time.sleep(RATE_LIMIT)
        resp = fetch(session, url, timeout=20)
        if not resp:
            continue

        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True,
                                   include_links=False, url=url)
        if not body or len(body) < 500:
            continue

        # Try to extract metadata
        from trafilatura.metadata import extract_metadata
        meta = extract_metadata(resp.text, default_url=url)

        title = meta.title if meta else None
        author = meta.author if meta else None
        date = meta.date if meta else None
        word_count = len(body.split())

        if insert_article(conn, outlet_id, url, body, title, author, date, word_count):
            inserted += 1
            if inserted % 20 == 0:
                logger.info(f"  {domain}: {inserted} articles inserted")

    return inserted


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_inserted = 0

    for domain in OUTLETS:
        logger.info(f"\n=== {domain} ===")
        try:
            inserted = scrape_sitemaps_for_outlet(session, domain, conn)
            total_inserted += inserted
            logger.info(f"  {domain}: {inserted} new articles")
        except Exception as e:
            logger.error(f"  {domain}: Error - {e}")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_inserted} new articles inserted. Total: {total}")
    conn.close()


if __name__ == "__main__":
    main()
