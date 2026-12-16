"""Scrape 2017 articles from all major Indian news outlets via section pages."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

OUTLETS = {
    "toi": {
        "base": "https://timesofindia.indiatimes.com",
        "sections": ["/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city"],
        "paginate": "?page={}",
        "max_page": 300,
        "link_pattern": r"articleshow/\d+",
    },
    "the_hindu": {
        "base": "https://www.thehindu.com",
        "sections": ["/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport"],
        "paginate": "?page={}",
        "max_page": 300,
        "link_pattern": r"/article",
    },
    "indian_express": {
        "base": "https://indianexpress.com",
        "sections": ["/section/india", "/section/world", "/section/opinion", "/section/politics"],
        "paginate": "/page/{}/",
        "max_page": 300,
        "link_pattern": r"/article/",
    },
    "hindustan_times": {
        "base": "https://www.hindustantimes.com",
        "sections": ["/india-news", "/world-news", "/opinion", "/business", "/sports"],
        "paginate": "?page={}",
        "max_page": 300,
        "link_pattern": r"/story-",
    },
    "economic_times": {
        "base": "https://economictimes.indiatimes.com",
        "sections": ["/news/economy", "/industry", "/markets", "/news", "/opinion"],
        "paginate": "?page={}",
        "max_page": 300,
        "link_pattern": r"articleshow/\d+",
    },
    "moneycontrol": {
        "base": "https://www.moneycontrol.com",
        "sections": ["/news/business", "/news/economy", "/news/markets"],
        "paginate": "/page/{}",
        "max_page": 200,
        "link_pattern": r"/news/",
    },
    "firstpost": {
        "base": "https://www.firstpost.com",
        "sections": ["/category/india", "/category/world", "/category/politics", "/category/business"],
        "paginate": "/page/{}/",
        "max_page": 200,
        "link_pattern": r"/category/",
    },
    "the_wire": {
        "base": "https://thewire.in",
        "sections": ["/politics", "/india", "/world", "/economy", "/science", "/culture"],
        "paginate": "/page/{}/",
        "max_page": 200,
        "link_pattern": r"/(politics|india|world|economy|science|culture|sports)/",
    },
    "scroll": {
        "base": "https://scroll.in",
        "sections": ["/category/politics", "/category/india", "/category/world", "/category/culture"],
        "paginate": "/page/{}/",
        "max_page": 200,
        "link_pattern": r"/article/",
    },
    "ndtv": {
        "base": "https://www.ndtv.com",
        "sections": ["/india-news", "/world-news", "/business", "/science", "/sports"],
        "paginate": "?page={}",
        "max_page": 300,
        "link_pattern": r"/\d{5,}",
    },
    "india_today": {
        "base": "https://www.indiatoday.in",
        "sections": ["/india", "/world", "/business", "/science", "/opinion"],
        "paginate": "?page={}",
        "max_page": 200,
        "link_pattern": r"/(india|world|business|science|opinion)/",
    },
}


def extract_date(text, url=""):
    """Try to extract a date from text or URL."""
    patterns = [
        r"(\d{4})-(\d{2})-(\d{2})",
        r"(\d{2})/(\d{2})/(\d{4})",
        r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s+(\d{1,2}),?\s+(\d{4})",
    ]
    for pat in patterns:
        m = re.search(pat, text or "")
        if m:
            groups = m.groups()
            try:
                if len(groups) == 3 and groups[0].isdigit() and len(groups[0]) == 4:
                    return f"{groups[0]}-{groups[1]}-{groups[2]}"
                elif len(groups) == 3 and groups[2].isdigit() and len(groups[2]) == 4:
                    return f"{groups[2]}-{groups[0].zfill(2)}-{groups[1].zfill(2)}"
            except:
                pass
    return None


def is_2017_date(date_str):
    return date_str and date_str.startswith("2017")


def is_before_2017(date_str):
    if not date_str:
        return False
    try:
        return int(date_str[:4]) < 2017
    except:
        return False


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0
    total_skipped = 0

    for outlet_slug, cfg in OUTLETS.items():
        outlet_row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (outlet_slug,)).fetchone()
        if not outlet_row:
            logger.warning(f"Outlet {outlet_slug} not found in DB")
            continue
        outlet_id = outlet_row[0]

        logger.info(f"=== {outlet_slug} (outlet_id={outlet_id}) ===")
        outlet_new = 0
        old_count = 0

        for section in cfg["sections"]:
            for page_num in range(1, cfg["max_page"] + 1):
                if page_num == 1:
                    url = cfg["base"] + section
                else:
                    url = cfg["base"] + section + cfg["paginate"].format(page_num)

                try:
                    time.sleep(RATE_LIMIT)
                    resp = session.get(url, timeout=15)
                    if resp.status_code != 200:
                        if resp.status_code == 404:
                            break
                        continue
                except Exception as e:
                    logger.debug(f"  Fetch error {url}: {e}")
                    break

                from bs4 import BeautifulSoup
                soup = BeautifulSoup(resp.text, "lxml")
                links = set()
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if re.search(cfg["link_pattern"], href):
                        full = href if href.startswith("http") else cfg["base"] + href
                        links.add(full)

                if not links:
                    break

                page_new = 0
                for link in links:
                    # Check if already in DB
                    exists = conn.execute(
                        "SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?",
                        (link, outlet_id)
                    ).fetchone()
                    if exists:
                        continue

                    try:
                        time.sleep(RATE_LIMIT)
                        art_resp = session.get(link, timeout=15)
                        if art_resp.status_code != 200:
                            continue
                    except:
                        continue

                    body = trafilatura_extract(art_resp.text, include_comments=False, include_tables=True, url=link)
                    if not body or len(body) < 500:
                        continue

                    meta = extract_metadata(art_resp.text, default_url=link)
                    title = meta.title if meta else None
                    author = meta.author if meta else None
                    pub_date = meta.date if meta else None

                    if not pub_date:
                        pub_date = extract_date(art_resp.text, link)

                    if not is_2017_date(pub_date):
                        if is_before_2017(pub_date):
                            old_count += 1
                            continue
                        continue

                    word_count = len(body.split())

                    try:
                        conn.execute("""
                            INSERT OR IGNORE INTO articles
                            (canonical_url, outlet_id, title, author, published_date,
                             published_date_precision, body_text, article_type, source_type,
                             language, word_count, is_complete, collection_date)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """, (
                            link, outlet_id, title, author, pub_date, "day",
                            body, "news", "direct_scrape", "en", word_count, 1,
                            datetime.utcnow().isoformat()
                        ))
                        conn.commit()
                        outlet_new += 1
                        page_new += 1
                        total_new += 1
                        if outlet_new % 20 == 0:
                            logger.info(f"  [{outlet_slug}] {outlet_new} new so far")
                    except sqlite3.IntegrityError:
                        pass
                    except Exception as e:
                        logger.debug(f"  Insert error: {e}")

                if old_count > 5:
                    logger.info(f"  [{outlet_slug}] {section} p{page_num}: too many old articles, stopping section")
                    break

        logger.info(f"[{outlet_slug}] Done: +{outlet_new} new ({total_new} total)")

    logger.info(f"\nDONE: {total_new} new 2017 articles inserted")
    conn.close()


if __name__ == "__main__":
    main()
