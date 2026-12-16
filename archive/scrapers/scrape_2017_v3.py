"""Scrape 2017 articles from all major Indian news outlets."""

import sqlite3
import time
import logging
import re
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

OUTLETS = {
    "timesofindia.indiatimes.com": {
        "slug": "toi",
        "sections": ["/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city"],
        "paginate": "?page={N}",
        "max_page": 300,
    },
    "thehindu.com": {
        "slug": "the_hindu",
        "sections": ["/news/national", "/news/international", "/opinion", "/editorial", "/business", "/sport"],
        "paginate": "?page={N}",
        "max_page": 200,
    },
    "indianexpress.com": {
        "slug": "indian_express",
        "sections": ["/section/india", "/section/world", "/section/opinion", "/section/politics"],
        "paginate": "/page/{N}",
        "max_page": 200,
    },
    "hindustantimes.com": {
        "slug": "hindustan_times",
        "sections": ["/india-news", "/world-news", "/opinion", "/business", "/sports"],
        "paginate": "?page={N}",
        "max_page": 200,
    },
    "economictimes.indiatimes.com": {
        "slug": "economic_times",
        "sections": ["/news/economy", "/industry", "/markets", "/news", "/opinion"],
        "paginate": "?page={N}",
        "max_page": 200,
    },
    "moneycontrol.com": {
        "slug": "moneycontrol",
        "sections": ["/news/business", "/news/economy", "/news/markets"],
        "paginate": "/page/{N}",
        "max_page": 200,
    },
    "firstpost.com": {
        "slug": "firstpost",
        "sections": ["/category/india", "/category/world", "/category/politics", "/category/business"],
        "paginate": "/page/{N}",
        "max_page": 200,
    },
    "thewire.in": {
        "slug": "the_wire",
        "sections": ["/politics", "/india", "/world", "/economy", "/science", "/culture"],
        "paginate": "/page/{N}",
        "max_page": 200,
    },
    "scroll.in": {
        "slug": "scroll",
        "sections": ["/category/politics", "/category/india", "/category/world", "/category/culture"],
        "paginate": "/page/{N}",
        "max_page": 200,
    },
    "ndtv.com": {
        "slug": "ndtv",
        "sections": ["/india-news", "/world-news", "/business", "/science", "/sports"],
        "paginate": "?page={N}",
        "max_page": 200,
    },
    "indiatoday.in": {
        "slug": "india_today",
        "sections": ["/india", "/world", "/business", "/science", "/opinion"],
        "paginate": "?page={N}",
        "max_page": 200,
    },
}


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    return row[0] if row else None


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id)
    ).fetchone()
    return row is not None


def parse_date(text):
    if not text:
        return None
    for fmt in ["%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ", "%B %d, %Y", "%d %B %Y", "%b %d, %Y"]:
        try:
            return datetime.strptime(text[:len(fmt)+5], fmt).strftime("%Y-%m-%d")
        except (ValueError, IndexError):
            continue
    # Try dateparser
    try:
        import dateparser
        dt = dateparser.parse(text)
        if dt:
            return dt.strftime("%Y-%m-%d")
    except:
        pass
    return None


def extract_article(session, url):
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None
        body = trafilatura_extract(resp.text, include_comments=False, include_tables=True, url=url)
        if not body or len(body) < 500:
            return None
        # Extract metadata
        soup = BeautifulSoup(resp.text, "lxml")
        title = None
        author = None
        date = None
        # Title
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        elif soup.find("h1"):
            title = soup.find("h1").get_text(strip=True)
        # Author
        for meta_name in ["author", "article:author"]:
            meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if meta and meta.get("content"):
                author = meta["content"].strip()
                break
        if not author:
            byline = soup.find(class_=re.compile(r"author|byline|writer", re.I))
            if byline:
                author = byline.get_text(strip=True)[:200]
        # Date
        for meta_name in ["article:published_time", "datePublished", "publish-date"]:
            meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
            if meta and meta.get("content"):
                date = parse_date(meta["content"])
                break
        return {"title": title, "author": author, "body": body, "date": date}
    except Exception as e:
        return None


def find_article_links(session, url, base_domain):
    """Extract article links from a listing page."""
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=15)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "lxml")
        links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if not href:
                continue
            # Build full URL
            if href.startswith("//"):
                href = "https:" + href
            elif href.startswith("/"):
                href = f"https://{base_domain}{href}"
            elif not href.startswith("http"):
                continue
            # Filter for article URLs (not section pages)
            if base_domain not in href:
                continue
            # Skip non-article URLs
            skip_patterns = ["/tag/", "/category/", "/author/", "/page/", "#", "javascript:", ".pdf", ".jpg", ".png", ".gif"]
            if any(p in href.lower() for p in skip_patterns):
                continue
            # Must have a path beyond just /
            path = href.split("//")[-1].split("/", 1)[-1] if "/" in href.split("//")[-1] else ""
            if not path or len(path) < 10:
                continue
            if href not in links:
                links.append(href)
        return links
    except Exception as e:
        return []


def is_2017_date(date_str):
    if not date_str:
        return False  # Can't verify, skip
    return date_str.startswith("2017")


def scrape_outlet(conn, session, domain, config):
    slug = config["slug"]
    outlet_id = get_outlet_id(conn, slug)
    if not outlet_id:
        logger.warning(f"  Outlet {slug} not found in DB")
        return 0

    new_count = 0
    old_streak = 0  # Count consecutive pages with only old articles

    for section in config["sections"]:
        section_new = 0
        for page in range(1, config["max_page"] + 1):
            paginate = config["paginate"].format(N=page)
            if "?" in paginate and "?" in section:
                paginate = paginate.replace("?", "&")
            url = f"https://{domain}{section}{paginate}"

            links = find_article_links(session, url, domain)
            if not links:
                break

            page_has_2017 = False
            page_old_count = 0

            for link in links:
                if url_exists(conn, link, outlet_id):
                    continue

                article = extract_article(session, link)
                if not article:
                    continue

                if not is_2017_date(article["date"]):
                    page_old_count += 1
                    continue

                page_has_2017 = True

                # Insert article
                try:
                    conn.execute(
                        """INSERT OR IGNORE INTO articles
                        (canonical_url, outlet_id, published_date, published_date_precision, title, author, body_text, word_count, is_complete, source_type, language, article_type)
                        VALUES (?, ?, ?, 'day', ?, ?, ?, ?, 1, 'direct_scrape', 'en', 'news')""",
                        (link, outlet_id, article["date"], article["title"], article["author"],
                         article["body"], len(article["body"].split()))
                    )
                    conn.commit()
                    new_count += 1
                    section_new += 1
                    old_streak = 0
                except Exception as e:
                    pass

            if new_count % 20 == 0 and new_count > 0:
                logger.info(f"  [{slug}] {section} p{page}: {new_count} new total")

            # Stop if too many consecutive old articles
            if page_old_count > len(links) * 0.8:
                old_streak += 1
                if old_streak >= 3:
                    logger.info(f"  [{slug}] {section} p{page}: too many old articles, stopping section")
                    break
            else:
                old_streak = 0

        logger.info(f"  [{slug}] {section}: {section_new} new articles")

    return new_count


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0

    for domain, config in OUTLETS.items():
        logger.info(f"\n=== {domain} ({config['slug']}) ===")
        try:
            new = scrape_outlet(conn, session, domain, config)
            total_new += new
            logger.info(f"  {domain}: {new} new articles")
        except Exception as e:
            logger.error(f"  {domain} failed: {e}")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    y2017 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: +{total_new} new articles for 2017")
    logger.info(f"Total articles: {total}")
    logger.info(f"2017 articles: {y2017}")
    conn.close()


if __name__ == "__main__":
    main()
