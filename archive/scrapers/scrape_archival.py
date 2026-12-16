"""Scrape archival Indian news sources - old blogs, defunct newspapers, archived content.

Targets content from 1996-2015 that's no longer easily available on live sites.
Uses Wayback Machine CDX API, archived newspaper pages, and old blog platforms.
"""

import sqlite3
import re
import time
import logging
import sys
import json
from urllib.parse import urljoin, quote

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
RATE_LIMIT = 2.5

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Archival sources to scrape via Wayback Machine
ARCHIVAL_SOURCES = [
    # Defunct Indian news sites
    ("Tehelka Archive", "tehelka_archive", "https://www.tehelka.com", "archive", "en", "Delhi", "Anant Media"),
    ("Daily News and Analysis (DNA)", "dna", "https://www.dnaindia.com", "archive", "en", "Mumbai", "Diligent Media"),
    ("Mail Today", "mail_today", "https://www.mailtoday.in", "archive", "en", "Delhi", "India Today Group"),
    ("The Pioneer", "pioneer", "https://www.dailypioneer.com", "archive", "en", "Delhi", "CMYK Printech"),

    # Indian sections of international outlets
    ("BBC Hindi", "bbc_hindi", "https://www.bbc.com/hindi", "archive", "hi", "London", "BBC"),
    ("BBC India", "bbc_india", "https://www.bbc.com/news/world/asia/india", "archive", "en", "London", "BBC"),
    ("Al Jazeera India", "aljazeera_india", "https://www.aljazeera.com/tag/india", "archive", "en", "Doha", "Al Jazeera"),

    # Historical blogs and opinion platforms
    ("Kafila", "kafila", "https://kafila.online", "blog", "en", "Delhi", "Independent"),
    ("Scrollback", "scrollback", "https://scroll.in", "archive", "en", "Delhi", "Times Group"),
    ("The Hoot", "the_hoot", "https://thehoot.org", "archive", "en", "Delhi", "Foundation for Media Professionals"),
    ("Infochange India", "infochange", "https://infochangeindia.org", "archive", "en", "Pune", "Infosys Foundation"),
    ("Governance Now", "governance_now", "https://www.governancenow.com", "archive", "en", "Delhi", "Society for Policy Studies"),

    # Regional English papers
    ("The New Indian Express", "new_indian_express", "https://www.newindianexpress.com", "archive", "en", "Chennai", "Express Publications"),
    ("Deccan Chronicle", "deccan_chronicle", "https://www.deccanchronicle.com", "archive", "en", "Hyderabad", "Deccan Chronicle Holdings"),
    ("Deccan Herald", "deccan_herald", "https://www.deccanherald.com", "archive", "en", "Bengaluru", "The Printers Mysore"),
    ("The Asian Age", "asian_age", "https://www.asianage.com", "archive", "en", "Delhi", "Deccan Chronicle Holdings"),
    ("The Statesman", "statesman", "https://www.thestatesman.com", "archive", "en", "Kolkata", "The Statesman Ltd"),
    ("The Tribune", "tribune", "https://www.tribuneindia.com", "archive", "en", "Chandigarh", "The Tribune Trust"),
    ("Free Press Journal", "free_press", "https://www.freepressjournal.in", "archive", "en", "Mumbai", "Free Press Journal"),
    ("The Navhind Times", "navhind_times", "https://www.navhindtimes.in", "archive", "en", "Panaji", "The Navhind Times"),

    # Business and economy
    ("Business Standard", "business_standard", "https://www.business-standard.com", "archive", "en", "Delhi", "Business Standard Ltd"),
    ("Financial Express", "financial_express", "https://www.financialexpress.com", "archive", "en", "Delhi", "Indian Express Group"),
    ("Mint Archive", "mint_archive", "https://www.livemint.com", "archive", "en", "Mumbai", "HT Media"),
    ("The Financial Express (Bangladesh)", "fin_ex_bd", "https://thefinancialexpress.com.bd", "archive", "en", "Dhaka", ""),

    # Digital-native and opinion
    ("Newslaundry", "newslaundry", "https://www.newslaundry.com", "archive", "en", "Delhi", "Newslaundry"),
    ("The Quint", "quint_archive", "https://www.thequint.com", "archive", "en", "Delhi", "Quintillion Media"),
    ("Youth Ki Awaaz", "youth_ki_awaaz", "https://www.youthkiawaaz.com", "archive", "en", "Delhi", "Youth Ki Awaaz"),
    ("The Better India", "better_india", "https://www.thebetterindia.com", "archive", "en", "Bengaluru", "The Better India"),
    ("Gaon Connection", "gaon_connection", "https://gaonconnection.com", "archive", "en", "Lucknow", "Gaon Connection"),
    ("IndiaSpend", "indiaspend", "https://www.indiaspend.com", "archive", "en", "Mumbai", "IndiaSpend"),
    ("DataLEAD", "datalead", "https://datalead.in", "archive", "en", "Delhi", "DataLEAD"),

    # Wire services and aggregators
    ("Press Trust of India", "pti", "https://www.ptinews.com", "archive", "en", "Delhi", "PTI"),
    ("Indo-Asian News Service", "ians", "https://ians.in", "archive", "en", "Delhi", "IANS"),
    ("UNI India", "uni", "https://www.uniindia.com", "archive", "en", "Delhi", "UNI"),

    # Hindi language news
    ("Dainik Bhaskar", "dainik_bhaskar", "https://www.bhaskar.com", "archive", "hi", "Bhopal", "Dainik Bhaskar Group"),
    ("Navbharat Times", "navbharat_times", "https://navbharattimes.indiatimes.com", "archive", "hi", "Mumbai", "Bennett Coleman"),
    ("Amar Ujala", "amar_ujala", "https://www.amarujala.com", "archive", "hi", "Noida", "Amar Ujala Publications"),
    ("Patrika", "patrika", "https://www.patrika.com", "archive", "hi", "Jaipur", "Rajasthan Patrika"),
    ("Prabhat Khabar", "prabhat_khabar", "https://www.prabhatkhabar.com", "archive", "hi", "Ranchi", "Prabhat Khabar"),

    # Urdu and other languages
    ("Siasat", "siasat", "https://www.siasat.com", "archive", "ur", "Hyderabad", "Siasat Daily"),
    ("The Siasat Daily (English)", "siasat_en", "https://english.siasat.com", "archive", "en", "Hyderabad", "Siasat Daily"),
]

CDX_API = "https://web.archive.org/cdx/search/cdx"


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch_page(session, url, retries=2):
    for attempt in range(retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code == 200:
                return resp
        except Exception as e:
            logger.debug(f"Attempt {attempt+1} failed for {url}: {e}")
    return None


def get_wayback_urls(session, domain, from_year=1996, to_year=2015, limit=500):
    """Get archived URLs from Wayback Machine CDX API."""
    params = {
        "url": f"{domain}/*",
        "output": "json",
        "fl": "original,timestamp,statuscode",
        "filter": "statuscode:200",
        "from": f"{from_year}0101",
        "to": f"{to_year}1231",
        "limit": limit,
        "collapse": "urlkey",
        "matchType": "prefix",
    }
    try:
        resp = session.get(CDX_API, params=params, timeout=60)
        if resp.status_code != 200:
            return []
        data = resp.json()
        urls = []
        for row in data[1:]:  # Skip header
            url = row[0]
            # Filter to likely article URLs
            skip = ["/tag/", "/category/", "/author/", "/page/", "/feed/",
                    "/wp-admin", "/wp-content", "/search", "/login",
                    ".css", ".js", ".jpg", ".png", ".gif", ".pdf"]
            if any(s in url.lower() for s in skip):
                continue
            urls.append(url)
        return urls
    except Exception as e:
        logger.debug(f"CDX API error for {domain}: {e}")
        return []


def scrape_article(session, url, outlet_id, outlet_slug):
    """Fetch and extract article content."""
    resp = fetch_page(session, url)
    if not resp:
        return None

    html = resp.text
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=url)
    if not body or len(body) < 500:
        return None

    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta and meta.title else None
    author = meta.author if meta and meta.author else None
    date = meta.date if meta and meta.date else None

    if not title:
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        elif soup.find("h1"):
            title = soup.find("h1").get_text(strip=True)

    if not title:
        return None

    word_count = len(body.split())
    return {
        "canonical_url": url,
        "outlet_id": outlet_id,
        "title": title,
        "author": author,
        "published_date": date[:10] if date else None,
        "body_text": body,
        "word_count": word_count,
        "is_complete": 1,
        "source_type": "direct_scrape",
        "language": "en",
    }


def scrape_live_site(session, conn, outlet_id, slug, base_url, max_pages=30):
    """Scrape live site archive pages."""
    inserted = 0
    page_url = base_url
    page_count = 0

    while page_url and page_count < max_pages:
        resp = fetch_page(session, page_url)
        if not resp:
            break

        soup = BeautifulSoup(resp.text, "lxml")
        domain = base_url.replace("https://", "").replace("http://", "").split("/")[0]

        links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if href.startswith("/"):
                href = urljoin(base_url, href)
            if domain in href and href not in links:
                skip = ["/tag/", "/category/", "/author/", "/page/", "/feed/",
                        "/wp-admin", "/wp-content", "/search", "/login"]
                if not any(s in href.lower() for s in skip):
                    links.append(href)

        for link in links[:50]:
            exists = conn.execute(
                "SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?",
                (link, outlet_id)
            ).fetchone()
            if exists:
                continue

            article = scrape_article(session, link, outlet_id, slug)
            if article:
                try:
                    conn.execute("""INSERT INTO articles
                        (canonical_url, outlet_id, title, author, published_date,
                         body_text, word_count, is_complete, source_type, language)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (article["canonical_url"], article["outlet_id"],
                         article["title"], article["author"], article["published_date"],
                         article["body_text"], article["word_count"],
                         article["is_complete"], article["source_type"], article["language"]))
                    conn.commit()
                    inserted += 1
                    if inserted % 10 == 0:
                        logger.info(f"    [{slug}] {inserted} inserted")
                except sqlite3.IntegrityError:
                    pass
                except Exception as e:
                    logger.debug(f"    DB error: {e}")

        # Next page
        next_a = soup.find("a", string=re.compile(r"next|older|>>", re.I))
        if next_a and next_a.get("href"):
            page_url = urljoin(base_url, next_a["href"])
        else:
            break
        page_count += 1

    return inserted


def scrape_wayback_site(session, conn, outlet_id, slug, domain, from_year=1996, to_year=2015, url_limit=300):
    """Scrape via Wayback Machine."""
    inserted = 0

    # Get archived URLs
    urls = get_wayback_urls(session, domain, from_year, to_year, url_limit)
    if not urls:
        logger.info(f"  No Wayback URLs found for {domain}")
        return 0

    logger.info(f"  Found {len(urls)} Wayback URLs for {domain}")

    for url in urls[:url_limit]:
        # Use Wayback Machine URL
        wayback_url = f"https://web.archive.org/web/{url}"

        exists = conn.execute(
            "SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?",
            (url, outlet_id)
        ).fetchone()
        if exists:
            continue

        resp = fetch_page(session, wayback_url)
        if not resp:
            continue

        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < 500:
            continue

        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta and meta.title else None
        author = meta.author if meta and meta.author else None
        date = meta.date if meta and meta.date else None

        if not title:
            soup = BeautifulSoup(html, "lxml")
            og = soup.find("meta", property="og:title")
            if og and og.get("content"):
                title = og["content"].strip()
            elif soup.find("h1"):
                title = soup.find("h1").get_text(strip=True)

        if not title:
            continue

        word_count = len(body.split())
        try:
            conn.execute("""INSERT INTO articles
                (canonical_url, outlet_id, title, author, published_date,
                 body_text, word_count, is_complete, source_type, language)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (url, outlet_id, title, author, date[:10] if date else None,
                 body, word_count, 1, "wayback", "en"))
            conn.commit()
            inserted += 1
            if inserted % 10 == 0:
                logger.info(f"    [{slug}] {inserted} inserted via Wayback")
        except sqlite3.IntegrityError:
            pass
        except Exception as e:
            logger.debug(f"    DB error: {e}")

    return inserted


def main():
    conn = sqlite3.connect(DB_PATH, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=120000")

    session = get_session()
    total_inserted = 0

    # Create outlets for archival sources
    for name, slug, url, stype, lang, city, owner in ARCHIVAL_SOURCES:
        conn.execute("""INSERT OR IGNORE INTO outlets (name, slug, type, language, city, owner_group, base_url)
                        VALUES (?, ?, ?, ?, ?, ?, ?)""",
                     (name, slug, stype, lang, city, owner, url))
    conn.commit()

    for name, slug, base_url, stype, lang, city, owner in ARCHIVAL_SOURCES:
        outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
        if not outlet_id:
            continue
        outlet_id = outlet_id[0]

        existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
        logger.info(f"\n=== {name} ({existing} existing) ===")

        if existing > 100:
            logger.info(f"  Skipping — already have {existing} articles")
            continue

        domain = base_url.replace("https://", "").replace("http://", "").rstrip("/")

        # Try live site first
        logger.info(f"  Trying live site: {base_url}")
        inserted = scrape_live_site(session, conn, outlet_id, slug, base_url, max_pages=20)

        # If few articles from live site, try Wayback
        if inserted < 10:
            logger.info(f"  Trying Wayback Machine for {domain} (2000-2015)")
            wayback_inserted = scrape_wayback_site(session, conn, outlet_id, slug,
                                                    domain, 2000, 2015, 200)
            inserted += wayback_inserted

        total_inserted += inserted
        logger.info(f"  [{name}] DONE: {inserted} new articles")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"ARCHIVAL SCRAPING COMPLETE")
    logger.info(f"  Total new: {total_inserted}")
    logger.info(f"  Total in DB: {total}")

    conn.close()


if __name__ == "__main__":
    main()
