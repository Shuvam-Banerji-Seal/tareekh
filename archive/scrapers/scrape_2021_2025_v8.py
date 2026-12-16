"""Scrape 2021-2025 articles from all major Indian news outlets via section pages."""

import sqlite3
import time
import logging
import re
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}
RATE = 2
MIN_BODY = 500
YEAR_MIN = 2021
YEAR_MAX = 2025
MAX_STALE_PAGES = 5  # stop after this many consecutive pages with no 2021-2025 articles

# (outlet_slug, base_url, sections, pagination_type, pagination_param)
OUTLETS = [
    ("toi", "https://timesofindia.indiatimes.com", [
        "/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city", "/environment"
    ], "query", "page"),
    ("the_hindu", "https://www.thehindu.com", [
        "/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport", "/sci-tech"
    ], "query", "page"),
    ("indian_express", "https://indianexpress.com", [
        "/section/india", "/section/world", "/section/opinion", "/section/politics", "/section/explained"
    ], "path", "/page"),
    ("hindustan_times", "https://www.hindustantimes.com", [
        "/india-news", "/world-news", "/opinion", "/business", "/sports", "/education", "/cities"
    ], "query", "page"),
    ("economic_times", "https://economictimes.indiatimes.com", [
        "/news/economy", "/industry", "/markets", "/news", "/opinion", "/tech"
    ], "query", "page"),
    ("moneycontrol", "https://www.moneycontrol.com", [
        "/news/business", "/news/economy", "/news/markets", "/news/ipo", "/news/commodities"
    ], "path", "/page"),
    ("livemint", "https://www.livemint.com", [
        "/industry", "/politics", "/opinion", "/markets", "/companies"
    ], "path", "/page"),
    ("firstpost", "https://www.firstpost.com", [
        "/category/india", "/category/world", "/category/politics", "/category/business", "/category/tech"
    ], "path", "/page"),
    ("the_wire", "https://thewire.in", [
        "/politics", "/india", "/world", "/economy", "/science", "/culture", "/sports"
    ], "path", "/page"),
    ("scroll", "https://scroll.in", [
        "/category/politics", "/category/india", "/category/world", "/category/culture"
    ], "path", "/page"),
    ("the_print", "https://theprint.in", [
        "/national", "/politics", "/opinion", "/explained", "/world", "/economy"
    ], "path", "/page"),
    ("ndtv", "https://www.ndtv.com", [
        "/india-news", "/world-news", "/business", "/science", "/sports", "/opinion"
    ], "query", "page"),
    ("alt_news", "https://www.altnews.in", [
        "/fact-check", "/category/news"
    ], "path", "/page"),
    ("india_today", "https://www.indiatoday.in", [
        "/india", "/world", "/business", "/science", "/opinion"
    ], "query", "page"),
]


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    return row[0] if row else None


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?", (url, outlet_id)
    ).fetchone()
    return row is not None


def extract_article(html, url):
    body = trafilatura.extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < MIN_BODY:
        return None
    meta = trafilatura.extract(html, output_format="json", url=url,
                               include_comments=False, include_tables=True, include_links=False)
    title = author = pub_date = None
    if meta:
        import json
        try:
            m = json.loads(meta)
            title = m.get("title")
            author = m.get("author")
            pub_date = m.get("date")
        except:
            pass
    if not pub_date:
        soup = BeautifulSoup(html, "lxml")
        for prop in ["article:published_time", "datePublished", "publish-date"]:
            tag = soup.find("meta", property=prop) or soup.find("meta", attrs={"name": prop})
            if tag and tag.get("content"):
                pub_date = tag["content"][:10]
                break
    if not pub_date:
        return None
    try:
        year = int(pub_date[:4])
    except:
        return None
    if year < YEAR_MIN or year > YEAR_MAX:
        return None
    if not title:
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        else:
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(strip=True)
    return {
        "title": title,
        "author": author,
        "body_text": body,
        "published_date": pub_date,
        "word_count": len(body.split()),
        "language": "en",
    }


def find_links(html, base_url, outlet_slug):
    soup = BeautifulSoup(html, "lxml")
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("/"):
            href = urljoin(base_url, href)
        if base_url not in href:
            continue
        # Skip non-article links
        if any(x in href for x in ["/tag/", "/category/", "/author/", "/page/", "#", ".jpg", ".png", ".css", ".js"]):
            continue
        # Must look like an article URL
        path = href.replace(base_url, "")
        if len(path) < 10:
            continue
        links.add(href)
    return links


def build_page_url(base_url, section, page, pag_type, pag_param):
    if pag_type == "query":
        sep = "&" if "?" in section else "?"
        return f"{base_url}{section}{sep}{pag_param}={page}"
    else:
        return f"{base_url}{section}{pag_param}/{page}"


def scrape_outlet(conn, session, outlet_slug, base_url, sections, pag_type, pag_param):
    outlet_id = get_outlet_id(conn, outlet_slug)
    if not outlet_id:
        logger.warning(f"Outlet {outlet_slug} not found")
        return 0

    total_new = 0
    for section in sections:
        stale_count = 0
        for page in range(1, 301):
            page_url = build_page_url(base_url, section, page, pag_type, pag_param)
            try:
                time.sleep(RATE)
                resp = session.get(page_url, timeout=20)
                if resp.status_code != 200:
                    logger.debug(f"  {page_url}: HTTP {resp.status_code}")
                    break
            except Exception as e:
                logger.debug(f"  {page_url}: {e}")
                break

            links = find_links(resp.text, base_url, outlet_slug)
            if not links:
                break

            page_new = 0
            for url in links:
                if url_exists(conn, url, outlet_id):
                    continue
                try:
                    time.sleep(RATE)
                    art_resp = session.get(url, timeout=20)
                    if art_resp.status_code != 200:
                        continue
                    art = extract_article(art_resp.text, url)
                    if not art:
                        continue
                    conn.execute(
                        """INSERT OR IGNORE INTO articles
                        (canonical_url, outlet_id, published_date, title, author, body_text,
                         word_count, language, article_type, source_type, is_complete, collection_date)
                        VALUES (?,?,?,?,?,?,?,?,?,?,1,?)""",
                        (url, outlet_id, art["published_date"], art["title"], art["author"],
                         art["body_text"], art["word_count"], art["language"], "news",
                         "direct_scrape", datetime.utcnow().isoformat())
                    )
                    conn.commit()
                    page_new += 1
                    total_new += 1
                    if total_new % 20 == 0:
                        logger.info(f"  [{outlet_slug}] {section} p{page}: +{page_new} ({total_new} total)")
                except Exception as e:
                    logger.debug(f"  Error {url}: {e}")

            if page_new == 0:
                stale_count += 1
                if stale_count >= MAX_STALE_PAGES:
                    break
            else:
                stale_count = 0

    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-16000")

    session = requests.Session()
    session.headers.update(HEADERS)

    total = 0
    for slug, base, sections, pag_type, pag_param in OUTLETS:
        logger.info(f"=== {slug} ({base}) ===")
        try:
            n = scrape_outlet(conn, session, slug, base, sections, pag_type, pag_param)
            total += n
            logger.info(f"  {slug}: +{n} new ({total} total)")
        except Exception as e:
            logger.error(f"  {slug} failed: {e}")

    final = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\nDONE: +{total} new articles. Total in DB: {final}")
    conn.close()


if __name__ == "__main__":
    main()
