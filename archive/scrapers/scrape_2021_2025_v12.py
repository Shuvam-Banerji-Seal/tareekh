#!/usr/bin/env python3
"""Scrape 2021-2025 articles from major Indian news outlets using Playwright for JS-rendered pages."""

import sqlite3
import time
import re
import logging
import sys
from datetime import datetime

from playwright.sync_api import sync_playwright
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
logger = logging.getLogger(__name__)

DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
MIN_YEAR = 2021
MAX_YEAR = 2025
MIN_BODY = 500

# Outlet configs: (slug, base_url, sections, pagination_style)
# style: "query" = ?page=N, "path" = /page/N/
OUTLETS = [
    ("toi", "https://timesofindia.indiatimes.com", [
        "/india", "/world", "/business", "/sports", "/opinion", "/elections", "/city",
    ], "query"),
    ("the_hindu", "https://www.thehindu.com", [
        "/news/national", "/news/international", "/opinion", "/editorial",
        "/business", "/sport", "/sci-tech",
    ], "path"),
    ("indian_express", "https://indianexpress.com", [
        "/section/india", "/section/world", "/section/opinion", "/section/politics",
        "/section/explained",
    ], "path"),
    ("hindustan_times", "https://www.hindustantimes.com", [
        "/india-news", "/world-news", "/opinion", "/business", "/sports", "/education", "/cities",
    ], "query"),
    ("economic_times", "https://economictimes.indiatimes.com", [
        "/news/economy", "/industry", "/markets", "/news", "/opinion", "/tech",
    ], "query"),
    ("moneycontrol", "https://www.moneycontrol.com", [
        "/news/business", "/news/economy", "/news/markets", "/news/ipo", "/news/commodities",
    ], "path"),
    ("firstpost", "https://www.firstpost.com", [
        "/category/india", "/category/world", "/category/politics", "/category/business", "/category/tech",
    ], "path"),
    ("the_wire", "https://thewire.in", [
        "/politics", "/india", "/world", "/economy", "/science", "/culture", "/sports",
    ], "path"),
    ("scroll", "https://scroll.in", [
        "/category/politics", "/category/india", "/category/world", "/category/culture",
    ], "path"),
    ("the_print", "https://theprint.in", [
        "/national", "/politics", "/opinion", "/explained", "/world", "/economy",
    ], "path"),
    ("ndtv", "https://www.ndtv.com", [
        "/india-news", "/world-news", "/business", "/science", "/sports", "/opinion",
    ], "query"),
    ("alt_news", "https://www.altnews.in", [
        "/fact-check", "/category/news",
    ], "path"),
    ("india_today", "https://www.indiatoday.in", [
        "/india", "/world", "/business", "/science", "/opinion",
    ], "query"),
]


def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (slug, name) VALUES (?, ?)", (slug, slug))
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()[0]


def article_exists(conn, url):
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def extract_date_from_url(url):
    """Try to extract date from URL patterns."""
    m = re.search(r'/(\d{4})[/-](\d{2})[/-](\d{2})', url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


def extract_article(html, url):
    """Extract article from HTML using trafilatura."""
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < MIN_BODY:
        return None

    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta and meta.title else None
    author = meta.author if meta and meta.author else None
    pub_date = meta.date if meta and meta.date else None

    if not pub_date:
        pub_date = extract_date_from_url(url)

    if not pub_date:
        return None

    try:
        year = int(pub_date[:4])
        if year < MIN_YEAR or year > MAX_YEAR:
            return None
    except (ValueError, IndexError):
        return None

    return {
        "title": title,
        "author": author,
        "published_date": pub_date,
        "body_text": body,
        "word_count": len(body.split()),
    }


def scrape_outlet(page, conn, outlet_slug, base_url, sections, style):
    """Scrape all sections of an outlet for 2021-2025 articles."""
    outlet_id = get_outlet_id(conn, outlet_slug)
    total_new = 0

    for section in sections:
        consecutive_empty = 0
        for page_num in range(1, 501):
            if consecutive_empty >= 3:
                break

            if style == "query":
                url = f"{base_url}{section}?page={page_num}"
            else:
                url = f"{base_url}{section}/page/{page_num}/"

            try:
                page.goto(url, wait_until="domcontentloaded", timeout=15000)
                time.sleep(RATE_LIMIT)
            except Exception as e:
                consecutive_empty += 1
                continue

            # Find article links
            links = set()
            for a in page.query_selector_all("a[href]"):
                href = a.get_attribute("href")
                if not href or href.startswith("#") or href.startswith("javascript"):
                    continue
                if href.startswith("/"):
                    href = base_url + href
                if not href.startswith("http"):
                    continue
                if base_url.split("//")[1].split("/")[0] not in href:
                    continue
                # Skip non-article links
                if any(skip in href for skip in ["/page/", "/category/", "/tag/", "?page=", "/feed", "/rss"]):
                    continue
                # Must look like article
                path = href.split("//")[-1].split("/", 1)[-1] if "//" in href else href
                if len(path) < 10:
                    continue
                links.add(href)

            if not links:
                consecutive_empty += 1
                continue

            page_new = 0
            for link in links:
                if article_exists(conn, link):
                    continue

                time.sleep(RATE_LIMIT)
                try:
                    page.goto(link, wait_until="domcontentloaded", timeout=15000)
                    time.sleep(1)
                    html = page.content()
                except Exception:
                    continue

                art = extract_article(html, link)
                if not art:
                    continue

                try:
                    conn.execute("""
                        INSERT OR IGNORE INTO articles
                        (canonical_url, outlet_id, title, author, published_date, body_text,
                         word_count, source_type, language, article_type, is_complete)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 'direct_scrape', 'en', 'news', 1)
                    """, (link, outlet_id, art["title"], art["author"],
                          art["published_date"], art["body_text"], art["word_count"]))
                    conn.commit()
                    page_new += 1
                    total_new += 1
                except Exception as e:
                    pass

            if page_new > 0:
                consecutive_empty = 0
                logger.info(f"  [{outlet_slug}] {section} p{page_num}: +{page_new} ({total_new} total)")
            else:
                consecutive_empty += 1

    return total_new


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    grand_total = 0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        for outlet_slug, base_url, sections, style in OUTLETS:
            logger.info(f"=== {outlet_slug} ({len(sections)} sections) ===")
            try:
                n = scrape_outlet(page, conn, outlet_slug, base_url, sections, style)
                grand_total += n
                logger.info(f"  {outlet_slug}: +{n} new articles")
            except Exception as e:
                logger.error(f"  {outlet_slug} failed: {e}")

        browser.close()

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    count_2021 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2021%'").fetchone()[0]
    count_2022 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2022%'").fetchone()[0]
    count_2023 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2023%'").fetchone()[0]
    count_2024 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2024%'").fetchone()[0]
    count_2025 = conn.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '2025%'").fetchone()[0]
    logger.info(f"\nDone: +{grand_total} new articles. Total: {total}")
    logger.info(f"2021: {count_2021}, 2022: {count_2022}, 2023: {count_2023}, 2024: {count_2024}, 2025: {count_2025}")
    conn.close()


if __name__ == "__main__":
    main()
