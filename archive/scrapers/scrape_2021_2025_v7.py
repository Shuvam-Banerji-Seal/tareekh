"""Scrape 2021-2025 articles from all major Indian news outlets via section pages."""

import sqlite3
import re
import time
import logging
import sys
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
logger = logging.getLogger(__name__)
logging.getLogger().setLevel(logging.INFO)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500
TARGET_YEARS = set(range(2021, 2026))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

OUTLETS = {
    "toi": {
        "base": "https://timesofindia.indiatimes.com",
        "sections": ["/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city", "/environment"],
        "paginate": "?page={N}",
        "max_page": 500,
    },
    "the_hindu": {
        "base": "https://www.thehindu.com",
        "sections": ["/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport", "/sci-tech"],
        "paginate": "/page/{N}/",
        "max_page": 200,
    },
    "indian_express": {
        "base": "https://indianexpress.com",
        "sections": ["/section/india", "/section/world", "/section/opinion", "/section/politics", "/section/explained"],
        "paginate": "/page/{N}/",
        "max_page": 500,
    },
    "hindustan_times": {
        "base": "https://www.hindustantimes.com",
        "sections": ["/india-news", "/world-news", "/opinion", "/business", "/sports", "/education", "/cities"],
        "paginate": "?page={N}",
        "max_page": 500,
    },
    "economic_times": {
        "base": "https://economictimes.indiatimes.com",
        "sections": ["/news/economy", "/industry", "/markets", "/news", "/opinion", "/tech"],
        "paginate": "?page={N}",
        "max_page": 300,
    },
    "moneycontrol": {
        "base": "https://www.moneycontrol.com",
        "sections": ["/news/business", "/news/economy", "/news/markets", "/news/ipo", "/news/commodities"],
        "paginate": "/page/{N}",
        "max_page": 200,
    },
    "livemint": {
        "base": "https://www.livemint.com",
        "sections": ["/industry", "/politics", "/opinion", "/markets", "/companies"],
        "paginate": "/page/{N}",
        "max_page": 200,
    },
    "firstpost": {
        "base": "https://www.firstpost.com",
        "sections": ["/category/india", "/category/world", "/category/politics", "/category/business", "/category/tech"],
        "paginate": "/page/{N}",
        "max_page": 300,
    },
    "the_wire": {
        "base": "https://thewire.in",
        "sections": ["/politics", "/india", "/world", "/economy", "/science", "/culture", "/sports"],
        "paginate": "/page/{N}",
        "max_page": 300,
    },
    "scroll": {
        "base": "https://scroll.in",
        "sections": ["/category/politics", "/category/india", "/category/world", "/category/culture"],
        "paginate": "/page/{N}",
        "max_page": 300,
    },
    "the_print": {
        "base": "https://theprint.in",
        "sections": ["/national", "/politics", "/opinion", "/explained", "/world", "/economy"],
        "paginate": "/page/{N}",
        "max_page": 200,
    },
    "ndtv": {
        "base": "https://www.ndtv.com",
        "sections": ["/india-news", "/world-news", "/business", "/science", "/sports", "/opinion"],
        "paginate": "?page={N}",
        "max_page": 200,
    },
    "alt_news": {
        "base": "https://www.altnews.in",
        "sections": ["/fact-check", "/category/news"],
        "paginate": "/page/{N}",
        "max_page": 200,
    },
    "india_today": {
        "base": "https://www.indiatoday.in",
        "sections": ["/india", "/world", "/business", "/science", "/opinion"],
        "paginate": "?page={N}",
        "max_page": 200,
    },
}


def extract_date_from_html(soup, url):
    """Try to extract published date from HTML meta tags."""
    for meta_name in ["article:published_time", "datePublished", "publish-date", "date"]:
        meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
        if meta and meta.get("content"):
            return meta["content"][:25]
    # Try time tag
    time_tag = soup.find("time", attrs={"datetime": True})
    if time_tag:
        return time_tag["datetime"][:25]
    return None


def extract_article_links(soup, base_url, outlet_slug):
    """Extract article links from a section page."""
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href or href.startswith("#") or href.startswith("javascript"):
            continue
        full = urljoin(base_url, href)
        # Filter for article-like URLs
        if outlet_slug == "toi":
            if "articleshow" in full or re.search(r"/\d{4}/\d{2}/\d{2}/", full):
                links.add(full)
        elif outlet_slug == "the_hindu":
            if "/article" in full and full.endswith("/"):
                links.add(full)
        elif outlet_slug == "indian_express":
            if "/article/" in full:
                links.add(full)
        elif outlet_slug == "hindustan_times":
            if "/story-" in full or "/article-" in full:
                links.add(full)
        elif outlet_slug == "economic_times":
            if "articleshow" in full:
                links.add(full)
        elif outlet_slug == "moneycontrol":
            if "/news/" in full and re.search(r"-news-\d+", full):
                links.add(full)
        elif outlet_slug == "livemint":
            if "/story-" in full or re.search(r"-\d{10,}", full):
                links.add(full)
        elif outlet_slug == "firstpost":
            if ".html" in full or re.search(r"/\d{6,}", full):
                links.add(full)
        elif outlet_slug == "the_wire":
            if re.search(r"/\d{5,}/", full) or "/article/" in full:
                links.add(full)
        elif outlet_slug == "scroll":
            if "/article/" in full:
                links.add(full)
        elif outlet_slug == "the_print":
            if re.search(r"/\d{5,}/", full) or "/article/" in full:
                links.add(full)
        elif outlet_slug == "ndtv":
            if re.search(r"/\d{5,}", full):
                links.add(full)
        elif outlet_slug == "alt_news":
            if "/fact-check/" in full or re.search(r"/\d{4}/\d{2}/", full):
                links.add(full)
        elif outlet_slug == "india_today":
            if "/story/" in full or re.search(r"/\d{4}-\d{2}-\d{2}/", full):
                links.add(full)
        else:
            if any(seg in full for seg in ["/article/", "/story/", "articleshow", "/news/"]):
                links.add(full)
    return list(links)


def extract_article_data(html, url):
    """Extract article data using trafilatura."""
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=url)
    if not body or len(body) < MIN_BODY:
        return None

    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta and meta.title else None
    author = meta.author if meta and meta.author else None
    date = meta.date if meta and meta.date else None

    # Fallback title extraction
    if not title:
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        elif soup.find("h1"):
            title = soup.find("h1").get_text(strip=True)

    # Fallback date
    if not date:
        soup = BeautifulSoup(html, "lxml")
        date = extract_date_from_html(soup, url)

    if not date:
        return None

    # Check year
    try:
        year = int(date[:4])
        if year not in TARGET_YEARS:
            return None
    except (ValueError, TypeError):
        return None

    word_count = len(body.split())

    return {
        "title": title,
        "author": author,
        "body_text": body,
        "published_date": date[:10],
        "word_count": word_count,
    }


def article_exists(conn, url, outlet_id):
    """Check if article already exists."""
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id)
    ).fetchone()
    return row is not None


def insert_article(conn, data, outlet_id, session):
    """Insert article into database."""
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, published_date, title, author,
               body_text, body_html, word_count, source_type, language, article_type,
               is_complete, quality_score, collection_date)
               VALUES (?, ?, ?, ?, ?, ?, NULL, ?, 'direct_scrape', 'en', 'news', 1, ?, ?)""",
            (data["url"], outlet_id, data["published_date"], data["title"],
             data["author"], data["body_text"], data["word_count"],
             compute_quality(data), datetime.utcnow().isoformat())
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def compute_quality(data):
    """Compute quality score."""
    score = 0.0
    wc = data.get("word_count", 0)
    if wc >= 500:
        score += 0.3
    elif wc >= 200:
        score += 0.2
    elif wc >= 100:
        score += 0.1
    if data.get("author"):
        score += 0.2
    score += 0.15  # day precision assumed
    score += 0.15  # is_complete
    score += 0.1   # news type
    return round(score, 2)


def scrape_outlet(conn, outlet_slug, outlet_cfg, session):
    """Scrape all sections of an outlet."""
    base = outlet_cfg["base"]
    sections = outlet_cfg["sections"]
    paginate = outlet_cfg["paginate"]
    max_page = outlet_cfg["max_page"]

    outlet_row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (outlet_slug,)).fetchone()
    if not outlet_row:
        logger.warning(f"  Outlet {outlet_slug} not found in DB")
        return 0
    outlet_id = outlet_row[0]

    total_new = 0
    old_streak = 0  # Track consecutive pages with old articles

    for section in sections:
        old_streak = 0
        for page in range(1, max_page + 1):
            if page == 1:
                url = f"{base}{section}"
            else:
                url = f"{base}{section}{paginate.format(N=page)}"

            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(url, timeout=15, allow_redirects=True)
                if resp.status_code != 200:
                    break
            except Exception as e:
                logger.debug(f"  Fetch error: {e}")
                break

            soup = BeautifulSoup(resp.text, "lxml")
            links = extract_article_links(soup, base, outlet_slug)

            if not links:
                break

            page_new = 0
            page_old = 0

            for link in links:
                if article_exists(conn, link, outlet_id):
                    page_old += 1
                    continue

                time.sleep(RATE_LIMIT)
                try:
                    art_resp = session.get(link, timeout=15, allow_redirects=True)
                    if art_resp.status_code != 200:
                        continue
                except Exception:
                    continue

                data = extract_article_data(art_resp.text, link)
                if not data:
                    continue

                data["url"] = link
                if insert_article(conn, data, outlet_id, session):
                    page_new += 1
                    total_new += 1

            if page_new > 0 or page_old > 0:
                logger.info(f"  [{outlet_slug}] {section} p{page}: +{page_new} new ({page_old} dupes)")

            if page_new == 0 and page_old > 0:
                old_streak += 1
                if old_streak >= 3:
                    logger.info(f"  [{outlet_slug}] {section}: 3 consecutive pages with 0 new, stopping")
                    break
            else:
                old_streak = 0

    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total = 0
    for outlet_slug, cfg in OUTLETS.items():
        logger.info(f"\n=== {outlet_slug} ===")
        try:
            n = scrape_outlet(conn, outlet_slug, cfg, session)
            logger.info(f"  {outlet_slug}: +{n} new articles")
            total += n
        except Exception as e:
            logger.error(f"  {outlet_slug} failed: {e}")

    final = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: +{total} new articles. Total: {final}")
    conn.close()


if __name__ == "__main__":
    main()
