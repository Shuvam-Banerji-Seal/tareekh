"""Optimized Republic World scraper using Playwright for JS rendering."""

import sqlite3
import time
import logging
import re
from datetime import datetime

from playwright.sync_api import sync_playwright
from trafilatura import extract as trafilatura_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
SECTIONS = [
    ("india", "/india"),
    ("india-politics", "/india/politics"),
    ("india-legal", "/india/legal"),
    ("india-general", "/india/general-news"),
    ("world", "/world"),
    ("business", "/business"),
    ("sports", "/sports"),
    ("entertainment", "/entertainment"),
    ("science", "/science"),
    ("technology", "/technology"),
    ("opinion", "/opinion"),
    ("elections", "/elections"),
    ("latest", "/latest-news"),
]


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'republic'").fetchone()
    if row:
        return row[0]
    conn.execute(
        "INSERT INTO outlets (name, slug, type, language, base_url) VALUES (?, ?, ?, ?, ?)",
        ("Republic World", "republic", "tv", "en", "https://www.republicworld.com"),
    )
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'republic'").fetchone()[0]


def article_exists(conn, url):
    return conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ?", (url,)
    ).fetchone() is not None


def extract_date_from_page(page):
    """Try to extract published date from meta tags or JSON-LD."""
    # Try meta tags
    for selector in [
        'meta[property="article:published_time"]',
        'meta[name="publish-date"]',
        'meta[name="date"]',
        'meta[property="og:article:published_time"]',
    ]:
        el = page.query_selector(selector)
        if el:
            content = el.get_attribute("content")
            if content:
                return content[:10]

    # Try JSON-LD
    try:
        ld = page.evaluate("""() => {
            const scripts = document.querySelectorAll('script[type="application/ld+json"]');
            for (const s of scripts) {
                try {
                    const d = JSON.parse(s.textContent);
                    if (d.datePublished) return d.datePublished;
                    if (d['@graph']) {
                        for (const g of d['@graph']) {
                            if (g.datePublished) return g.datePublished;
                        }
                    }
                } catch(e) {}
            }
            return null;
        }""")
        if ld:
            return ld[:10]
    except:
        pass

    return None


def extract_author_from_page(page):
    """Try to extract author from meta tags or JSON-LD."""
    for selector in [
        'meta[name="author"]',
        'meta[property="article:author"]',
    ]:
        el = page.query_selector(selector)
        if el:
            content = el.get_attribute("content")
            if content:
                return content.strip()

    # Try JSON-LD
    try:
        author = page.evaluate("""() => {
            const scripts = document.querySelectorAll('script[type="application/ld+json"]');
            for (const s of scripts) {
                try {
                    const d = JSON.parse(s.textContent);
                    if (d.author) {
                        if (typeof d.author === 'string') return d.author;
                        if (Array.isArray(d.author)) return d.author.map(a => a.name || a).join(', ');
                        if (d.author.name) return d.author.name;
                    }
                    if (d['@graph']) {
                        for (const g of d['@graph']) {
                            if (g.author) {
                                if (typeof g.author === 'string') return g.author;
                                if (Array.isArray(g.author)) return g.author.map(a => a.name || a).join(', ');
                                if (g.author.name) return g.author.name;
                            }
                        }
                    }
                } catch(e) {}
            }
            return null;
        }""")
        if author:
            return author.strip()
    except:
        pass

    # Try byline element
    byline = page.query_selector('.story-byline, .author-name, .byline, [class*="author"]')
    if byline:
        text = byline.inner_text().strip()
        if text and len(text) < 100:
            return text

    return None


def scrape_section_page(page, section_name, section_path, outlet_id, conn, max_pages=200):
    """Scrape all articles from a section's paginated pages."""
    stats = {"found": 0, "new": 0, "errors": 0}
    base_url = "https://www.republicworld.com"

    for page_num in range(1, max_pages + 1):
        if page_num == 1:
            url = f"{base_url}{section_path}"
        else:
            url = f"{base_url}{section_path}?page={page_num}"

        logger.info(f"[{section_name}] Page {page_num}: {url}")

        try:
            page.goto(url, wait_until="networkidle", timeout=20000)
            time.sleep(1)
        except Exception as e:
            logger.warning(f"  Failed to load page: {e}")
            break

        # Find article links
        links = page.query_selector_all("a[href]")
        article_urls = set()
        for link in links:
            href = link.get_attribute("href")
            if not href:
                continue
            full = href if href.startswith("http") else f"{base_url}{href}"
            # Filter for article URLs (not section pages)
            if "republicworld.com" not in full:
                continue
            path = full.replace("https://www.republicworld.com", "")
            # Articles have at least 2 path segments and a slug
            parts = [p for p in path.split("/") if p]
            if len(parts) >= 2 and len(parts[-1]) > 10:
                article_urls.add(full)

        if not article_urls:
            logger.info(f"  No article links found, stopping pagination")
            break

        stats["found"] += len(article_urls)

        for article_url in article_urls:
            if article_exists(conn, article_url):
                continue

            try:
                time.sleep(2)
                page.goto(article_url, wait_until="networkidle", timeout=20000)
                time.sleep(1)

                # Extract body text
                body = trafilatura_extract(
                    page.content(),
                    include_comments=False,
                    include_tables=True,
                    include_links=False,
                    url=article_url,
                )

                if not body or len(body) < 500:
                    continue

                # Extract title
                title_el = page.query_selector("h1")
                title = title_el.inner_text().strip() if title_el else None

                if not title:
                    og = page.query_selector('meta[property="og:title"]')
                    title = og.get_attribute("content") if og else None

                # Extract author and date
                author = extract_author_from_page(page)
                pub_date = extract_date_from_page(page)

                # Insert article
                conn.execute(
                    """INSERT OR IGNORE INTO articles
                    (canonical_url, outlet_id, title, author, body_text, published_date,
                     published_date_precision, article_type, source_type, language,
                     word_count, is_complete, quality_score)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        article_url, outlet_id, title, author, body, pub_date,
                        "day" if pub_date else None, "news", "direct_scrape", "en",
                        len(body.split()), 1, 0.0,
                    ),
                )
                conn.commit()
                stats["new"] += 1

                if stats["new"] % 10 == 0:
                    logger.info(f"  Progress: {stats['new']} new articles")

            except Exception as e:
                stats["errors"] += 1
                logger.debug(f"  Error scraping {article_url}: {e}")

    return stats


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    outlet_id = get_outlet_id(conn)
    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"Starting Republic World scraper. Current articles: {total}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(20000)

        total_new = 0
        for section_name, section_path in SECTIONS:
            logger.info(f"\n=== {section_name} ===")
            stats = scrape_section_page(page, section_name, section_path, outlet_id, conn)
            total_new += stats["new"]
            logger.info(f"  {section_name}: {stats['found']} found, {stats['new']} new, {stats['errors']} errors")

        browser.close()

    final = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,)).fetchone()[0]
    logger.info(f"\nDone. Total Republic World articles: {final} (+{total_new})")
    conn.close()


if __name__ == "__main__":
    main()
