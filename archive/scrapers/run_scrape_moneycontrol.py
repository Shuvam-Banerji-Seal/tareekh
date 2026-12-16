"""Scrape Moneycontrol (moneycontrol.com) articles and store in database."""

import sys
import time
import logging
import sqlite3
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, ".")
from src.parsers.article_extractor import ArticleExtractor

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
BASE_URL = "https://www.moneycontrol.com"
SECTIONS = [
    "/news/business",
    "/news/economy",
    "/news/markets",
    "/news/companies",
    "/news/opinion",
]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}
RATE_LIMIT = 3  # seconds between requests


def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'moneycontrol'").fetchone()
    if not row:
        logger.error("Outlet 'moneycontrol' not found in database. Run seed.sql first.")
        sys.exit(1)
    return row[0]


def get_existing_urls(conn, outlet_id):
    """Load existing article URLs for dedup."""
    rows = conn.execute(
        "SELECT canonical_url FROM articles WHERE outlet_id = ?", (outlet_id,)
    ).fetchall()
    return {r[0] for r in rows}


def fetch_page(session, url):
    """Fetch a page with retries."""
    for attempt in range(3):
        try:
            resp = session.get(url, headers=HEADERS, timeout=30)
            if resp.status_code == 200:
                return resp.text
            if resp.status_code == 404:
                return None
            logger.warning(f"HTTP {resp.status_code} for {url}")
        except requests.RequestException as e:
            logger.warning(f"Fetch error (attempt {attempt+1}): {e}")
        time.sleep(2)
    return None


def extract_article_links(html, section_path):
    """Extract article links from an archive/listing page."""
    soup = BeautifulSoup(html, "lxml")
    links = set()

    for a in soup.find_all("a", href=True):
        href = a["href"]
        full_url = urljoin(BASE_URL, href)

        # Must be from moneycontrol.com
        if "moneycontrol.com" not in full_url:
            continue

        # Skip non-article URLs
        path = full_url.replace("https://www.moneycontrol.com", "").replace("http://www.moneycontrol.com", "")
        parts = [p for p in path.split("/") if p]

        # Article URLs typically have /news/ prefix with at least 3 segments
        if len(parts) < 3:
            continue

        # Skip pagination, category, tag pages
        skip_patterns = [
            "/page/", "/category/", "/tag/", "/author/", "/search",
            "?page=", "#", ".jpg", ".png", ".gif", ".pdf", ".mp4",
            "/photos/", "/videos/", "/podcast/", "/web-stories/",
            "/news/topic/", "/news/tags/", "/news/authors/",
        ]
        if any(p in full_url for p in skip_patterns):
            continue

        # Skip very short slugs (likely not articles)
        slug = parts[-1] if parts else ""
        if len(slug) < 15:
            continue

        # Moneycontrol article URLs typically contain a news ID pattern
        # e.g. /news/business/companies/some-article-slug-1234567.html
        if not any(c.isdigit() for c in slug):
            continue

        links.add(full_url)

    return links


def scrape_section(session, conn, outlet_id, extractor, existing_urls, section_path):
    """Scrape all articles from a section."""
    new_count = 0
    dup_count = 0
    err_count = 0

    # Scrape paginated archive pages
    for page_num in range(1, 100):  # Max 100 pages per section
        if page_num == 1:
            archive_url = f"{BASE_URL}{section_path}"
        else:
            archive_url = f"{BASE_URL}{section_path}/page-{page_num}"

        logger.info(f"  Fetching archive: {archive_url}")
        html = fetch_page(session, archive_url)
        if not html:
            break

        links = extract_article_links(html, section_path)
        if not links:
            logger.info(f"  No more links at page {page_num}")
            break

        for url in links:
            if url in existing_urls:
                dup_count += 1
                continue

            time.sleep(RATE_LIMIT)
            article_html = fetch_page(session, url)
            if not article_html:
                err_count += 1
                continue

            extracted = extractor.extract(article_html, url)
            body = extracted.get("body_text", "")
            if not body or len(body) < 100:
                err_count += 1
                continue

            article_data = {
                "canonical_url": url,
                "outlet_id": outlet_id,
                "title": extracted.get("title"),
                "author": extracted.get("author"),
                "published_date": extracted.get("published_date"),
                "published_date_precision": "day" if extracted.get("published_date") else None,
                "section": extracted.get("section") or section_path.strip("/"),
                "article_type": extracted.get("article_type", "news"),
                "body_text": body,
                "body_html": article_html,
                "language": extracted.get("language", "en"),
                "word_count": extracted.get("word_count"),
                "is_complete": 1,
                "source_type": "direct_scrape",
            }

            try:
                cursor = conn.execute(
                    """INSERT INTO articles
                       (canonical_url, content_hash, outlet_id, published_date,
                        published_date_precision, title, author, section,
                        article_type, body_text, body_html, source_type,
                        collection_date, language, word_count, is_complete, quality_score)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), ?, ?, ?, ?)""",
                    (
                        article_data["canonical_url"],
                        None,  # will compute below
                        article_data["outlet_id"],
                        article_data["published_date"],
                        article_data["published_date_precision"],
                        article_data["title"],
                        article_data["author"],
                        article_data["section"],
                        article_data["article_type"],
                        article_data["body_text"],
                        article_data["body_html"],
                        article_data["source_type"],
                        article_data["language"],
                        article_data["word_count"],
                        article_data["is_complete"],
                        None,  # quality_score computed by trigger or left null
                    ),
                )
                conn.commit()
                existing_urls.add(url)
                new_count += 1
                if new_count % 25 == 0:
                    logger.info(f"    Progress: {new_count} new articles from {section_path}")
            except sqlite3.IntegrityError:
                dup_count += 1
            except Exception as e:
                err_count += 1
                logger.warning(f"    DB error for {url}: {e}")

    return new_count, dup_count, err_count


def main():
    conn = sqlite3.connect(DB_PATH)
    extractor = ArticleExtractor()

    outlet_id = get_outlet_id(conn)
    logger.info(f"Outlet 'moneycontrol' id={outlet_id}")

    existing_urls = get_existing_urls(conn, outlet_id)
    logger.info(f"Existing articles: {len(existing_urls)}")

    session = requests.Session()

    total_new = 0
    total_dup = 0
    total_err = 0

    for section in SECTIONS:
        logger.info(f"Scraping section: {section}")
        new, dup, err = scrape_section(
            session, conn, outlet_id, extractor, existing_urls, section
        )
        total_new += new
        total_dup += dup
        total_err += err
        logger.info(f"  Section {section}: {new} new, {dup} dup, {err} errors")

    conn.close()

    logger.info(f"DONE. Total: {total_new} new, {total_dup} duplicates, {total_err} errors")
    return total_new


if __name__ == "__main__":
    count = main()
    print(f"\nScraped {count} new articles from Moneycontrol.")
