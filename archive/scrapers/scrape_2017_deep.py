"""Scrape 2017 articles from all major Indian news outlets via section pages."""

import sqlite3
import time
import re
import logging
import sys
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 2
MAX_PAGES = 300

OUTLETS = [
    {"slug": "toi", "base": "https://timesofindia.indiatimes.com", "sections": [
        "/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city"
    ], "page_param": "?page={N}", "link_pattern": r"/articleshow/"},
    {"slug": "the_hindu", "base": "https://www.thehindu.com", "sections": [
        "/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport"
    ], "page_param": "/page/{N}/", "link_pattern": r"/article\d+\.ece"},
    {"slug": "indian_express", "base": "https://indianexpress.com", "sections": [
        "/section/india", "/section/world", "/section/opinion", "/section/politics"
    ], "page_param": "/page/{N}/", "link_pattern": r"/article/"},
    {"slug": "hindustan_times", "base": "https://www.hindustantimes.com", "sections": [
        "/india-news", "/world-news", "/opinion", "/business", "/sports"
    ], "page_param": "?page={N}", "link_pattern": r"/story-"},
    {"slug": "economic_times", "base": "https://economictimes.indiatimes.com", "sections": [
        "/news/economy", "/industry", "/markets", "/news", "/opinion"
    ], "page_param": "?page={N}", "link_pattern": r"/articleshow/"},
    {"slug": "moneycontrol", "base": "https://www.moneycontrol.com", "sections": [
        "/news/business", "/news/economy", "/news/markets"
    ], "page_param": "/page/{N}", "link_pattern": r"/news/"},
    {"slug": "firstpost", "base": "https://www.firstpost.com", "sections": [
        "/category/india", "/category/world", "/category/politics", "/category/business"
    ], "page_param": "/page/{N}", "link_pattern": r"\.html"},
    {"slug": "the_wire", "base": "https://thewire.in", "sections": [
        "/politics", "/india", "/world", "/economy", "/science", "/culture"
    ], "page_param": "/page/{N}", "link_pattern": r"/\w+/\w+"},
    {"slug": "scroll", "base": "https://scroll.in", "sections": [
        "/category/politics", "/category/india", "/category/world", "/category/culture"
    ], "page_param": "/page/{N}", "link_pattern": r"/article/"},
    {"slug": "ndtv", "base": "https://www.ndtv.com", "sections": [
        "/india-news", "/world-news", "/business", "/science", "/sports"
    ], "page_param": "?page={N}", "link_pattern": r"/\d{5,}"},
    {"slug": "india_today", "base": "https://www.indiatoday.in", "sections": [
        "/india", "/world", "/business", "/science", "/opinion"
    ], "page_param": "?page={N}", "link_pattern": r"/story/"},
]


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    conn.execute("INSERT INTO outlets (name, slug, type) VALUES (?, ?, 'digital')", (slug.replace("_", " ").title(), slug))
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()[0]


def article_exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone() is not None


def extract_date(html, url):
    soup = BeautifulSoup(html, "lxml")
    for meta in soup.find_all("meta"):
        prop = meta.get("property", "") or meta.get("name", "")
        if "published_time" in prop or "datePublished" in prop or "publish-date" in prop:
            val = meta.get("content", "")
            if val:
                try:
                    return datetime.fromisoformat(val.replace("Z", "+00:00")).strftime("%Y-%m-%d")
                except:
                    if re.match(r"\d{4}-\d{2}-\d{2}", val):
                        return val[:10]
    m = re.search(r"2017[-/]\d{2}[-/]\d{2}", url)
    if m:
        return m.group().replace("/", "-")
    return None


def fetch_page(session, url):
    try:
        resp = session.get(url, timeout=20)
        if resp.status_code == 200:
            return resp.text
    except:
        pass
    return None


def extract_links(html, base, pattern):
    soup = BeautifulSoup(html, "lxml")
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("/"):
            href = urljoin(base, href)
        if base in href and re.search(pattern, href):
            links.add(href.split("?")[0].split("#")[0])
    return links


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"})

    total_new = 0

    for outlet in OUTLETS:
        slug = outlet["slug"]
        base = outlet["base"]
        oid = get_outlet_id(conn, slug)
        logger.info(f"\n=== {slug} (outlet_id={oid}) ===")

        outlet_new = 0
        old_streak = 0

        for section in outlet["sections"]:
            logger.info(f"  Section: {section}")
            for page in range(1, MAX_PAGES + 1):
                if outlet["page_param"].startswith("?"):
                    url = f"{base}{section}{outlet['page_param'].format(N=page)}"
                else:
                    url = f"{base}{section}{outlet['page_param'].format(N=page)}"

                time.sleep(RATE)
                html = fetch_page(session, url)
                if not html:
                    break

                links = extract_links(html, base, outlet["link_pattern"])
                if not links:
                    break

                section_new = 0
                section_old = 0

                for link in links:
                    if article_exists(conn, link):
                        continue

                    time.sleep(RATE)
                    art_html = fetch_page(session, link)
                    if not art_html:
                        continue

                    body = trafilatura.extract(art_html, include_comments=False, include_tables=True, url=link)
                    if not body or len(body) < 500:
                        continue

                    date = extract_date(art_html, link)
                    if not date or not date.startswith("2017"):
                        if date and date < "2017":
                            section_old += 1
                        continue

                    meta = trafilatura.extract(art_html, output_format="json", url=link)
                    title = author = None
                    if meta:
                        import json
                        try:
                            m = json.loads(meta)
                            title = m.get("title")
                            author = m.get("author")
                        except:
                            pass

                    try:
                        conn.execute(
                            "INSERT INTO articles (canonical_url, outlet_id, published_date, title, author, body_text, word_count, source_type, is_complete) VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1)",
                            (link, oid, date, title, author, body, len(body.split()))
                        )
                        conn.commit()
                        section_new += 1
                        outlet_new += 1
                        total_new += 1
                    except sqlite3.IntegrityError:
                        pass

                if section_new > 0:
                    logger.info(f"    p{page}: +{section_new}")

                if section_old > 10:
                    logger.info(f"    p{page}: too many old articles, stopping section")
                    break

        logger.info(f"  {slug} done: +{outlet_new} new")

    logger.info(f"\nTotal new 2017 articles: {total_new}")
    conn.close()


if __name__ == "__main__":
    main()
