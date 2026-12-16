"""Scrape 1996-2002 from Wayback Machine using Availability API."""
import sqlite3, time, logging, re
import requests
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("wayback")
DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 3
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

DOMAINS = [
    ("timesofindia.indiatimes.com", "toi"),
    ("thehindu.com", "the_hindu"),
    ("indianexpress.com", "indian_express"),
    ("hindustantimes.com", "hindustan_times"),
    ("ndtv.com", "ndtv"),
    ("rediff.com", "rediff"),
    ("sify.com", "sify"),
    ("deccanherald.com", "deccan_herald"),
    ("telegraphindia.com", "the_telegraph"),
    ("tribuneindia.com", "the_tribune"),
    ("outlookindia.com", "outlook"),
    ("frontline.in", "frontline"),
]

PATHS = ["/news/", "/india/", "/world/", "/politics/", "/opinion/", "/"]

def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA synchronous=NORMAL")
    return conn

def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    if row: return row[0]
    try:
        conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language) VALUES (?,?,?,?)",
                     (slug.replace("_", " ").title(), slug, "print", "en"))
        conn.commit()
        return conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()[0]
    except: return None

def url_exists(conn, url, oid):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?", (url, oid)).fetchone() is not None

def get_wayback_url(session, url, year):
    api = f"https://archive.org/wayback/available?url={url}&timestamp={year}0615"
    try:
        time.sleep(1)
        resp = session.get(api, timeout=20)
        data = resp.json()
        snap = data.get("archived_snapshots", {}).get("closest", {})
        if snap.get("available"):
            return snap.get("url"), snap.get("timestamp")
    except: pass
    return None, None

def fetch_extract(session, url):
    try:
        time.sleep(RATE)
        resp = session.get(url, timeout=40, headers=HEADERS)
        if resp.status_code != 200: return None
        html = resp.text
        try:
            from trafilatura import extract as te
            body = te(html, include_comments=False, include_tables=True, url=url)
            if body and len(body) >= 500:
                from trafilatura.metadata import extract_metadata
                meta = extract_metadata(html, default_url=url)
                return {"body": body, "title": meta.title if meta else "", "author": meta.author if meta else "", "date": meta.date if meta else ""}
        except: pass
        soup = BeautifulSoup(html, "lxml")
        title = ""; author = ""; date = ""
        og = soup.find("meta", property="og:title")
        if og and og.get("content"): title = og["content"]
        for m in soup.find_all("meta"):
            if m.get("name") == "author" and m.get("content"): author = m["content"]
            if m.get("property") == "article:published_time" and m.get("content"): date = m["content"][:10]
        art = soup.find("article") or soup.find("div", class_=re.compile("content|story"))
        body = art.get_text(separator="\n", strip=True) if art else ""
        return {"body": body, "title": title, "author": author, "date": date}
    except: return None

def insert(conn, oid, url, title, body, author, date, year):
    if url_exists(conn, url, oid): return False
    if not body or len(body) < 500: return False
    if not date: date = f"{year}-06-15"
    try:
        conn.execute("INSERT INTO articles (canonical_url, outlet_id, title, body_text, author, published_date, word_count, source_type, is_complete) VALUES (?,?,?,?,?,?,?,?,1)",
                     (url, oid, title or None, body, author or None, date, len(body.split()), "wayback"))
        conn.commit(); return True
    except: return False

def main():
    conn = get_db(); session = requests.Session()
    total_new = 0
    for domain, slug in DOMAINS:
        oid = get_outlet_id(conn, slug)
        if not oid: continue
        dom_new = 0
        for year in range(1996, 2003):
            for path in PATHS:
                url = f"https://{domain}{path}"
                snap_url, ts = get_wayback_url(session, url, year)
                if not snap_url: continue
                if url_exists(conn, url, oid): continue
                d = fetch_extract(session, snap_url)
                if d and insert(conn, oid, url, d["title"], d["body"], d["author"], d["date"], year):
                    dom_new += 1; total_new += 1
                    logger.info(f"[{slug}/{year}] +{dom_new}")
        logger.info(f"{domain}: +{dom_new}")
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"DONE: +{total_new} new. Total: {total}")
    conn.close()

if __name__ == "__main__": main()
