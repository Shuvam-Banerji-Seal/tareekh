"""Additional scrapers for Hindustan Times, Economic Times, and Wayback Machine."""

import sys
import time
import logging
import sqlite3
import hashlib
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "data" / "news.db"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}


def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def compute_hash(text):
    normalized = " ".join(text.lower().split())
    return hashlib.sha256(normalized.encode()).hexdigest()


def article_exists(conn, url, outlet_id):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
        (url, outlet_id)
    ).fetchone()
    return row is not None


def hash_exists(conn, content_hash):
    row = conn.execute(
        "SELECT 1 FROM articles WHERE content_hash = ?",
        (content_hash,)
    ).fetchone()
    return row is not None


def insert_article(conn, article):
    if article_exists(conn, article["canonical_url"], article["outlet_id"]):
        return None
    body = article.get("body_text", "")
    if body:
        article["content_hash"] = compute_hash(body)
        if hash_exists(conn, article["content_hash"]):
            return None
        article["word_count"] = len(body.split())
    article.setdefault("collection_date", datetime.utcnow().isoformat())
    article.setdefault("is_complete", 1)
    article.setdefault("published_date_precision", "exact")
    article.setdefault("source_type", "direct_scrape")
    fields = [
        "canonical_url", "content_hash", "outlet_id", "published_date",
        "published_date_precision", "title", "subtitle", "author",
        "section", "article_type", "body_text", "body_html",
        "source_type", "collection_date", "wayback_timestamp",
        "language", "word_count", "is_complete", "quality_score"
    ]
    values = [article.get(f) for f in fields]
    placeholders = ", ".join(["?"] * len(fields))
    field_names = ", ".join(fields)
    try:
        cursor = conn.execute(
            f"INSERT INTO articles ({field_names}) VALUES ({placeholders})", values
        )
        conn.commit()
        return cursor.lastrowid
    except sqlite3.IntegrityError:
        return None


def extract_article(html, url):
    result = {}
    metadata = trafilatura.extract(
        html, output_format="json", url=url, include_comments=False,
        include_tables=True, include_links=False
    )
    if metadata:
        import json
        try:
            meta = json.loads(metadata)
            result["title"] = meta.get("title")
            result["author"] = meta.get("author")
            result["published_date"] = meta.get("date")
            result["body_text"] = meta.get("text")
        except (json.JSONDecodeError, TypeError):
            pass
    if not result.get("body_text"):
        result["body_text"] = trafilatura.extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )
    if not result.get("body_text") or len(result["body_text"]) < 100:
        return None
    if not result.get("title"):
        soup = BeautifulSoup(html, "lxml")
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            result["title"] = og["content"].strip()
        else:
            h1 = soup.find("h1")
            if h1:
                result["title"] = h1.get_text(strip=True)
    if not result.get("author"):
        soup = BeautifulSoup(html, "lxml")
        for meta_name in ["author", "article:author"]:
            meta = soup.find("meta", attrs={"name": meta_name}) or soup.find("meta", property=meta_name)
            if meta and meta.get("content"):
                result["author"] = meta["content"].strip()
                break
    if not result.get("published_date"):
        soup = BeautifulSoup(html, "lxml")
        for meta_name in ["article:published_time", "datePublished", "publish-date"]:
            meta = soup.find("meta", property=meta_name) or soup.find("meta", attrs={"name": meta_name})
            if meta and meta.get("content"):
                result["published_date"] = meta["content"][:10]
                break
    if "/opinion" in url or "/editorial" in url:
        result["article_type"] = "opinion"
    else:
        result["article_type"] = "news"
    try:
        from langdetect import detect
        result["language"] = detect(result["body_text"][:1000])
    except Exception:
        result["language"] = "en"
    return result


def fetch(url, session, rate_limit=2.5):
    time.sleep(rate_limit)
    try:
        resp = session.get(url, headers=HEADERS, timeout=30, allow_redirects=True)
        resp.raise_for_status()
        return resp.text
    except Exception as e:
        logger.debug(f"Failed: {url}: {e}")
        return None


# ============================================================
# HINDUSTAN TIMES
# ============================================================

def scrape_ht(conn, start_page=1, max_pages=200):
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'hindustan_times'").fetchone()[0]
    session = requests.Session()
    sections = [
        "india-news", "world-news", "business", "technology",
        "opinion", "politics", "education",
    ]
    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}
    for section in sections:
        page = start_page
        stale = 0
        while page <= max_pages and stale < 3:
            url = f"https://www.hindustantimes.com/{section}/page-{page}"
            logger.info(f"[HT] {section} page {page}")
            html = fetch(url, session, rate_limit=2.5)
            if not html:
                break
            soup = BeautifulSoup(html, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "hindustantimes.com/" in href and re.search(r"/\d{8,}", href):
                    full = href if href.startswith("http") else urljoin("https://www.hindustantimes.com", href)
                    if full not in links:
                        links.append(full)
            if not links:
                break
            found_new = False
            for link in links:
                stats["found"] += 1
                if article_exists(conn, link, outlet_id):
                    stats["dup"] += 1
                    continue
                article_html = fetch(link, session, rate_limit=2.5)
                if not article_html:
                    stats["err"] += 1
                    continue
                extracted = extract_article(article_html, link)
                if not extracted:
                    stats["err"] += 1
                    continue
                article_data = {
                    "canonical_url": link, "outlet_id": outlet_id,
                    "title": extracted.get("title"), "author": extracted.get("author"),
                    "published_date": extracted.get("published_date"),
                    "article_type": extracted.get("article_type", "news"),
                    "body_text": extracted.get("body_text"), "body_html": article_html,
                    "language": extracted.get("language", "en"), "source_type": "direct_scrape",
                }
                aid = insert_article(conn, article_data)
                if aid:
                    stats["new"] += 1
                    found_new = True
                    if stats["new"] % 50 == 0:
                        logger.info(f"[HT] Progress: {stats['new']} new articles")
                else:
                    stats["dup"] += 1
            if not found_new:
                stale += 1
            else:
                stale = 0
            page += 1
    logger.info(f"[HT] Complete: {stats}")
    return stats


# ============================================================
# ECONOMIC TIMES
# ============================================================

def scrape_et(conn, start_page=1, max_pages=200):
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = 'economic_times'").fetchone()[0]
    session = requests.Session()
    sections = [
        "economy", "industry", "markets", "wealth", "tech",
        "politics", "opinion", "news",
    ]
    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}
    for section in sections:
        page = start_page
        stale = 0
        while page <= max_pages and stale < 3:
            url = f"https://economictimes.indiatimes.com/{section}/{page}"
            logger.info(f"[ET] {section} page {page}")
            html = fetch(url, session, rate_limit=2.5)
            if not html:
                break
            soup = BeautifulSoup(html, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "economictimes.indiatimes.com/" in href and re.search(r"/\d{6,}", href):
                    full = href if href.startswith("http") else urljoin("https://economictimes.indiatimes.com", href)
                    if full not in links:
                        links.append(full)
            if not links:
                break
            found_new = False
            for link in links:
                stats["found"] += 1
                if article_exists(conn, link, outlet_id):
                    stats["dup"] += 1
                    continue
                article_html = fetch(link, session, rate_limit=2.5)
                if not article_html:
                    stats["err"] += 1
                    continue
                extracted = extract_article(article_html, link)
                if not extracted:
                    stats["err"] += 1
                    continue
                article_data = {
                    "canonical_url": link, "outlet_id": outlet_id,
                    "title": extracted.get("title"), "author": extracted.get("author"),
                    "published_date": extracted.get("published_date"),
                    "article_type": extracted.get("article_type", "news"),
                    "body_text": extracted.get("body_text"), "body_html": article_html,
                    "language": extracted.get("language", "en"), "source_type": "direct_scrape",
                }
                aid = insert_article(conn, article_data)
                if aid:
                    stats["new"] += 1
                    found_new = True
                    if stats["new"] % 50 == 0:
                        logger.info(f"[ET] Progress: {stats['new']} new articles")
                else:
                    stats["dup"] += 1
            if not found_new:
                stale += 1
            else:
                stale = 0
            page += 1
    logger.info(f"[ET] Complete: {stats}")
    return stats


# ============================================================
# WAYBACK MACHINE
# ============================================================

def scrape_wayback(conn, outlet_slug, domain, start_year=1999, end_year=2010):
    outlet_id = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (outlet_slug,)).fetchone()
    if not outlet_id:
        logger.error(f"Outlet {outlet_slug} not found")
        return {"err": "outlet not found"}
    outlet_id = outlet_id[0]

    session = requests.Session()
    session.headers.update({"User-Agent": "IndianNewsResearch/1.0 (Academic Research)"})

    stats = {"found": 0, "new": 0, "dup": 0, "err": 0}

    for year in range(start_year, end_year + 1):
        for month in range(1, 13):
            start = f"{year}{month:02d}01"
            end = f"{year}{month:02d}28" if month == 2 else f"{year}{month:02d}30"
            if month in [1, 3, 5, 7, 8, 10, 12]:
                end = f"{year}{month:02d}31"

            cdx_url = f"http://web.archive.org/cdx/search/cdx?url={domain}/*&output=json&fl=timestamp,original,statuscode&filter=statuscode:200&limit=30&from={start}&to={end}"

            try:
                time.sleep(3)
                resp = session.get(cdx_url, timeout=60)
                if resp.status_code != 200:
                    continue
                data = resp.json()
                if len(data) <= 1:
                    continue
                headers = data[0]
                snapshots = [dict(zip(headers, row)) for row in data[1:]]
                stats["found"] += len(snapshots)

                for snap in snapshots:
                    url = snap.get("original", "")
                    ts = snap.get("timestamp", "")

                    if not any(kw in url.lower() for kw in ["/article", "/news", "/story", "/opinion", "/india", "/world"]):
                        continue

                    if article_exists(conn, url, outlet_id):
                        stats["dup"] += 1
                        continue

                    wayback_url = f"https://web.archive.org/web/{ts}/{url}"
                    try:
                        time.sleep(3)
                        resp2 = session.get(wayback_url, timeout=30)
                        if resp2.status_code != 200:
                            stats["err"] += 1
                            continue

                        extracted = extract_article(resp2.text, url)
                        if not extracted:
                            stats["err"] += 1
                            continue

                        date_str = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
                        article_data = {
                            "canonical_url": url, "outlet_id": outlet_id,
                            "title": extracted.get("title"), "author": extracted.get("author"),
                            "published_date": extracted.get("published_date") or date_str,
                            "published_date_precision": "day",
                            "article_type": extracted.get("article_type", "news"),
                            "body_text": extracted.get("body_text"), "body_html": resp2.text,
                            "language": extracted.get("language", "en"),
                            "source_type": "wayback", "wayback_timestamp": ts,
                        }
                        aid = insert_article(conn, article_data)
                        if aid:
                            stats["new"] += 1
                            if stats["new"] % 20 == 0:
                                logger.info(f"[Wayback/{outlet_slug}] Progress: {stats['new']} new articles")
                        else:
                            stats["dup"] += 1
                    except Exception as e:
                        stats["err"] += 1
                        logger.debug(f"Wayback fetch error: {e}")
            except Exception as e:
                logger.debug(f"CDX API error: {e}")

    logger.info(f"[Wayback/{outlet_slug}] Complete: {stats}")
    return stats


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":
    conn = get_db()
    target = sys.argv[1] if len(sys.argv) > 1 else "all"

    if target == "ht" or target == "all":
        scrape_ht(conn)

    if target == "et" or target == "all":
        scrape_et(conn)

    if target == "wayback":
        outlet_slug = sys.argv[2] if len(sys.argv) > 2 else "toi"
        domain = sys.argv[3] if len(sys.argv) > 3 else "timesofindia.indiatimes.com"
        start_year = int(sys.argv[4]) if len(sys.argv) > 4 else 1999
        end_year = int(sys.argv[5]) if len(sys.argv) > 5 else 2005
        scrape_wayback(conn, outlet_slug, domain, start_year, end_year)

    # Print stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    by_outlet = conn.execute(
        """SELECT o.slug, COUNT(a.article_id) as cnt
           FROM outlets o LEFT JOIN articles a ON o.outlet_id = a.outlet_id
           GROUP BY o.outlet_id ORDER BY cnt DESC"""
    ).fetchall()
    logger.info(f"Total articles in DB: {total}")
    for row in by_outlet:
        if row[1] > 0:
            logger.info(f"  {row[0]}: {row[1]}")
    conn.close()
