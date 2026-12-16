"""Scrape regional Indian news sources via RSS and section pages."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
MIN_BODY = 300

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,*/*",
}

SOURCES = [
    # Hindi
    {"slug": "dainik_bhaskar", "name": "Dainik Bhaskar", "domain": "dainikbhaskar.com", "lang": "hi", "type": "print",
     "rss": ["https://www.dainikbhaskar.com/rss.xml", "https://www.dainikbhaskar.com/rss/bhopal", "https://www.dainikbhaskar.com/rss/indore"],
     "sections": ["/national/", "/madhya-pradesh/", "/rajasthan/", "/chhattisgarh/"]},
    {"slug": "amar_ujala", "name": "Amar Ujala", "domain": "www.amarujala.com", "lang": "hi", "type": "print",
     "rss": ["https://www.amarujala.com/rss.xml", "https://www.amarujala.com/rss/national"],
     "sections": ["/national/", "/uttar-pradesh/", "/delhi/", "/uttarakhand/"]},
    {"slug": "punjab_kesari", "name": "Punjab Kesari", "domain": "www.punjabkesari.in", "lang": "hi", "type": "print",
     "rss": ["https://www.punjabkesari.in/rss", "https://www.punjabkesari.in/rss/national-news"],
     "sections": ["/national-news/", "/state-news/", "/international-news/"]},
    {"slug": "navbharat_times", "name": "Navbharat Times", "domain": "navbharattimes.indiatimes.com", "lang": "hi", "type": "print",
     "rss": ["https://navbharattimes.indiatimes.com/rssfeedstopstories.cms"],
     "sections": ["/news/", "/city/", "/sports/"]},
    {"slug": "aaj_tak", "name": "Aaj Tak", "domain": "www.aajtak.in", "lang": "hi", "type": "tv",
     "rss": ["https://www.aajtak.in/rss"],
     "sections": ["/india-news/", "/world-news/", "/sports/"]},
    {"slug": "abp_news", "name": "ABP News", "domain": "www.abplive.in", "lang": "hi", "type": "tv",
     "rss": ["https://www.abplive.in/rss"],
     "sections": ["/news/national/", "/news/world/", "/news/sports/"]},
    {"slug": "zee_news", "name": "Zee News", "domain": "zeenews.india.com", "lang": "hi", "type": "tv",
     "rss": ["https://zeenews.india.com/rss/india-national-news.xml", "https://zeenews.india.com/rss.xml"],
     "sections": ["/india/", "/world/", "/sports/"]},
    {"slug": "ndtv_hindi", "name": "NDTV Hindi", "domain": "ndtv.in", "lang": "hi", "type": "tv",
     "rss": ["https://ndtv.in/rss"],
     "sections": ["/india-news/", "/world-news/", "/sports/"]},
    # Telugu
    {"slug": "eenadu", "name": "Eenadu", "domain": "www.eenadu.net", "lang": "te", "type": "print",
     "rss": ["https://www.eenadu.net/rss"],
     "sections": ["/national/", "/telangana/", "/andhra-pradesh/"]},
    {"slug": "sakshi", "name": "Sakshi", "domain": "www.sakshi.com", "lang": "te", "type": "print",
     "rss": ["https://www.sakshi.com/rss"],
     "sections": ["/news/", "/politics/", "/telangana/"]},
    # Tamil
    {"slug": "dinamalar", "name": "Dinamalar", "domain": "www.dinamalar.com", "lang": "ta", "type": "print",
     "rss": ["https://www.dinamalar.com/rss"],
     "sections": ["/news/", "/tamilnadu/"]},
    {"slug": "daily_thanthi", "name": "Daily Thanthi", "domain": "www.dailythanthi.com", "lang": "ta", "type": "print",
     "rss": ["https://www.dailythanthi.com/rss"],
     "sections": ["/news/", "/tamilnadu/", "/national/"]},
    # Kannada
    {"slug": "prajavani", "name": "Prajavani", "domain": "www.prajavani.net", "lang": "kn", "type": "print",
     "rss": ["https://www.prajavani.net/rss"],
     "sections": ["/news/", "/karnataka/", "/national/"]},
    # Malayalam
    {"slug": "mathrubhumi", "name": "Mathrubhumi", "domain": "www.mathrubhumi.com", "lang": "ml", "type": "print",
     "rss": ["https://www.mathrubhumi.com/rss"],
     "sections": ["/news/", "/kerala/", "/national/"]},
    # Gujarati
    {"slug": "gujarat_samachar", "name": "Gujarat Samachar", "domain": "www.gujaratsamachar.com", "lang": "gu", "type": "print",
     "rss": ["https://www.gujaratsamachar.com/rss"],
     "sections": ["/news/", "/national/"]},
    {"slug": "divya_bhaskar", "name": "Divya Bhaskar", "domain": "www.divyabhaskar.co.in", "lang": "gu", "type": "print",
     "rss": ["https://www.divyabhaskar.co.in/rss.xml"],
     "sections": ["/news/", "/national/"]},
    # Bengali
    {"slug": "anandabazar", "name": "Anandabazar Patrika", "domain": "www.anandabazar.com", "lang": "bn", "type": "print",
     "rss": ["https://www.anandabazar.com/rss"],
     "sections": ["/national/", "/international/", "/state/"]},
    # Marathi
    {"slug": "loksatta", "name": "Loksatta", "domain": "www.loksatta.com", "lang": "mr", "type": "print",
     "rss": ["https://www.loksatta.com/rss"],
     "sections": ["/news/", "/national/", "/maharashtra/"]},
]


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def get_or_create_outlet(conn, source):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (source["slug"],)).fetchone()
    if row:
        return row[0]
    try:
        cur = conn.execute(
            "INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, ?, ?, ?)",
            (source["name"], source["slug"], source["type"], source["lang"], f'https://{source["domain"]}')
        )
        conn.commit()
        return cur.lastrowid or conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (source["slug"],)).fetchone()[0]
    except:
        return conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (source["slug"],)).fetchone()[0]


def article_exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone() is not None


def insert_article(conn, outlet_id, url, title, author, body_text, published_date, word_count):
    try:
        conn.execute(
            "INSERT INTO articles (canonical_url, outlet_id, title, author, body_text, published_date, word_count, source_type, is_complete, collection_date) VALUES (?, ?, ?, ?, ?, ?, ?, 'rss', 1, ?)",
            (url, outlet_id, title, author, body_text, published_date, word_count, datetime.utcnow().isoformat())
        )
        conn.commit()
        return True
    except:
        return False


def fetch_url(session, url, retries=2):
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=20, allow_redirects=True)
            if resp.status_code == 200:
                return resp
        except Exception as e:
            if attempt == retries - 1:
                return None
            time.sleep(1)
    return None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True, include_links=False, url=url)
    if not body or len(body) < MIN_BODY:
        return None
    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta else None
    author = meta.author if meta else None
    date = meta.date if meta else None
    word_count = len(body.split())
    return {"title": title, "author": author, "body_text": body, "published_date": date, "word_count": word_count}


def scrape_rss(session, conn, outlet_id, rss_urls, source_name):
    total = 0
    for rss_url in rss_urls:
        try:
            feed = feedparser.parse(rss_url)
            entries = feed.entries
            if not entries:
                continue
            logger.info(f"  RSS {rss_url}: {len(entries)} entries")
            for entry in entries:
                url = entry.get("link")
                if not url or article_exists(conn, url):
                    continue
                time.sleep(RATE_LIMIT)
                resp = fetch_url(session, url)
                if not resp:
                    continue
                data = extract_article(resp.text, url)
                if not data:
                    continue
                if data["title"]:
                    if insert_article(conn, outlet_id, url, data["title"], data["author"], data["body_text"], data["published_date"], data["word_count"]):
                        total += 1
                        if total % 10 == 0:
                            logger.info(f"  [{source_name}] +{total} articles")
        except Exception as e:
            logger.debug(f"  RSS error {rss_url}: {e}")
    return total


def scrape_sections(session, conn, outlet_id, sections, domain, source_name):
    total = 0
    from bs4 import BeautifulSoup
    from urllib.parse import urljoin

    for section in sections:
        base_url = f"https://{domain}{section}"
        for page in range(1, 50):
            url = f"{base_url}?page={page}" if "?" not in base_url else f"{base_url}&page={page}"
            time.sleep(RATE_LIMIT)
            resp = fetch_url(session, url)
            if not resp:
                break
            soup = BeautifulSoup(resp.text, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                full = urljoin(f"https://{domain}", href)
                if domain in full and "/news/" in full or "/article/" in full or len(full.split("/")) > 5:
                    if full not in links:
                        links.append(full)
            if not links:
                break
            for link in links[:30]:
                if article_exists(conn, link):
                    continue
                time.sleep(RATE_LIMIT)
                resp2 = fetch_url(session, link)
                if not resp2:
                    continue
                data = extract_article(resp2.text, link)
                if not data:
                    continue
                if data["title"]:
                    if insert_article(conn, outlet_id, link, data["title"], data["author"], data["body_text"], data["published_date"], data["word_count"]):
                        total += 1
                        if total % 10 == 0:
                            logger.info(f"  [{source_name}] +{total} articles")
    return total


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    grand_total = 0

    for source in SOURCES:
        logger.info(f"\n=== {source['name']} ({source['lang']}) ===")
        outlet_id = get_or_create_outlet(conn, source)
        if not outlet_id:
            logger.warning(f"  Could not get outlet_id for {source['slug']}")
            continue

        # RSS
        rss_total = scrape_rss(session, conn, outlet_id, source.get("rss", []), source["name"])
        logger.info(f"  RSS: +{rss_total} articles")

        # Sections
        section_total = scrape_sections(session, conn, outlet_id, source.get("sections", []), source["domain"], source["name"])
        logger.info(f"  Sections: +{section_total} articles")

        source_total = rss_total + section_total
        grand_total += source_total
        logger.info(f"  Total for {source['name']}: +{source_total}")

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_lang = conn.execute("""
        SELECT o.language, COUNT(*) FROM articles a
        LEFT JOIN outlets o ON a.outlet_id = o.outlet_id
        WHERE o.language != 'en' AND o.language IS NOT NULL
        GROUP BY o.language ORDER BY COUNT(*) DESC
    """).fetchall()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: +{grand_total} new articles")
    logger.info(f"Total articles: {total}")
    logger.info("By language:")
    for lang, cnt in by_lang:
        logger.info(f"  {lang}: {cnt}")

    conn.close()


if __name__ == "__main__":
    main()
