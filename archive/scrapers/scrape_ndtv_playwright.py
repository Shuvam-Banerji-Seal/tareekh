"""NDTV Playwright-based scraper - bypasses 403 blocks."""

import sqlite3
import time
import logging
import re
from datetime import datetime

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
MIN_BODY = 500
RATE_LIMIT = 2

SECTIONS = [
    "india-news", "world-news", "business", "science", "sports",
    "opinion", "cities", "offbeat", "education", "health",
]

BASE = "https://www.ndtv.com"


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", ("ndtv",)).fetchone()
    return row[0] if row else None


def url_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?", (url, outlet_id)
    ).fetchone()
    return row is not None


def insert_article(conn, outlet_id, url, title, author, body_text, published_date, word_count):
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, title, author, body_text,
               published_date, published_date_precision, word_count, is_complete, source_type,
               language, article_type, collection_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))""",
            (url, outlet_id, title, author, body_text, published_date,
             "day" if published_date else None, word_count, 1, "direct_scrape", "en", "news"),
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def main():
    from playwright.sync_api import sync_playwright
    import trafilatura

    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    if not outlet_id:
        logger.error("NDTV outlet not found")
        return

    before = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"NDTV before: {before}")

    new = 0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        for section in SECTIONS:
            for page_num in range(1, 201):
                if new >= 3000:
                    break

                url = f"{BASE}/{section}/page-{page_num}"
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=20000)
                    time.sleep(1)

                    # Find article links
                    links = page.evaluate("""
                        () => {
                            const anchors = document.querySelectorAll('a[href]');
                            const urls = [];
                            for (const a of anchors) {
                                const href = a.href;
                                if (href && href.includes('ndtv.com') && /-\\d{5,}$/.test(href)) {
                                    urls.push(href);
                                }
                            }
                            return [...new Set(urls)];
                        }
                    """)

                    if not links:
                        break

                    page_new = 0
                    for link in links:
                        if new >= 3000:
                            break
                        if url_exists(conn, link, outlet_id):
                            continue

                        time.sleep(RATE_LIMIT)
                        try:
                            page.goto(link, wait_until="domcontentloaded", timeout=15000)
                            time.sleep(1)
                            html = page.content()

                            body = trafilatura.extract(html, include_comments=False, include_tables=True,
                                                        include_links=False, url=link)
                            if not body or len(body) < MIN_BODY:
                                continue

                            # Extract metadata
                            title = page.title()
                            author = ""
                            date = ""

                            # Try to get author from page
                            try:
                                author_el = page.query_selector(".author-name, .story-author, [itemprop='author']")
                                if author_el:
                                    author = author_el.inner_text().strip()
                            except:
                                pass

                            # Try to get date
                            try:
                                date_el = page.query_selector("time[datetime], .story-date, [itemprop='datePublished']")
                                if date_el:
                                    dt = date_el.get_attribute("datetime")
                                    if dt:
                                        date = dt[:10]
                            except:
                                pass

                            if not date:
                                m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', html)
                                if m:
                                    date = m.group(1)[:10]

                            word_count = len(body.split())
                            if insert_article(conn, outlet_id, link, title, author, body, date, word_count):
                                page_new += 1
                                new += 1

                        except Exception as e:
                            logger.debug(f"Article error: {e}")

                    logger.info(f"[{section}] p{page_num}: +{page_new} ({new} total)")
                    if page_new == 0 and page_num > 3:
                        break

                except Exception as e:
                    logger.warning(f"[{section}] p{page_num} error: {e}")
                    break

        browser.close()

    after = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"NDTV done: +{new} new. Total: {after}")
    conn.close()


if __name__ == "__main__":
    main()
