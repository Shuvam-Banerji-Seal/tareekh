"""Scrape historical Indian news from archived and dormant sources."""

import sqlite3
import re
import time
import logging
from datetime import datetime
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2.5
MIN_BODY_LEN = 500

HEADERS = {"User-Agent": "IndianNewsResearch/1.0 (Academic Research)"}

HISTORICAL_SOURCES = [
    # Indian language news with English sections
    {"name": "Scroll Hindi", "slug": "scroll_hindi", "base_url": "https://scroll.in",
     "sections": ["/hindi"], "lang": "hi"},
    {"name": "BBC Hindi", "slug": "bbc_hindi", "base_url": "https://www.bbc.com/hindi",
     "sections": ["/india", "/world"], "lang": "hi"},
    {"name": "DW Hindi", "slug": "dw_hindi", "base_url": "https://www.dw.com/hi",
     "sections": ["/indien", "/asien"], "lang": "hi"},
    {"name": "VOA Hindi", "slug": "voa_hindi", "base_url": "https://www.voahindi.com",
     "sections": ["/z/4456"], "lang": "hi"},
    # Independent/alternative media
    {"name": "The Logical Indian", "slug": "logical_indian", "base_url": "https://thelogicalindian.com",
     "sections": ["/news", "/politics", "/education"], "lang": "en"},
    {"name": "Feminism in India", "slug": "feminism_india", "base_url": "https://feminisminindia.com",
     "sections": ["/news", "/politics"], "lang": "en"},
    {"name": "The Better India", "slug": "better_india", "base_url": "https://www.thebetterindia.com",
     "sections": ["/category/news"], "lang": "en"},
    {"name": "India Spend", "slug": "india_spend", "base_url": "https://www.indiaspend.com",
     "sections": ["/investigation", "/analysis"], "lang": "en"},
    {"name": "Data Baaz", "slug": "data_baaz", "base_url": "https://databaaz.com",
     "sections": [""], "lang": "en"},
    {"name": "Article 14", "slug": "article_14", "base_url": "https://article-14.com",
     "sections": ["/post", "/analysis"], "lang": "en"},
    {"name": "The Wire Science", "slug": "wire_science", "base_url": "https://science.thewire.in",
     "sections": [""], "lang": "en"},
    {"name": "The Wire Urdu", "slug": "wire_urdu", "base_url": "https://urdu.thewire.in",
     "sections": ["/siasat", "/samaaj"], "lang": "ur"},
    # Regional English
    {"name": "Kashmir Observer", "slug": "kashmir_observer", "base_url": "https://kashmirobserver.net",
     "sections": ["/category/news"], "lang": "en"},
    {"name": "East Mojo", "slug": "east_mojo", "base_url": "https://www.eastmojo.com",
     "sections": ["/news"], "lang": "en"},
    {"name": "The Shillong Times", "slug": "shillong_times", "base_url": "https://theshillongtimes.com",
     "sections": ["/category/news"], "lang": "en"},
    {"name": "Imphal Free Press", "slug": "imphal_free_press", "base_url": "https://www.ifp.co.in",
     "sections": ["/category/news"], "lang": "en"},
    {"name": "Assam Tribune", "slug": "assam_tribune", "base_url": "https://assamtribune.com",
     "sections": ["/category/news"], "lang": "en"},
    {"name": "Nagaland Post", "slug": "nagaland_post", "base_url": "https://nagalandpost.com",
     "sections": ["/category/news"], "lang": "en"},
    {"name": "Mizoram Post", "slug": "mizoram_post", "base_url": "https://mizorampost.com",
     "sections": ["/category/news"], "lang": "en"},
    # Business/Finance
    {"name": "Moneylife", "slug": "moneylife", "base_url": "https://www.moneylife.in",
     "sections": ["/article", "/analysis"], "lang": "en"},
    {"name": "Bloomberg Quint", "slug": "bloomberg_quint", "base_url": "https://www.bqprime.com",
     "sections": ["/markets", "/economy", "/politics"], "lang": "en"},
    {"name": "CNBC TV18", "slug": "cnbc_tv18", "base_url": "https://www.cnbctv18.com",
     "sections": ["/economy", "/market"], "lang": "en"},
    {"name": "Financial Express", "slug": "financial_express", "base_url": "https://www.financialexpress.com",
     "sections": ["/economy", "/market"], "lang": "en"},
    # Tech
    {"name": "Inc42", "slug": "inc42", "base_url": "https://inc42.com",
     "sections": ["/buzz", "/features"], "lang": "en"},
    {"name": "Factor Daily", "slug": "factor_daily", "base_url": "https://factordaily.com",
     "sections": [""], "lang": "en"},
    {"name": "Medianama", "slug": "medianama", "base_url": "https://www.medianama.com",
     "sections": [""], "lang": "en"},
]


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch(session, url, retries=2):
    for _ in range(retries):
        time.sleep(RATE_LIMIT)
        try:
            r = session.get(url, timeout=30, allow_redirects=True)
            if r.status_code == 200:
                return r
        except:
            pass
    return None


def extract_article(session, url, outlet_id, lang="en"):
    resp = fetch(session, url)
    if not resp:
        return None
    html = resp.text
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=url)
    if not body or len(body) < MIN_BODY_LEN:
        return None
    meta = extract_metadata(html, default_url=url)
    soup = BeautifulSoup(html, "lxml")
    title = (meta.title if meta and meta.title else None) or \
            (soup.find("h1").get_text(strip=True) if soup.find("h1") else None)
    author = meta.author if meta and meta.author else None
    date = meta.date[:10] if meta and meta.date else None
    return {"title": title, "author": author, "body_text": body, "published_date": date,
            "word_count": len(body.split()), "language": lang}


def insert_article(conn, article, outlet_id, url):
    if conn.execute("SELECT 1 FROM articles WHERE canonical_url=?", (url,)).fetchone():
        return False
    try:
        conn.execute("""INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
            published_date, word_count, source_type, language, is_complete, quality_score)
            VALUES (?,?,?,?,?,?,?,'direct_scrape',?,1,0.7)""",
            (url, outlet_id, article.get("title"), article.get("author"),
             article["body_text"], article.get("published_date"), article.get("word_count"),
             article.get("language", "en")))
        conn.commit()
        return True
    except:
        return False


def ensure_outlet(conn, name, slug, lang, base_url):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    if row:
        return row[0]
    try:
        cur = conn.execute("INSERT INTO outlets (name,slug,type,language,base_url) VALUES (?,?,?,?,?)",
                           (name, slug, "digital", lang, base_url))
        conn.commit()
        return cur.lastrowid
    except:
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
        return row[0] if row else None


def get_article_links(session, url, base_url):
    resp = fetch(session, url)
    if not resp:
        return []
    soup = BeautifulSoup(resp.text, "lxml")
    domain = urlparse(base_url).netloc
    links = []
    for a in soup.find_all("a", href=True):
        full = urljoin(base_url, a["href"])
        parsed = urlparse(full)
        if parsed.netloc == domain and parsed.path.count("/") >= 2:
            if len(parsed.path) > 15:
                if full not in links:
                    links.append(full)
    return links[:30]


def scrape_source(conn, session, source):
    outlet_id = ensure_outlet(conn, source["name"], source["slug"], source["lang"], source["base_url"])
    if not outlet_id:
        return 0
    new_count = 0
    for section in source["sections"]:
        section_url = source["base_url"] + section
        links = get_article_links(session, section_url, source["base_url"])
        for link in links:
            article = extract_article(session, link, outlet_id, source["lang"])
            if insert_article(conn, article, outlet_id, link):
                new_count += 1
                if new_count % 10 == 0:
                    logger.info(f"[{source['slug']}] {new_count} new articles")
    return new_count


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    session = get_session()
    total_new = 0
    for source in HISTORICAL_SOURCES:
        logger.info(f"\n{'='*60}\nScraping: {source['name']}")
        try:
            count = scrape_source(conn, session, source)
            total_new += count
            logger.info(f"[{source['slug']}] Done: {count} new articles")
        except Exception as e:
            logger.error(f"[{source['slug']}] Failed: {e}")
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}\nDONE: {total_new} new articles. Total in DB: {total}")
    conn.close()


if __name__ == "__main__":
    main()
