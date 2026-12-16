"""Scrape 2021-2025 articles from all major Indian news outlets via section pages."""

import sqlite3
import time
import re
import logging
import gc
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
RATE = 2
MIN_BODY = 500
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}

# Outlets and their section pages with pagination style
OUTLETS = {
    "timesofindia.indiatimes.com": {
        "sections": [
            "/india", "/world", "/business", "/sports", "/opinion",
            "/elections", "/city", "/environment"
        ],
        "paginate": "?page={}",
        "max_page": 500,
        "link_pattern": re.compile(r'/articleshow/\d+'),
        "base": "https://timesofindia.indiatimes.com",
    },
    "thehindu.com": {
        "sections": [
            "/news/national", "/news/international", "/opinion",
            "/editorial", "/business", "/sport", "/sci-tech", "/society"
        ],
        "paginate": "?page={}",
        "max_page": 200,
        "link_pattern": re.compile(r'/article\d+\.ece'),
        "base": "https://www.thehindu.com",
    },
    "indianexpress.com": {
        "sections": [
            "/section/india", "/section/world", "/section/opinion",
            "/section/politics", "/section/explained", "/section/business",
            "/section/sports"
        ],
        "paginate": "/page/{}",
        "max_page": 500,
        "link_pattern": re.compile(r'/article/'),
        "base": "https://indianexpress.com",
    },
    "hindustantimes.com": {
        "sections": [
            "/india-news", "/world-news", "/opinion", "/business",
            "/sports", "/education", "/cities"
        ],
        "paginate": "?page={}",
        "max_page": 500,
        "link_pattern": re.compile(r'/story-'),
        "base": "https://www.hindustantimes.com",
    },
    "economictimes.indiatimes.com": {
        "sections": [
            "/news/economy", "/industry", "/markets", "/news",
            "/opinion", "/tech"
        ],
        "paginate": "?page={}",
        "max_page": 500,
        "link_pattern": re.compile(r'/articleshow/\d+'),
        "base": "https://economictimes.indiatimes.com",
    },
    "moneycontrol.com": {
        "sections": [
            "/news/business", "/news/economy", "/news/markets",
            "/news/ipo", "/news/commodities"
        ],
        "paginate": "/page/{}",
        "max_page": 500,
        "link_pattern": re.compile(r'/news/'),
        "base": "https://www.moneycontrol.com",
    },
    "livemint.com": {
        "sections": [
            "/industry", "/politics", "/opinion", "/markets", "/companies"
        ],
        "paginate": "/page/{}",
        "max_page": 200,
        "link_pattern": re.compile(r'/[a-z-]+/[a-z-]+\d+'),
        "base": "https://www.livemint.com",
    },
    "firstpost.com": {
        "sections": [
            "/category/india", "/category/world", "/category/politics",
            "/category/business", "/category/tech", "/category/sports"
        ],
        "paginate": "/page/{}",
        "max_page": 300,
        "link_pattern": re.compile(r'/\d+/\d+/'),
        "base": "https://www.firstpost.com",
    },
    "thewire.in": {
        "sections": [
            "/politics", "/india", "/world", "/economy",
            "/science", "/culture", "/sports"
        ],
        "paginate": "/page/{}",
        "max_page": 300,
        "link_pattern": re.compile(r'/[a-z]+/\d+/'),
        "base": "https://thewire.in",
    },
    "scroll.in": {
        "sections": [
            "/category/politics", "/category/india", "/category/world",
            "/category/culture"
        ],
        "paginate": "/page/{}",
        "max_page": 300,
        "link_pattern": re.compile(r'/article/\d+'),
        "base": "https://scroll.in",
    },
    "theprint.in": {
        "sections": [
            "/national", "/politics", "/opinion", "/explained",
            "/world", "/economy"
        ],
        "paginate": "/page/{}",
        "max_page": 300,
        "link_pattern": re.compile(r'/[a-z]+/\d+/'),
        "base": "https://theprint.in",
    },
    "ndtv.com": {
        "sections": [
            "/india-news", "/world-news", "/business", "/science",
            "/sports", "/opinion"
        ],
        "paginate": "?page={}",
        "max_page": 300,
        "link_pattern": re.compile(r'/\d{5,}'),
        "base": "https://www.ndtv.com",
    },
    "altnews.in": {
        "sections": ["/fact-check", "/category/news"],
        "paginate": "/page/{}",
        "max_page": 200,
        "link_pattern": re.compile(r'/\d{4}/\d{2}/'),
        "base": "https://www.altnews.in",
    },
    "indiatoday.in": {
        "sections": ["/india", "/world", "/business", "/science", "/opinion"],
        "paginate": "?page={}",
        "max_page": 300,
        "link_pattern": re.compile(r'/story/'),
        "base": "https://www.indiatoday.in",
    },
}


def get_outlet_id(conn, domain):
    """Get outlet_id from domain."""
    slug_map = {
        "timesofindia.indiatimes.com": "toi",
        "thehindu.com": "the_hindu",
        "indianexpress.com": "indian_express",
        "hindustantimes.com": "hindustan_times",
        "economictimes.indiatimes.com": "economic_times",
        "moneycontrol.com": "moneycontrol",
        "livemint.com": "livemint",
        "firstpost.com": "firstpost",
        "thewire.in": "the_wire",
        "scroll.in": "scroll",
        "theprint.in": "the_print",
        "ndtv.com": "ndtv",
        "altnews.in": "alt_news",
        "indiatoday.in": "india_today",
    }
    slug = slug_map.get(domain)
    if slug:
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
        if row:
            return row[0]
    return None


def url_exists(conn, url, outlet_id):
    """Check if article URL already exists."""
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?",
        (url, outlet_id)
    ).fetchone()
    return row is not None


def insert_article(conn, url, outlet_id, title, author, body_text, published_date, word_count):
    """Insert an article into the database."""
    conn.execute(
        """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
           published_date, word_count, collection_date, source_type, language, article_type)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (url, outlet_id, title, author, body_text, published_date,
         word_count, datetime.utcnow().isoformat(), "direct_scrape", "en", "news")
    )
    conn.commit()


def extract_article(session, url):
    """Fetch and extract article content."""
    try:
        resp = session.get(url, timeout=15)
        if resp.status_code != 200:
            return None
        html = resp.text
        text = trafilatura.extract(html, include_tables=True, include_links=False, url=url)
        if not text or len(text) < MIN_BODY:
            return None

        # Extract metadata
        soup = BeautifulSoup(html, "lxml")
        title = None
        author = None
        pub_date = None

        # Title
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        elif soup.find("h1"):
            title = soup.find("h1").get_text(strip=True)

        # Author
        for meta_name in ["author", "article:author", "sailthru.author"]:
            meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if meta and meta.get("content"):
                author = meta["content"].strip()
                break

        # Published date
        for meta_name in ["article:published_time", "datePublished", "publish-date", "DC.date"]:
            meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
            if meta and meta.get("content"):
                pub_date = meta["content"][:10]
                break

        word_count = len(text.split())
        return {
            "title": title,
            "author": author,
            "body_text": text,
            "published_date": pub_date,
            "word_count": word_count,
        }
    except Exception as e:
        logger.debug(f"Extract error {url}: {e}")
        return None


def parse_date_from_url(url):
    """Try to extract year from URL."""
    m = re.search(r'/(\d{4})/(\d{2})/', url)
    if m:
        return int(m.group(1))
    return None


def scrape_outlet(conn, session, domain, config):
    """Scrape all sections of an outlet for 2021-2025 articles."""
    outlet_id = get_outlet_id(conn, domain)
    if not outlet_id:
        logger.warning(f"  No outlet_id for {domain}")
        return 0

    base = config["base"]
    link_re = config["link_pattern"]
    new_count = 0
    too_old_count = 0

    for section in config["sections"]:
        logger.info(f"  [{domain}] Section: {section}")
        too_old_count = 0

        for page_num in range(1, config["max_page"] + 1):
            if config["paginate"].startswith("?"):
                url = f"{base}{section}{config['paginate'].format(page_num)}"
            else:
                url = f"{base}{section}{config['paginate'].format(page_num)}"

            try:
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    break
            except Exception as e:
                logger.debug(f"  Page error: {e}")
                break

            soup = BeautifulSoup(resp.text, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                full = urljoin(base, href)
                if link_re.search(full) and domain in full and full not in links:
                    links.append(full)

            if not links:
                break

            page_old = 0
            for link in links:
                # Quick year check from URL
                url_year = parse_date_from_url(link)
                if url_year and url_year < 2021:
                    page_old += 1
                    if page_old > 5:
                        too_old_count += 10
                        break
                    continue

                if url_exists(conn, link, outlet_id):
                    continue

                article = extract_article(session, link)
                if not article:
                    continue

                # Check published date is 2021-2025
                pub = article.get("published_date", "")
                if pub:
                    try:
                        year = int(pub[:4])
                        if year < 2021 or year > 2025:
                            continue
                    except (ValueError, IndexError):
                        continue

                insert_article(conn, link, outlet_id, article["title"],
                              article["author"], article["body_text"],
                              article["published_date"], article["word_count"])
                new_count += 1
                too_old_count = 0
                time.sleep(RATE)

                if new_count % 20 == 0:
                    logger.info(f"    [{domain}] {section} p{page_num}: +{new_count} total new")

            if too_old_count > 20:
                break

            time.sleep(0.5)
            gc.collect()

    return new_count


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0
    for domain, config in OUTLETS.items():
        logger.info(f"\n=== {domain} ===")
        try:
            count = scrape_outlet(conn, session, domain, config)
            total_new += count
            logger.info(f"  {domain}: +{count} new articles")
        except Exception as e:
            logger.error(f"  {domain} failed: {e}")
        gc.collect()

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\n=== DONE ===")
    logger.info(f"  Total new: {total_new}")
    logger.info(f"  Total articles in DB: {total}")
    conn.close()


if __name__ == "__main__":
    main()
