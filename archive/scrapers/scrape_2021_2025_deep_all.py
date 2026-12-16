"""Scrape 2021-2025 articles from all major Indian news outlets via section pages."""

import sqlite3
import time
import re
import logging
import sys

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

OUTLETS = {
    "toi": {
        "base": "https://timesofindia.indiatimes.com",
        "sections": [
            "/india?page={N}", "/world?page={N}", "/business?page={N}",
            "/sports?page={N}", "/opinion?page={N}", "/elections?page={N}",
            "/city?page={N}", "/environment?page={N}",
        ],
        "max_pages": 300,
        "link_pattern": re.compile(r"articleshow/\d+\.cms"),
    },
    "the_hindu": {
        "base": "https://www.thehindu.com",
        "sections": [
            "/news/national/", "/news/international/", "/opinion/",
            "/editorial/", "/business/", "/sport/", "/sci-tech/", "/society/",
        ],
        "max_pages": 200,
        "link_pattern": re.compile(r"/article\d+\.ece"),
        "pagination": "archive",  # uses /archive/YYYY/MM/DD/
    },
    "indian_express": {
        "base": "https://indianexpress.com",
        "sections": [
            "/section/india/page/{N}/", "/section/world/page/{N}/",
            "/section/opinion/page/{N}/", "/section/politics/page/{N}/",
            "/section/explained/page/{N}/", "/section/business/page/{N}/",
            "/section/sports/page/{N}/",
        ],
        "max_pages": 300,
        "link_pattern": re.compile(r"/article/"),
    },
    "hindustan_times": {
        "base": "https://www.hindustantimes.com",
        "sections": [
            "/india-news?page={N}", "/world-news?page={N}", "/opinion?page={N}",
            "/business?page={N}", "/sports?page={N}", "/education?page={N}",
            "/cities?page={N}",
        ],
        "max_pages": 300,
        "link_pattern": re.compile(r"/story-"),
    },
    "economic_times": {
        "base": "https://economictimes.indiatimes.com",
        "sections": [
            "/news/economy?page={N}", "/industry?page={N}", "/markets?page={N}",
            "/news?page={N}", "/opinion?page={N}", "/tech?page={N}",
        ],
        "max_pages": 200,
        "link_pattern": re.compile(r"articleshow/\d+\.cms"),
    },
    "moneycontrol": {
        "base": "https://www.moneycontrol.com",
        "sections": [
            "/news/business/page/{N}", "/news/economy/page/{N}",
            "/news/markets/page/{N}", "/news/ipo/page/{N}",
            "/news/commodities/page/{N}",
        ],
        "max_pages": 300,
        "link_pattern": re.compile(r"/news/"),
    },
    "firstpost": {
        "base": "https://www.firstpost.com",
        "sections": [
            "/category/india/page/{N}/", "/category/world/page/{N}/",
            "/category/politics/page/{N}/", "/category/business/page/{N}/",
            "/category/tech/page/{N}/",
        ],
        "max_pages": 300,
        "link_pattern": re.compile(r"firstpost\.com/(?!category)"),
    },
    "thewire": {
        "base": "https://thewire.in",
        "sections": [
            "/politics/page/{N}/", "/india/page/{N}/", "/world/page/{N}/",
            "/economy/page/{N}/", "/science/page/{N}/", "/culture/page/{N}/",
            "/sports/page/{N}/",
        ],
        "max_pages": 300,
        "link_pattern": re.compile(r"thewire\.in/\w+/[\w-]+"),
    },
    "scroll": {
        "base": "https://scroll.in",
        "sections": [
            "/category/politics/page/{N}", "/category/india/page/{N}",
            "/category/world/page/{N}", "/category/culture/page/{N}",
        ],
        "max_pages": 300,
        "link_pattern": re.compile(r"scroll\.in/article/"),
    },
    "the_print": {
        "base": "https://theprint.in",
        "sections": [
            "/national/page/{N}/", "/politics/page/{N}/", "/opinion/page/{N}/",
            "/explained/page/{N}/", "/world/page/{N}/", "/economy/page/{N}/",
        ],
        "max_pages": 200,
        "link_pattern": re.compile(r"theprint\.in/(?!category|page)"),
    },
    "ndtv": {
        "base": "https://www.ndtv.com",
        "sections": [
            "/india-news?page={N}", "/world-news?page={N}", "/business?page={N}",
            "/science?page={N}", "/sports?page={N}", "/opinion?page={N}",
        ],
        "max_pages": 200,
        "link_pattern": re.compile(r"ndtv\.com/[\w-]+/[\w-]+-\d+"),
    },
    "alt_news": {
        "base": "https://www.altnews.in",
        "sections": [
            "/fact-check/page/{N}/", "/category/news/page/{N}/",
        ],
        "max_pages": 200,
        "link_pattern": re.compile(r"altnews\.in/(?!category|page)"),
    },
    "india_today": {
        "base": "https://www.indiatoday.in",
        "sections": [
            "/india?page={N}", "/world?page={N}", "/business?page={N}",
            "/science?page={N}", "/opinion?page={N}",
        ],
        "max_pages": 200,
        "link_pattern": re.compile(r"indiatoday\.in/[\w-]+/[\w-]+"),
    },
}


def get_existing_urls(conn):
    return set(r[0] for r in conn.execute("SELECT canonical_url FROM articles").fetchall())


def get_outlet_id(conn, slug):
    r = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    return r[0] if r else None


def extract_links(soup, base_url, pattern):
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("/"):
            href = base_url + href
        if pattern.search(href):
            links.add(href.split("?")[0].split("#")[0])
    return links


def fetch_article(session, url):
    try:
        resp = session.get(url, timeout=15)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True, url=url)
        if not body or len(body) < 500:
            return None
        meta = extract_metadata(resp.text, default_url=url)
        return {
            "body_text": body,
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "published_date": meta.date if meta else None,
            "word_count": len(body.split()),
        }
    except Exception:
        return None


def scrape_outlet(conn, session, slug, config, existing_urls, outlet_id):
    base = config["base"]
    pattern = config["link_pattern"]
    max_pages = config["max_pages"]
    new_count = 0
    old_streak = 0

    for section_template in config["sections"]:
        section_name = section_template.split("?")[0].split("/page")[0]
        logger.info(f"  [{slug}] {section_name}")

        for page in range(1, max_pages + 1):
            if "{N}" in section_template:
                url = base + section_template.format(N=page)
            else:
                url = base + section_template

            try:
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    break
            except Exception:
                break

            soup = BeautifulSoup(resp.text, "lxml")
            links = extract_links(soup, base, pattern)

            if not links:
                break

            page_old = 0
            for link in links:
                if link in existing_urls:
                    page_old += 1
                    continue

                time.sleep(RATE_LIMIT)
                data = fetch_article(session, link)
                if not data:
                    continue

                pub_date = data.get("published_date", "")
                if not pub_date or not pub_date.startswith(("2021", "2022", "2023", "2024", "2025")):
                    page_old += 1
                    continue

                try:
                    conn.execute(
                        "INSERT OR IGNORE INTO articles (canonical_url, outlet_id, published_date, title, author, body_text, word_count, source_type, is_complete, collection_date) VALUES (?,?,?,?,?,?,?,?,1,datetime('now'))",
                        (link, outlet_id, pub_date, data["title"], data["author"], data["body_text"], data["word_count"], "direct_scrape")
                    )
                    conn.commit()
                    existing_urls.add(link)
                    new_count += 1
                    if new_count % 20 == 0:
                        logger.info(f"    [{slug}] {new_count} new so far")
                except Exception:
                    pass

            if page_old > len(links) * 0.8:
                old_streak += 1
                if old_streak >= 3:
                    break
            else:
                old_streak = 0

        old_streak = 0

    return new_count


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    existing_urls = get_existing_urls(conn)
    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0
    for slug, config in OUTLETS.items():
        outlet_id = get_outlet_id(conn, slug)
        if not outlet_id:
            logger.info(f"  [{slug}] not in DB, skipping")
            continue

        logger.info(f"=== {slug} (outlet_id={outlet_id}) ===")
        try:
            n = scrape_outlet(conn, session, slug, config, existing_urls, outlet_id)
            total_new += n
            logger.info(f"  [{slug}] DONE: +{n} new")
        except Exception as e:
            logger.error(f"  [{slug}] ERROR: {e}")

    logger.info(f"\n=== TOTAL: +{total_new} new 2021-2025 articles ===")
    conn.close()


if __name__ == "__main__":
    main()
