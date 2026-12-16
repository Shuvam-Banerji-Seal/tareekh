"""Optimized Indian political magazines scraper."""
import sqlite3, time, logging, re
import requests, feedparser
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("magazines")
DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

SOURCES = [
    ("Frontline", "frontline", "https://frontline.thehindu.com", ["/politics", "/society", "/economy", "/international"]),
    ("Caravan", "caravan", "https://caravanmagazine.in", ["/politics", "/society", "/reportage"]),
    ("Open Magazine", "open_magazine", "https://openthemagazine.com", ["/politics", "/society", "/india"]),
    ("The Week", "the_week", "https://www.theweek.in", ["/national", "/world", "/business"]),
    ("Outlook", "outlook", "https://www.outlookindia.com", ["/national", "/politics", "/business"]),
    ("Tehelka", "tehelka", "https://tehelka.com", ["/politics", "/investigation"]),
    ("EPW", "epw", "https://www.epw.in", ["/engage"]),
    ("Mainstream Weekly", "mainstream", "https://mainstreamweekly.net", []),
    ("Countercurrents", "countercurrents", "https://countercurrents.org", ["/category/articles"]),
    ("Sabrang India", "sabrang", "https://sabrangindia.in", []),
    ("The Citizen", "the_citizen", "https://thecitizen.in", []),
    ("NewsClick", "newsclick", "https://www.newsclick.in", ["/politics", "/economy"]),
    ("The Logical Indian", "logical_indian", "https://thelogicalindian.com", ["/politics", "/social"]),
    ("Factly", "factly", "https://factly.in", ["/polity", "/data"]),
    ("Youth Ki Awaaz", "youth_ki_awaz", "https://youthkiawaaz.com", ["/politics"]),
    ("Two Circles", "two_circles", "https://twocircles.net", ["/category/news"]),
    ("Ground Report", "ground_report", "https://groundreport.in", ["/category/india"]),
    ("The Probe", "the_probe", "https://theprobe.in", []),
    ("LiveWire", "livewire", "https://www.livelaw.in", ["/category/news"]),
    ("Bar and Bench", "bar_and_bench", "https://www.barandbench.com", ["/news"]),
    ("Article 14", "article_14", "https://www.article-14.com", []),
    ("The Ken", "the_ken", "https://the-ken.com", []),
    ("Boom Live", "boom_live", "https://boomlive.in", ["/fact-check", "/news"]),
    ("Alt News Hindi", "alt_news_hindi", "https://www.altnews.in/hindi", []),
    ("Newslaundry", "newslaundry", "https://www.newslaundry.com", ["/category/media", "/category/politics"]),
    ("The News Minute", "news_minute", "https://www.thenewsminute.com", ["/politics", "/south-india"]),
    ("India Resists", "india_resists", "https://indiaresists.com", []),
    ("The Leaflet", "the_leaflet", "https://www.theleaflet.in", []),
    ("The Wire Science", "wire_science", "https://science.thewire.in", ["/science"]),
    ("Feminism India", "feminism_india", "https://feminisminindia.com", []),
]

def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA synchronous=NORMAL")
    return conn

def get_outlet_id(conn, name, slug, base):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    if row: return row[0]
    try:
        conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?,?,?,?,?)",
                     (name, slug, "digital", "en", base))
        conn.commit()
        return conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()[0]
    except: return None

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

def insert(conn, oid, url, title, body, author, date):
    if url_exists(conn, url, oid): return False
    if not body or len(body) < 500: return False
    try:
        conn.execute("INSERT INTO articles (canonical_url, outlet_id, title, body_text, author, published_date, word_count, source_type, is_complete) VALUES (?,?,?,?,?,?,?,?,1)",
                     (url, oid, title or None, body, author or None, date, len(body.split()), "direct_scrape"))
        conn.commit(); return True
    except: return False

def main():
    conn = get_db(); session = requests.Session()
    total_new = 0
    for name, slug, base, sections in SOURCES:
        oid = get_outlet_id(conn, name, slug, base)
        if not oid: continue
        src_new = 0
        # Try RSS first
        for feed_path in ["/feed", "/rss", "/feed.xml", "/rss.xml"]:
            try:
                feed = feedparser.parse(f"{base}{feed_path}")
                if feed.entries:
                    for entry in feed.entries:
                        link = entry.get("link", "")
                        if not link: continue
                        body = ""
                        if hasattr(entry, "content") and entry.content: body = entry.content[0].get("value", "")
                        elif hasattr(entry, "summary"): body = entry.summary or ""
                        if body: body = BeautifulSoup(body, "lxml").get_text(separator="\n", strip=True)
                        if insert(conn, oid, link, entry.get("title", ""), body, entry.get("author", ""), ""):
                            src_new += 1; total_new += 1
                    break
            except: pass
        # Section pages
        for section in (sections or [""]):
            for page in range(1, 100):
                url = f"{base}{section}/page/{page}"
                try:
                    time.sleep(RATE)
                    resp = session.get(url, timeout=20, headers=HEADERS)
                    if resp.status_code != 200: break
                    soup = BeautifulSoup(resp.text, "lxml")
                    links = []
                    for a in soup.find_all("a", href=True):
                        href = a["href"]
                        if base.split("//")[1] in href and len(href) > len(base) + 10:
                            full = href if href.startswith("http") else f"{base}{href}"
                            if full not in links: links.append(full)
                    if not links: break
                    for link in links:
                        if url_exists(conn, link, oid): continue
                        d = fetch_extract(session, link)
                        if d and insert(conn, oid, link, d["title"], d["body"], d["author"], d["date"]):
                            src_new += 1; total_new += 1
                except: break
        if src_new > 0:
            logger.info(f"{name}: +{src_new}")
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"DONE: +{total_new} new. Total: {total}")
    conn.close()

if __name__ == "__main__": main()
