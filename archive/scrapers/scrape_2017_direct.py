"""Scrape 2017 articles from Indian news outlet archives."""

import sqlite3
import re
import time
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
YEAR = "2017"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/533.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

OUTLETS = {
    "thewire.in": {
        "name": "The Wire", "slug": "the_wire",
        "sections": ["/politics/", "/india/", "/world/", "/economy/", "/science/", "/culture/", "/sports/"],
        "paginate": "/page/{n}/",
        "max_page": 200,
    },
    "scroll.in": {
        "name": "Scroll", "slug": "scroll",
        "sections": ["/category/politics/", "/category/india/", "/category/world/", "/category/culture/", "/category/film-and-tv/"],
        "paginate": "/page/{n}/",
        "max_page": 200,
    },
    "theprint.in": {
        "name": "The Print", "slug": "the_print",
        "sections": ["/national/", "/politics/", "/opinion/", "/explained/", "/world/", "/economy/"],
        "paginate": "/page/{n}/",
        "max_page": 200,
    },
    "ndtv.com": {
        "name": "NDTV", "slug": "ndtv",
        "sections": ["/india-news", "/world-news", "/business", "/science", "/sports", "/opinion"],
        "paginate": "?page={n}",
        "max_page": 100,
    },
    "thehindu.com": {
        "name": "The Hindu", "slug": "the_hindu",
        "sections": ["/news/national/", "/news/international/", "/opinion/", "/editorial/", "/business/", "/sport/"],
        "paginate": None,  # use archive
        "max_page": 0,
    },
    "indianexpress.com": {
        "name": "Indian Express", "slug": "indian_express",
        "sections": ["/section/india/", "/section/world/", "/section/opinion/", "/section/politics/", "/section/explained/"],
        "paginate": "/page/{n}/",
        "max_page": 200,
    },
    "hindustantimes.com": {
        "name": "Hindustan Times", "slug": "hindustan_times",
        "sections": ["/india-news/", "/world-news/", "/opinion/", "/business/", "/sports/"],
        "paginate": "?page={n}",
        "max_page": 100,
    },
    "timesofindia.indiatimes.com": {
        "name": "Times of India", "slug": "toi",
        "sections": ["/india/", "/world/", "/business/", "/sports/", "/opinion/", "/elections/"],
        "paginate": "?page={n}",
        "max_page": 100,
    },
    "firstpost.com": {
        "name": "Firstpost", "slug": "firstpost",
        "sections": ["/category/india/", "/category/world/", "/category/politics/", "/category/business/"],
        "paginate": "/page/{n}/",
        "max_page": 200,
    },
    "indiatoday.in": {
        "name": "India Today", "slug": "india_today",
        "sections": ["/india/", "/world/", "/business/", "/opinion/", "/science/"],
        "paginate": "?page={n}",
        "max_page": 100,
    },
}


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def fetch(session, url, retries=2):
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=15, allow_redirects=True)
            if resp.status_code == 200:
                return resp
            if resp.status_code == 404:
                return None
        except Exception as e:
            logger.debug(f"Fetch error ({attempt}): {e}")
            time.sleep(1)
    return None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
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
        else:
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(strip=True)

    if not author:
        soup = BeautifulSoup(html, "lxml")
        for name in ["author", "article:author"]:
            m = soup.find("meta", attrs={"name": name}) or soup.find("meta", property=name)
            if m and m.get("content"):
                author = m["content"].strip()
                break

    return {
        "title": title,
        "author": author,
        "date": date,
        "body_text": body,
        "word_count": len(body.split()),
    }


def is_2017(date_str):
    if not date_str:
        return False
    return date_str.startswith("2017")


def article_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone()
    return row is not None


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    return None


def insert_article(conn, url, outlet_id, data):
    try:
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, published_date, title, author,
                body_text, word_count, source_type, is_complete, language)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, 'en')
        """, (url, outlet_id, data["date"], data["title"], data["author"],
              data["body_text"], data["word_count"]))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def extract_links(soup, base_url, domain):
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href:
            continue
        full = urljoin(base_url, href)
        if domain in full and "/2017/" in full:
            if full not in links:
                links.append(full)
    return links


def scrape_outlet(session, conn, domain, config):
    outlet_id = get_outlet_id(conn, config["slug"])
    if not outlet_id:
        logger.warning(f"Outlet {config['slug']} not found in DB")
        return 0

    total_new = 0
    base_url = f"https://www.{domain}"

    for section in config["sections"]:
        page = 1
        consecutive_old = 0

        while page <= config.get("max_page", 100):
            if config["paginate"]:
                url = f"{base_url}{section}{config['paginate'].format(n=page)}"
            else:
                break

            time.sleep(RATE)
            resp = fetch(session, url)
            if not resp:
                break

            soup = BeautifulSoup(resp.text, "lxml")
            links = extract_links(soup, url, domain)

            if not links:
                break

            found_2017 = False
            for link in links:
                if article_exists(conn, link):
                    continue

                time.sleep(RATE)
                art_resp = fetch(session, link)
                if not art_resp:
                    continue

                data = extract_article(art_resp.text, link)
                if not data:
                    continue

                if not is_2017(data["date"]):
                    consecutive_old += 1
                    if consecutive_old > 20:
                        break
                    continue

                consecutive_old = 0
                found_2017 = True

                if insert_article(conn, link, outlet_id, data):
                    total_new += 1
                    if total_new % 20 == 0:
                        logger.info(f"  [{config['name']}] {total_new} new 2017 articles")

            if consecutive_old > 20:
                break

            page += 1

        logger.info(f"  [{config['name']}] {section}: done (page {page})")

    return total_new


def scrape_hindu_archive(session, conn):
    """Scrape The Hindu using daily archive pages."""
    outlet_id = get_outlet_id(conn, "the_hindu")
    if not outlet_id:
        return 0

    total_new = 0
    base_url = "https://www.thehindu.com"

    for month in range(1, 13):
        for day in range(1, 32):
            try:
                date_str = f"2017/{month:02d}/{day:02d}"
                url = f"{base_url}/archive/{date_str}/"
                time.sleep(RATE)
                resp = fetch(session, url)
                if not resp:
                    continue

                soup = BeautifulSoup(resp.text, "lxml")
                links = extract_links(soup, url, "thehindu.com")

                for link in links:
                    if article_exists(conn, link):
                        continue

                    time.sleep(RATE)
                    art_resp = fetch(session, link)
                    if not art_resp:
                        continue

                    data = extract_article(art_resp.text, link)
                    if not data:
                        continue

                    data["date"] = f"2017-{month:02d}-{day:02d}"

                    if insert_article(conn, link, outlet_id, data):
                        total_new += 1
                        if total_new % 20 == 0:
                            logger.info(f"  [The Hindu] {total_new} new 2017 articles")

            except ValueError:
                continue

    return total_new


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total = 0

    # Check current 2017 count
    current = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    logger.info(f"Current 2017 articles: {current}")

    for domain, config in OUTLETS.items():
        logger.info(f"\n=== {config['name']} ===")

        if domain == "thehindu.com":
            new = scrape_hindu_archive(session, conn)
        else:
            new = scrape_outlet(session, conn, domain, config)

        total += new
        logger.info(f"  {config['name']}: {new} new articles")

    final = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"2017 articles: {current} -> {final} (+{final - current})")
    logger.info(f"Total articles: {total_articles}")

    conn.close()


if __name__ == "__main__":
    main()
