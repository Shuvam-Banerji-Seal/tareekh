"""Optimized Hindustan Times scraper."""
import sqlite3, time, logging, re
from datetime import datetime
import requests, feedparser
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("ht")
DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
BASE = "https://www.hindustantimes.com"

RSS_FEEDS = [
    f"{BASE}/feeds/rss/india-news/rssfeed.xml",
    f"{BASE}/feeds/rss/world-news/rssfeed.xml",
    f"{BASE}/feeds/rss/business/rssfeed.xml",
    f"{BASE}/feeds/rss/sports/rssfeed.xml",
    f"{BASE}/feeds/rss/opinion/rssfeed.xml",
    f"{BASE}/feeds/rss/science/rssfeed.xml",
    f"{BASE}/feeds/rss/education/rssfeed.xml",
    f"{BASE}/feeds/rss/entertainment/rssfeed.xml",
    f"{BASE}/feeds/rss/trending/rssfeed.xml",
]

SECTIONS = ["india-news", "world-news", "business", "sports", "opinion", "science", "education", "entertainment", "trending", "cities"]

def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA synchronous=NORMAL")
    return conn

def get_outlet_id(conn):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug='hindustan_times'").fetchone()
    if row: return row[0]
    conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language, city, base_url) VALUES (?,?,?,?,?,?)",
                 ("Hindustan Times", "hindustan_times", "print", "en", "Delhi", BASE))
    conn.commit()
    return conn.execute("SELECT outlet_id FROM outlets WHERE slug='hindustan_times'").fetchone()[0]

def url_exists(conn, url, oid):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?", (url, oid)).fetchone() is not None

def try_parse_date(val):
    if not val: return None
    try:
        if hasattr(val, "tm_year"): return f"{val.tm_year}-{val.tm_mon:02d}-{val.tm_mday:02d}"
    except: pass
    try: dt = datetime(*val[:6]); return dt.strftime("%Y-%m-%d")
    except: pass
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(val))
    return m.group(0) if m else None

def fetch_extract(session, url):
    try:
        time.sleep(RATE)
        resp = session.get(url, timeout=30, headers=HEADERS)
        if resp.status_code != 200: return None
        html = resp.text
        try:
            from trafilatura import extract as te
            from trafilatura.metadata import extract_metadata
            body = te(html, include_comments=False, include_tables=True, url=url)
            meta = extract_metadata(html, default_url=url)
            return {"body": body or "", "title": meta.title if meta else "", "author": meta.author if meta else "", "date": meta.date if meta else ""}
        except ImportError: pass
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
        logger.debug(f"Fetch error {url}: {e}"); return None

def insert(conn, oid, url, title, body, author, date):
    if url_exists(conn, url, oid): return False
    if not body or len(body) < 500: return False
    try:
        conn.execute("INSERT INTO articles (canonical_url, outlet_id, title, body_text, author, published_date, word_count, source_type, is_complete) VALUES (?,?,?,?,?,?,?,?,1)",
                     (url, oid, title or None, body, author or None, date, len(body.split()), "direct_scrape"))
        conn.commit(); return True
    except: return False

def scrape_rss(conn, session, oid):
    total = 0
    for feed_url in RSS_FEEDS:
        try:
            time.sleep(RATE)
            feed = feedparser.parse(feed_url)
            new = 0
            for entry in feed.entries:
                body = ""
                if hasattr(entry, "content") and entry.content: body = entry.content[0].get("value", "")
                elif hasattr(entry, "summary"): body = entry.summary or ""
                if body: body = BeautifulSoup(body, "lxml").get_text(separator="\n", strip=True)
                link = entry.get("link", "")
                if not link: continue
                if insert(conn, oid, link, entry.get("title", ""), body, entry.get("author", ""),
                         try_parse_date(entry.get("published_parsed") or entry.get("updated_parsed"))):
                    new += 1; total += 1
            logger.info(f"RSS {feed_url.split('/')[-1].replace('.xml','')}: +{new}")
        except Exception as e: logger.debug(f"RSS error: {e}")
    return total

def scrape_section(conn, session, oid, section, max_page=300):
    new = 0
    for page in range(1, max_page + 1):
        url = f"{BASE}/{section}/page-{page}"
        try:
            time.sleep(RATE)
            resp = session.get(url, timeout=20, headers=HEADERS)
            if resp.status_code != 200: break
            soup = BeautifulSoup(resp.text, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "hindustantimes.com" in href and "/story-" in href and href not in links:
                    links.append(href)
            if not links: break
            for link in links:
                if url_exists(conn, link, oid): continue
                d = fetch_extract(session, link)
                if d and insert(conn, oid, link, d["title"], d["body"], d["author"], d["date"]):
                    new += 1
                    if new % 10 == 0: logger.info(f"[{section}] p{page}: +{new}")
        except Exception as e: logger.debug(f"Section error {section} p{page}: {e}"); break
    logger.info(f"[{section}] Done: +{new}")
    return new

def main():
    conn = get_db(); oid = get_outlet_id(conn); session = requests.Session()
    logger.info(f"Starting HT scraper (outlet_id={oid})")
    rss = scrape_rss(conn, session, oid)
    logger.info(f"RSS total: +{rss}")
    total = rss
    for s in SECTIONS: total += scrape_section(conn, session, oid, s)
    cnt = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (oid,)).fetchone()[0]
    logger.info(f"DONE: +{total} new. Total HT articles: {cnt}")
    conn.close()

if __name__ == "__main__": main()
