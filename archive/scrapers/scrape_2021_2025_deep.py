"""Scrape 2021-2025 articles deeply from all major Indian news outlets."""

import sqlite3
import time
import logging
import re
import gc
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500
TARGET_YEARS = {"2021", "2022", "2023", "2024", "2025"}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

OUTLETS = {
    "toi": (1, "https://timesofindia.indiatimes.com", [
        ("/india", "?page={N}"), ("/world", "?page={N}"), ("/business", "?page={N}"),
        ("/sports", "?page={N}"), ("/opinion", "?page={N}"), ("/elections", "?page={N}"),
        ("/city", "?page={N}"), ("/environment", "?page={N}"),
    ]),
    "the_hindu": (2, "https://www.thehindu.com", [
        ("/news/national/", ""), ("/news/international/", ""), ("/opinion/", ""),
        ("/editorial/", ""), ("/business/", ""), ("/sport/", ""), ("/sci-tech/", ""),
    ]),
    "indian_express": (3, "https://indianexpress.com", [
        ("/section/india/", "/page/{N}/"), ("/section/world/", "/page/{N}/"),
        ("/section/opinion/", "/page/{N}/"), ("/section/politics/", "/page/{N}/"),
        ("/section/explained/", "/page/{N}/"), ("/section/business/", "/page/{N}/"),
    ]),
    "hindustan_times": (4, "https://www.hindustantimes.com", [
        ("/india-news", "?page={N}"), ("/world-news", "?page={N}"),
        ("/opinion", "?page={N}"), ("/business", "?page={N}"),
        ("/sports", "?page={N}"), ("/education", "?page={N}"), ("/cities", "?page={N}"),
    ]),
    "economic_times": (5, "https://economictimes.indiatimes.com", [
        ("/news/economy", "?page={N}"), ("/industry", "?page={N}"),
        ("/markets", "?page={N}"), ("/news", "?page={N}"),
        ("/opinion", "?page={N}"), ("/tech", "?page={N}"),
    ]),
    "ndtv": (7, "https://www.ndtv.com", [
        ("/india-news", "?page={N}"), ("/world-news", "?page={N}"),
        ("/business", "?page={N}"), ("/science", "?page={N}"),
        ("/sports", "?page={N}"), ("/opinion", "?page={N}"),
    ]),
    "the_wire": (13, "https://thewire.in", [
        ("/politics", "/page/{N}/"), ("/india", "/page/{N}/"),
        ("/world", "/page/{N}/"), ("/economy", "/page/{N}/"),
        ("/science", "/page/{N}/"), ("/culture", "/page/{N}/"),
    ]),
    "scroll": (14, "https://scroll.in", [
        ("/category/politics", "/page/{N}"), ("/category/india", "/page/{N}"),
        ("/category/world", "/page/{N}"), ("/category/culture", "/page/{N}"),
        ("/category/film-and-tv", "/page/{N}"), ("/category/business-and-economy", "/page/{N}"),
    ]),
    "the_print": (15, "https://theprint.in", [
        ("/national", "/page/{N}/"), ("/politics", "/page/{N}/"),
        ("/opinion", "/page/{N}/"), ("/explained", "/page/{N}/"),
        ("/world", "/page/{N}/"), ("/economy", "/page/{N}/"),
    ]),
    "alt_news": (16, "https://www.altnews.in", [
        ("/fact-check", "/page/{N}/"), ("/category/news", "/page/{N}/"),
    ]),
    "moneycontrol": (19, "https://www.moneycontrol.com", [
        ("/news/business", "/page/{N}"), ("/news/economy", "/page/{N}"),
        ("/news/markets", "/page/{N}"), ("/news/ipo", "/page/{N}"),
    ]),
    "firstpost": (20, "https://www.firstpost.com", [
        ("/category/india", "/page/{N}"), ("/category/world", "/page/{N}"),
        ("/category/politics", "/page/{N}"), ("/category/business", "/page/{N}"),
        ("/category/tech", "/page/{N}"),
    ]),
    "india_today": (8, "https://www.indiatoday.in", [
        ("/india", "?page={N}"), ("/world", "?page={N}"),
        ("/business", "?page={N}"), ("/science", "?page={N}"),
        ("/opinion", "?page={N}"),
    ]),
    "livemint": (141, "https://www.livemint.com", [
        ("/industry", "/page/{N}"), ("/politics", "/page/{N}"),
        ("/opinion", "/page={N}"), ("/markets", "/page/{N}"),
        ("/companies", "/page/{N}"),
    ]),
}


def extract_links(soup, base_url):
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("/"):
            href = base_url + href
        if base_url in href and len(href) > len(base_url) + 10:
            skip = ["/tag/", "/category/", "/author/", "/page/", "/search",
                    "/login", "/signup", "/subscribe", "/contact", "/about",
                    "#", "javascript:", ".css", ".js", ".jpg", ".png", ".gif"]
            if not any(s in href.lower() for s in skip):
                links.add(href.split("?")[0].split("#")[0])
    return list(links)


def process_article(session, url, outlet_id, conn):
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return False

        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=url)
        if not body or len(body) < MIN_BODY:
            return False

        soup = BeautifulSoup(html, "lxml")
        date = None
        for tag in ["article:published_time", "datePublished", "publish-date"]:
            meta = soup.find("meta", property=tag) or soup.find("meta", attrs={"name": tag})
            if meta and meta.get("content"):
                date = meta["content"][:10]
                break
        if not date:
            time_tag = soup.find("time")
            if time_tag and time_tag.get("datetime"):
                date = time_tag["datetime"][:10]
        if not date:
            meta = extract_metadata(html, default_url=url)
            if meta and meta.date:
                date = meta.date[:10]
        if not date:
            return False

        year = date[:4]
        if year not in TARGET_YEARS:
            return False

        existing = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
        if existing:
            return False

        title = None
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        elif soup.find("h1"):
            title = soup.find("h1").get_text(strip=True)

        author = None
        for atag in ["author", "article:author"]:
            meta = soup.find("meta", attrs={"name": atag}) or soup.find("meta", property=atag)
            if meta and meta.get("content"):
                author = meta["content"].strip()
                break

        word_count = len(body.split())
        conn.execute("""
            INSERT INTO articles (canonical_url, outlet_id, published_date, title,
                author, body_text, word_count, is_complete, source_type, collection_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'direct_scrape', datetime('now'))
        """, (url, outlet_id, date, title, author, body, word_count))
        conn.commit()
        return True

    except Exception as e:
        logger.debug(f"Error {url}: {e}")
        return False


def scrape_outlet(session, slug, outlet_id, base_url, sections, conn):
    total_new = 0
    for section_path, pagination in sections:
        no_new_streak = 0
        for page in range(1, 200):
            if "{N}" in pagination:
                url = base_url + section_path + pagination.replace("{N}", str(page))
            else:
                url = base_url + section_path
                if page > 1:
                    break

            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(url, timeout=15, allow_redirects=True)
                if resp.status_code != 200:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = extract_links(soup, base_url)
                if not links:
                    break

                section_new = 0
                for link in links:
                    if process_article(session, link, outlet_id, conn):
                        section_new += 1
                        total_new += 1

                if total_new % 20 == 0 and total_new > 0:
                    logger.info(f"  [{slug}] {section_path} p{page}: +{total_new} total")

                if section_new == 0:
                    no_new_streak += 1
                    if no_new_streak >= 3:
                        break
                else:
                    no_new_streak = 0

                gc.collect()

            except Exception as e:
                logger.debug(f"Error {url}: {e}")
                break

    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total = 0
    for slug, (outlet_id, base_url, sections) in OUTLETS.items():
        logger.info(f"\n=== {slug} (outlet_id={outlet_id}) ===")
        new = scrape_outlet(session, slug, outlet_id, base_url, sections, conn)
        total += new
        logger.info(f"  {slug}: +{new} articles")

    final = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_year = conn.execute("""
        SELECT SUBSTR(published_date, 1, 4) as year, COUNT(*)
        FROM articles WHERE year IN ('2021','2022','2023','2024','2025')
        GROUP BY year ORDER BY year
    """).fetchall()

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: +{total} new articles. Total: {final}")
    logger.info("By year:")
    for y, c in by_year:
        logger.info(f"  {y}: {c}")

    conn.close()


if __name__ == "__main__":
    main()
