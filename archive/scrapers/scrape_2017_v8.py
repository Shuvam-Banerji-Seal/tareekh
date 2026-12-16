"""Scrape 2017 articles from all major Indian news outlets via section page pagination."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
import feedparser
from trafilatura import extract as trafilatura_extract
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500
TARGET_YEAR = "2017"

OUTLETS = {
    "toi": {
        "slug": "times_of_india",
        "outlet_slug": "toi",
        "base": "https://timesofindia.indiatimes.com",
        "sections": [
            "/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city"
        ],
        "paginate": "?page={N}",
        "max_page": 300,
        "link_pattern": re.compile(r"articleshow/\d+\.cms"),
    },
    "the_hindu": {
        "slug": "the_hindu",
        "outlet_slug": "the_hindu",
        "base": "https://www.thehindu.com",
        "sections": [
            "/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport"
        ],
        "paginate": "/page/{N}/",
        "max_page": 200,
        "link_pattern": re.compile(r"/article\d+\.ece"),
    },
    "indian_express": {
        "slug": "indian_express",
        "outlet_slug": "indian_express",
        "base": "https://indianexpress.com",
        "sections": [
            "/section/india", "/section/world", "/section/opinion", "/section/politics"
        ],
        "paginate": "/page/{N}/",
        "max_page": 300,
        "link_pattern": re.compile(r"/article/(?:india|world|opinion|politics|explained)/"),
    },
    "hindustan_times": {
        "slug": "hindustan_times",
        "outlet_slug": "hindustan_times",
        "base": "https://www.hindustantimes.com",
        "sections": [
            "/india-news", "/world-news", "/opinion", "/business", "/sports"
        ],
        "paginate": "?page={N}",
        "max_page": 300,
        "link_pattern": re.compile(r"/story-"),
    },
    "economic_times": {
        "slug": "economic_times",
        "outlet_slug": "economic_times",
        "base": "https://economictimes.indiatimes.com",
        "sections": [
            "/news/economy", "/industry", "/markets", "/news", "/opinion"
        ],
        "paginate": "?page={N}",
        "max_page": 300,
        "link_pattern": re.compile(r"articleshow/\d+\.cms"),
    },
    "moneycontrol": {
        "slug": "moneycontrol",
        "outlet_slug": "moneycontrol",
        "base": "https://www.moneycontrol.com",
        "sections": [
            "/news/business", "/news/economy", "/news/markets"
        ],
        "paginate": "/page/{N}",
        "max_page": 200,
        "link_pattern": re.compile(r"/news/(?:business|economy|markets)/"),
    },
    "firstpost": {
        "slug": "firstpost",
        "outlet_slug": "firstpost",
        "base": "https://www.firstpost.com",
        "sections": [
            "/category/india", "/category/world", "/category/politics", "/category/business"
        ],
        "paginate": "/page/{N}/",
        "max_page": 300,
        "link_pattern": re.compile(r"firstpost\.com/(?:category/)?(?:india|world|politics|business|tech|sports)/"),
    },
    "the_wire": {
        "slug": "the_wire",
        "outlet_slug": "the_wire",
        "base": "https://thewire.in",
        "sections": [
            "/politics", "/india", "/world", "/economy", "/science", "/culture"
        ],
        "paginate": "/page/{N}/",
        "max_page": 300,
        "link_pattern": re.compile(r"thewire\.in/\d+/"),
    },
    "scroll": {
        "slug": "scroll",
        "outlet_slug": "scroll",
        "base": "https://scroll.in",
        "sections": [
            "/category/politics", "/category/india", "/category/world", "/category/culture"
        ],
        "paginate": "/page/{N}",
        "max_page": 300,
        "link_pattern": re.compile(r"scroll\.in/article/\d+"),
    },
    "ndtv": {
        "slug": "ndtv",
        "outlet_slug": "ndtv",
        "base": "https://www.ndtv.com",
        "sections": [
            "/india-news", "/world-news", "/business", "/science", "/sports"
        ],
        "paginate": "?page={N}",
        "max_page": 300,
        "link_pattern": re.compile(r"ndtv\.com/.+-\d+"),
    },
    "india_today": {
        "slug": "india_today",
        "outlet_slug": "india_today",
        "base": "https://www.indiatoday.in",
        "sections": [
            "/india", "/world", "/business", "/science", "/opinion"
        ],
        "paginate": "?page={N}",
        "max_page": 200,
        "link_pattern": re.compile(r"indiatoday\.in/.+"),
    },
}


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    if row:
        return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type) VALUES (?, ?, 'digital')", (slug, slug))
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()[0]


def url_exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url=?", (url,)).fetchone() is not None


def extract_date_from_html(soup, url):
    """Try to extract published date from article HTML."""
    # meta tags
    for attr in [("property", "article:published_time"), ("name", "date"), ("property", "og:updated_time")]:
        tag = soup.find("meta", attrs={attr[0]: attr[1]})
        if tag and tag.get("content"):
            val = tag["content"][:10]
            try:
                datetime.strptime(val, "%Y-%m-%d")
                return val
            except:
                pass
    # URL pattern
    m = re.search(r"/(\d{4})/(\d{2})/(\d{2})/", url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


def scrape_article(session, url, conn, outlet_cfg, outlet_id):
    """Fetch and insert a single article if it's from 2017 with enough body text."""
    if url_exists(conn, url):
        return False
    try:
        resp = session.get(url, timeout=15)
        if resp.status_code != 200:
            return False
        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True, url=url)
        if not body or len(body) < MIN_BODY:
            return False
        soup = BeautifulSoup(html, "lxml")
        # Title
        title = None
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        if not title:
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(strip=True)
        # Author
        author = None
        for meta_name in ["author", "article:author"]:
            m = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if m and m.get("content"):
                author = m["content"].strip()
                break
        # Date
        date = extract_date_from_html(soup, url)
        if not date or not date.startswith(TARGET_YEAR):
            return False
        # Insert
        try:
            conn.execute(
                "INSERT INTO articles (canonical_url, outlet_id, published_date, title, author, body_text, source_type, language, word_count, is_complete, quality_score) VALUES (?, ?, ?, ?, ?, ?, 'direct_scrape', 'en', ?, 1, NULL)",
                (url, outlet_id, date, title, author, body, len(body.split())),
            )
            conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False
    except Exception:
        return False


def scrape_outlet(session, conn, outlet_key, cfg):
    """Scrape all sections of an outlet for 2017 articles."""
    outlet_id = get_outlet_id(conn, cfg["outlet_slug"])
    total_new = 0
    consecutive_old = 0

    for section in cfg["sections"]:
        base_url = cfg["base"] + section
        logger.info(f"  [{outlet_key}] {section}")

        for page_num in range(1, cfg["max_page"] + 1):
            if page_num == 1:
                page_url = base_url
            else:
                page_url = base_url + cfg["paginate"].format(N=page_num)

            try:
                resp = session.get(page_url, timeout=15)
                if resp.status_code != 200:
                    break
            except:
                break

            soup = BeautifulSoup(resp.text, "lxml")
            links = set()
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if cfg["link_pattern"].search(href):
                    full = href if href.startswith("http") else cfg["base"] + href
                    links.add(full)

            if not links:
                break

            page_new = 0
            for link in links:
                time.sleep(RATE_LIMIT)
                if scrape_article(session, link, conn, cfg, outlet_id):
                    page_new += 1
                    total_new += 1
                    consecutive_old = 0
                    if total_new % 20 == 0:
                        logger.info(f"  [{outlet_key}] {total_new} new articles so far")
                else:
                    consecutive_old += 1

            if page_new == 0:
                consecutive_old += 10
            if consecutive_old > 50:
                logger.info(f"  [{outlet_key}] Too many old/duplicate articles, stopping section")
                break

    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })

    total = 0
    for outlet_key, cfg in OUTLETS.items():
        logger.info(f"=== {outlet_key} ===")
        try:
            n = scrape_outlet(session, conn, outlet_key, cfg)
            logger.info(f"  {outlet_key}: {n} new 2017 articles")
            total += n
        except Exception as e:
            logger.error(f"  {outlet_key} failed: {e}")

    count_2017 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    logger.info(f"\nTotal 2017 articles in DB: {count_2017}")
    logger.info(f"This run: {total} new")
    conn.close()


if __name__ == "__main__":
    main()
