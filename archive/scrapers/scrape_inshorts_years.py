"""Scrape Inshorts articles using Playwright for JS rendering.

Covers all categories, scrolls to load historical articles,
and extracts full article data including body text, author, and date.
"""

import sqlite3
import json
import re
import time
import logging
from datetime import datetime

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
OUTLET_ID = 24  # inshorts
SOURCE_TYPE = "direct_scrape"

CATEGORIES = [
    "national", "business", "sports", "technology",
    "politics", "entertainment", "india", "world"
]

BASE_URL = "https://inshorts.com/en/read"


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def url_exists(conn, url):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, OUTLET_ID)
    ).fetchone()
    return row is not None


def insert_article(conn, article):
    if url_exists(conn, article["canonical_url"]):
        return False

    body = article.get("body_text", "")
    if not body or len(body) < 50:
        return False

    word_count = len(body.split())
    published_date = article.get("published_date")
    published_date_precision = None
    if published_date:
        published_date_precision = "day"

    try:
        conn.execute("""
            INSERT INTO articles (
                canonical_url, outlet_id, published_date, published_date_precision,
                title, author, section, article_type, body_text,
                source_type, word_count, is_complete, language
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'en')
        """, (
            article["canonical_url"], OUTLET_ID, published_date, published_date_precision,
            article.get("title"), article.get("author"), article.get("section"),
            "news", body, SOURCE_TYPE, word_count
        ))
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def extract_date_from_timestamp(ts_ms):
    """Convert millisecond timestamp to date string."""
    try:
        dt = datetime.fromtimestamp(ts_ms / 1000)
        return dt.strftime("%Y-%m-%d")
    except:
        return None


def scrape_category(page, conn, category, max_articles=2000):
    """Scrape all articles from a category page by scrolling."""
    url = f"{BASE_URL}/{category}"
    logger.info(f"Scraping {url}")

    page.goto(url, wait_until="networkidle", timeout=30000)
    time.sleep(2)

    articles_found = 0
    articles_inserted = 0
    seen_urls = set()
    no_new_count = 0
    max_scrolls = 200  # Safety limit

    for scroll_num in range(max_scrolls):
        # Extract articles from current page state
        articles = page.evaluate("""
            () => {
                const state = window.__STATE__;
                if (!state || !state.news_list || !state.news_list.list) return [];
                return state.news_list.list.map(item => {
                    const news = item.news_obj || {};
                    return {
                        title: news.title || '',
                        content: news.content || '',
                        author: news.author_name || '',
                        source_url: news.source_url || '',
                        created_at: news.created_at || 0,
                        category_names: news.category_names || [],
                        hash_id: news.old_hash_id || news.hash_id || ''
                    };
                }).filter(a => a.content && a.content.length > 50);
            }
        """)

        if not articles:
            break

        new_this_scroll = 0
        for art in articles:
            # Construct canonical URL
            if art["source_url"]:
                canonical_url = art["source_url"]
            elif art["hash_id"]:
                canonical_url = f"https://inshorts.com/en/news/{art['hash_id']}"
            else:
                continue

            if canonical_url in seen_urls:
                continue
            seen_urls.add(canonical_url)

            articles_found += 1

            # Filter by date (2015-2025)
            date_str = extract_date_from_timestamp(art["created_at"])
            if date_str:
                year = int(date_str[:4])
                if year < 2015 or year > 2025:
                    continue

            article_data = {
                "canonical_url": canonical_url,
                "title": art["title"],
                "body_text": art["content"],
                "author": art["author"],
                "published_date": date_str,
                "section": category,
            }

            if insert_article(conn, article_data):
                articles_inserted += 1
                new_this_scroll += 1

        if new_this_scroll == 0:
            no_new_count += 1
            if no_new_count >= 5:
                logger.info(f"  No new articles after {no_new_count} scrolls, stopping")
                break
        else:
            no_new_count = 0

        # Scroll down to load more
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(1.5)

        # Check if we've loaded more content
        current_height = page.evaluate("document.body.scrollHeight")

        if scroll_num % 20 == 0 and scroll_num > 0:
            logger.info(f"  Scroll {scroll_num}: {articles_found} found, {articles_inserted} inserted")

        if articles_inserted >= max_articles:
            logger.info(f"  Reached max articles ({max_articles})")
            break

    return articles_found, articles_inserted


def main():
    from playwright.sync_api import sync_playwright

    conn = get_db()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(30000)

        total_found = 0
        total_inserted = 0

        for category in CATEGORIES:
            try:
                found, inserted = scrape_category(page, conn, category)
                total_found += found
                total_inserted += inserted
                logger.info(f"  {category}: {found} found, {inserted} inserted")
            except Exception as e:
                logger.error(f"  {category} failed: {e}")

        browser.close()

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Found: {total_found}")
    logger.info(f"  Inserted: {total_inserted}")
    logger.info(f"  Total Inshorts articles: {total}")

    conn.close()


if __name__ == "__main__":
    main()
