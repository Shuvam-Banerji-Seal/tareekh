"""Scrape regional Indian language news sources."""

import sqlite3
import re
import time
import logging
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
RATE_LIMIT = 2.0
MIN_BODY_LEN = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

SOURCES = [
    {
        "name": "Gujarat Samachar", "slug": "gujarat_samachar", "lang": "gu",
        "base_url": "https://www.gujaratsamachar.com",
        "sections": ["/category/national", "/category/business", "/category/international", "/category/sports", "/category/entertainment"],
    },
    {
        "name": "Daily Thanthi", "slug": "daily_thanthi", "lang": "ta",
        "base_url": "https://www.dailythanthi.com",
        "sections": ["/business", "/national", "/international", "/sports", "/cinema"],
    },
    {
        "name": "Dainik Bhaskar", "slug": "dainik_bhaskar", "lang": "hi",
        "base_url": "https://www.bhaskar.com",
        "sections": ["/national-news", "/international-news", "/state-news", "/sports"],
    },
    {
        "name": "Greater Kashmir", "slug": "greater_kashmir", "lang": "en",
        "base_url": "https://www.greaterkashmir.com",
        "sections": ["/business", "/opinion", "/sports", "/national"],
    },
    {
        "name": "Prajavani", "slug": "prajavani", "lang": "kn",
        "base_url": "https://www.prajavani.net",
        "sections": ["/business", "/national", "/international", "/state", "/sports"],
    },
    {
        "name": "Mathrubhumi", "slug": "mathrubhumi", "lang": "ml",
        "base_url": "https://www.mathrubhumi.com",
        "sections": ["/national", "/international", "/kerala", "/sports"],
    },
    {
        "name": "Siasat", "slug": "siasat", "lang": "ur",
        "base_url": "https://www.siasat.com",
        "sections": ["/news/national", "/news/local", "/news/international"],
    },
    {
        "name": "Rajasthan Patrika", "slug": "rajasthan_patrika", "lang": "hi",
        "base_url": "https://www.patrika.com",
        "sections": ["/rajasthan-news", "/india-news", "/world-news", "/sports"],
    },
    {
        "name": "Dinamani", "slug": "dinamani", "lang": "ta",
        "base_url": "https://www.dinamani.com",
        "sections": ["/national", "/international", "/tamilnadu", "/sports"],
    },
    {
        "name": "Sakshi", "slug": "sakshi", "lang": "te",
        "base_url": "https://www.sakshi.com",
        "sections": ["/news/national", "/news/international", "/news/state"],
    },
    {
        "name": "Andhra Jyothy", "slug": "andhra_jyothy", "lang": "te",
        "base_url": "https://www.andhrajyothy.com",
        "sections": ["/national", "/international", "/state", "/sports"],
    },
    {
        "name": "Vijaya Karnataka", "slug": "vijaya_karnataka", "lang": "kn",
        "base_url": "https://www.vijaykarnataka.com",
        "sections": ["/national", "/state", "/international", "/sports"],
    },
    {
        "name": "Malayala Manorama", "slug": "malayala_manorama", "lang": "ml",
        "base_url": "https://www.manoramaonline.com",
        "sections": ["/news/national", "/news/international", "/news/kerala"],
    },
    {
        "name": "Naidunia", "slug": "naidunia", "lang": "hi",
        "base_url": "https://www.naidunia.com",
        "sections": ["/national", "/international", "/state", "/sports"],
    },
    {
        "name": "Prabhat Khabar", "slug": "prabhat_khabar", "lang": "hi",
        "base_url": "https://www.prabhatkhabar.com",
        "sections": ["/national", "/international", "/state", "/sports"],
    },
    {
        "name": "Anandabazar Patrika", "slug": "anandabazar", "lang": "bn",
        "base_url": "https://www.anandabazar.com",
        "sections": ["/national", "/international", "/state", "/kolkata"],
    },
]


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch_page(session, url, retries=2):
    for attempt in range(retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=20)
            if resp.status_code == 200:
                return resp.text
        except Exception as e:
            logger.debug(f"Fetch error: {e}")
    return None


def extract_article_links(html, base_url):
    """Extract article links from a page."""
    soup = BeautifulSoup(html, "lxml")
    links = []
    seen = set()

    for a in soup.find_all("a", href=True):
        href = a["href"]
        full = urljoin(base_url + "/", href)
        if not full.startswith(base_url):
            continue
        if full in seen:
            continue

        path = full[len(base_url):]
        skip = ["/category/", "/tag/", "/author/", "/page/", "/login", "/subscribe",
                "/contact", "/about", "/privacy", "/terms", "/sitemap", "#",
                ".jpg", ".png", ".gif", ".pdf", ".css", ".js", "?", "/rss"]
        if any(p in path.lower() for p in skip):
            continue

        # Must have enough path depth for an article
        if path.count("/") >= 1 and len(path) > 15:
            # Must look like an article URL (has a slug with hyphens)
            last_part = path.rstrip("/").split("/")[-1]
            if "-" in last_part and len(last_part) > 10:
                links.append(full)
                seen.add(full)

    return links


def extract_article_data(html, url):
    """Extract article data using trafilatura."""
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=url)
    if not body or len(body) < MIN_BODY_LEN:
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
        for meta_name in ["author", "article:author"]:
            m = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if m and m.get("content"):
                author = m["content"].strip()
                break

    try:
        from langdetect import detect
        language = detect(body[:1000])
    except:
        language = "en"

    return {
        "title": title,
        "author": author,
        "body_text": body,
        "published_date": date,
        "language": language,
        "word_count": len(body.split()),
    }


def article_exists(conn, url):
    try:
        row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
        return row is not None
    except:
        return False


def insert_article(conn, outlet_id, url, data):
    try:
        conn.execute(
            "INSERT INTO articles (canonical_url, outlet_id, published_date, title, author, body_text, "
            "language, word_count, is_complete, source_type, article_type) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 'direct_scrape', 'news')",
            (url, outlet_id, data.get("published_date"), data.get("title"),
             data.get("author"), data["body_text"], data.get("language", "en"),
             data.get("word_count"))
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def scrape_source(conn, session, source):
    """Scrape all articles from a single source."""
    try:
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (source["slug"],)).fetchone()
        outlet_id = row[0] if row else None
    except:
        outlet_id = None

    if not outlet_id:
        logger.error(f"Outlet not found: {source['slug']}")
        return 0

    total_new = 0
    base_url = source["base_url"]

    for section in source["sections"]:
        section_url = base_url + section
        logger.info(f"  [{source['slug']}] Section: {section}")

        html = fetch_page(session, section_url)
        if not html:
            logger.info(f"    Could not fetch {section_url}")
            continue

        links = extract_article_links(html, base_url)
        logger.info(f"    Found {len(links)} article links")

        for url in links[:30]:  # Limit per section
            if article_exists(conn, url):
                continue

            article_html = fetch_page(session, url)
            if not article_html:
                continue

            data = extract_article_data(article_html, url)
            if not data:
                continue

            if insert_article(conn, outlet_id, url, data):
                total_new += 1
                if total_new % 10 == 0:
                    logger.info(f"    [{source['slug']}] {total_new} new articles so far")

    return total_new


def main():
    conn = sqlite3.connect(DB_PATH, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = get_session()
    total_new = 0

    for source in SOURCES:
        logger.info(f"\n{'='*60}")
        logger.info(f"Scraping: {source['name']} ({source['lang']})")
        try:
            new = scrape_source(conn, session, source)
            total_new += new
            logger.info(f"{source['name']}: {new} new articles")
        except Exception as e:
            logger.error(f"Error scraping {source['name']}: {e}")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_new} new articles from regional sources")
    logger.info(f"Total articles in DB: {total}")

    conn.close()


if __name__ == "__main__":
    main()
