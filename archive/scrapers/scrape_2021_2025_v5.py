"""Scrape 2021-2025 articles from all major Indian news outlets."""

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

DB = "data/news.db"
RATE_LIMIT = 2
YEAR_MIN, YEAR_MAX = 2021, 2025

OUTLETS = [
    {
        "slug": "toi", "outlet_id": 1,
        "base": "https://timesofindia.indiatimes.com",
        "sections": ["/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city", "/environment"],
        "page_fmt": "?page={N}", "max_pages": 500,
        "link_pattern": re.compile(r"/\d{4}-\d{2}-\d{2}/|articleshow/"),
    },
    {
        "slug": "the_hindu", "outlet_id": 2,
        "base": "https://www.thehindu.com",
        "sections": ["/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport", "/sci-tech"],
        "page_fmt": "?page={N}", "max_pages": 300,
        "link_pattern": re.compile(r"/article\d+\.ece"),
    },
    {
        "slug": "indian_express", "outlet_id": 3,
        "base": "https://indianexpress.com",
        "sections": ["/section/india", "/section/world", "/section/opinion", "/section/politics", "/section/explained"],
        "page_fmt": "/page/{N}/", "max_pages": 500,
        "link_pattern": re.compile(r"/article/"),
    },
    {
        "slug": "hindustan_times", "outlet_id": 4,
        "base": "https://www.hindustantimes.com",
        "sections": ["/india-news", "/world-news", "/opinion", "/business", "/sports", "/education", "/cities"],
        "page_fmt": "?page={N}", "max_pages": 500,
        "link_pattern": re.compile(r"/story-"),
    },
    {
        "slug": "economic_times", "outlet_id": 5,
        "base": "https://economictimes.indiatimes.com",
        "sections": ["/news/economy", "/industry", "/markets", "/news", "/opinion", "/tech"],
        "page_fmt": "?page={N}", "max_pages": 300,
        "link_pattern": re.compile(r"articleshow/"),
    },
    {
        "slug": "moneycontrol", "outlet_id": 19,
        "base": "https://www.moneycontrol.com",
        "sections": ["/news/business", "/news/economy", "/news/markets", "/news/ipo", "/news/commodities"],
        "page_fmt": "/page/{N}", "max_pages": 300,
        "link_pattern": re.compile(r"/news/"),
    },
    {
        "slug": "firstpost", "outlet_id": 20,
        "base": "https://www.firstpost.com",
        "sections": ["/category/india", "/category/world", "/category/politics", "/category/business", "/category/tech"],
        "page_fmt": "/page/{N}/", "max_pages": 300,
        "link_pattern": re.compile(r"-\d+\.html"),
    },
    {
        "slug": "the_wire", "outlet_id": 13,
        "base": "https://thewire.in",
        "sections": ["/politics", "/india", "/world", "/economy", "/science", "/culture", "/sports"],
        "page_fmt": "/page/{N}/", "max_pages": 300,
        "link_pattern": re.compile(r"/(politics|india|world|economy|science|culture|sports)/"),
    },
    {
        "slug": "scroll", "outlet_id": 14,
        "base": "https://scroll.in",
        "sections": ["/category/politics", "/category/india", "/category/world", "/category/culture"],
        "page_fmt": "/page/{N}", "max_pages": 500,
        "link_pattern": re.compile(r"/article/\d+"),
    },
    {
        "slug": "the_print", "outlet_id": 15,
        "base": "https://theprint.in",
        "sections": ["/national", "/politics", "/opinion", "/explained", "/world", "/economy"],
        "page_fmt": "/page/{N}/", "max_pages": 300,
        "link_pattern": re.compile(r"/(national|politics|opinion|explained|world|economy)/"),
    },
    {
        "slug": "ndtv", "outlet_id": 7,
        "base": "https://www.ndtv.com",
        "sections": ["/india-news", "/world-news", "/business", "/science", "/sports", "/opinion"],
        "page_fmt": "?page={N}", "max_pages": 300,
        "link_pattern": re.compile(r"/\d{5,}"),
    },
    {
        "slug": "alt_news", "outlet_id": 16,
        "base": "https://www.altnews.in",
        "sections": ["/fact-check", "/category/news"],
        "page_fmt": "/page/{N}/", "max_pages": 300,
        "link_pattern": re.compile(r"/(fact-check|category)/"),
    },
    {
        "slug": "india_today", "outlet_id": 8,
        "base": "https://www.indiatoday.in",
        "sections": ["/india", "/world", "/business", "/science", "/opinion"],
        "page_fmt": "?page={N}", "max_pages": 300,
        "link_pattern": re.compile(r"/(india|world|business|science|opinion)/"),
    },
    {
        "slug": "livemint", "outlet_id": 141,
        "base": "https://www.livemint.com",
        "sections": ["/industry", "/politics", "/opinion", "/markets", "/companies"],
        "page_fmt": "/page/{N}", "max_pages": 200,
        "link_pattern": re.compile(r"/(industry|politics|opinion|markets|companies)/"),
    },
]


def get_existing_urls(conn):
    """Get set of existing canonical URLs."""
    rows = conn.execute("SELECT canonical_url FROM articles").fetchall()
    return {r[0] for r in rows if r[0]}


def extract_article(html, url):
    """Extract article data using trafilatura."""
    result = {}
    metadata = trafilatura.extract(
        html, output_format="json", url=url,
        include_comments=False, include_tables=True, include_links=False
    )
    if metadata:
        import json
        try:
            meta = json.loads(metadata)
            result["title"] = meta.get("title")
            result["author"] = meta.get("author")
            result["published_date"] = meta.get("date")
            result["body_text"] = meta.get("text")
        except (json.JSONDecodeError, TypeError):
            pass

    if not result.get("body_text"):
        result["body_text"] = trafilatura.extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )

    if not result.get("body_text") or len(result["body_text"]) < 500:
        return None

    if not result.get("title"):
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            result["title"] = og["content"].strip()
        else:
            h1 = soup.find("h1")
            if h1:
                result["title"] = h1.get_text(strip=True)

    if not result.get("author"):
        soup = BeautifulSoup(html, "lxml")
        for meta_name in ["author", "article:author"]:
            meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if meta and meta.get("content"):
                result["author"] = meta["content"].strip()
                break

    if not result.get("published_date"):
        soup = BeautifulSoup(html, "lxml")
        for meta_name in ["article:published_time", "datePublished"]:
            meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
            if meta and meta.get("content"):
                result["published_date"] = meta["content"][:10]
                break

    if not result.get("title"):
        return None

    return result


def is_in_range(date_str):
    """Check if date string is in 2021-2025 range."""
    if not date_str:
        return False
    try:
        year = int(date_str[:4])
        return YEAR_MIN <= year <= YEAR_MAX
    except (ValueError, IndexError):
        return False


def scrape_outlet(conn, outlet, existing_urls, session):
    """Scrape all sections of an outlet."""
    outlet_id = outlet["outlet_id"]
    base = outlet["base"]
    stats = {"found": 0, "new": 0, "dup": 0, "old": 0, "err": 0}

    for section in outlet["sections"]:
        consecutive_old = 0

        for page_num in range(1, outlet["max_pages"] + 1):
            if "{N}" in outlet["page_fmt"]:
                page_url = base + section + outlet["page_fmt"].replace("{N}", str(page_num))
            else:
                page_url = base + section + outlet["page_fmt"].replace("{N}", str(page_num))

            try:
                resp = session.get(page_url, timeout=15)
                if resp.status_code != 200:
                    break
            except Exception:
                break

            soup = BeautifulSoup(resp.text, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if not href.startswith("http"):
                    href = urljoin(base, href)
                if base in href and href not in existing_urls:
                    if outlet["link_pattern"].search(href):
                        links.append(href)

            if not links:
                break

            for link in links:
                if link in existing_urls:
                    stats["dup"] += 1
                    continue

                try:
                    time.sleep(RATE_LIMIT)
                    resp = session.get(link, timeout=15)
                    if resp.status_code != 200:
                        stats["err"] += 1
                        continue

                    article = extract_article(resp.text, link)
                    if not article:
                        stats["err"] += 1
                        continue

                    if not is_in_range(article.get("published_date")):
                        stats["old"] += 1
                        consecutive_old += 1
                        if consecutive_old > 10:
                            break
                        continue

                    consecutive_old = 0

                    cursor = conn.execute(
                        """INSERT OR IGNORE INTO articles
                        (canonical_url, outlet_id, published_date, title, author,
                         body_text, word_count, is_complete, source_type, language,
                         collection_date, article_type)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'direct_scrape', 'en', ?, 'news')""",
                        (link, outlet_id, article.get("published_date"),
                         article.get("title"), article.get("author"),
                         article.get("body_text"),
                         len(article.get("body_text", "").split()),
                         datetime.utcnow().isoformat())
                    )
                    if cursor.rowcount > 0:
                        conn.commit()
                        stats["new"] += 1
                        existing_urls.add(link)
                        if stats["new"] % 20 == 0:
                            logger.info(f"  [{outlet['slug']}] {section} p{page_num}: +{stats['new']} total")
                    else:
                        stats["dup"] += 1

                except Exception as e:
                    stats["err"] += 1

            if consecutive_old > 10:
                break

    return stats


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    existing_urls = get_existing_urls(conn)
    logger.info(f"Existing URLs: {len(existing_urls)}")

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
    })

    total_stats = {"found": 0, "new": 0, "dup": 0, "old": 0, "err": 0}

    for outlet in OUTLETS:
        logger.info(f"\n=== {outlet['slug']} (id={outlet['outlet_id']}) ===")
        stats = scrape_outlet(conn, outlet, existing_urls, session)
        logger.info(f"{outlet['slug']}: {stats}")
        for k in total_stats:
            total_stats[k] += stats[k]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_stats}")

    conn.close()


if __name__ == "__main__":
    main()
