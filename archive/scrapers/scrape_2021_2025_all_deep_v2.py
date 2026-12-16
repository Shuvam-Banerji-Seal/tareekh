"""Scrape 2021-2025 articles from all major Indian news outlets via section pages."""

import sqlite3
import time
import logging
import re
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2
MAX_PAGES = 500
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

OUTLETS = {
    "timesofindia.indiatimes.com": {
        "slug": "toi",
        "sections": ["/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city", "/environment"],
        "pagination": "query",  # ?page=N
        "link_patterns": [r"/articleshow/", r"/\d{4}-\d{2}-\d{2}/"],
    },
    "thehindu.com": {
        "slug": "the_hindu",
        "sections": ["/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport", "/sci-tech"],
        "pagination": "query",
        "link_patterns": [r"/article\d+\.ece"],
    },
    "indianexpress.com": {
        "slug": "indian_express",
        "sections": ["/section/india", "/section/world", "/section/opinion", "/section/politics", "/section/explained"],
        "pagination": "path",  # /page/N/
        "link_patterns": [r"/article/"],
    },
    "hindustantimes.com": {
        "slug": "hindustan_times",
        "sections": ["/india-news", "/world-news", "/opinion", "/business", "/sports", "/education", "/cities"],
        "pagination": "query",
        "link_patterns": [r"/story-"],
    },
    "economictimes.indiatimes.com": {
        "slug": "economic_times",
        "sections": ["/news/economy", "/industry", "/markets", "/news", "/opinion", "/tech"],
        "pagination": "query",
        "link_patterns": [r"/articleshow/"],
    },
    "moneycontrol.com": {
        "slug": "moneycontrol",
        "sections": ["/news/business", "/news/economy", "/news/markets", "/news/ipo", "/news/commodities"],
        "pagination": "path",
        "link_patterns": [r"/news/"],
    },
    "livemint.com": {
        "slug": "livemint",
        "sections": ["/industry", "/politics", "/opinion", "/markets", "/companies"],
        "pagination": "path",
        "link_patterns": [r"/\w+/\w+"],
    },
    "firstpost.com": {
        "slug": "firstpost",
        "sections": ["/category/india", "/category/world", "/category/politics", "/category/business", "/category/tech"],
        "pagination": "path",
        "link_patterns": [r"\.html$"],
    },
    "thewire.in": {
        "slug": "the_wire",
        "sections": ["/politics", "/india", "/world", "/economy", "/science", "/culture", "/sports"],
        "pagination": "path",
        "link_patterns": [r"/(politics|india|world|economy|science|culture|sports)/"],
    },
    "scroll.in": {
        "slug": "scroll",
        "sections": ["/category/politics", "/category/india", "/category/world", "/category/culture"],
        "pagination": "path",
        "link_patterns": [r"/article/"],
    },
    "theprint.in": {
        "slug": "the_print",
        "sections": ["/national", "/politics", "/opinion", "/explained", "/world", "/economy"],
        "pagination": "path",
        "link_patterns": [r"/\w+/[\w-]+"],
    },
    "ndtv.com": {
        "slug": "ndtv",
        "sections": ["/india-news", "/world-news", "/business", "/science", "/sports", "/opinion"],
        "pagination": "query",
        "link_patterns": [r"/\d{5,}"],
    },
    "altnews.in": {
        "slug": "alt_news",
        "sections": ["/fact-check", "/category/news"],
        "pagination": "path",
        "link_patterns": [r"/\w+/\w+"],
    },
    "indiatoday.in": {
        "slug": "india_today",
        "sections": ["/india", "/world", "/business", "/science", "/opinion"],
        "pagination": "query",
        "link_patterns": [r"/\w+/story/"],
    },
}


def is_article_url(url, patterns):
    return any(re.search(p, url) for p in patterns)


def is_2021_2025(date_str):
    if not date_str:
        return False
    try:
        year = int(date_str[:4])
        return 2021 <= year <= 2025
    except:
        return False


def extract_date(html):
    soup = BeautifulSoup(html, "lxml")
    for meta in soup.find_all("meta"):
        prop = meta.get("property", "") or meta.get("name", "")
        if prop in ("article:published_time", "datePublished", "og:article:published_time"):
            content = meta.get("content", "")
            if content:
                return content[:10]
    for time_tag in soup.find_all("time"):
        dt = time_tag.get("datetime", "")
        if dt:
            return dt[:10]
    return None


def fetch_article(session, url):
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, timeout=20, allow_redirects=True)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True, url=url)
        if not body or len(body) < MIN_BODY:
            return None
        date = extract_date(resp.text)
        soup = BeautifulSoup(resp.text, "lxml")
        title = ""
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        elif soup.find("h1"):
            title = soup.find("h1").get_text(strip=True)
        author = ""
        for meta_name in ["author", "article:author"]:
            meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if meta and meta.get("content"):
                author = meta["content"].strip()
                break
        return {"body": body, "date": date, "title": title, "author": author}
    except Exception as e:
        logger.debug(f"Error fetching {url}: {e}")
        return None


def scrape_outlet(session, conn, outlet_domain, config, outlet_id):
    base = f"https://{outlet_domain}"
    total_new = 0
    for section in config["sections"]:
        old_streak = 0
        for page in range(1, MAX_PAGES + 1):
            if config["pagination"] == "query":
                url = f"{base}{section}?page={page}"
            else:
                url = f"{base}{section}/page/{page}"
            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(url, timeout=20)
                if resp.status_code != 200:
                    break
            except Exception as e:
                logger.debug(f"Error fetching {url}: {e}")
                break
            soup = BeautifulSoup(resp.text, "lxml")
            links = set()
            for a in soup.find_all("a", href=True):
                href = a["href"]
                full = urljoin(base, href)
                if outlet_domain in full and is_article_url(full, config["link_patterns"]):
                    links.add(full)
            if not links:
                break
            page_new = 0
            for link in links:
                existing = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (link,)).fetchone()
                if existing:
                    continue
                article = fetch_article(session, link)
                if not article or not is_2021_2025(article["date"]):
                    continue
                try:
                    conn.execute(
                        """INSERT OR IGNORE INTO articles
                        (canonical_url, outlet_id, published_date, title, author, body_text, word_count, source_type, is_complete, collection_date)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 1, datetime('now'))""",
                        (link, outlet_id, article["date"], article["title"], article["author"],
                         article["body"], len(article["body"].split()))
                    )
                    conn.commit()
                    page_new += 1
                    total_new += 1
                except Exception as e:
                    logger.debug(f"Insert error: {e}")
            if page_new == 0:
                old_streak += 1
                if old_streak >= 3:
                    break
            else:
                old_streak = 0
            if total_new % 20 == 0 and total_new > 0:
                logger.info(f"  [{outlet_domain}] {section} p{page}: +{page_new} ({total_new} total)")
    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total = 0
    for domain, config in OUTLETS.items():
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (config["slug"],)).fetchone()
        if not row:
            logger.warning(f"Outlet {config['slug']} not found, skipping")
            continue
        outlet_id = row[0]
        logger.info(f"=== {domain} (outlet_id={outlet_id}) ===")
        new = scrape_outlet(session, conn, domain, config, outlet_id)
        total += new
        logger.info(f"  {domain}: +{new} articles")

    final = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    y2021 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2021%'").fetchone()[0]
    y2022 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2022%'").fetchone()[0]
    y2023 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2023%'").fetchone()[0]
    y2024 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2024%'").fetchone()[0]
    y2025 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2025%'").fetchone()[0]

    logger.info(f"\nDONE: +{total} new articles")
    logger.info(f"Total: {final}")
    logger.info(f"2021: {y2021}, 2022: {y2022}, 2023: {y2023}, 2024: {y2024}, 2025: {y2025}")
    conn.close()


if __name__ == "__main__":
    main()
