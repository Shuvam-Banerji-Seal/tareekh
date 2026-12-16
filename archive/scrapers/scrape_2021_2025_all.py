"""Scrape 2021-2025 articles from all major Indian news outlets."""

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
RATE = 2
MIN_BODY = 500
MAX_PAGES = 300

OUTLETS = [
    {
        "name": "Times of India", "slug": "toi", "base": "https://timesofindia.indiatimes.com",
        "sections": ["/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city"],
        "paginate": "?page={N}", "link_pattern": r"/articleshow/\d+\.cms"
    },
    {
        "name": "The Hindu", "slug": "the_hindu", "base": "https://www.thehindu.com",
        "sections": ["/news/national/", "/news/international/", "/opinion/", "/editorial/", "/business/", "/sport/", "/sci-tech/"],
        "paginate": None, "link_pattern": r"/news/|/opinion/|/editorial/|/business/|/sport/|/sci-tech/|/society/"
    },
    {
        "name": "Indian Express", "slug": "indian_express", "base": "https://indianexpress.com",
        "sections": ["/section/india/", "/section/world/", "/section/opinion/", "/section/politics/", "/section/explained/"],
        "paginate": "/page/{N}/", "link_pattern": r"/article/[^/]+/[^/]+/\d+/"
    },
    {
        "name": "Hindustan Times", "slug": "hindustan_times", "base": "https://www.hindustantimes.com",
        "sections": ["/india-news/", "/world-news/", "/opinion/", "/business/", "/sports/", "/education/", "/cities/"],
        "paginate": "?page={N}", "link_pattern": r"/[^/]+/[^/]+/story-"
    },
    {
        "name": "Economic Times", "slug": "economic_times", "base": "https://economictimes.indiatimes.com",
        "sections": ["/news/economy", "/industry", "/markets", "/news", "/opinion", "/tech"],
        "paginate": "?page={N}", "link_pattern": r"/\d+\.cms"
    },
    {
        "name": "Moneycontrol", "slug": "moneycontrol", "base": "https://www.moneycontrol.com",
        "sections": ["/news/business/", "/news/economy/", "/news/markets/", "/news/ipo/", "/news/commodities/"],
        "paginate": "/page/{N}", "link_pattern": r"/news/[^/]+/[^/]+-\d+\.html"
    },
    {
        "name": "Livemint", "slug": "livemint", "base": "https://www.livemint.com",
        "sections": ["/industry/", "/politics/", "/opinion/", "/markets/", "/companies/"],
        "paginate": "/page/{N}", "link_pattern": r"/[^/]+/[^/]+/[^/]+"
    },
    {
        "name": "Firstpost", "slug": "firstpost", "base": "https://www.firstpost.com",
        "sections": ["/category/india/", "/category/world/", "/category/politics/", "/category/business/", "/category/tech/"],
        "paginate": "/page/{N}/", "link_pattern": r"/[^/]+/[^/]+-\d+\.html"
    },
    {
        "name": "The Wire", "slug": "the_wire", "base": "https://thewire.in",
        "sections": ["/politics/", "/india/", "/world/", "/economy/", "/science/", "/culture/", "/sports/"],
        "paginate": "/page/{N}/", "link_pattern": r"/[^/]+/[^/]+/\d+"
    },
    {
        "name": "Scroll", "slug": "scroll", "base": "https://scroll.in",
        "sections": ["/category/politics/", "/category/india/", "/category/world/", "/category/culture/"],
        "paginate": "/page/{N}/", "link_pattern": r"/article/\d+/"
    },
    {
        "name": "The Print", "slug": "the_print", "base": "https://theprint.in",
        "sections": ["/national/", "/politics/", "/opinion/", "/explained/", "/world/", "/economy/"],
        "paginate": "/page/{N}/", "link_pattern": r"/[^/]+/[^/]+/\d+/"
    },
    {
        "name": "NDTV", "slug": "ndtv", "base": "https://www.ndtv.com",
        "sections": ["/india-news", "/world-news", "/business", "/science", "/sports", "/opinion"],
        "paginate": "?page={N}", "link_pattern": r"/[^/]+/\d+"
    },
    {
        "name": "Alt News", "slug": "alt_news", "base": "https://www.altnews.in",
        "sections": ["/fact-check/", "/category/news/"],
        "paginate": "/page/{N}/", "link_pattern": r"/[^/]+/[^/]+/"
    },
    {
        "name": "India Today", "slug": "india_today", "base": "https://www.indiatoday.in",
        "sections": ["/india/", "/world/", "/business/", "/science/", "/opinion/"],
        "paginate": "?page={N}", "link_pattern": r"/[^/]+/story/[^/]+"
    },
]

def get_outlet_id(conn, slug, name, base_url):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    if row:
        return row[0]
    try:
        cur = conn.execute(
            "INSERT INTO outlets (name, slug, type, base_url, language) VALUES (?, ?, 'digital', ?, 'en')",
            (name, slug, base_url)
        )
        conn.commit()
        return cur.lastrowid
    except:
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
        return row[0] if row else None

def url_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url=?", (url,)).fetchone()
    return row is not None

def is_good_date(date_str):
    if not date_str:
        return False
    try:
        year = int(date_str[:4])
        return 2021 <= year <= 2025
    except:
        return False

def extract_article(session, url):
    time.sleep(RATE)
    try:
        resp = session.get(url, timeout=15)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True, url=url)
        if not body or len(body) < MIN_BODY:
            return None
        meta = extract_metadata(resp.text, default_url=url)
        return {
            "title": meta.title if meta else None,
            "author": meta.author if meta else None,
            "date": meta.date if meta else None,
            "body": body,
        }
    except:
        return None

def find_links(soup, base_url, pattern):
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        full = urljoin(base_url, href)
        if re.search(pattern, full) and base_url.split("//")[1].split("/")[0] in full:
            links.add(full)
    return links

def scrape_outlet(conn, session, outlet, outlet_id):
    total_new = 0
    total_found = 0
    base = outlet["base"]
    pattern = outlet["link_pattern"]

    for section in outlet["sections"]:
        old_streak = 0
        for page in range(1, MAX_PAGES + 1):
            paginate = outlet["paginate"]
            if paginate:
                section_url = base + section + (paginate.format(N=page) if "?" in paginate else paginate.format(N=page))
            else:
                section_url = base + section

            time.sleep(RATE)
            try:
                resp = session.get(section_url, timeout=15)
                if resp.status_code != 200:
                    break
            except:
                break

            soup = BeautifulSoup(resp.text, "lxml")
            links = find_links(soup, base, pattern)

            if not links:
                break

            found_older = False
            for link in links:
                if url_exists(conn, link):
                    continue

                article = extract_article(session, link)
                if not article:
                    continue

                if not is_good_date(article["date"]):
                    found_older = True
                    continue

                total_found += 1
                try:
                    conn.execute(
                        "INSERT OR IGNORE INTO articles (canonical_url, outlet_id, published_date, title, author, body_text, source_type, collection_date, word_count, is_complete) VALUES (?, ?, ?, ?, ?, ?, 'direct_scrape', datetime('now'), ?, 1)",
                        (link, outlet_id, article["date"], article["title"], article["author"], article["body"], len(article["body"].split()))
                    )
                    conn.commit()
                    total_new += 1
                except:
                    pass

                if total_new % 20 == 0 and total_new > 0:
                    logger.info(f"  [{outlet['slug']}] {total_new} new articles")

            if found_older:
                old_streak += 1
                if old_streak >= 2:
                    break
            else:
                old_streak = 0

    return total_new

def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"})

    total = 0
    for outlet in OUTLETS:
        outlet_id = get_outlet_id(conn, outlet["slug"], outlet["name"], outlet["base"])
        if not outlet_id:
            continue

        logger.info(f"\n=== {outlet['name']} (id={outlet_id}) ===")
        new = scrape_outlet(conn, session, outlet, outlet_id)
        total += new
        logger.info(f"  {outlet['name']}: +{new} articles")

    logger.info(f"\nTotal new articles: {total}")
    conn.close()

if __name__ == "__main__":
    main()
