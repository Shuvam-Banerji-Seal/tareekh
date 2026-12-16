"""Scrape 2017 articles from all major Indian news outlets via section page pagination."""

import sqlite3
import time
import re
import logging
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
YEAR = "2017"

OUTLETS = {
    "timesofindia.indiatimes.com": {
        "name": "toi",
        "sections": ["/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city"],
        "paginate": "?page={N}",
        "max_pages": 300,
    },
    "www.thehindu.com": {
        "name": "the_hindu",
        "sections": ["/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport"],
        "paginate": "?page={N}",
        "max_pages": 200,
    },
    "indianexpress.com": {
        "name": "indian_express",
        "sections": ["/section/india", "/section/world", "/section/opinion", "/section/politics"],
        "paginate": "/page/{N}",
        "max_pages": 200,
    },
    "www.hindustantimes.com": {
        "name": "hindustan_times",
        "sections": ["/india-news", "/world-news", "/opinion", "/business", "/sports"],
        "paginate": "?page={N}",
        "max_pages": 200,
    },
    "economictimes.indiatimes.com": {
        "name": "economic_times",
        "sections": ["/news/economy", "/industry", "/markets", "/news", "/opinion"],
        "paginate": "?page={N}",
        "max_pages": 200,
    },
    "www.moneycontrol.com": {
        "name": "moneycontrol",
        "sections": ["/news/business", "/news/economy", "/news/markets"],
        "paginate": "/page/{N}",
        "max_pages": 200,
    },
    "www.firstpost.com": {
        "name": "firstpost",
        "sections": ["/category/india", "/category/world", "/category/politics", "/category/business"],
        "paginate": "/page/{N}",
        "max_pages": 200,
    },
    "thewire.in": {
        "name": "the_wire",
        "sections": ["/politics", "/india", "/world", "/economy", "/science", "/culture"],
        "paginate": "/page/{N}",
        "max_pages": 200,
    },
    "scroll.in": {
        "name": "scroll",
        "sections": ["/category/politics", "/category/india", "/category/world", "/category/culture"],
        "paginate": "/page/{N}",
        "max_pages": 200,
    },
    "www.ndtv.com": {
        "name": "ndtv",
        "sections": ["/india-news", "/world-news", "/business", "/science", "/sports"],
        "paginate": "?page={N}",
        "max_pages": 200,
    },
    "www.indiatoday.in": {
        "name": "india_today",
        "sections": ["/india", "/world", "/business", "/science", "/opinion"],
        "paginate": "?page={N}",
        "max_pages": 200,
    },
}


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def article_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def insert_article(conn, data):
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, published_date, published_date_precision,
               title, author, body_text, article_type, language, word_count, is_complete, source_type,
               collection_date, quality_score)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                data["url"], data["outlet_id"], data["published_date"], "day",
                data.get("title"), data.get("author"), data["body_text"],
                "news", data.get("language", "en"), data.get("word_count", 0),
                1, "direct_scrape", datetime.utcnow().isoformat(), None,
            ),
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        conn.rollback()
        return False


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True, url=url)
    if not body or len(body) < 500:
        return None

    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta else None
    author = meta.author if meta else None
    date = meta.date if meta else None

    if not title:
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()

    if not date:
        soup = BeautifulSoup(html, "lxml")
        for prop in ["article:published_time", "datePublished"]:
            m = soup.find("meta", property=prop) or soup.find("meta", attrs={"name": prop})
            if m and m.get("content"):
                date = m["content"][:10]
                break

    if not date:
        return None

    return {
        "title": title,
        "author": author,
        "published_date": date[:10] if date else None,
        "body_text": body,
        "word_count": len(body.split()),
    }


def find_links(html, base_url, domain):
    soup = BeautifulSoup(html, "lxml")
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("/"):
            href = urljoin(f"https://{domain}", href)
        if domain in href and len(href) > 30:
            links.add(href.split("?")[0].split("#")[0])
    return list(links)


def is_2017_date(date_str):
    if not date_str:
        return False
    return date_str.startswith("2017")


def scrape_outlet(conn, domain, config, session):
    outlet_id = get_outlet_id(conn, config["name"])
    if not outlet_id:
        logger.warning(f"Outlet {config['name']} not found")
        return 0

    total_new = 0
    for section in config["sections"]:
        old_count = 0
        for page in range(1, config["max_pages"] + 1):
            url = f"https://{domain}{section}{config['paginate'].format(N=page)}"
            time.sleep(RATE_LIMIT)

            try:
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    break
            except Exception:
                break

            links = find_links(resp.text, url, domain)
            if not links:
                break

            section_new = 0
            for link in links:
                if article_exists(conn, link):
                    continue

                time.sleep(RATE_LIMIT)
                try:
                    r = session.get(link, timeout=15)
                    if r.status_code != 200:
                        continue
                except Exception:
                    continue

                data = extract_article(r.text, link)
                if not data:
                    continue

                if not is_2017_date(data["published_date"]):
                    old_count += 1
                    if old_count > 10:
                        break
                    continue

                data["url"] = link
                data["outlet_id"] = outlet_id
                if insert_article(conn, data):
                    total_new += 1
                    section_new += 1
                    if total_new % 20 == 0:
                        logger.info(f"  [{config['name']}] {total_new} new articles so far")

            if old_count > 10:
                logger.info(f"  [{config['name']}] {section} p{page}: too many old articles, stopping section")
                break

    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })

    # Check current 2017 count
    current = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    logger.info(f"Starting 2017 scrape. Current 2017 articles: {current}")

    grand_total = 0
    for domain, config in OUTLETS.items():
        logger.info(f"\n=== {config['name']} ({domain}) ===")
        new = scrape_outlet(conn, domain, config, session)
        grand_total += new
        logger.info(f"  {config['name']}: +{new} new articles")

    final = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    logger.info(f"\nDone. 2017 articles: {current} -> {final} (+{final - current})")
    conn.close()


if __name__ == "__main__":
    main()
