"""Scrape 2021-2025 articles from all major Indian news outlets."""
import sqlite3, time, logging, re, requests
from bs4 import BeautifulSoup
from trafilatura import extract as t_extract

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)
DB = "data/news.db"
RATE = 2
MIN_BODY = 500
HDR = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"}

OUTLETS = {
    "toi": ("https://timesofindia.indiatimes.com", ["/india","/world","/business","/sports","/opinion"], "?page={N}", 300),
    "the_hindu": ("https://www.thehindu.com", ["/news/national/","/news/international/","/opinion/","/editorial/","/business/","/sport/"], "?page={N}", 200),
    "indian_express": ("https://indianexpress.com", ["/section/india/","/section/world/","/section/opinion/","/section/politics/","/section/explained/"], "/page/{N}/", 300),
    "hindustan_times": ("https://www.hindustantimes.com", ["/india-news/","/world-news/","/opinion/","/business/","/sports/"], "?page={N}", 300),
    "economic_times": ("https://economictimes.indiatimes.com", ["/news/economy","/industry","/markets","/news","/opinion"], "?page={N}", 200),
    "moneycontrol": ("https://www.moneycontrol.com", ["/news/business","/news/economy","/news/markets"], "/page/{N}", 200),
    "firstpost": ("https://www.firstpost.com", ["/category/india/","/category/world/","/category/politics/","/category/business/"], "/page/{N}/", 200),
    "the_wire": ("https://thewire.in", ["/politics/","/india/","/world/","/economy/","/science/","/culture/"], "/page/{N}/", 300),
    "scroll": ("https://scroll.in", ["/category/politics/","/category/india/","/category/world/","/category/culture/"], "/page/{N}/", 300),
    "the_print": ("https://theprint.in", ["/national/","/politics/","/opinion/","/explained/","/world/","/economy/"], "/page/{N}/", 200),
    "alt_news": ("https://www.altnews.in", ["/fact-check/","/category/news/"], "/page/{N}/", 200),
    "india_today": ("https://www.indiatoday.in", ["/india/","/world/","/business/","/opinion/"], "?page={N}", 200),
}

def get_oid(conn, slug):
    r = conn.execute("SELECT outlet_id FROM outlets WHERE slug=?", (slug,)).fetchone()
    return r[0] if r else None

def exists(conn, url):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url=?", (url,)).fetchone() is not None

def extract(html, url):
    body = t_extract(html, include_comments=False, include_tables=True, url=url)
    if not body or len(body) < MIN_BODY: return None
    soup = BeautifulSoup(html, "lxml")
    title = None
    og = soup.find("meta", property="og:title")
    if og and og.get("content"): title = og["content"].strip()
    if not title:
        h1 = soup.find("h1")
        if h1: title = h1.get_text(strip=True)
    author = None
    for sel in ["meta[name='author']","meta[property='article:author']",".author_name",".byline"]:
        tag = soup.select_one(sel)
        if tag:
            author = tag.get("content") or tag.get_text(strip=True)
            if author: break
    pub = None
    for sel in ["meta[property='article:published_time']","meta[name='publish-date']","meta[name='date']"]:
        tag = soup.select_one(sel)
        if tag and tag.get("content"): pub = tag["content"][:10]; break
    return {"title": title, "author": author, "body_text": body, "published_date": pub, "word_count": len(body.split())}

def insert(conn, oid, url, d):
    if exists(conn, url): return False
    conn.execute("INSERT INTO articles (canonical_url,outlet_id,title,author,body_text,published_date,word_count,source_type,language,article_type,is_complete) VALUES (?,?,?,?,?,?,?,?,?,?,1)",
        (url, oid, d.get("title"), d.get("author"), d["body_text"], d.get("published_date"), d.get("word_count"), "direct_scrape", "en", "news"))
    conn.commit(); return True

def scrape(conn, slug, base, sections, pag, maxp, sess):
    oid = get_oid(conn, slug)
    if not oid: return 0
    total = 0
    for sec in sections:
        sn = 0
        for p in range(1, maxp+1):
            url = f"{base}{sec}" if p==1 else f"{base}{sec}{pag.format(N=p)}"
            time.sleep(RATE)
            try:
                r = sess.get(url, timeout=15)
                if r.status_code != 200: break
                soup = BeautifulSoup(r.text, "lxml")
                links = []
                for a in soup.find_all("a", href=True):
                    h = a["href"]
                    if h.startswith("/"): h = f"{base}{h}"
                    if base in h and h not in links and len(h) > len(base)+10: links.append(h)
                if not links: break
                old = 0
                for link in links[:50]:
                    if exists(conn, link): old += 1; continue
                    time.sleep(RATE)
                    try:
                        r2 = sess.get(link, timeout=15)
                        if r2.status_code != 200: continue
                        d = extract(r2.text, link)
                        if not d: continue
                        pub = d.get("published_date","")
                        if pub and pub[:4] in ("2021","2022","2023","2024","2025"):
                            if insert(conn, oid, link, d): total += 1; sn += 1
                    except: pass
                if old > len(links)*0.8: break
            except: break
        logger.info(f"[{slug}] {sec}: +{sn}")
    return total

def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA synchronous=NORMAL")
    sess = requests.Session(); sess.headers.update(HDR)
    t0 = time.time(); gt = 0
    for slug, (base, secs, pag, maxp) in OUTLETS.items():
        logger.info(f"=== {slug} ===")
        n = scrape(conn, slug, base, secs, pag, maxp, sess)
        gt += n; logger.info(f"[{slug}] total: +{n}")
    logger.info(f"\nDONE in {time.time()-t0:.0f}s, total: +{gt}")
    conn.close()

if __name__ == "__main__":
    main()
