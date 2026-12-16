"""Scrape 2021-2025 articles via RSS feeds."""
import sqlite3, time, logging, re
import requests, feedparser
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("rss_2021")
DB = "/home/shuvam/codes/indian_news/data/news.db"
RATE = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

FEEDS = [
    ("the_wire", "https://thewire.in/feed"),
    ("the_wire", "https://thewire.in/politics/feed"),
    ("the_wire", "https://thewire.in/india/feed"),
    ("the_wire", "https://thewire.in/world/feed"),
    ("the_wire", "https://thewire.in/economy/feed"),
    ("scroll", "https://scroll.in/feed"),
    ("scroll", "https://scroll.in/category/politics/feed"),
    ("scroll", "https://scroll.in/category/india/feed"),
    ("the_print", "https://theprint.in/feed"),
    ("the_print", "https://theprint.in/politics/feed"),
    ("the_print", "https://theprint.in/national/feed"),
    ("alt_news", "https://www.altnews.in/feed/"),
    ("ndtv", "https://feeds.feedburner.com/ndtvnews-top-stories"),
    ("ndtv", "https://feeds.feedburner.com/ndtvnews-latest"),
    ("ndtv", "https://feeds.feedburner.com/ndtvnews-india-news"),
    ("ndtv", "https://feeds.feedburner.com/ndtvnews-world-news"),
    ("the_hindu", "https://www.thehindu.com/feeder/default.rss"),
    ("the_hindu", "https://www.thehindu.com/news/feeder/default.rss"),
    ("the_hindu", "https://www.thehindu.com/opinion/feeder/default.rss"),
    ("indian_express", "https://indianexpress.com/feed/"),
    ("indian_express", "https://indianexpress.com/section/india/feed/"),
    ("indian_express", "https://indianexpress.com/section/world/feed/"),
    ("hindustan_times", "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml"),
    ("hindustan_times", "https://www.hindustantimes.com/feeds/rss/world-news/rssfeed.xml"),
    ("times_of_india", "https://timesofindia.indiatimes.com/rssfeedstopstories.cms"),
    ("firstpost", "https://www.firstpost.com/feed"),
    ("india_today", "https://www.indiatoday.in/rss/home"),
    ("frontline", "https://frontline.in/feed/"),
    ("newslaundry", "https://www.newslaundry.com/feed"),
    ("caravan", "https://caravanmagazine.in/feed"),
    ("boom_live", "https://boomlive.in/feed"),
    ("the_logical_indian", "https://thelogicalindian.com/feed"),
    ("newsclick", "https://www.newsclick.in/feed"),
    ("the_citizen", "https://thecitizen.in/feed"),
    ("countercurrents", "https://countercurrents.org/feed"),
    ("sabrang", "https://sabrangindia.in/feed"),
    ("youth_ki_awaz", "https://youthkiawaaz.com/feed"),
    ("two_circles", "https://twocircles.net/feed"),
    ("ground_report", "https://groundreport.in/feed"),
    ("the_probe", "https://theprobe.in/feed"),
    ("economic_times", "https://economictimes.indiatimes.com/rssfeedstopstories.cms"),
    ("moneycontrol", "https://www.moneycontrol.com/rss/latestnews.xml"),
    ("livemint", "https://www.livemint.com/rss/news"),
]

def get_db():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA synchronous=NORMAL")
    return conn

def get_outlet_ids(conn):
    rows = conn.execute("SELECT slug, outlet_id FROM outlets").fetchall()
    return {slug: oid for slug, oid in rows}

def url_exists(conn, url, oid):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?", (url, oid)).fetchone() is not None

def try_parse_date(val):
    if not val: return None
    try:
        if hasattr(val, "tm_year"): return f"{val.tm_year}-{val.tm_mon:02d}-{val.tm_mday:02d}"
    except: pass
    try:
        import datetime as dt
        d = dt.datetime(*val[:6]); return d.strftime("%Y-%m-%d")
    except: pass
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(val))
    return m.group(0) if m else None

def fetch_and_extract(session, url):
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
    if date and not re.match(r"202[1-5]", date): return False
    try:
        conn.execute("INSERT INTO articles (canonical_url, outlet_id, title, body_text, author, published_date, word_count, source_type, is_complete) VALUES (?,?,?,?,?,?,?,?,1)",
                     (url, oid, title or None, body, author or None, date, len(body.split()), "rss"))
        conn.commit(); return True
    except: return False

def main():
    conn = get_db(); session = requests.Session()
    outlet_ids = get_outlet_ids(conn)
    total_new = 0
    for slug, feed_url in FEEDS:
        oid = outlet_ids.get(slug)
        if not oid: continue
        try:
            time.sleep(RATE)
            feed = feedparser.parse(feed_url)
            new = 0
            for entry in feed.entries:
                link = entry.get("link", "")
                if not link: continue
                # Check RSS content first
                body = ""
                if hasattr(entry, "content") and entry.content:
                    body = entry.content[0].get("value", "")
                elif hasattr(entry, "summary"):
                    body = entry.summary or ""
                if body:
                    body = BeautifulSoup(body, "lxml").get_text(separator="\n", strip=True)
                date = try_parse_date(entry.get("published_parsed") or entry.get("updated_parsed"))
                if body and len(body) >= 500 and date and re.match(r"202[1-5]", date):
                    if insert(conn, oid, link, entry.get("title", ""), body, entry.get("author", ""), date):
                        new += 1; total_new += 1
                else:
                    # Fetch the URL for full content
                    d = fetch_and_extract(session, link)
                    if d and insert(conn, oid, link, d["title"], d["body"], d["author"], d["date"]):
                        new += 1; total_new += 1
            if new > 0:
                logger.info(f"{slug} {feed_url.split('/')[-1]}: +{new}")
        except Exception as e:
            logger.debug(f"RSS error {feed_url}: {e}")
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info(f"DONE: +{total_new} new. Total: {total}")
    conn.close()

if __name__ == "__main__": main()
