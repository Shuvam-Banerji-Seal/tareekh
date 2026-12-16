"""Scrape The Wire articles from 2015-2025 via paginated API."""

import sqlite3
import re
import time
import logging
import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
API_BASE = "https://m.thewire.in/recentnewsdata/page"
OUTLET_ID = 13
RATE_LIMIT = 2
YEAR_MIN = 2015
YEAR_MAX = 2025


def get_session():
    s = requests.Session()
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json,text/html,*/*",
    })
    return s


def fetch_page(session, page_num):
    url = f"{API_BASE}/{page_num}"
    try:
        resp = session.get(url, timeout=30)
        if resp.status_code == 200:
            data = resp.json()
            html = data.get("html", "")
            last_page = data.get("last_page", 1000)
            urls = re.findall(r'href="(https://m\.thewire\.in/article/[^"]+)"', html)
            return urls, last_page
    except Exception as e:
        logger.debug(f"Page {page_num} error: {e}")
    return [], 0


def extract_article(session, article_url):
    """Fetch article page and extract metadata + body text."""
    try:
        resp = session.get(article_url, timeout=30)
        if resp.status_code != 200:
            return None

        html = resp.text
        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                    include_links=False, url=article_url)
        if not body or len(body) < 100:
            return None

        meta = extract_metadata(html, default_url=article_url)
        title = meta.title if meta else None
        author = meta.author if meta else None
        date = meta.date if meta else None

        # Parse date
        published_date = None
        year = None
        if date:
            match = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(date))
            if match:
                published_date = f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
                year = int(match.group(1))

        return {
            "url": article_url,
            "title": title,
            "author": author,
            "published_date": published_date,
            "year": year,
            "body_text": body,
            "word_count": len(body.split()),
        }
    except Exception as e:
        logger.debug(f"Extract error for {article_url}: {e}")
        return None


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = get_session()

    # Get existing URLs
    existing = set(row[0] for row in conn.execute(
        "SELECT canonical_url FROM articles WHERE outlet_id = ?", (OUTLET_ID,)
    ).fetchall())
    logger.info(f"Existing Wire articles: {len(existing)}")

    # Get last page
    _, last_page = fetch_page(session, 1)
    logger.info(f"Total pages: {last_page}")

    stats = {"found": 0, "new": 0, "skipped_year": 0, "skipped_dup": 0, "errors": 0}
    consecutive_old = 0

    for page_num in range(1, last_page + 1):
        time.sleep(0.5)
        urls, _ = fetch_page(session, page_num)
        if not urls:
            stats["errors"] += 1
            if stats["errors"] > 10:
                break
            continue

        for article_url in urls:
            stats["found"] += 1

            if article_url in existing:
                stats["skipped_dup"] += 1
                continue

            time.sleep(RATE_LIMIT)
            article = extract_article(session, article_url)
            if not article:
                stats["errors"] += 1
                continue

            # Check year range
            if article["year"]:
                if article["year"] < YEAR_MIN:
                    consecutive_old += 1
                    stats["skipped_year"] += 1
                    if consecutive_old > 20:
                        logger.info("20+ consecutive pre-2015 articles, stopping")
                        break
                    continue
                elif article["year"] > YEAR_MAX:
                    stats["skipped_year"] += 1
                    continue
            consecutive_old = 0

            try:
                conn.execute("""
                    INSERT INTO articles (canonical_url, outlet_id, published_date, title,
                        author, body_text, word_count, is_complete, source_type,
                        article_type, language)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'direct_scrape', 'news', 'en')
                """, (article["url"], OUTLET_ID, article["published_date"],
                      article["title"], article["author"], article["body_text"],
                      article["word_count"]))
                conn.commit()
                stats["new"] += 1
                existing.add(article_url)

                if stats["new"] % 50 == 0:
                    logger.info(f"Progress: {stats['new']} new (page {page_num}/{last_page})")
            except sqlite3.IntegrityError:
                stats["skipped_dup"] += 1
            except Exception as e:
                logger.debug(f"Insert error: {e}")
                stats["errors"] += 1

        if consecutive_old > 20:
            break

        if page_num % 50 == 0:
            logger.info(f"Page {page_num}/{last_page}: {stats['new']} new, {stats['errors']} err")

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    conn.close()

    logger.info(f"\n{'='*50}")
    logger.info(f"DONE - {stats['new']} new articles, {total} total in DB")


if __name__ == "__main__":
    main()
