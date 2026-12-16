"""Optimized The Hindu scraper - RSS + section pages + daily archives."""
import sqlite3, time, logging, re, sys
from datetime import datetime, timedelta
import requests, feedparser
from bs4 import BeautifulSoup
from trafilatura import extract as te
from trafilatura.metadata import extract_metadata

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
    force=True,
)
logger = logging.getLogger("hindu")
DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
BASE = "https://www.thehindu.com"

RSS_FEEDS = [
    f"{BASE}/feeder/default.rss",
    f"{BASE}/news/feeder/default.rss",
    f"{BASE}/opinion/feeder/default.rss",
    f"{BASE}/editorial/feeder/default.rss",
    f"{BASE}/business/feeder/default.rss",
    f"{BASE}/sport/feeder/default.rss",
    f"{BASE}/sci-tech/feeder/default.rss",
    f"{BASE}/society/feeder/default.rss",
    f"{BASE}/entertainment/feeder/default.rss",
    f"{BASE}/national/feeder/default.rss",
    f"{BASE}/international/feeder/default.rss",
    f"{BASE}/states/feeder/default.rss",
]

SECTIONS = [
    "news/national", "news/international", "opinion", "editorial",
    "business", "sport", "sci-tech", "society", "entertainment",
    "national", "international", "states",
]

def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn

def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug='the_hindu'").fetchone()
    if row: return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language, city, base_url) VALUES (?,?,?,?,?,?)",
                 ("The Hindu", "the_hindu", "print", "en", "Chennai", BASE))
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug='the_hindu'").fetchone()[0]

def url_exists(conn, url, oid):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?", (url, oid)).fetchone() is not None

def try_parse_date(val):
    if not val: return None
    try:
        if hasattr(val, "tm_year"): return f"{val.tm_year}-{val.tm_mon:02d}-{val.tm_mday:02d}"
    except: pass
    try:
        dt = datetime(*val[:6]); return dt.strftime("%Y-%m-%d")
    except: pass
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(val))
    return m.group(0) if m else None

def extract_rss_entry(entry):
    body = ""
    if hasattr(entry, "content") and entry.content:
        body = entry.content[0].get("value", "")
    elif hasattr(entry, "summary"):
        body = entry.summary or ""
    if body:
        body = BeautifulSoup(body, "lxml").get_text(separator="\n", strip=True)
    return {
        "title": entry.get("title", ""),
        "link": entry.get("link", ""),
        "body": body,
        "author": entry.get("author", ""),
        "date": try_parse_date(entry.get("published_parsed") or entry.get("updated_parsed")),
    }

def fetch_extract(session, url):
    try:
        time.sleep(RATE)
        resp = session.get(url, timeout=30, headers=HEADERS)
        if resp.status_code != 200: return None
        html = resp.text
        try:
            body = te(html, include_comments=False, include_tables=True, url=url)
            meta = extract_metadata(html, default_url=url)
            return {"body": body or "", "title": meta.title if meta else "", "author": meta.author if meta else "", "date": meta.date if meta else ""}
        except: pass
        soup = BeautifulSoup(html, "lxml")
        title = ""
        og = soup.find("meta", property="og:title")
        if og and og.get("content"): title = og["content"]
        elif soup.find("h1"): title = soup.find("h1").get_text(strip=True)
        author = ""
        for m in soup.find_all("meta"):
            if m.get("name") == "author" or m.get("property") == "article:author":
                if m.get("content"): author = m["content"]; break
        date = ""
        for m in soup.find_all("meta"):
            if m.get("property") == "article:published_time":
                if m.get("content"): date = m["content"][:10]; break
        art = soup.find("article") or soup.find("div", class_=re.compile("content|story|article"))
        body = art.get_text(separator="\n", strip=True) if art else ""
        return {"body": body, "title": title, "author": author, "date": date}
    except Exception as e:
        logger.debug(f"Fetch error {url}: {e}")
        return None

def insert(conn, oid, url, title, body, author, date):
    if url_exists(conn, url, oid): return False
    if not body or len(body) < 500: return False
    try:
        conn.execute("INSERT INTO articles (canonical_url, outlet_id, title, body_text, author, published_date, word_count, source_type, is_complete) VALUES (?,?,?,?,?,?,?,?,1)",
                     (url, oid, title or None, body, author or None, date, len(body.split()), "direct_scrape"))
        conn.commit()
        return True
    except: return False

def scrape_rss(conn, session, oid):
    total = 0
    for feed_url in RSS_FEEDS:
        try:
            time.sleep(RATE)
            feed = feedparser.parse(feed_url)
            new = 0
            for entry in feed.entries:
                d = extract_rss_entry(entry)
                if d["link"] and insert(conn, oid, d["link"], d["title"], d["body"], d["author"], d["date"]):
                    new += 1; total += 1
            logger.info(f"RSS {feed_url.split('/')[-2]}: +{new}")
        except Exception as e:
            logger.debug(f"RSS error {feed_url}: {e}")
    return total

def scrape_section(conn, session, oid, section, max_page=200):
    new = 0
    for page in range(1, max_page + 1):
        url = f"{BASE}/{section}/?page={page}"
        try:
            time.sleep(RATE)
            resp = session.get(url, timeout=20, headers=HEADERS)
            if resp.status_code != 200: break
            soup = BeautifulSoup(resp.text, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "thehindu.com" in href and "/article" in href and href not in links:
                    links.append(href)
            if not links: break
            for link in links:
                if url_exists(conn, link, oid): continue
                d = fetch_extract(session, link)
                if d and insert(conn, oid, link, d["title"], d["body"], d["author"], d["date"]):
                    new += 1
                    if new % 10 == 0: logger.info(f"[{section}] p{page}: +{new}")
        except Exception as e:
            logger.debug(f"Section error {section} p{page}: {e}"); break
    logger.info(f"[{section}] Done: +{new}")
    return new

def scrape_archive(conn, session, oid, start_year=2006, end_year=2026):
    """Scrape The Hindu daily archive pages - most comprehensive approach."""
    new = 0
    dup = 0
    err = 0
    current = datetime(start_year, 1, 1)
    end = datetime(end_year, 12, 31)

    while current <= end:
        archive_url = f"{BASE}/archive/{current.strftime('%Y/%m/%d')}/"
        try:
            time.sleep(RATE)
            resp = session.get(archive_url, timeout=20, headers=HEADERS)
            if resp.status_code != 200:
                current += timedelta(days=1)
                continue

            soup = BeautifulSoup(resp.text, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "thehindu.com" in href and "/article" in href and href not in links:
                    links.append(href)

            if not links:
                current += timedelta(days=1)
                continue

            for link in links:
                if url_exists(conn, link, oid):
                    dup += 1
                    continue

                d = fetch_extract(session, link)
                if d and insert(conn, oid, link, d["title"], d["body"], d["author"], d["date"]):
                    new += 1
                    if new % 10 == 0:
                        logger.info(f"[archive {current.strftime('%Y-%m')}] +{new} new, {dup} dup, {err} err")
                else:
                    if d is None:
                        err += 1

        except Exception as e:
            logger.debug(f"Archive error {archive_url}: {e}")

        current += timedelta(days=1)

    logger.info(f"[archive] Done: +{new} new, {dup} dup, {err} err")
    return new


def main():
    conn = get_db()
    oid = get_outlet_id(conn)
    session = requests.Session()
    logger.info(f"Starting The Hindu scraper (outlet_id={oid})")

    # Phase 1: RSS feeds (fastest)
    rss = scrape_rss(conn, session, oid)
    logger.info(f"RSS total: +{rss}")

    # Phase 2: Section pages
    sec_total = 0
    for s in SECTIONS:
        sec_total += scrape_section(conn, session, oid, s)
    logger.info(f"Sections total: +{sec_total}")

    # Phase 3: Daily archives (most comprehensive)
    archive_total = scrape_archive(conn, session, oid)

    total = rss + sec_total + archive_total
    cnt = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (oid,)).fetchone()[0]
    logger.info(f"DONE: +{total} new. Total The Hindu articles: {cnt}")
    conn.close()

if __name__ == "__main__":
    main()
