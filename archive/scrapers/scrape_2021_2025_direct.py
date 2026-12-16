"""Scrape 2021-2025 articles directly from outlet section pages."""
import sqlite3, time, logging, re
import requests
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("2021_2025")
DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

# (base_url, section_path, pagination_param, link_pattern)
OUTLETS = [
    ("https://timesofindia.indiatimes.com", "/india", "?page={N}", r"timesofindia.*\.cms"),
    ("https://timesofindia.indiatimes.com", "/world", "?page={N}", r"timesofindia.*\.cms"),
    ("https://timesofindia.indiatimes.com", "/business", "?page={N}", r"timesofindia.*\.cms"),
    ("https://timesofindia.indiatimes.com", "/sports", "?page={N}", r"timesofindia.*\.cms"),
    ("https://timesofindia.indiatimes.com", "/opinion", "?page={N}", r"timesofindia.*\.cms"),
    ("https://www.thehindu.com", "/news/national/", "", r"thehindu\.com.*article"),
    ("https://www.thehindu.com", "/news/international/", "", r"thehindu\.com.*article"),
    ("https://www.thehindu.com", "/opinion/", "", r"thehindu\.com.*article"),
    ("https://www.thehindu.com", "/business/", "", r"thehindu\.com.*article"),
    ("https://indianexpress.com", "/section/india/", "/page/{N}/", r"indianexpress\.com/article"),
    ("https://indianexpress.com", "/section/world/", "/page/{N}/", r"indianexpress\.com/article"),
    ("https://indianexpress.com", "/section/opinion/", "/page/{N}/", r"indianexpress\.com/article"),
    ("https://indianexpress.com", "/section/politics/", "/page/{N}/", r"indianexpress\.com/article"),
    ("https://www.hindustantimes.com", "/india-news", "/page-{N}", r"hindustantimes\.com.*story"),
    ("https://www.hindustantimes.com", "/world-news", "/page-{N}", r"hindustantimes\.com.*story"),
    ("https://www.hindustantimes.com", "/opinion", "/page-{N}", r"hindustantimes\.com.*story"),
    ("https://www.hindustantimes.com", "/business", "/page-{N}", r"hindustantimes\.com.*story"),
    ("https://thewire.in", "/politics", "/page/{N}", r"thewire\.in/\d"),
    ("https://thewire.in", "/india", "/page/{N}", r"thewire\.in/\d"),
    ("https://thewire.in", "/world", "/page/{N}", r"thewire\.in/\d"),
    ("https://thewire.in", "/economy", "/page/{N}", r"thewire\.in/\d"),
    ("https://scroll.in", "/category/politics", "/page/{N}", r"scroll\.in/article"),
    ("https://scroll.in", "/category/india", "/page/{N}", r"scroll\.in/article"),
    ("https://scroll.in", "/category/world", "/page/{N}", r"scroll\.in/article"),
    ("https://www.altnews.in", "/fact-check", "/page/{N}", r"altnews\.in/"),
    ("https://www.altnews.in", "/category/news", "/page/{N}", r"altnews\.in/"),
    ("https://theprint.in", "/politics", "/page/{N}", r"theprint\.in/"),
    ("https://theprint.in", "/national", "/page/{N}", r"theprint\.in/"),
    ("https://theprint.in", "/opinion", "/page/{N}", r"theprint\.in/"),
    ("https://www.firstpost.com", "/category/india", "/page/{N}", r"firstpost\.com/"),
    ("https://www.firstpost.com", "/category/world", "/page/{N}", r"firstpost\.com/"),
    ("https://www.firstpost.com", "/category/politics", "/page/{N}", r"firstpost\.com/"),
]

def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA synchronous=NORMAL")
    return conn

def get_outlet_id(conn, base_url):
    domain = base_url.replace("https://", "").replace("http://", "").replace("www.", "")
    slug_map = {
        "timesofindia.indiatimes.com": "toi",
        "thehindu.com": "the_hindu",
        "indianexpress.com": "indian_express",
        "hindustantimes.com": "hindustan_times",
        "thewire.in": "the_wire",
        "scroll.in": "scroll",
        "altnews.in": "alt_news",
        "theprint.in": "the_print",
        "firstpost.com": "firstpost",
    }
    slug = slug_map.get(domain)
    if slug:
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
    if not date or not re.match(r"202[1-5]", date): return False
    try:
        conn.execute("INSERT INTO articles (canonical_url, outlet_id, title, body_text, author, published_date, word_count, source_type, is_complete) VALUES (?,?,?,?,?,?,?,?,1)",
                     (url, oid, title or None, body, author or None, date, len(body.split()), "direct_scrape"))
        conn.commit(); return True
    except: return False

def main():
    conn = get_db(); session = requests.Session()
    total_new = 0
    for base, section, page_fmt, link_pat in OUTLETS:
        oid = get_outlet_id(conn, base)
        if not oid: continue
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
                    if re.search(link_pat, href):
                        full = href if href.startswith("http") else f"{base}{href}"
                        if full not in links: links.append(full)
                if not links: break
                for link in links:
                    if url_exists(conn, link, oid): continue
                    d = fetch_extract(session, link)
                    if d and insert(conn, oid, link, d["title"], d["body"], d["author"], d["date"]):
                        sec_new += 1; total_new += 1
                        if sec_new % 10 == 0: logger.info(f"[{section}] p{page}: +{sec_new}")
                if not page_fmt: break  # No pagination
            except Exception as e: logger.debug(f"Error {section} p{page}: {e}"); break
        logger.info(f"{base}{section}: +{sec_new}")
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"DONE: +{total_new} new. Total articles: {total}")
    conn.close()

if __name__ == "__main__": main()
