"""Scrape wire service articles from PTI, ANI, IANS, UNI."""

import sqlite3
import time
import logging
import re
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
RATE_LIMIT = 2
MIN_BODY_LEN = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# Wire service configs: name, slug, base_url, sections, type
WIRE_SERVICES = [
    {
        "name": "Press Trust of India",
        "slug": "pti",
        "base_url": "https://www.ptinews.com",
        "sections": ["/national", "/world", "/business", "/sports", "/science"],
        "outlet_id": 17,
    },
    {
        "name": "Asian News Agency",
        "slug": "ani",
        "base_url": "https://aninews.in",
        "sections": ["/category/national", "/category/world",
                     "/category/business", "/category/sports"],
        "outlet_id": 18,
    },
    {
        "name": "Indo-Asian News Service",
        "slug": "ians",
        "base_url": "https://www.ians.in",
        "sections": ["/national", "/world", "/business", "/sports", "/science"],
        "outlet_id": None,  # Will be created
    },
    {
        "name": "United News of India",
        "slug": "uni",
        "base_url": "https://www.uniindia.com",
        "sections": ["/national", "/world", "/business", "/sports"],
        "outlet_id": None,
    },
]


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def ensure_outlet(conn, service):
    """Insert outlet if not exists, return outlet_id."""
    if service["outlet_id"]:
        return service["outlet_id"]
    cur = conn.execute(
        "INSERT OR IGNORE INTO outlets (name, slug, type, base_url, language) "
        "VALUES (?, ?, 'wire_service', ?, 'en')",
        (service["name"], service["slug"], service["base_url"])
    )
    conn.commit()
    row = conn.execute(
        "SELECT outlet_id FROM outlets WHERE slug = ?",
        (service["slug"],)
    ).fetchone()
    return row[0]


def article_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id)
    ).fetchone()
    return row is not None


def extract_article(html, url):
    """Extract article metadata and body from HTML."""
    result = {}

    # Try trafilatura first
    text = trafilatura_extract(
        html, include_comments=False, include_tables=True,
        include_links=False, url=url
    )
    if text and len(text) >= MIN_BODY_LEN:
        result["body_text"] = text
    else:
        return None

    # Extract metadata
    meta = extract_metadata(html, default_url=url)
    if meta:
        result["title"] = meta.title
        result["author"] = meta.author
        result["date"] = meta.date

    # Fallback for title
    if not result.get("title"):
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            result["title"] = og["content"].strip()
        elif soup.find("h1"):
            result["title"] = soup.find("h1").get_text(strip=True)

    # Fallback for author
    if not result.get("author"):
        soup = BeautifulSoup(html, "lxml")
        for tag in ["author", "article:author"]:
            meta_tag = soup.find("meta", attrs={"name": tag}) or \
                       soup.find("meta", property=tag)
            if meta_tag and meta_tag.get("content"):
                result["author"] = meta_tag["content"].strip()
                break

    # Fallback for date
    if not result.get("date"):
        soup = BeautifulSoup(html, "lxml")
        for tag in ["article:published_time", "datePublished", "publish-date"]:
            meta_tag = soup.find("meta", property=tag) or \
                       soup.find("meta", attrs={"name": tag})
            if meta_tag and meta_tag.get("content"):
                result["date"] = meta_tag["content"][:10]
                break

    # Word count
    result["word_count"] = len(result["body_text"].split())

    return result


def find_article_links(soup, base_url, section_url):
    """Extract article links from a section/archive page."""
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        full = urljoin(base_url, href)

        # Must be on same domain
        if not full.startswith(base_url):
            continue

        # Skip non-article paths
        skip = ["/tag/", "/category/", "/author/", "/page/", "/search",
                "/about", "/contact", "/privacy", "/terms", "/login",
                "/subscribe", "/newsletter", "#"]
        if any(s in full.lower() for s in skip):
            continue

        # Must look like an article URL (has a slug/id)
        path = full.replace(base_url, "")
        if len(path) > 10 and "/" in path[1:]:
            links.append(full)

    return list(dict.fromkeys(links))  # Dedupe preserving order


def scrape_service(conn, session, service):
    """Scrape all articles from a wire service."""
    outlet_id = ensure_outlet(conn, service)
    stats = {"found": 0, "new": 0, "errors": 0}

    logger.info(f"=== {service['name']} (outlet_id={outlet_id}) ===")

    for section in service["sections"]:
        page = 1
        empty_pages = 0

        while page <= 200 and empty_pages < 5:
            if page == 1:
                url = service["base_url"] + section
            else:
                # Common pagination patterns
                url = f"{service['base_url']}{section}/page/{page}"

            time.sleep(RATE_LIMIT)

            try:
                resp = session.get(url, timeout=30)
                if resp.status_code != 200:
                    empty_pages += 1
                    page += 1
                    continue

                soup = BeautifulSoup(resp.text, "lxml")
                links = find_article_links(soup, service["base_url"], url)

                if not links:
                    empty_pages += 1
                    page += 1
                    continue

                empty_pages = 0

                for link in links:
                    stats["found"] += 1

                    if article_exists(conn, link, outlet_id):
                        continue

                    time.sleep(RATE_LIMIT)

                    try:
                        art_resp = session.get(link, timeout=30)
                        if art_resp.status_code != 200:
                            stats["errors"] += 1
                            continue

                        article = extract_article(art_resp.text, link)
                        if not article:
                            stats["errors"] += 1
                            continue

                        conn.execute(
                            "INSERT INTO articles "
                            "(canonical_url, outlet_id, title, author, published_date, "
                            " body_text, source_type, language, word_count, is_complete) "
                            "VALUES (?, ?, ?, ?, ?, ?, 'direct_scrape', 'en', ?, 1)",
                            (link, outlet_id,
                             article.get("title"),
                             article.get("author"),
                             article.get("date"),
                             article["body_text"],
                             article.get("word_count", 0))
                        )
                        conn.commit()
                        stats["new"] += 1

                        if stats["new"] % 10 == 0:
                            logger.info(
                                f"  [{service['slug']}] {section} p{page}: "
                                f"{stats['new']} new, {stats['found']} found, "
                                f"{stats['errors']} errors"
                            )

                    except Exception as e:
                        stats["errors"] += 1
                        logger.debug(f"Article error {link}: {e}")

            except Exception as e:
                logger.debug(f"Page error {url}: {e}")
                empty_pages += 1

            page += 1

    return stats


def main():
    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_new = 0

    for service in WIRE_SERVICES:
        try:
            stats = scrape_service(conn, session, service)
            total_new += stats["new"]
            logger.info(
                f"[{service['slug']}] DONE: +{stats['new']} new, "
                f"{stats['found']} found, {stats['errors']} errors"
            )
        except Exception as e:
            logger.error(f"[{service['slug']}] FAILED: {e}")

    final = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\nTotal new from wire services: {total_new}")
    logger.info(f"Total articles in DB: {final}")

    # Show wire service breakdown
    rows = conn.execute(
        "SELECT o.slug, COUNT(*) FROM articles a "
        "JOIN outlets o ON a.outlet_id = o.outlet_id "
        "WHERE o.type = 'wire_service' GROUP BY o.slug"
    ).fetchall()
    for slug, cnt in rows:
        logger.info(f"  {slug}: {cnt}")

    conn.close()


if __name__ == "__main__":
    main()
