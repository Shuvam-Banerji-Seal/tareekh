"""Scrape Indian political magazines and opinion journals for high-quality long-form articles."""

import sqlite3
import re
import time
import logging
import sys
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
RATE_LIMIT = 2
MIN_BODY_LEN = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Each entry: (outlet_name, slug, base_url, archive_paths, type, language, city, owner_group)
SOURCES = [
    ("Frontline", "frontline", "https://frontline.thehindu.com",
     ["/frontline-today/", "/cover-story/", "/national/", "/international/", "/the-nation/"],
     "magazine", "en", "Chennai", "Kasturi & Sons"),

    ("Caravan", "caravan", "https://www.caravanmagazine.in",
     ["/politics", "/reportage", "/essay", "/criticism", "/perspective"],
     "magazine", "en", "Delhi", "Caravan"),

    ("Open Magazine", "open_magazine", "https://openthemagazine.com",
     ["/cover-stories/", "/columns/", "/opinion/", "/national/", "/world/"],
     "magazine", "en", "Delhi", "Open Media Network"),

    ("The Week", "the_week", "https://www.theweek.in",
     ["/news/national/", "/news/world/", "/business/", "/opinion/", "/science/", "/sports/"],
     "magazine", "en", "Kochi", "MM Publications"),

    ("Outlook", "outlook", "https://www.outlookindia.com",
     ["/national/", "/politics/", "/business/", "/world/", "/opinion/", "/society/"],
     "magazine", "en", "Delhi", "Outlook Publishing"),

    ("Tehelka", "tehelka", "https://www.tehelka.com",
     ["/category/national/", "/category/politics/", "/category/investigation/", "/category/world/"],
     "magazine", "en", "Delhi", "Anant Media"),

    ("Economic and Political Weekly", "epw", "https://www.epw.in",
     ["/engage", "/journals/economic-and-political-weekly"],
     "journal", "en", "Mumbai", "Sameeksha Trust"),

    ("Seminar Magazine", "seminar", "https://www.india-seminar.com",
     ["/"],
     "magazine", "en", "Delhi", "Seminar Publications"),

    ("Mainstream Weekly", "mainstream", "https://mainstreamweekly.net",
     ["/category/national/", "/category/politics/", "/category/international/", "/category/economy/"],
     "magazine", "en", "Delhi", "Mainstream Weekly"),

    ("Counter Currents", "countercurrents", "https://countercurrents.org",
     ["/category/politics/", "/category/india/", "/category/economy/", "/category/human-rights/"],
     "magazine", "en", "Delhi", "Countercurrents"),

    ("Sabrang India", "sabrang", "https://www.sabrangindia.in",
     ["/politics/", "/communalism/", "/human-rights/", "/judiciary/"],
     "magazine", "en", "Mumbai", "Sabrang Communications"),

    ("The Citizen", "the_citizen", "https://www.thecitizen.in",
     ["/category/news/", "/category/opinion/", "/category/politics/", "/category/analysis/"],
     "magazine", "en", "Delhi", "The Citizen"),

    ("NewsClick", "newsclick", "https://www.newsclick.in",
     ["/politics", "/economy", "/world", "/opinion", "/science-technology", "/environment"],
     "digital", "en", "Delhi", "NewsClick"),

    ("The Logical Indian", "logical_indian", "https://thelogicalindian.com",
     ["/news/", "/politics/", "/opinion/", "/society/"],
     "digital", "en", "Delhi", "The Logical Indian"),

    ("Factly", "factly", "https://factly.in",
     ["/category/politics/", "/category/economy/", "/category/governance/", "/category/data-stories/"],
     "digital", "en", "Hyderabad", "Factly Media"),

    ("Article 14", "article14", "https://article-14.com",
     ["/politics/", "/law/", "/society/", "/analysis/"],
     "digital", "en", "Delhi", "Article 14"),

    ("The India Forum", "india_forum", "https://www.theindiaforum.in",
     ["/politics/", "/economy/", "/society/", "/culture/"],
     "journal", "en", "Delhi", "The India Forum"),

    ("LiveWire", "livewire", "https://www.news18.com/livewire/",
     ["/politics/", "/india/", "/world/"],
     "digital", "en", "Delhi", "Network18"),

    ("Swarajya", "swarajya", "https://swarajyamag.com",
     ["/politics", "/economy", "/world", "/ideas", "/insta"],
     "magazine", "en", "Bengaluru", "Swarajya"),
]


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch_page(session, url, retries=2):
    for attempt in range(retries):
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code == 200:
                return resp
        except Exception as e:
            logger.debug(f"Attempt {attempt+1} failed for {url}: {e}")
    return None


def extract_article_links(soup, base_url, max_links=200):
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("/"):
            href = urljoin(base_url, href)
        if not href.startswith("http"):
            continue
        # Filter: must be from same domain, must look like article
        domain = base_url.replace("https://", "").replace("http://", "").split("/")[0]
        if domain not in href:
            continue
        # Skip category/tag/author pages
        path = href.split(domain)[-1] if domain in href else href
        skip_patterns = ["/category/", "/tag/", "/author/", "/page/", "/wp-admin",
                        "/wp-content/", "/feed/", "/search", "/login", "/register",
                        "#", ".jpg", ".png", ".gif", ".pdf", ".mp4", ".mp3"]
        if any(p in path.lower() for p in skip_patterns):
            continue
        # Must have enough path segments to be an article
        clean_path = path.rstrip("/").lstrip("/")
        if clean_path and "/" in clean_path and href not in links:
            links.append(href)
    return links[:max_links]


def extract_next_page(soup, base_url):
    for a in soup.find_all("a", href=True):
        text = a.get_text(strip=True).lower()
        cls = " ".join(a.get("class", []))
        if any(kw in text for kw in ["next", "older", ">>", "→"]) or any(kw in cls for kw in ["next", "older"]):
            href = a["href"]
            if href.startswith("/"):
                href = urljoin(base_url, href)
            return href
    return None


def scrape_article(session, url, outlet_id, outlet_slug):
    resp = fetch_page(session, url)
    if not resp:
        return None

    html = resp.text
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                include_links=False, url=url)
    if not body or len(body) < MIN_BODY_LEN:
        return None

    meta = extract_metadata(html, default_url=url)
    title = meta.title if meta and meta.title else None
    author = meta.author if meta and meta.author else None
    date = meta.date if meta and meta.date else None

    # Fallback title extraction
    if not title:
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"].strip()
        elif soup.find("h1"):
            title = soup.find("h1").get_text(strip=True)

    if not title:
        return None

    word_count = len(body.split())
    return {
        "canonical_url": url,
        "outlet_id": outlet_id,
        "title": title,
        "author": author,
        "published_date": date[:10] if date else None,
        "body_text": body,
        "word_count": word_count,
        "is_complete": 1,
        "source_type": "direct_scrape",
        "language": "en",
    }


def main():
    conn = sqlite3.connect(DB_PATH, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=120000")
    session = get_session()

    # Ensure outlets exist
    for name, slug, url, paths, otype, lang, city, owner in SOURCES:
        conn.execute("""INSERT OR IGNORE INTO outlets (name, slug, type, language, city, owner_group, base_url)
                        VALUES (?, ?, ?, ?, ?, ?, ?)""",
                     (name, slug, otype, lang, city, owner, url))
    conn.commit()

    total_inserted = 0
    total_skipped = 0

    for name, slug, base_url, archive_paths, otype, lang, city, owner in SOURCES:
        outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
        if not outlet_id:
            continue
        outlet_id = outlet_id[0]

        existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
        logger.info(f"\n=== {name} ({existing} existing) ===")

        inserted = 0
        skipped = 0
        visited = set()

        for path in archive_paths:
            page_url = urljoin(base_url, path)
            page_count = 0

            while page_url and page_count < 50:  # Max 50 pages per section
                logger.info(f"  Fetching {page_url}")
                resp = fetch_page(session, page_url)
                if not resp:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = extract_article_links(soup, base_url)

                if not links:
                    break

                for link in links:
                    if link in visited:
                        continue
                    visited.add(link)

                    # Check if already in DB
                    exists = conn.execute(
                        "SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?",
                        (link, outlet_id)
                    ).fetchone()
                    if exists:
                        skipped += 1
                        continue

                    article = scrape_article(session, link, outlet_id, slug)
                    if not article:
                        skipped += 1
                        continue

                    try:
                        conn.execute("""INSERT INTO articles
                            (canonical_url, outlet_id, title, author, published_date,
                             body_text, word_count, is_complete, source_type, language)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (article["canonical_url"], article["outlet_id"],
                             article["title"], article["author"], article["published_date"],
                             article["body_text"], article["word_count"],
                             article["is_complete"], article["source_type"], article["language"]))
                        conn.commit()
                        inserted += 1
                        total_inserted += 1

                        if inserted % 10 == 0:
                            logger.info(f"  [{name}] {inserted} articles inserted so far")
                    except sqlite3.IntegrityError:
                        skipped += 1
                    except Exception as e:
                        logger.debug(f"  DB error for {link}: {e}")
                        skipped += 1

                # Next page
                next_url = extract_next_page(soup, base_url)
                if next_url and next_url != page_url:
                    page_url = next_url
                else:
                    break
                page_count += 1

        total_skipped += skipped
        logger.info(f"  [{name}] DONE: {inserted} new, {skipped} skipped")

    total_articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    total_with_author = conn.execute("SELECT COUNT(*) FROM articles WHERE author IS NOT NULL AND author != ''").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"ALL MAGAZINES DONE")
    logger.info(f"  New articles: {total_inserted}")
    logger.info(f"  Skipped: {total_skipped}")
    logger.info(f"  Total in DB: {total_articles}")
    logger.info(f"  Total with author: {total_with_author}")

    conn.close()


if __name__ == "__main__":
    main()
