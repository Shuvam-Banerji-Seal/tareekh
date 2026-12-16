"""Scrape regional Indian news sources via section pages and Google News decoded links."""

import sqlite3
import time
import logging
import re
import base64
import struct

import requests
import feedparser
import trafilatura
from langdetect import detect
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2.0
MIN_BODY_LEN = 300

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,*/*",
}

def decode_google_news_url(source_url):
    """Decode Google News redirect URL to get the actual article URL."""
    try:
        # Google News URLs have format: /articles/ENCODED?oc=5
        match = re.search(r'/articles/([A-Za-z0-9_-]+)', source_url)
        if not match:
            return None

        encoded = match.group(1)
        # Add padding
        padding = 4 - len(encoded) % 4
        if padding != 4:
            encoded += '=' * padding

        decoded = base64.urlsafe_b64decode(encoded)

        # Find URL in decoded bytes
        # Format: 0x08 + length + url_bytes
        for i, b in enumerate(decoded):
            if b == 0x08 and i + 1 < len(decoded):
                url_len = decoded[i+1]
                if i + 2 + url_len <= len(decoded):
                    url = decoded[i+2:i+2+url_len].decode('utf-8', errors='ignore')
                    if url.startswith('http'):
                        return url
    except Exception:
        pass
    return None


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def ensure_outlet(conn, name, slug, lang, base_url):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    try:
        cur = conn.execute(
            "INSERT INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, 'regional', ?, ?)",
            (name, slug, lang, base_url)
        )
        conn.commit()
        return cur.lastrowid
    except:
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
        return row[0] if row else None


def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def insert_article(conn, outlet_id, url, title, author, body_text, pub_date, lang, article_type="news"):
    if not body_text or len(body_text) < MIN_BODY_LEN:
        return False
    if url_exists(conn, url):
        return False

    word_count = len(body_text.split())
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, published_date, title, author,
               article_type, body_text, source_type, language, word_count, is_complete)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'rss', ?, ?, 1)""",
            (url, outlet_id, pub_date, title, author, article_type, body_text, lang, word_count)
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def fetch_url(session, url, timeout=15):
    try:
        resp = session.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code == 200:
            return resp.text
    except:
        pass
    return None


def extract_article(html, url):
    try:
        body = trafilatura.extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < MIN_BODY_LEN:
            return None
        from trafilatura.metadata import extract_metadata
        meta = extract_metadata(html, default_url=url)
        return {
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
            "body": body,
        }
    except:
        return None


def detect_lang(text):
    try:
        return detect(text[:500])
    except:
        return "en"


def scrape_section_pages(session, conn, outlet_id, section_urls, lang):
    """Scrape articles from section/category pages."""
    new_count = 0
    for page_url in section_urls:
        logger.info(f"  Section: {page_url}")
        html = fetch_url(session, page_url)
        if not html:
            continue

        soup = BeautifulSoup(html, "lxml")
        links = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if not href or href.startswith('#') or href.startswith('javascript'):
                continue
            if href.startswith('/'):
                from urllib.parse import urljoin
                href = urljoin(page_url, href)
            # Filter for article URLs (not homepages/sections)
            if any(skip in href.lower() for skip in ['/category/', '/tag/', '/page/', '/author/',
                                                       '/login', '/register', '/search', '#',
                                                       'javascript:', 'mailto:']):
                continue
            if href.startswith('http') and len(href) > 30:
                links.add(href)

        for url in list(links)[:30]:
            if url_exists(conn, url):
                continue
            time.sleep(RATE_LIMIT)
            article_html = fetch_url(session, url)
            if not article_html:
                continue
            article = extract_article(article_html, url)
            if not article:
                continue
            alang = detect_lang(article["body"]) or lang
            if insert_article(conn, outlet_id, url, article["title"], article["author"],
                            article["body"], article["date"], alang):
                new_count += 1
                if new_count % 10 == 0:
                    logger.info(f"    +{new_count} so far")

    return new_count


def scrape_google_news(session, conn, outlet_id, query, lang, max_entries=50):
    """Scrape articles via Google News RSS with URL decoding."""
    new_count = 0
    try:
        rss_url = f"https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"
        feed = feedparser.parse(rss_url)
        if not feed.entries:
            return 0

        for entry in feed.entries[:max_entries]:
            source_url = entry.get("link", "")
            if not source_url:
                continue

            # Decode the Google News URL to get actual article URL
            actual_url = decode_google_news_url(source_url)
            if not actual_url:
                # Try following the redirect
                try:
                    resp = session.get(source_url, timeout=10, allow_redirects=True)
                    actual_url = resp.url
                except:
                    continue

            if not actual_url or url_exists(conn, actual_url):
                continue

            time.sleep(RATE_LIMIT)
            html = fetch_url(session, actual_url)
            if not html:
                continue

            article = extract_article(html, actual_url)
            if not article:
                continue

            alang = detect_lang(article["body"]) or lang
            if insert_article(conn, outlet_id, actual_url, article["title"], article["author"],
                            article["body"], article["date"], alang):
                new_count += 1

    except Exception as e:
        logger.debug(f"Google News error: {e}")

    return new_count


SOURCES = [
    {"name": "Dainik Bhaskar", "slug": "dainik_bhaskar", "lang": "hi",
     "sections": ["https://www.bhaskar.com/national/", "https://www.bhaskar.com/rss/feed.xml"],
     "gquery": "site:bhaskar.com OR site:dainikbhaskar.com"},
    {"name": "Amar Ujala", "slug": "amar_ujala", "lang": "hi",
     "sections": ["https://www.amarujala.com/national", "https://www.amarujala.com/uttar-pradesh"],
     "gquery": "site:amarujala.com"},
    {"name": "Punjab Kesari", "slug": "punjab_kesari", "lang": "hi",
     "sections": ["https://www.punjabkesari.in/national", "https://www.punjabkesari.in/punjab"],
     "gquery": "site:punjabkesari.in"},
    {"name": "Eenadu", "slug": "eenadu", "lang": "te",
     "sections": ["https://www.eenadu.net/telugu-news/andhra-pradesh", "https://www.eenadu.net/telugu-news/telangana"],
     "gquery": "site:eenadu.net"},
    {"name": "Sakshi", "slug": "sakshi", "lang": "te",
     "sections": ["https://www.sakshi.com/news/andhra-pradesh", "https://www.sakshi.com/news/telangana"],
     "gquery": "site:sakshi.com"},
    {"name": "Dinamalar", "slug": "dinamalar", "lang": "ta",
     "sections": ["https://www.dinamalar.com/news"],
     "gquery": "site:dinamalar.com"},
    {"name": "Daily Thanthi", "slug": "daily_thanthi", "lang": "ta",
     "sections": ["https://www.dailythanthi.com/news"],
     "gquery": "site:dailythanthi.com"},
    {"name": "Prajavani", "slug": "prajavani", "lang": "kn",
     "sections": ["https://www.prajavani.net/karnataka"],
     "gquery": "site:prajavani.net"},
    {"name": "Mathrubhumi", "slug": "mathrubhumi", "lang": "ml",
     "sections": ["https://www.mathrubhumi.com/news"],
     "gquery": "site:mathrubhumi.com"},
    {"name": "Gujarat Samachar", "slug": "gujarat_samachar", "lang": "gu",
     "sections": ["https://www.gujaratsamachar.com/national"],
     "gquery": "site:gujaratsamachar.com"},
    {"name": "Anandabazar Patrika", "slug": "anandabazar", "lang": "bn",
     "sections": ["https://www.anandabazar.com/national"],
     "gquery": "site:anandabazar.com"},
    {"name": "BBC Hindi", "slug": "bbc_hindi", "lang": "hi",
     "sections": ["https://www.bbc.com/hindi"],
     "gquery": "site:bbc.com/hindi"},
    {"name": "NDTV Hindi", "slug": "ndtv_hindi", "lang": "hi",
     "sections": ["https://hindi.ndtv.com/news/", "https://hindi.ndtv.com/india/"],
     "gquery": "site:hindi.ndtv.com"},
    {"name": "Aaj Tak", "slug": "aaj_tak", "lang": "hi",
     "sections": ["https://www.aajtak.in/india", "https://www.aajtak.in/world"],
     "gquery": "site:aajtak.in"},
    {"name": "ABP News", "slug": "abp_news", "lang": "hi",
     "sections": ["https://www.abplive.in/news/india", "https://www.abplive.in/news/world"],
     "gquery": "site:abplive.in"},
    {"name": "Zee News", "slug": "zee_news", "lang": "hi",
     "sections": ["https://zeenews.india.com/india", "https://zeenews.india.com/world"],
     "gquery": "site:zeenews.india.com"},
    {"name": "Navbharat Times", "slug": "navbharat_times", "lang": "hi",
     "sections": ["https://navbharattimes.indiatimes.com/nation", "https://navbharattimes.indiatimes.com/state"],
     "gquery": "site:navbharattimes.indiatimes.com"},
    {"name": "Loksatta", "slug": "loksatta", "lang": "mr",
     "sections": ["https://www.loksatta.com/maharashtra"],
     "gquery": "site:loksatta.com"},
    {"name": "Divya Bhaskar", "slug": "divya_bhaskar", "lang": "gu",
     "sections": ["https://www.divyabhaskar.co.in/gujarat"],
     "gquery": "site:divyabhaskar.co.in"},
]


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0

    for source in SOURCES:
        name = source["name"]
        slug = source["slug"]
        lang = source["lang"]

        base_url = source["sections"][0].split("/")[0] + "//" + source["sections"][0].split("/")[2]
        outlet_id = ensure_outlet(conn, name, slug, lang, base_url)
        if not outlet_id:
            logger.warning(f"Could not create outlet for {name}")
            continue

        existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
        logger.info(f"\n=== {name} ({lang}) - {existing} existing ===")

        source_new = 0

        # 1. Try section pages
        section_new = scrape_section_pages(session, conn, outlet_id, source["sections"], lang)
        source_new += section_new
        logger.info(f"  Sections: +{section_new}")

        # 2. Google News RSS with decoded URLs
        gquery = source.get("gquery", "")
        if gquery:
            gn_new = scrape_google_news(session, conn, outlet_id, gquery, lang)
            source_new += gn_new
            logger.info(f"  Google News: +{gn_new}")

        total_new += source_new
        logger.info(f"  Total for {name}: +{source_new}")

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    regional = conn.execute("""
        SELECT o.slug, COUNT(*) FROM articles a LEFT JOIN outlets o ON a.outlet_id = o.outlet_id
        WHERE o.language != 'en' OR o.type = 'regional'
        GROUP BY o.slug ORDER BY COUNT(*) DESC
    """).fetchall()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  New articles: {total_new}")
    logger.info(f"  Total in DB: {total}")
    logger.info(f"\nRegional sources:")
    for slug, cnt in regional:
        logger.info(f"  {slug}: {cnt}")

    conn.close()


if __name__ == "__main__":
    main()
