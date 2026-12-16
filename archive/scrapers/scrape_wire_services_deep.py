"""
Deep scraper for Indian wire services: ANI, PTI, IANS, UNI.
Uses RSS feeds, section page crawling, and APIs.
"""

import sqlite3
import time
import logging
import re
import hashlib
import json
import sys
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
import feedparser

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
LOG_PATH = "/home/shuvam/codes/indian_news/data/logs/wire_services_deep.log"
RATE_LIMIT = 2
MIN_BODY_LEN = 300

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

import os
os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH, mode="a"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)

# ─── Database helpers ───────────────────────────────────────────────────────

def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-64000")
    return conn


def article_exists(cur, url, outlet_id):
    cur.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id),
    )
    return cur.fetchone() is not None


def insert_article(conn, outlet_id, url, title, body_text, published_date,
                   author=None, section=None, source_type="direct_scrape"):
    if not title or not body_text or len(body_text) < MIN_BODY_LEN:
        return False
    word_count = len(body_text.split())
    content_hash = hashlib.md5(body_text.encode()).hexdigest()
    try:
        conn.execute(
            """INSERT OR IGNORE INTO articles
               (canonical_url, outlet_id, title, author, published_date,
                body_text, source_type, language, word_count, is_complete,
                section, content_hash, article_type, collection_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'en', ?, 1, ?, ?, 'news',
                       datetime('now'))""",
            (url, outlet_id, title, author, published_date,
             body_text, source_type, word_count, section, content_hash),
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    except Exception as e:
        logger.debug(f"Insert error for {url}: {e}")
        return False


def count_articles(cur, outlet_id):
    cur.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (outlet_id,))
    return cur.fetchone()[0]


# ─── Article extraction ─────────────────────────────────────────────────────

def extract_article(html, url, default_title=None, default_date=None):
    """Extract article metadata and body from HTML."""
    result = {}
    text = trafilatura_extract(
        html, include_comments=False, include_tables=True,
        include_links=False, url=url
    )
    if text and len(text) >= MIN_BODY_LEN:
        result["body_text"] = text
    else:
        return None

    meta = extract_metadata(html, default_url=url)
    if meta:
        result["title"] = meta.title
        result["author"] = meta.author
        result["date"] = meta.date

    if not result.get("title"):
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            result["title"] = og["content"].strip()
        elif soup.find("h1"):
            result["title"] = soup.find("h1").get_text(strip=True)
        elif default_title:
            result["title"] = default_title

    if not result.get("author"):
        soup = BeautifulSoup(html, "lxml")
        for tag in ["author", "article:author"]:
            meta_tag = (soup.find("meta", attrs={"name": tag})
                        or soup.find("meta", property=tag))
            if meta_tag and meta_tag.get("content"):
                result["author"] = meta_tag["content"].strip()
                break

    if not result.get("date") and default_date:
        result["date"] = default_date

    if not result.get("date"):
        soup = BeautifulSoup(html, "lxml")
        for tag in ["article:published_time", "datePublished", "publish-date"]:
            meta_tag = (soup.find("meta", property=tag)
                        or soup.find("meta", attrs={"name": tag}))
            if meta_tag and meta_tag.get("content"):
                result["date"] = meta_tag["content"][:10]
                break

    result["word_count"] = len(result["body_text"].split())
    return result


def clean_html_to_text(html_str):
    """Strip HTML tags and clean whitespace."""
    soup = BeautifulSoup(html_str, "lxml")
    text = soup.get_text(separator=" ", strip=True)
    text = re.sub(r'\s+', ' ', text).strip()
    # Remove PTI wire tags like "PTI AG SHS" at end
    text = re.sub(r'\s+PTI\s+\w+(\s+\w+)*\s*$', '', text)
    return text


def parse_pti_date(releasetime_str):
    """Parse PTI date like 'Monday, May 18, 2026 19:03:12'."""
    if not releasetime_str:
        return None
    try:
        # Format: "Monday, May 18, 2026 19:03:12"
        dt = datetime.strptime(releasetime_str, "%A, %B %d, %Y %H:%M:%S")
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        pass
    try:
        # Try just date part
        parts = releasetime_str.split(",")
        if len(parts) >= 3:
            date_str = ",".join(parts[1:]).strip().split()[0:3]
            # e.g. "May 18 2026"
            pass
    except Exception:
        pass
    # Fallback: extract date pattern
    m = re.search(r'(\w+ \d{1,2}),?\s+(\d{4})', releasetime_str)
    if m:
        try:
            dt = datetime.strptime(f"{m.group(1)} {m.group(2)}", "%B %d %Y")
            return dt.strftime("%Y-%m-%d")
        except Exception:
            pass
    return None


# ─── ANI Scraper ────────────────────────────────────────────────────────────

ANI_SECTIONS = [
    "/category/national",
    "/category/world",
    "/category/politics",
    "/category/business",
    "/category/sports",
    "/category/entertainment",
    "/category/science-technology",
    "/category/lifestyle",
]


def scrape_ani(conn, session):
    """Scrape ANI articles from section pages."""
    outlet_id = 18
    stats = {"found": 0, "new": 0, "errors": 0}

    initial_count = count_articles(conn.cursor(), outlet_id)
    logger.info(f"[ANI] Starting. Current articles: {initial_count}")

    for section in ANI_SECTIONS:
        section_new = 0
        for page_num in range(1, 30):  # Up to 30 pages per section
            if page_num == 1:
                url = f"https://www.aninews.in{section}"
            else:
                url = f"https://www.aninews.in{section}/page/{page_num}"

            time.sleep(RATE_LIMIT)

            try:
                resp = session.get(url, timeout=20)
                if resp.status_code != 200:
                    logger.debug(f"[ANI] {section} page {page_num}: HTTP {resp.status_code}")
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    full = href if href.startswith("http") else f"https://www.aninews.in{href}"
                    if (full.startswith("https://www.aninews.in/news/")
                            and re.search(r'\d{14}$', full)
                            and full not in links):
                        links.append(full)

                if not links:
                    logger.debug(f"[ANI] {section} page {page_num}: no links")
                    break

                for link in links:
                    stats["found"] += 1
                    if article_exists(conn.cursor(), link, outlet_id):
                        continue

                    time.sleep(RATE_LIMIT)
                    try:
                        art_resp = session.get(link, timeout=20)
                        if art_resp.status_code != 200:
                            stats["errors"] += 1
                            continue

                        # Extract date from URL
                        date_match = re.search(r'(\d{4})(\d{2})(\d{2})\d{6}$', link)
                        url_date = f"{date_match.group(1)}-{date_match.group(2)}-{date_match.group(3)}" if date_match else None

                        article = extract_article(art_resp.text, link, default_date=url_date)
                        if not article:
                            stats["errors"] += 1
                            continue

                        success = insert_article(
                            conn, outlet_id, link,
                            article.get("title"), article["body_text"],
                            article.get("date") or url_date,
                            author=article.get("author"),
                            section=section.split("/")[-1],
                        )
                        if success:
                            stats["new"] += 1
                            section_new += 1

                    except Exception as e:
                        stats["errors"] += 1
                        logger.debug(f"[ANI] Article error {link}: {e}")

            except Exception as e:
                logger.debug(f"[ANI] Page error {url}: {e}")
                break

        logger.info(f"[ANI] {section}: +{section_new} new articles")

    final_count = count_articles(conn.cursor(), outlet_id)
    logger.info(f"[ANI] Done. {initial_count} -> {final_count} (+{stats['new']})")
    return stats


# ─── PTI Scraper (API-based) ───────────────────────────────────────────────

PTI_CATEGORIES = ["NAT", "INT", "SPO", "ECO", "LGL", "CRM", "ENT", "HLS"]
PTI_API_BASE = "https://api.ptivideos.com/pti"


def scrape_pti(conn, session):
    """Scrape PTI articles via their REST API."""
    outlet_id = 17
    stats = {"found": 0, "new": 0, "errors": 0}

    initial_count = count_articles(conn.cursor(), outlet_id)
    logger.info(f"[PTI] Starting. Current articles: {initial_count}")

    # Scrape each category
    for cat in PTI_CATEGORIES:
        cat_new = 0
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(
                f"{PTI_API_BASE}/app-allnews/{cat}",
                timeout=25, verify=False
            )
            if resp.status_code != 200:
                logger.warning(f"[PTI] {cat}: HTTP {resp.status_code}")
                continue

            data = resp.json()
            articles = data.get("data", []) + data.get("other_news", [])

            for art in articles:
                stats["found"] += 1
                art_id = art.get("id")
                headline = art.get("headline", "").strip()
                story_html = art.get("story", "")

                if not story_html or not headline:
                    stats["errors"] += 1
                    continue

                body_text = clean_html_to_text(story_html)
                if len(body_text) < MIN_BODY_LEN:
                    stats["errors"] += 1
                    continue

                # Construct a canonical URL
                slug = re.sub(r'[^a-z0-9]+', '-', headline.lower()).strip('-')
                canonical_url = f"https://www.ptinews.com/story/{slug}/{art_id}"

                if article_exists(conn.cursor(), canonical_url, outlet_id):
                    continue

                # Parse date from releasetime or story text
                published_date = None
                releasetime = art.get("releasetime")
                if releasetime:
                    published_date = parse_pti_date(releasetime)
                if not published_date:
                    # Try to extract from story: "New Delhi, May 18 (PTI)"
                    m = re.search(
                        r',\s+(\w+ \d{1,2})\s+\(PTI\)',
                        story_html[:200]
                    )
                    if m:
                        try:
                            dt = datetime.strptime(f"{m.group(1)} 2026", "%B %d %Y")
                            published_date = dt.strftime("%Y-%m-%d")
                        except Exception:
                            pass

                category = art.get("category", cat)
                success = insert_article(
                    conn, outlet_id, canonical_url,
                    headline, body_text, published_date,
                    section=category,
                )
                if success:
                    stats["new"] += 1
                    cat_new += 1

        except Exception as e:
            logger.warning(f"[PTI] {cat} error: {e}")

    # Scrape additional endpoints
    for endpoint_name, endpoint_path in [
        ("latest-news", "/latest-news"),
        ("big-stories", "/big-stories"),
        ("news-alerts", "/news-alerts"),
        ("press-release", "/pressrelease"),
    ]:
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(
                f"{PTI_API_BASE}{endpoint_path}",
                timeout=25, verify=False
            )
            if resp.status_code != 200:
                continue
            data = resp.json()
            # Extract articles from various keys
            articles = []
            for key in data:
                if isinstance(data[key], list):
                    articles.extend(data[key])

            ep_new = 0
            for art in articles:
                stats["found"] += 1
                art_id = art.get("id")
                headline = art.get("headline", "").strip()
                story_html = art.get("story", "")

                if not story_html or not headline:
                    continue

                body_text = clean_html_to_text(story_html)
                if len(body_text) < MIN_BODY_LEN:
                    continue

                slug = re.sub(r'[^a-z0-9]+', '-', headline.lower()).strip('-')
                canonical_url = f"https://www.ptinews.com/story/{slug}/{art_id}"

                if article_exists(conn.cursor(), canonical_url, outlet_id):
                    continue

                published_date = None
                releasetime = art.get("releasetime")
                if releasetime:
                    published_date = parse_pti_date(releasetime)

                success = insert_article(
                    conn, outlet_id, canonical_url,
                    headline, body_text, published_date,
                    section=endpoint_name,
                )
                if success:
                    stats["new"] += 1
                    ep_new += 1

            logger.info(f"[PTI] {endpoint_name}: +{ep_new} new")

        except Exception as e:
            logger.warning(f"[PTI] {endpoint_name} error: {e}")

    final_count = count_articles(conn.cursor(), outlet_id)
    logger.info(f"[PTI] Done. {initial_count} -> {final_count} (+{stats['new']})")
    return stats


# ─── UNI Scraper ───────────────────────────────────────────────────────────

UNI_SECTIONS = [
    "/news/india/",
    "/news/world/",
    "/news/sports/",
    "/news/cricket/",
    "/news/East/",
    "/news/North/",
    "/news/South/",
    "/news/West/",
]


def scrape_uni(conn, session):
    """Scrape UNI articles from section pages."""
    outlet_id = 150
    stats = {"found": 0, "new": 0, "errors": 0}

    initial_count = count_articles(conn.cursor(), outlet_id)
    logger.info(f"[UNI] Starting. Current articles: {initial_count}")

    for section in UNI_SECTIONS:
        section_new = 0
        for page_num in range(1, 20):
            if page_num == 1:
                url = f"https://www.uniindia.com{section}"
            else:
                url = f"https://www.uniindia.com{section}page/{page_num}/"

            time.sleep(RATE_LIMIT)

            try:
                resp = session.get(url, timeout=20)
                if resp.status_code != 200:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    full = href if href.startswith("http") else f"https://www.uniindia.com{href}"
                    if ("uniindia.com" in full and "/news/" in full
                            and ".html" in full and full not in links):
                        links.append(full)

                if not links:
                    break

                for link in links:
                    stats["found"] += 1
                    if article_exists(conn.cursor(), link, outlet_id):
                        continue

                    time.sleep(RATE_LIMIT)
                    try:
                        art_resp = session.get(link, timeout=20)
                        if art_resp.status_code != 200:
                            stats["errors"] += 1
                            continue

                        article = extract_article(art_resp.text, link)
                        if not article:
                            stats["errors"] += 1
                            continue

                        # Extract section from URL
                        sec_match = re.search(r'/news/(\w+)/', link)
                        section_name = sec_match.group(1) if sec_match else section.strip("/").split("/")[-1]

                        success = insert_article(
                            conn, outlet_id, link,
                            article.get("title"), article["body_text"],
                            article.get("date"),
                            section=section_name,
                        )
                        if success:
                            stats["new"] += 1
                            section_new += 1

                    except Exception as e:
                        stats["errors"] += 1
                        logger.debug(f"[UNI] Article error {link}: {e}")

            except Exception as e:
                logger.debug(f"[UNI] Page error {url}: {e}")
                break

        logger.info(f"[UNI] {section}: +{section_new} new articles")

    final_count = count_articles(conn.cursor(), outlet_id)
    logger.info(f"[UNI] Done. {initial_count} -> {final_count} (+{stats['new']})")
    return stats


# ─── IANS Scraper (Google News RSS + direct) ───────────────────────────────

IANS_GOOGLE_QUERIES = [
    "IANS news",
    "site:ians.in",
    "IANS india news",
    "IANS business news",
    "IANS sports news",
    "IANS politics",
    "Indo-Asian News Service",
]


def resolve_google_news_url(gn_url, session):
    """Try to resolve a Google News URL to the actual article URL."""
    try:
        # Extract the encoded part
        encoded = gn_url.split("/articles/")[1].split("?")[0]

        # The new Google News URL format uses a different encoding
        # Try following redirects with JavaScript-capable approach
        # First try the simple approach: fetch and check for redirect in HTML
        resp = session.get(gn_url, timeout=10, allow_redirects=True)
        if resp.url and "ians.in" in resp.url:
            return resp.url

        # Check the response HTML for the actual URL
        soup = BeautifulSoup(resp.text, "lxml")
        # Look for canonical or og:url
        for tag in soup.find_all("meta"):
            prop = tag.get("property", "") or tag.get("name", "")
            content = tag.get("content", "")
            if prop in ("og:url", "canonical") and "ians.in" in content:
                return content

        # Look for any ians.in links in the page
        for a in soup.find_all("a", href=True):
            if "ians.in" in a["href"] and "/news/" in a["href"]:
                return a["href"]

    except Exception:
        pass
    return None


def scrape_ians(conn, session):
    """Scrape IANS articles via Google News RSS and direct attempts."""
    outlet_id = 135
    stats = {"found": 0, "new": 0, "errors": 0}

    initial_count = count_articles(conn.cursor(), outlet_id)
    logger.info(f"[IANS] Starting. Current articles: {initial_count}")

    seen_urls = set()

    # Try Google News RSS
    for query in IANS_GOOGLE_QUERIES:
        time.sleep(RATE_LIMIT)
        try:
            rss_url = f"https://news.google.com/rss/search?q={query.replace(' ', '+')}&hl=en-IN&gl=IN&ceid=IN:en"
            resp = session.get(rss_url, timeout=15)
            feed = feedparser.parse(resp.text)

            for entry in feed.entries:
                stats["found"] += 1

                # Check if it's actually from IANS
                source = entry.get("source", {})
                source_title = ""
                if isinstance(source, dict):
                    source_title = source.get("title", "")
                elif hasattr(entry, "source"):
                    source_title = getattr(entry.source, "title", "")

                title = entry.get("title", "")
                is_ians = (
                    "ians" in source_title.lower()
                    or "indo-asian" in title.lower()
                    or "ians" in title.lower()
                )
                if not is_ians:
                    continue

                gn_link = entry.get("link", "")
                if gn_link in seen_urls:
                    continue
                seen_urls.add(gn_link)

                # Try to resolve to actual IANS URL
                real_url = resolve_google_news_url(gn_link, session)

                if real_url and "ians.in" in real_url:
                    if article_exists(conn.cursor(), real_url, outlet_id):
                        continue

                    time.sleep(RATE_LIMIT)
                    try:
                        art_resp = session.get(real_url, timeout=20)
                        if art_resp.status_code != 200:
                            stats["errors"] += 1
                            continue

                        article = extract_article(art_resp.text, real_url, default_title=title)
                        if not article:
                            stats["errors"] += 1
                            continue

                        success = insert_article(
                            conn, outlet_id, real_url,
                            article.get("title") or title,
                            article["body_text"],
                            article.get("date"),
                        )
                        if success:
                            stats["new"] += 1
                    except Exception as e:
                        stats["errors"] += 1
                        logger.debug(f"[IANS] Article error {real_url}: {e}")

        except Exception as e:
            logger.debug(f"[IANS] Google News RSS error for '{query}': {e}")

    # Try direct access with different approaches
    for url in [
        "https://www.ians.in/",
        "https://www.ians.in/national",
        "https://www.ians.in/sitemap.xml",
    ]:
        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(url, timeout=10)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "lxml")
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if "/news/" in href or "/article/" in href:
                        full = href if href.startswith("http") else f"https://www.ians.in{href}"
                        stats["found"] += 1
                        if not article_exists(conn.cursor(), full, outlet_id):
                            time.sleep(RATE_LIMIT)
                            try:
                                art_resp = session.get(full, timeout=20)
                                if art_resp.status_code == 200:
                                    article = extract_article(art_resp.text, full)
                                    if article:
                                        if insert_article(
                                            conn, outlet_id, full,
                                            article.get("title"),
                                            article["body_text"],
                                            article.get("date"),
                                        ):
                                            stats["new"] += 1
                            except Exception:
                                stats["errors"] += 1
        except Exception:
            pass

    final_count = count_articles(conn.cursor(), outlet_id)
    logger.info(f"[IANS] Done. {initial_count} -> {final_count} (+{stats['new']})")
    return stats


# ─── Main ───────────────────────────────────────────────────────────────────

def main():
    logger.info("=" * 70)
    logger.info("Wire services deep scrape starting")
    logger.info("=" * 70)

    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    total_stats = {}

    # ANI
    try:
        total_stats["ANI"] = scrape_ani(conn, session)
    except Exception as e:
        logger.error(f"[ANI] FAILED: {e}")
        import traceback; traceback.print_exc()
        total_stats["ANI"] = {"found": 0, "new": 0, "errors": 0}

    # PTI
    try:
        total_stats["PTI"] = scrape_pti(conn, session)
    except Exception as e:
        logger.error(f"[PTI] FAILED: {e}")
        import traceback; traceback.print_exc()
        total_stats["PTI"] = {"found": 0, "new": 0, "errors": 0}

    # UNI
    try:
        total_stats["UNI"] = scrape_uni(conn, session)
    except Exception as e:
        logger.error(f"[UNI] FAILED: {e}")
        import traceback; traceback.print_exc()
        total_stats["UNI"] = {"found": 0, "new": 0, "errors": 0}

    # IANS
    try:
        total_stats["IANS"] = scrape_ians(conn, session)
    except Exception as e:
        logger.error(f"[IANS] FAILED: {e}")
        import traceback; traceback.print_exc()
        total_stats["IANS"] = {"found": 0, "new": 0, "errors": 0}

    # Final summary
    logger.info("=" * 70)
    logger.info("FINAL SUMMARY")
    logger.info("=" * 70)
    grand_total_new = 0
    for outlet, stats in total_stats.items():
        logger.info(f"  {outlet}: +{stats['new']} new, {stats['found']} found, {stats['errors']} errors")
        grand_total_new += stats["new"]

    # Wire service breakdown
    cur = conn.cursor()
    cur.execute(
        "SELECT o.slug, o.name, COUNT(a.article_id) "
        "FROM outlets o LEFT JOIN articles a ON o.outlet_id = a.outlet_id "
        "WHERE o.outlet_id IN (17, 18, 135, 150) "
        "GROUP BY o.outlet_id ORDER BY o.outlet_id"
    )
    logger.info(f"\nWire service article counts:")
    for slug, name, cnt in cur.fetchall():
        logger.info(f"  {name} ({slug}): {cnt}")

    total_in_db = cur.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"\nTotal new from this run: {grand_total_new}")
    logger.info(f"Total articles in DB: {total_in_db}")

    conn.close()
    logger.info("Done.")


if __name__ == "__main__":
    main()
