"""Scrape 2017 articles via direct archive pages with date-specific URLs."""

import sqlite3
import time
import logging
import re
import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}

# Direct archive URLs for 2017
ARCHIVE_SOURCES = [
    # The Hindu - monthly archive pages
    {
        "domain": "thehindu.com",
        "slug": "the_hindu",
        "urls": [f"https://www.thehindu.com/archive/web/{year}/{month:02d}/"
                 for year in [2017]
                 for month in range(1, 13)],
        "link_pattern": r"thehindu\.com/.+/article\d+\.ece",
    },
    # Indian Express - year archive
    {
        "domain": "indianexpress.com",
        "slug": "indian_express",
        "urls": [f"https://indianexpress.com/section/india/{year}/"
                 for year in [2017]],
        "link_pattern": r"indianexpress\.com/article/[^/]+/[^/]+",
    },
    # Times of India - year archive
    {
        "domain": "timesofindia.indiatimes.com",
        "slug": "toi",
        "urls": [f"https://timesofindia.indiatimes.com/{year}/{month:02d}/{day:02d}/"
                 for year in [2017]
                 for month in range(1, 13)
                 for day in range(1, 32)],
        "link_pattern": r"timesofindia\.indiatimes\.com/.+/\d{4}/\d{2}/\d{2}/",
    },
    # NDTV - year archive
    {
        "domain": "ndtv.com",
        "slug": "ndtv",
        "urls": [f"https://www.ndtv.com/india-news?page={page}"
                 for page in range(1, 100)],
        "link_pattern": r"ndtv\.com/(india|world|business|science|sports|.+)-\d{5,}",
    },
    # Hindustan Times - year archive
    {
        "domain": "hindustantimes.com",
        "slug": "hindustan_times",
        "urls": [f"https://www.hindustantimes.com/india-news?page={page}"
                 for page in range(1, 100)],
        "link_pattern": r"hindustantimes\.com/[^/]+/[^/]+",
    },
    # Firstpost - year archive
    {
        "domain": "firstpost.com",
        "slug": "firstpost",
        "urls": [f"https://www.firstpost.com/category/india/page/{page}"
                 for page in range(1, 100)],
        "link_pattern": r"firstpost\.com/(category/)?[^/]+/[^/]+-\d+\.html",
    },
    # The Wire - year archive
    {
        "domain": "thewire.in",
        "slug": "the_wire",
        "urls": [f"https://thewire.in/india/page/{page}"
                 for page in range(1, 100)],
        "link_pattern": r"thewire\.in/\d+/[^/]+",
    },
    # Scroll - year archive
    {
        "domain": "scroll.in",
        "slug": "scroll",
        "urls": [f"https://scroll.in/category/india/page/{page}"
                 for page in range(1, 100)],
        "link_pattern": r"scroll\.in/article/\d+",
    },
    # India Today - year archive
    {
        "domain": "indiatoday.in",
        "slug": "india_today",
        "urls": [f"https://www.indiatoday.in/india?page={page}"
                 for page in range(1, 100)],
        "link_pattern": r"indiatoday\.in/(.+/.+)",
    },
]


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    return row[0] if row else None


def article_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url=?", (url,)).fetchone()
    return row is not None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True, url=url)
    if not body or len(body) < MIN_BODY:
        return None

    soup = BeautifulSoup(html, "lxml")
    title = None
    for sel in ["h1", "meta[property='og:title']", "meta[name='title']"]:
        el = soup.select_one(sel)
        if el:
            title = el.get("content") or el.get_text(strip=True)
            break

    author = None
    for meta_name in ["author", "article:author"]:
        meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
        if meta and meta.get("content"):
            author = meta["content"].strip()
            break

    date = None
    for meta_name in ["article:published_time", "datePublished", "publish-date"]:
        meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
        if meta and meta.get("content"):
            date = meta["content"][:10]
            break

    return {"title": title, "author": author, "body_text": body, "date": date}


def insert_article(conn, url, outlet_id, data):
    if article_exists(conn, url):
        return False
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, published_date, title, author,
               body_text, article_type, source_type, word_count, is_complete, quality_score)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (url, outlet_id, data.get("date"), data.get("title"), data.get("author"),
             data["body_text"], "news", "direct_scrape", len(data["body_text"].split()), 1, 0.5)
        )
        conn.commit()
        return True
    except Exception:
        return False


def is_2017_date(date_str):
    if not date_str:
        return False
    return date_str.startswith("2017")


def main():
    session = requests.Session()
    session.headers.update(HEADERS)

    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    total_new = 0

    for source in ARCHIVE_SOURCES:
        domain = source["domain"]
        slug = source["slug"]
        outlet_id = get_outlet_id(conn, slug)
        if not outlet_id:
            logger.warning(f"No outlet_id for {slug}, skipping")
            continue

        domain_new = 0
        logger.info(f"\n=== {domain} ({slug}) ===")

        for url in source["urls"]:
            try:
                resp = session.get(url, timeout=15)
                if resp.status_code != 200:
                    continue
            except Exception:
                continue

            soup = BeautifulSoup(resp.text, "lxml")
            links_found = 0

            for a in soup.find_all("a", href=True):
                href = a["href"]
                if not href.startswith("http"):
                    href = f"https://www.{domain}" + href

                if not re.search(source["link_pattern"], href):
                    continue

                links_found += 1

                # Skip non-2017 URLs
                if any(str(y) in href for y in range(2018, 2027)):
                    continue

                if article_exists(conn, href):
                    continue

                time.sleep(RATE_LIMIT)
                try:
                    r = session.get(href, timeout=15)
                    if r.status_code != 200:
                        continue
                    data = extract_article(r.text, href)
                    if not data:
                        continue

                    pub_date = data.get("date", "")
                    if pub_date and not pub_date.startswith("2017"):
                        continue
                    if not pub_date:
                        # Try to extract date from URL
                        date_match = re.search(r"/(\d{4})/(\d{2})/(\d{2})/", href)
                        if date_match and date_match.group(1) == "2017":
                            data["date"] = f"{date_match.group(1)}-{date_match.group(2)}-{date_match.group(3)}"
                        else:
                            continue

                    if insert_article(conn, href, outlet_id, data):
                        domain_new += 1
                        total_new += 1
                        if total_new % 20 == 0:
                            logger.info(f"  Total: {total_new} new articles")
                except Exception:
                    pass

            # Stop if no links found
            if links_found == 0:
                break

            time.sleep(RATE_LIMIT)

        logger.info(f"  {domain} done: {domain_new} new articles")

    total_2017 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2017%'").fetchone()[0]
    logger.info(f"\n=== DONE: {total_new} new 2017 articles, {total_2017} total ===")
    conn.close()


if __name__ == "__main__":
    main()
