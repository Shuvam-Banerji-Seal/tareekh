"""Scrape historical Indian newspaper archives (pre-2010+).

Targets regional and national newspapers including Hindi, Marathi, Tamil,
Telugu, Kannada, Malayalam, and English sources.
"""

import sqlite3
import re
import time
import logging
import sys
from datetime import datetime
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("data/logs/newspaper_archives.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
RATE_LIMIT = 2.0
MIN_BODY_LEN = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# Newspaper sources to scrape
SOURCES = [
    {
        "name": "The Tribune",
        "slug": "the_tribune",
        "domain": "www.tribuneindia.com",
        "base_url": "https://www.tribuneindia.com",
        "sections": ["/news/nation", "/news/punjab", "/news/haryana", "/news/himachal",
                     "/news/jammu-kashmir", "/news/sports", "/news/business", "/columns"],
        "lang": "en",
        "city": "Chandigarh",
        "owner": "Trust",
        "type": "print",
        "start_year": 2000,
    },
    {
        "name": "The Statesman",
        "slug": "the_statesman",
        "domain": "www.thestatesman.com",
        "base_url": "https://www.thestatesman.com",
        "sections": ["/india", "/west-bengal", "/world", "/sports", "/opinion", "/business"],
        "lang": "en",
        "city": "Kolkata",
        "owner": "The Statesman Ltd",
        "type": "print",
        "start_year": 2002,
    },
    {
        "name": "The Pioneer",
        "slug": "the_pioneer",
        "domain": "www.dailypioneer.com",
        "base_url": "https://www.dailypioneer.com",
        "sections": ["/national", "/state-editions", "/world", "/business", "/sports", "/opinion"],
        "lang": "en",
        "city": "Delhi",
        "owner": "CMYK Printech",
        "type": "print",
        "start_year": 2003,
    },
    {
        "name": "Kashmir Times",
        "slug": "kashmir_times",
        "domain": "kashmirtimes.com",
        "base_url": "https://kashmirtimes.com",
        "sections": ["/news", "/opinion", "/sports", "/business"],
        "lang": "en",
        "city": "Srinagar",
        "owner": "Kashmir Times Group",
        "type": "print",
        "start_year": 2002,
    },
    {
        "name": "Deccan Chronicle",
        "slug": "deccan_chronicle",
        "domain": "www.deccanchronicle.com",
        "base_url": "https://www.deccanchronicle.com",
        "sections": ["/nation", "/andhra-pradesh", "/telangana", "/world", "/sports", "/business", "/opinion"],
        "lang": "en",
        "city": "Hyderabad",
        "owner": "Deccan Chronicle Holdings",
        "type": "print",
        "start_year": 2004,
    },
    {
        "name": "The Hans India",
        "slug": "hans_india",
        "domain": "www.thehansindia.com",
        "base_url": "https://www.thehansindia.com",
        "sections": ["/news/national", "/news/andhra-pradesh", "/news/telangana", "/news/sports", "/news/business"],
        "lang": "en",
        "city": "Hyderabad",
        "owner": "The Hans India",
        "type": "print",
        "start_year": 2011,
    },
    {
        "name": "Navbharat Times",
        "slug": "navbharat_times",
        "domain": "navbharattimes.indiatimes.com",
        "base_url": "https://navbharattimes.indiatimes.com",
        "sections": ["/india", "/world", "/sports", "/business", "/entertainment"],
        "lang": "hi",
        "city": "Delhi",
        "owner": "Bennett Coleman",
        "type": "print",
        "start_year": 2005,
    },
    {
        "name": "Punjab Kesari",
        "slug": "punjab_kesari",
        "domain": "www.punjabkesari.in",
        "base_url": "https://www.punjabkesari.in",
        "sections": ["/national", "/punjab", "/haryana", "/international", "/sports", "/business"],
        "lang": "hi",
        "city": "Jalandhar",
        "owner": "Punjab Kesari Group",
        "type": "print",
        "start_year": 2005,
    },
    {
        "name": "Dainik Jagran",
        "slug": "dainik_jagran",
        "domain": "www.jagran.com",
        "base_url": "https://www.jagran.com",
        "sections": ["/news/national", "/news/world", "/news/sports", "/news/business"],
        "lang": "hi",
        "city": "Kanpur",
        "owner": "Jagran Prakashan",
        "type": "print",
        "start_year": 2004,
    },
    {
        "name": "Amar Ujala",
        "slug": "amar_ujala",
        "domain": "www.amarujala.com",
        "base_url": "https://www.amarujala.com",
        "sections": ["/national", "/world", "/sports", "/business"],
        "lang": "hi",
        "city": "Agra",
        "owner": "Amar Ujala Publications",
        "type": "print",
        "start_year": 2004,
    },
    {
        "name": "Lokmat",
        "slug": "lokmat",
        "domain": "www.lokmat.com",
        "base_url": "https://www.lokmat.com",
        "sections": ["/national", "/maharashtra", "/sports", "/business", "/world"],
        "lang": "mr",
        "city": "Nagpur",
        "owner": "Lokmat Media",
        "type": "print",
        "start_year": 2005,
    },
    {
        "name": "Sakal",
        "slug": "sakal",
        "domain": "www.sakal.com",
        "base_url": "https://www.sakal.com",
        "sections": ["/national", "/maharashtra", "/pune", "/sports", "/business"],
        "lang": "mr",
        "city": "Pune",
        "owner": "Sakal Media Group",
        "type": "print",
        "start_year": 2005,
    },
    {
        "name": "Dinamalar",
        "slug": "dinamalar",
        "domain": "www.dinamalar.com",
        "base_url": "https://www.dinamalar.com",
        "sections": ["/news", "/tamilnadu", "/india", "/world", "/sports"],
        "lang": "ta",
        "city": "Chennai",
        "owner": "Dinamalar",
        "type": "print",
        "start_year": 2003,
    },
    {
        "name": "Eenadu",
        "slug": "eenadu",
        "domain": "www.eenadu.net",
        "base_url": "https://www.eenadu.net",
        "sections": ["/national", "/andhra-pradesh", "/telangana", "/sports", "/business"],
        "lang": "te",
        "city": "Hyderabad",
        "owner": "Ushodaya Enterprises",
        "type": "print",
        "start_year": 2003,
    },
    {
        "name": "Prajavani",
        "slug": "prajavani",
        "domain": "www.prajavani.net",
        "base_url": "https://www.prajavani.net",
        "sections": ["/news", "/karnataka", "/national", "/sports", "/business"],
        "lang": "kn",
        "city": "Bangalore",
        "owner": "Prajavani",
        "type": "print",
        "start_year": 2004,
    },
    {
        "name": "Mathrubhumi",
        "slug": "mathrubhumi",
        "domain": "www.mathrubhumi.com",
        "base_url": "https://www.mathrubhumi.com",
        "sections": ["/news", "/kerala", "/india", "/world", "/sports", "/business"],
        "lang": "ml",
        "city": "Kozhikode",
        "owner": "Mathrubhumi Group",
        "type": "print",
        "start_year": 2004,
    },
]


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch_page(session, url, retries=2):
    for attempt in range(retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=30, allow_redirects=True)
            if resp.status_code == 200:
                return resp
        except Exception as e:
            logger.debug(f"Attempt {attempt+1} failed for {url}: {e}")
            time.sleep(1)
    return None


def extract_article_urls_from_page(soup, base_url, domain):
    """Extract article URLs from a section/archive page."""
    urls = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href:
            continue
        full = urljoin(base_url, href)
        parsed = urlparse(full)

        # Must be same domain
        if domain not in parsed.netloc:
            continue

        path = parsed.path

        # Skip non-article paths
        skip_patterns = [
            "/tag/", "/category/", "/author/", "/page/", "/search",
            "/login", "/register", "/subscribe", "/about", "/contact",
            "/privacy", "/terms", "/rss", "/feed", ".xml", ".pdf",
            "/gallery/", "/video/", "/podcast/", "/newsletter",
            "/trending", "/latest", "/breaking",
        ]
        if any(p in path.lower() for p in skip_patterns):
            continue

        # Must have some path depth (article URLs are usually deep)
        if path.count("/") < 2:
            continue

        # Must look like an article URL (has year or ID patterns)
        has_year = re.search(r"/20[0-2]\d/", path)
        has_id = re.search(r"/\d{5,}", path)
        has_slug = re.search(r"/[a-z0-9-]{15,}", path.lower())

        if has_year or has_id or has_slug:
            urls.add(full)

    return list(urls)


def extract_article_data(session, url):
    """Fetch article and extract metadata."""
    resp = fetch_page(session, url)
    if not resp:
        return None

    html = resp.text

    # Extract body text with trafilatura
    body = trafilatura_extract(
        html,
        include_comments=False,
        include_tables=True,
        include_links=False,
        url=url
    )
    if not body or len(body) < MIN_BODY_LEN:
        return None

    # Extract metadata
    meta = extract_metadata(html, default_url=url)
    soup = BeautifulSoup(html, "lxml")

    # Title
    title = None
    if meta and meta.title:
        title = meta.title
    else:
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"]
        elif soup.find("h1"):
            title = soup.find("h1").get_text(strip=True)

    if not title:
        return None

    # Author
    author = None
    if meta and meta.author:
        author = meta.author
    else:
        for meta_name in ["author", "article:author", "sailthru.author"]:
            tag = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if tag and tag.get("content"):
                author = tag["content"]
                break

    # Try JSON-LD for author
    if not author:
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                import json
                data = json.loads(script.string)
                if isinstance(data, dict):
                    if data.get("author"):
                        if isinstance(data["author"], list):
                            author = ", ".join(a.get("name", "") for a in data["author"] if a.get("name"))
                        elif isinstance(data["author"], dict):
                            author = data["author"].get("name")
                        elif isinstance(data["author"], str):
                            author = data["author"]
            except:
                pass

    # Published date
    published_date = None
    if meta and meta.date:
        published_date = meta.date[:10]
    else:
        for meta_name in ["article:published_time", "datePublished", "publish-date", "date"]:
            tag = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if tag and tag.get("content"):
                published_date = tag["content"][:10]
                break

    # Try JSON-LD for date
    if not published_date:
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                import json
                data = json.loads(script.string)
                if isinstance(data, dict):
                    published_date = data.get("datePublished", "")[:10] or None
            except:
                pass

    # Detect language
    language = "en"
    try:
        from langdetect import detect
        language = detect(body[:1000])
    except:
        pass

    # Word count
    word_count = len(body.split())

    # Article type
    article_type = "news"
    if any(p in url.lower() for p in ["/opinion", "/editorial", "/column", "/comment"]):
        article_type = "opinion"

    return {
        "title": title[:500],
        "author": author[:200] if author else None,
        "body_text": body,
        "published_date": published_date,
        "word_count": word_count,
        "language": language,
        "article_type": article_type,
    }


def ensure_outlet(conn, source):
    """Ensure outlet exists, return outlet_id."""
    row = conn.execute(
        "SELECT outlet_id FROM outlets WHERE slug = ?", (source["slug"],)
    ).fetchone()
    if row:
        return row[0]

    try:
        cur = conn.execute(
            """INSERT INTO outlets (name, slug, type, language, city, owner_group, base_url)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (source["name"], source["slug"], source["type"], source["lang"],
             source["city"], source["owner"], source["base_url"])
        )
        conn.commit()
        return cur.lastrowid
    except Exception as e:
        logger.debug(f"Outlet insert error: {e}")
        # Try to get existing
        row = conn.execute(
            "SELECT outlet_id FROM outlets WHERE slug = ?", (source["slug"],)
        ).fetchone()
        return row[0] if row else None


def article_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id)
    ).fetchone()
    return row is not None


def insert_article(conn, data, outlet_id, url, source_type="direct_scrape"):
    """Insert article, return article_id or None."""
    if article_exists(conn, url, outlet_id):
        return None

    # Compute content hash
    import hashlib
    content_hash = hashlib.sha256(
        (data["body_text"] or "").encode("utf-8")
    ).hexdigest()

    # Check for duplicate content
    row = conn.execute(
        "SELECT 1 FROM articles WHERE content_hash = ?", (content_hash,)
    ).fetchone()
    if row:
        return None

    try:
        cur = conn.execute(
            """INSERT INTO articles
               (canonical_url, content_hash, outlet_id, published_date, title, author,
                body_text, source_type, language, word_count, is_complete, article_type,
                published_date_precision, collection_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)""",
            (url, content_hash, outlet_id, data["published_date"],
             data["title"], data["author"], data["body_text"],
             source_type, data["language"], data["word_count"],
             data["article_type"],
             "day" if data["published_date"] else None,
             datetime.utcnow().isoformat())
        )
        conn.commit()
        return cur.lastrowid
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return None


def scrape_source(conn, session, source):
    """Scrape a single newspaper source."""
    outlet_id = ensure_outlet(conn, source)
    if not outlet_id:
        logger.error(f"Could not create outlet for {source['name']}")
        return {"found": 0, "new": 0, "errors": 0}

    base_url = source["base_url"]
    domain = source["domain"]

    # Get already-scraped count
    existing = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)
    ).fetchone()[0]

    stats = {"found": 0, "new": 0, "errors": 0, "pages": 0}

    for section in source["sections"]:
        section_url = base_url + section
        logger.info(f"[{source['name']}] Scraping section: {section_url}")

        # Try multiple page patterns
        page_urls = [section_url]
        for p in range(2, 50):
            # Common pagination patterns
            page_urls.append(f"{section_url}/page/{p}")
            page_urls.append(f"{section_url}?page={p}")
            page_urls.append(f"{section_url}/p/{p}")

        for page_url in page_urls:
            resp = fetch_page(session, page_url)
            if not resp:
                continue

            soup = BeautifulSoup(resp.text, "lxml")
            article_urls = extract_article_urls_from_page(soup, base_url, domain)

            if not article_urls:
                break  # No more articles in this section

            stats["pages"] += 1
            stats["found"] += len(article_urls)

            for url in article_urls:
                if article_exists(conn, url, outlet_id):
                    continue

                data = extract_article_data(session, url)
                if not data:
                    stats["errors"] += 1
                    continue

                article_id = insert_article(conn, data, outlet_id, url)
                if article_id:
                    stats["new"] += 1
                    if stats["new"] % 10 == 0:
                        logger.info(f"[{source['name']}] {stats['new']} new articles (page {stats['pages']})")
                else:
                    stats["errors"] += 1

    logger.info(
        f"[{source['name']}] DONE: {stats['new']} new, {stats['errors']} errors, "
        f"{stats['pages']} pages, {existing} existing"
    )
    return stats


def main():
    conn = get_db()
    session = get_session()

    # Create logs directory
    import os
    os.makedirs("data/logs", exist_ok=True)

    total_stats = {"sources": 0, "articles": 0, "errors": 0}

    logger.info(f"Starting newspaper archive scrape: {len(SOURCES)} sources")

    for i, source in enumerate(SOURCES):
        logger.info(f"\n{'='*60}")
        logger.info(f"[{i+1}/{len(SOURCES)}] {source['name']} ({source['domain']})")
        logger.info(f"  Language: {source['lang']}, City: {source['city']}")

        try:
            stats = scrape_source(conn, session, source)
            total_stats["sources"] += 1
            total_stats["articles"] += stats["new"]
            total_stats["errors"] += stats["errors"]
        except Exception as e:
            logger.error(f"[{source['name']}] FAILED: {e}")
            total_stats["errors"] += 1

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_outlet = conn.execute("""
        SELECT o.slug, COUNT(*) FROM articles a
        LEFT JOIN outlets o ON a.outlet_id = o.outlet_id
        GROUP BY o.slug ORDER BY COUNT(*) DESC
    """).fetchall()

    logger.info(f"\n{'='*60}")
    logger.info(f"NEWSPAPER ARCHIVE SCRAPE COMPLETE")
    logger.info(f"  Sources scraped: {total_stats['sources']}")
    logger.info(f"  New articles: {total_stats['articles']}")
    logger.info(f"  Errors: {total_stats['errors']}")
    logger.info(f"  Total articles in DB: {total}")
    logger.info(f"\nArticles by outlet:")
    for slug, cnt in by_outlet:
        logger.info(f"  {slug}: {cnt}")

    conn.close()


if __name__ == "__main__":
    main()
