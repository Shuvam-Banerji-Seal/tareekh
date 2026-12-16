"""Deep scraper for Indian political blogs and magazines.

Targets: Kafila, Countercurrents, The Citizen, Sabrang, Mainstream Weekly,
EPW, Seminar Magazine, LiveWire, The Logical Indian, Alt News, Boom Live,
FactChecker, The Wire Hindi, Scroll Hindi, Frontline, Caravan, Open Magazine,
The Week, Outlook, Tehelka, India Today Magazine.
"""

import sqlite3
import time
import logging
import hashlib
import re
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import requests
import feedparser
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

LOG_PATH = "/home/shuvam/codes/indian_news/data/logs/blogs_magazines_deep.log"
DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE_LIMIT = 2
MIN_BODY = 500

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH, mode="a"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger("blogs_mags")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,hi;q=0.8",
}

SOURCES = [
    {
        "name": "Kafila",
        "slug": "kafila",
        "base_url": "https://kafila.online",
        "language": "en",
        "rss": ["https://kafila.online/feed", "https://kafila.online/feed/atom"],
        "sections": ["/category/politics", "/category/caste", "/category/gender", "/category/media"],
        "max_pages": 50,
    },
    {
        "name": "Countercurrents",
        "slug": "countercurrents",
        "base_url": "https://countercurrents.org",
        "language": "en",
        "rss": [
            "https://countercurrents.org/feed",
            "https://countercurrents.org/category/articles/feed",
            "https://countercurrents.org/category/politics/feed",
            "https://countercurrents.org/category/human-rights/feed",
        ],
        "sections": ["/category/articles", "/category/politics", "/category/human-rights"],
        "max_pages": 80,
    },
    {
        "name": "The Citizen",
        "slug": "the_citizen",
        "base_url": "https://thecitizen.in",
        "language": "en",
        "rss": ["https://thecitizen.in/feed", "https://thecitizen.in/rss"],
        "sections": ["/national", "/politics", "/law-rights", "/environment"],
        "max_pages": 50,
    },
    {
        "name": "Sabrang",
        "slug": "sabrang",
        "base_url": "https://sabrangindia.in",
        "language": "en",
        "rss": ["https://sabrangindia.in/feed", "https://sabrangindia.in/rss"],
        "sections": ["/category/politics", "/category/human-rights", "/category/communalism"],
        "max_pages": 50,
    },
    {
        "name": "Mainstream Weekly",
        "slug": "mainstream_weekly",
        "base_url": "https://mainstreamweekly.net",
        "language": "en",
        "rss": ["https://mainstreamweekly.net/feed"],
        "sections": ["/category/politics", "/category/current-affairs", "/category/social-issues"],
        "max_pages": 40,
    },
    {
        "name": "EPW",
        "slug": "epw",
        "base_url": "https://www.epw.in",
        "language": "en",
        "rss": ["https://www.epw.in/rss.xml", "https://www.epw.in/feed"],
        "sections": ["/engage", "/political-economy", "/society"],
        "max_pages": 40,
    },
    {
        "name": "Seminar Magazine",
        "slug": "seminar_magazine",
        "base_url": "https://www.india-seminar.com",
        "language": "en",
        "rss": [],
        "sections": ["", "/web-exclusives"],
        "max_pages": 30,
    },
    {
        "name": "LiveWire",
        "slug": "livewire",
        "base_url": "https://www.news18.com/livewire/",
        "language": "en",
        "rss": ["https://www.news18.com/livewire/feed/"],
        "sections": [],
        "max_pages": 30,
    },
    {
        "name": "The Logical Indian",
        "slug": "logical_indian",
        "base_url": "https://thelogicalindian.com",
        "language": "en",
        "rss": ["https://thelogicalindian.com/feed", "https://thelogicalindian.com/rss"],
        "sections": ["/politics", "/social", "/exclusive"],
        "max_pages": 40,
    },
    {
        "name": "Alt News",
        "slug": "alt_news",
        "base_url": "https://www.altnews.in",
        "language": "en",
        "rss": ["https://www.altnews.in/feed/", "https://www.altnews.in/hindi/feed/"],
        "sections": ["/category/fact-check", "/category/news"],
        "max_pages": 50,
    },
    {
        "name": "Alt News Hindi",
        "slug": "alt_news_hindi",
        "base_url": "https://www.altnews.in/hindi",
        "language": "hi",
        "rss": ["https://www.altnews.in/hindi/feed/"],
        "sections": [],
        "max_pages": 30,
    },
    {
        "name": "Boom Live",
        "slug": "boom_live",
        "base_url": "https://boomlive.in",
        "language": "en",
        "rss": ["https://boomlive.in/feed", "https://boomlive.in/rss"],
        "sections": ["/fact-check", "/news", "/explainers"],
        "max_pages": 40,
    },
    {
        "name": "FactChecker",
        "slug": "factchecker",
        "base_url": "https://www.factchecker.in",
        "language": "en",
        "rss": ["https://www.factchecker.in/feed"],
        "sections": ["/category/politics", "/category/health", "/category/environment"],
        "max_pages": 30,
    },
    {
        "name": "The Wire Hindi",
        "slug": "wire_hindi",
        "base_url": "https://thewire.in/hindi",
        "language": "hi",
        "rss": ["https://thewire.in/hindi/feed"],
        "sections": ["/hindi/politics", "/hindi/society", "/hindi/science"],
        "max_pages": 50,
    },
    {
        "name": "Scroll Hindi",
        "slug": "scroll_hindi",
        "base_url": "https://scroll.in/article/hindi",
        "language": "hi",
        "rss": [],
        "sections": ["/hindi"],
        "max_pages": 40,
    },
    # Magazines
    {
        "name": "Frontline",
        "slug": "frontline",
        "base_url": "https://frontline.thehindu.com",
        "language": "en",
        "rss": ["https://frontline.thehindu.com/feeds/rss"],
        "sections": ["/politics", "/society", "/economy", "/international", "/cover-story"],
        "max_pages": 60,
    },
    {
        "name": "Caravan",
        "slug": "caravan",
        "base_url": "https://caravanmagazine.in",
        "language": "en",
        "rss": ["https://caravanmagazine.in/feed", "https://caravanmagazine.in/rss"],
        "sections": ["/politics", "/reportage", "/society", "/environment"],
        "max_pages": 50,
    },
    {
        "name": "Open Magazine",
        "slug": "open_magazine",
        "base_url": "https://openthemagazine.com",
        "language": "en",
        "rss": ["https://openthemagazine.com/feed"],
        "sections": ["/politics", "/india", "/society", "/columns"],
        "max_pages": 40,
    },
    {
        "name": "The Week",
        "slug": "the_week",
        "base_url": "https://www.theweek.in",
        "language": "en",
        "rss": ["https://www.theweek.in/feed"],
        "sections": ["/national", "/world", "/business", "/columns"],
        "max_pages": 50,
    },
    {
        "name": "Outlook",
        "slug": "outlook",
        "base_url": "https://www.outlookindia.com",
        "language": "en",
        "rss": ["https://www.outlookindia.com/rss/main", "https://www.outlookindia.com/national/rss"],
        "sections": ["/national", "/politics", "/business", "/columns"],
        "max_pages": 60,
    },
    {
        "name": "Tehelka",
        "slug": "tehelka",
        "base_url": "https://tehelka.com",
        "language": "en",
        "rss": ["https://tehelka.com/feed"],
        "sections": ["/category/politics", "/category/investigation", "/category/national"],
        "max_pages": 40,
    },
    {
        "name": "India Today Magazine",
        "slug": "india_today_mag",
        "base_url": "https://www.indiatoday.in/magazine",
        "language": "en",
        "rss": ["https://www.indiatoday.in/rss/home"],
        "sections": ["/magazine/nation", "/magazine/politics", "/magazine/cover-story"],
        "max_pages": 30,
    },
]


def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-64000")
    return conn


def ensure_outlet(conn, name, slug, base_url, language):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    if row:
        return row[0]
    try:
        conn.execute(
            "INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?,?,?,?,?)",
            (name, slug, "digital", language, base_url),
        )
        conn.commit()
        return conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()[0]
    except Exception as e:
        logger.error(f"Failed to create outlet {name}: {e}")
        return None


def url_exists(conn, url, outlet_id):
    return conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?", (url, outlet_id)
    ).fetchone() is not None


def normalize_url(url):
    """Strip query params and fragments for dedup, but keep canonical form."""
    parsed = urlparse(url)
    clean = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    return clean.rstrip("/")


def content_hash(text):
    return hashlib.md5(text.encode("utf-8", errors="ignore")).hexdigest()


def insert_article(conn, outlet_id, url, title, author, date, body, language):
    url = normalize_url(url)
    if not body or len(body) < MIN_BODY:
        return False
    if url_exists(conn, url, outlet_id):
        return False
    ch = content_hash(body)
    dup = conn.execute("SELECT 1 FROM articles WHERE content_hash=? AND outlet_id=?", (ch, outlet_id)).fetchone()
    if dup:
        return False
    wc = len(body.split())
    if isinstance(date, str) and len(date) > 10:
        date = date[:10]
    if date and hasattr(date, "strftime"):
        date = date.strftime("%Y-%m-%d")
    try:
        conn.execute(
            """INSERT INTO articles
            (canonical_url, outlet_id, title, author, published_date, body_text, content_hash,
             word_count, source_type, is_complete, collection_date, language)
            VALUES (?,?,?,?,?,?,?,?,1,?,?,?)""",
            (url, outlet_id, title or None, author or None, date, body, ch, wc, "direct_scrape",
             datetime.now(timezone.utc).isoformat(), language),
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error {url}: {e}")
        return False


def extract_article(session, url, language="en"):
    url = normalize_url(url)
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(url, timeout=25, headers=HEADERS)
        if resp.status_code != 200:
            return None
        html = resp.text
        body = trafilatura_extract(
            html, include_comments=False, include_tables=True, url=url,
            favor_precision=False, favor_recall=True
        )
        if not body or len(body) < MIN_BODY:
            soup = BeautifulSoup(html, "lxml")
            article = soup.find("article") or soup.find("div", class_=re.compile(r"content|story|post|entry|article"))
            if article:
                body = article.get_text(separator="\n", strip=True)
                body = re.sub(r'\n{3,}', '\n\n', body).strip()
        if not body or len(body) < MIN_BODY:
            return None
        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta and meta.title else None
        author = meta.author if meta and meta.author else None
        date = meta.date if meta and meta.date else None
        if date and hasattr(date, "strftime"):
            date = date.strftime("%Y-%m-%d")
        elif date:
            date = str(date)[:10]
        if not title:
            soup = BeautifulSoup(html, "lxml")
            og = soup.find("meta", property="og:title")
            if og and og.get("content"):
                title = og["content"]
            elif soup.title and soup.title.string:
                title = soup.title.string.strip()
        if not author:
            soup = BeautifulSoup(html, "lxml")
            for m in soup.find_all("meta"):
                n = m.get("name", "").lower()
                if n in ("author", "dc.creator", "article:author"):
                    author = m.get("content")
                    break
        return {"title": title, "author": author, "date": date, "body": body}
    except Exception as e:
        logger.debug(f"Extract error {url}: {e}")
        return None


def discover_links_from_rss(session, feed_url):
    links = []
    try:
        feed = feedparser.parse(feed_url)
        for entry in feed.entries:
            url = normalize_url(entry.get("link", ""))
            if not url:
                continue
            title = entry.get("title", "")
            author = ""
            if hasattr(entry, "author") and entry.author:
                author = entry.author
            elif hasattr(entry, "authors") and entry.authors:
                author = ", ".join(a.get("name", "") for a in entry.authors if a.get("name"))
            date = ""
            if hasattr(entry, "published_parsed") and entry.published_parsed:
                try:
                    date = time.strftime("%Y-%m-%d", entry.published_parsed)
                except:
                    pass
            elif hasattr(entry, "updated_parsed") and entry.updated_parsed:
                try:
                    date = time.strftime("%Y-%m-%d", entry.updated_parsed)
                except:
                    pass
            body = ""
            if hasattr(entry, "content") and entry.content:
                body = entry.content[0].get("value", "")
            elif hasattr(entry, "summary") and entry.summary:
                body = entry.summary or ""
            if body:
                body = BeautifulSoup(body, "lxml").get_text(separator="\n", strip=True)
            links.append({"url": url, "title": title, "author": author, "date": date, "body": body})
    except Exception as e:
        logger.debug(f"RSS parse error {feed_url}: {e}")
    return links


def discover_links_from_page(session, url, base_domain):
    links = []
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(url, timeout=20, headers=HEADERS)
        if resp.status_code != 200:
            return links
        soup = BeautifulSoup(resp.text, "lxml")
        seen = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if not href or href.startswith("#") or href.startswith("javascript:"):
                continue
            full = href if href.startswith("http") else urljoin(url, href)
            parsed = urlparse(full)
            if base_domain not in parsed.netloc:
                continue
            path = parsed.path
            if len(path) < 10:
                continue
            if any(skip in path.lower() for skip in [
                "/tag/", "/category/", "/author/", "/page/", "/search",
                "/login", "/register", "/wp-admin", "/wp-content",
                "/feed", "/rss", "/sitemap", "#comment", "?replytocom",
            ]):
                continue
            full = normalize_url(full)
            if full not in seen:
                seen.add(full)
                links.append(full)
    except Exception as e:
        logger.debug(f"Page parse error {url}: {e}")
    return links


def scrape_source(conn, session, src):
    name = src["name"]
    slug = src["slug"]
    base_url = src["base_url"]
    language = src.get("language", "en")
    rss_feeds = src.get("rss", [])
    sections = src.get("sections", [])
    max_pages = src.get("max_pages", 40)

    outlet_id = ensure_outlet(conn, name, slug, base_url, language)
    if not outlet_id:
        logger.error(f"Could not get outlet_id for {name}")
        return 0

    existing = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (outlet_id,)).fetchone()[0]
    logger.info(f"=== {name} (outlet_id={outlet_id}, existing={existing}) ===")

    new_count = 0
    base_domain = urlparse(base_url).netloc

    # Phase 1: RSS feeds
    for feed_url in rss_feeds:
        logger.info(f"  RSS: {feed_url}")
        entries = discover_links_from_rss(session, feed_url)
        logger.info(f"    Found {len(entries)} entries")
        for entry in entries:
            url = normalize_url(entry["url"])
            if url_exists(conn, url, outlet_id):
                continue
            # Use RSS body if long enough, otherwise fetch
            body = entry.get("body", "")
            title = entry.get("title", "")
            author = entry.get("author", "")
            date = entry.get("date", "")
            if body and len(body) >= MIN_BODY:
                if insert_article(conn, outlet_id, url, title, author, date, body, language):
                    new_count += 1
                    logger.info(f"    + {title[:60]}")
            else:
                art = extract_article(session, url, language)
                if art and insert_article(conn, outlet_id, url, art["title"] or title, art["author"] or author,
                                          art["date"] or date, art["body"], language):
                    new_count += 1
                    logger.info(f"    + {(art['title'] or title)[:60]}")

    # Phase 2: Section page crawling
    if sections:
        for section in sections:
            logger.info(f"  Section: {section}")
            stale = 0
            for page in range(1, max_pages + 1):
                if stale >= 3:
                    break
                if section and "/page/" in section:
                    page_url = section
                else:
                    sep = "" if section.startswith("/") else "/"
                    page_url = f"{base_url}{section}/page/{page}"
                try:
                    time.sleep(RATE_LIMIT)
                    resp = session.get(page_url, timeout=20, headers=HEADERS)
                    if resp.status_code != 200:
                        break
                    links = discover_links_from_page(session, page_url, base_domain)
                    if not links:
                        stale += 1
                        continue
                    page_new = 0
                    for link in links:
                        if url_exists(conn, link, outlet_id):
                            continue
                        art = extract_article(session, link, language)
                        if art and insert_article(conn, outlet_id, link, art["title"], art["author"],
                                                  art["date"], art["body"], language):
                            new_count += 1
                            page_new += 1
                            logger.info(f"    + {art['title'][:60]}")
                    if page_new == 0:
                        stale += 1
                    else:
                        stale = 0
                except Exception as e:
                    logger.debug(f"    Page error {page_url}: {e}")
                    break

    # Phase 3: Sitemap discovery for outlets with few results
    if new_count < 10 and sections:
        logger.info(f"  Trying sitemap for {name}")
        for sitemap_url in [f"{base_url}/sitemap.xml", f"{base_url}/sitemap_index.xml",
                            f"{base_url}/post-sitemap.xml"]:
            try:
                time.sleep(RATE_LIMIT)
                resp = session.get(sitemap_url, timeout=20, headers=HEADERS)
                if resp.status_code != 200:
                    continue
                soup = BeautifulSoup(resp.text, "lxml-xml")
                urls_found = []
                for loc in soup.find_all("loc"):
                    u = loc.text.strip()
                    if ".xml" in u and "sitemap" in u.lower():
                        try:
                            time.sleep(RATE_LIMIT)
                            sub = session.get(u, timeout=20, headers=HEADERS)
                            if sub.status_code == 200:
                                sub_soup = BeautifulSoup(sub.text, "lxml-xml")
                                for loc2 in sub_soup.find_all("loc"):
                                    vu = loc2.text.strip()
                                    if base_domain in urlparse(vu).netloc and ".xml" not in vu:
                                        urls_found.append(vu)
                        except:
                            pass
                    elif base_domain in urlparse(u).netloc and ".xml" not in u:
                        urls_found.append(u)
                logger.info(f"    Sitemap: {len(urls_found)} URLs from {sitemap_url}")
                for u in urls_found[:500]:
                    u = normalize_url(u)
                    if url_exists(conn, u, outlet_id):
                        continue
                    art = extract_article(session, u, language)
                    if art and insert_article(conn, outlet_id, u, art["title"], art["author"],
                                              art["date"], art["body"], language):
                        new_count += 1
                        logger.info(f"    + {art['title'][:60]}")
                break
            except Exception as e:
                logger.debug(f"    Sitemap error {sitemap_url}: {e}")

    logger.info(f"  {name}: +{new_count} new articles")
    return new_count


def main():
    logger.info("=" * 70)
    logger.info("Starting blogs & magazines deep scrape")
    logger.info("=" * 70)

    conn = get_db()
    session = requests.Session()
    session.headers.update(HEADERS)

    grand_total = 0
    for src in SOURCES:
        try:
            count = scrape_source(conn, session, src)
            grand_total += count
        except Exception as e:
            logger.error(f"Error scraping {src['name']}: {e}")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"=" * 70)
    logger.info(f"DONE. New articles: {grand_total}. Total in DB: {total}")
    logger.info(f"=" * 70)

    conn.close()
    return grand_total


if __name__ == "__main__":
    result = main()
    print(f"\nTotal new articles inserted: {result}")
