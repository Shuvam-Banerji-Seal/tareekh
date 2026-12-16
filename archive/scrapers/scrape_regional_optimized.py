"""Optimized regional Indian news scraper."""
import sqlite3, time, logging, re
import requests, feedparser
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("regional")
DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

SOURCES = [
    # (name, slug, base_url, rss_feeds, sections)
    ("Dainik Bhaskar", "dainik_bhaskar", "https://www.bhaskar.com", ["https://www.bhaskar.com/rss"], ["/national", "/state"]),
    ("Amar Ujala", "amar_ujala", "https://www.amarujala.com", ["https://www.amarujala.com/rss"], ["/national", "/uttar-pradesh"]),
    ("Punjab Kesari", "punjab_kesari", "https://www.punjabkesari.in", ["https://www.punjabkesari.in/rss"], ["/national", "/punjab"]),
    ("Navbharat Times", "navbharat_times", "https://navbharattimes.indiatimes.com", [], ["/national", "/india"]),
    ("Aaj Tak", "aaj_tak", "https://www.aajtak.in", ["https://www.aajtak.in/rss"], ["/national", "/india"]),
    ("ABP News", "abp_news", "https://www.abplive.in", ["https://www.abplive.in/rss"], ["/national", "/india"]),
    ("Zee News", "zee_news", "https://zeenews.india.com", ["https://zeenews.india.com/rss"], ["/national", "/india"]),
    ("NDTV Hindi", "ndtv_hindi", "https://ndtv.in", ["https://ndtv.in/rss"], ["/national", "/india"]),
    ("BBC Hindi", "bbc_hindi", "https://www.bbc.com/hindi", [], ["/india"]),
    ("Eenadu", "eenadu", "https://www.eenadu.net", [], ["/national", "/andhra-pradesh"]),
    ("Sakshi", "sakshi", "https://www.sakshi.com", [], ["/national", "/andhra-pradesh"]),
    ("Dinamalar", "dinamalar", "https://www.dinamalar.com", [], ["/national", "/tamilnadu"]),
    ("Daily Thanthi", "daily_thanthi", "https://www.dailythanthi.com", [], ["/national", "/tamilnadu"]),
    ("Prajavani", "prajavani", "https://www.prajavani.net", [], ["/national", "/karnataka"]),
    ("Mathrubhumi", "mathrubhumi", "https://www.mathrubhumi.com", [], ["/national", "/kerala"]),
    ("Gujarat Samachar", "gujarat_samachar", "https://www.gujaratsamachar.com", [], ["/national", "/gujarat"]),
    ("Anandabazar Patrika", "anandabazar", "https://www.anandabazar.com", [], ["/national", "/west-bengal"]),
    ("Sikkim Express", "sikkim_express", "https://www.sikkimexpress.com", [], ["/sikkim"]),
    ("Kashmir Observer", "kashmir_observer", "https://kashmirobserver.net", [], ["/news"]),
    ("Greater Kashmir", "greater_kashmir", "https://greaterkashmir.com", [], ["/news", "/kashmir"]),
    ("Northeast Now", "northeast_now", "https://nenow.in", [], ["/news", "/northeast"]),
    ("The Shillong Times", "shillong_times", "https://theshillongtimes.com", [], ["/news", "/northeast"]),
    ("Assam Tribune", "assam_tribune", "https://assamtribune.com", [], ["/news", "/assam"]),
    ("The Morung Express", "morung_express", "https://morungexpress.com", [], ["/news", "/nagaland"]),
    ("Imphal Free Press", "imphal_free_press", "https://ifp.co.in", [], ["/news", "/manipur"]),
    ("The Sangai Express", "sangai_express", "https://thesangaiexpress.com", [], ["/news", "/manipur"]),
    ("Eastern Panorama", "eastern_panorama", "https://easternpanorama.in", [], ["/northeast"]),
    ("Arunachal Times", "arunachal_times", "https://arunachaltimes.in", [], ["/news", "/arunachal"]),
    ("Meghalaya Guardian", "meghalaya_guardian", "https://meghalayaguardian.com", [], ["/news", "/meghalaya"]),
    ("Nagaland Post", "nagaland_post", "https://nagalandpost.com", [], ["/news", "/nagaland"]),
    ("Mizoram Post", "mizoram_post", "https://mizorampost.com", [], ["/news", "/mizoram"]),
    ("Loksatta", "loksatta", "https://www.loksatta.com", [], ["/national", "/maharashtra"]),
    ("Divya Bhaskar", "divya_bhaskar", "https://www.divyabhaskar.co.in", [], ["/national", "/gujarat"]),
]

def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA synchronous=NORMAL")
    return conn

def get_outlet_id(conn, name, slug, base_url):
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    if row: return row[0]
    try:
        conn.execute("INSERT OR IGNORE INTO outlets (name, slug, type, language, base_url) VALUES (?,?,?,?,?)",
                     (name, slug, "digital", "en", base_url))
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
            if body and len(body) >= 300:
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
    if not body or len(body) < 300: return False  # Lower threshold for regional
    try:
        conn.execute("INSERT INTO articles (canonical_url, outlet_id, title, body_text, author, published_date, word_count, source_type, is_complete) VALUES (?,?,?,?,?,?,?,?,1)",
                     (url, oid, title or None, body, author or None, date, len(body.split()), "direct_scrape"))
        conn.commit(); return True
    except: return False

def main():
    conn = get_db(); session = requests.Session()
    total_new = 0
    for name, slug, base, rss_feeds, sections in SOURCES:
        oid = get_outlet_id(conn, name, slug, base)
        if not oid: continue
        src_new = 0
        # RSS feeds
        for feed_url in rss_feeds:
            try:
                time.sleep(RATE)
                feed = feedparser.parse(feed_url)
                for entry in feed.entries:
                    link = entry.get("link", "")
                    if not link: continue
                    body = ""
                    if hasattr(entry, "content") and entry.content: body = entry.content[0].get("value", "")
                    elif hasattr(entry, "summary"): body = entry.summary or ""
                    if body: body = BeautifulSoup(body, "lxml").get_text(separator="\n", strip=True)
                    title = entry.get("title", "")
                    if insert(conn, oid, link, title, body, "", ""):
                        src_new += 1; total_new += 1
            except: pass
        # Section pages
        for section in sections:
            for page in range(1, 50):
                url = f"{base}{section}?page={page}"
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
