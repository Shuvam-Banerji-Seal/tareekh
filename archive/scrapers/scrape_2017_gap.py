"""Fill 2017 gap - only 796 articles currently."""
import sqlite3, time, logging, re
import requests
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("2017")
DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

SECTIONS = [
    ("https://timesofindia.indiatimes.com", ["/india", "/world", "/business", "/sports", "/opinion"], "toi", "?page={N}"),
    ("https://www.thehindu.com", ["/news/national", "/news/international", "/opinion", "/editorial", "/business"], "the_hindu", ""),
    ("https://indianexpress.com", ["/section/india", "/section/world", "/section/opinion", "/section/politics"], "indian_express", "/page/{N}/"),
    ("https://www.hindustantimes.com", ["/india-news", "/world-news", "/opinion", "/business"], "hindustan_times", "/page-{N}"),
    ("https://thewire.in", ["/politics", "/india", "/world", "/economy"], "the_wire", "/page/{N}"),
    ("https://scroll.in", ["/category/politics", "/category/india", "/category/world"], "scroll", "/page/{N}"),
    ("https://theprint.in", ["/national", "/politics", "/opinion"], "the_print", "/page/{N}"),
    ("https://www.altnews.in", ["/fact-check", "/category/news"], "alt_news", "/page/{N}"),
    ("https://www.firstpost.com", ["/category/india", "/category/world", "/category/politics"], "firstpost", "/page/{N}"),
]

def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA synchronous=NORMAL")
    return conn

def get_outlet_id(conn, slug):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    if row: return row[0]
    return None

def url_exists(conn, url, oid):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?", (url, oid)).fetchone() is not None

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

def insert(conn, oid, url, title, body, author, date):
    if url_exists(conn, url, oid): return False
    if not body or len(body) < 500: return False
    if date and not date.startswith("2017"): return False
    try:
        conn.execute("INSERT INTO articles (canonical_url, outlet_id, title, body_text, author, published_date, word_count, source_type, is_complete) VALUES (?,?,?,?,?,?,?,?,1)",
                     (url, oid, title or None, body, author or None, date, len(body.split()), "direct_scrape"))
        conn.commit(); return True
    except: return False

def main():
    conn = get_db(); session = requests.Session()
    total_new = 0
    for base, sections, slug, page_fmt in SECTIONS:
        oid = get_outlet_id(conn, slug)
        if not oid: continue
        for section in sections:
            sec_new = 0
            for page in range(1, 200):
                url = f"{base}{section}{page_fmt.format(N=page)}" if page_fmt else f"{base}{section}"
                try:
                    time.sleep(RATE)
                    resp = session.get(url, timeout=20, headers=HEADERS)
                    if resp.status_code != 200: break
                    soup = BeautifulSoup(resp.text, "lxml")
                    links = []
                    for a in soup.find_all("a", href=True):
                        href = a["href"]
                        if base.split("//")[1] in href and href not in links:
                            links.append(href)
                    if not links: break
                    for link in links:
                        if url_exists(conn, link, oid): continue
                        d = fetch_extract(session, link)
                        if d and insert(conn, oid, link, d["title"], d["body"], d["author"], d["date"]):
                            sec_new += 1; total_new += 1
                            if sec_new % 10 == 0: logger.info(f"[{section}] p{page}: +{sec_new}")
                    if not page_fmt: break
                except: break
            logger.info(f"{slug}/{section}: +{sec_new}")
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"DONE: +{total_new} new. Total: {total}")
    conn.close()

if __name__ == "__main__": main()
