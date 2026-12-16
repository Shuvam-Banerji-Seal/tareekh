"""Scrape The Wire articles using the mobile site's recentnewsdata API."""

import sys
import time
import logging
import sqlite3

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, ".")
from src.parsers.article_extractor import ArticleExtractor

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
API_BASE = "https://m.thewire.in/recentnewsdata/page"
ARTICLE_BASE = "https://m.thewire.in"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
}
RATE_LIMIT = 2


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'the_wire'").fetchone()
    if not row:
        logger.error("Outlet 'the_wire' not found.")
        sys.exit(1)
    return row[0]


def get_existing_urls(conn, outlet_id):
    rows = conn.execute(
        "SELECT canonical_url FROM articles WHERE outlet_id = ?", (outlet_id,)
    ).fetchall()
    return {r[0] for r in rows}


def fetch_page(session, url):
    for attempt in range(3):
        try:
            resp = session.get(url, headers=HEADERS, timeout=30)
            if resp.status_code == 200:
                return resp
            if resp.status_code == 404:
                return None
            logger.warning(f"HTTP {resp.status_code} for {url}")
        except requests.RequestException as e:
            logger.warning(f"Fetch error (attempt {attempt+1}): {e}")
        time.sleep(2)
    return None


def extract_article_links(html):
    """Extract article links from the API HTML response."""
    soup = BeautifulSoup(html, "lxml")
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/article/" in href:
            full = href if href.startswith("http") else f"{ARTICLE_BASE}{href}"
            canonical = full.replace("m.thewire.in", "thewire.in")
            if canonical not in links:
                links.append(canonical)
    return links


def main():
    conn = sqlite3.connect(DB_PATH)
    extractor = ArticleExtractor()

    outlet_id = get_outlet_id(conn)
    logger.info(f"Outlet 'the_wire' id={outlet_id}")

    existing_urls = get_existing_urls(conn, outlet_id)
    logger.info(f"Existing articles: {len(existing_urls)}")

    session = requests.Session()

    new_count = 0
    dup_count = 0
    err_count = 0
    stale_count = 0

    # First, get the last_page from page 1
    resp = fetch_page(session, f"{API_BASE}/1")
    if not resp:
        logger.error("Failed to fetch page 1")
        conn.close()
        return 0

    data = resp.json()
    last_page = data.get("last_page", 1000)
    logger.info(f"Total pages: {last_page}")

    for page_num in range(1, last_page + 1):
        if page_num > 1:
            time.sleep(RATE_LIMIT)
            resp = fetch_page(session, f"{API_BASE}/{page_num}")
            if not resp:
                logger.warning(f"Failed to fetch page {page_num}")
                break
            data = resp.json()

        html = data.get("html", "")
        links = extract_article_links(html)

        if not links:
            stale_count += 1
            if stale_count >= 5:
                logger.info(f"5 empty pages in a row, stopping")
                break
            continue

        found_new = False
        for link_url in links:
            if link_url in existing_urls:
                dup_count += 1
                continue

            time.sleep(RATE_LIMIT)
            # Fetch the article page
            mobile_url = link_url.replace("thewire.in", "m.thewire.in")
            article_resp = fetch_page(session, mobile_url)
            if not article_resp:
                err_count += 1
                continue

            article_html = article_resp.text
            extracted = extractor.extract(article_html, link_url)
            body = extracted.get("body_text", "")
            if not body or len(body) < 100:
                err_count += 1
                continue

            try:
                conn.execute(
                    """INSERT INTO articles
                       (canonical_url, outlet_id, published_date,
                        published_date_precision, title, author, section,
                        article_type, body_text, body_html, source_type,
                        collection_date, language, word_count, is_complete)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), ?, ?, ?)""",
                    (
                        link_url,
                        outlet_id,
                        extracted.get("published_date"),
                        "day" if extracted.get("published_date") else None,
                        extracted.get("title"),
                        extracted.get("author"),
                        extracted.get("section"),
                        extracted.get("article_type", "news"),
                        body,
                        article_html,
                        "direct_scrape",
                        extracted.get("language", "en"),
                        extracted.get("word_count"),
                        1,
                    ),
                )
                conn.commit()
                existing_urls.add(link_url)
                new_count += 1
                found_new = True
                if new_count % 25 == 0:
                    logger.info(f"  Progress: {new_count} new articles (page {page_num}/{last_page})")
            except sqlite3.IntegrityError:
                dup_count += 1
            except Exception as e:
                err_count += 1
                logger.warning(f"  DB error: {e}")

        if found_new:
            stale_count = 0
        else:
            stale_count += 1
            if stale_count >= 5:
                logger.info(f"5 stale pages in a row, stopping at page {page_num}")
                break

        if page_num % 100 == 0:
            logger.info(f"  Checkpoint: page {page_num}/{last_page}, {new_count} new, {dup_count} dup, {err_count} err")

    conn.close()
    logger.info(f"DONE. Total: {new_count} new, {dup_count} duplicates, {err_count} errors")
    return new_count


if __name__ == "__main__":
    count = main()
    print(f"\nScraped {count} new articles from The Wire.")
