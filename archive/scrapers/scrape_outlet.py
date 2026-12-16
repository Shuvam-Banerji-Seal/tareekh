#!/usr/bin/env python3
"""Generic outlet scraper with deep crawling. Usage: python3 scrape_outlet.py <outlet_id> <start_year> <end_year>"""

import sqlite3, time, logging, hashlib, re, json, sys, feedparser
from collections import deque
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
import trafilatura

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
RATE = 2.0

OUTLETS = {
    1:  {"name": "toi", "base": "https://timesofindia.indiatimes.com", "sections": ["/india","/world","/business","/sports","/opinion","/city"]},
    2:  {"name": "the_hindu", "base": "https://www.thehindu.com", "sections": ["/news","/opinion","/international","/business","/sport","/sci-tech"]},
    3:  {"name": "indian_express", "base": "https://indianexpress.com", "sections": ["/section/india","/section/politics","/section/explained","/opinion","/section/business","/section/sports"]},
    4:  {"name": "hindustan_times", "base": "https://www.hindustantimes.com", "sections": ["/india-news","/world-news","/opinion","/business","/sports","/education"]},
    5:  {"name": "economic_times", "base": "https://economictimes.indiatimes.com", "sections": ["/economy","/industry","/markets","/news","/opinion"]},
    7:  {"name": "the_telegraph", "base": "https://www.telegraphindia.com", "sections": ["/india","/world","/business","/sports","/opinion"]},
    13: {"name": "the_wire", "base": "https://thewire.in", "sections": ["/politics","/india","/world","/science","/economy","/culture"]},
    14: {"name": "scroll", "base": "https://scroll.in", "sections": ["/topic/politics","/topic/india","/topic/world","/topic/business","/topic/sport"]},
    15: {"name": "the_print", "base": "https://theprint.in", "sections": ["/india","/politics","/economy","/opinion","/world"]},
    16: {"name": "alt_news", "base": "https://www.altnews.in", "sections": ["/archive"]},
    19: {"name": "moneycontrol", "base": "https://www.moneycontrol.com", "sections": ["/news/business","/news/economy","/news/markets","/news/companies"]},
    20: {"name": "firstpost", "base": "https://www.firstpost.com", "sections": ["/india","/world","/business","/sports","/science"]},
    21: {"name": "the_quint", "base": "https://www.thequint.com", "sections": ["/news","/politics","/opinion","/business","/technology"]},
    22: {"name": "livemint", "base": "https://www.livemint.com", "sections": ["/news","/opinion","/politics","/companies","/markets"]},
    24: {"name": "inshorts", "base": "https://www.inshorts.com", "sections": ["/news","/national","/business","/sports","/technology"]},
    31: {"name": "ndtv", "base": "https://www.ndtv.com", "sections": ["/india-news","/world-news","/business","/science","/sports","/opinion"]},
}

def compute_hash(text):
    return hashlib.sha256(re.sub(r"\s+", " ", text.strip().lower()).encode()).hexdigest()

def exists(conn, url, oid):
    return conn.execute("SELECT 1 FROM articles WHERE canonical_url=? AND outlet_id=?",(url,oid)).fetchone() is not None

def hash_exists(conn, h):
    return conn.execute("SELECT 1 FROM articles WHERE content_hash=?",(h,)).fetchone() is not None

def insert(conn, art, oid):
    url = art["canonical_url"]
    if exists(conn, url, oid): return None
    body = art.get("body_text","")
    if not body or len(body) < 100: return None
    ch = compute_hash(body)
    if hash_exists(conn, ch): return None
    wc = len(body.split())
    now = datetime.now(timezone.utc).isoformat()
    try:
        cur = conn.execute("""INSERT INTO articles
            (canonical_url,content_hash,outlet_id,published_date,published_date_precision,
             title,author,section,article_type,body_text,source_type,collection_date,
             language,word_count,is_complete)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (url,ch,oid,art.get("published_date"),"day",art.get("title"),art.get("author"),
             art.get("section"),art.get("article_type","news"),body,"direct_scrape",now,
             art.get("language","en"),wc,1))
        conn.commit()
        return cur.lastrowid
    except sqlite3.IntegrityError:
        return None

def fetch_page(session, url):
    for attempt in range(2):
        try:
            r = session.get(url, timeout=30)
            if r.status_code == 200: return r
            if r.status_code in (403,404,410): return None
        except: time.sleep(2**attempt)
    return None

def extract(html, url):
    result = {}
    meta = trafilatura.extract(html, output_format="json", url=url, include_comments=False, include_tables=True, include_links=False)
    if meta:
        try:
            m = json.loads(meta)
            result["title"]=m.get("title"); result["author"]=m.get("author")
            result["published_date"]=m.get("date"); result["body_text"]=m.get("text")
        except: pass
    if not result.get("body_text"):
        result["body_text"] = trafilatura.extract(html, include_comments=False, include_tables=True, include_links=False, url=url)
    if not result.get("body_text") or len(result["body_text"]) < 100: return None
    soup = BeautifulSoup(html, "lxml")
    if not result.get("title"):
        og = soup.find("meta", property="og:title")
        result["title"] = og["content"].strip() if og and og.get("content") else (soup.find("h1").get_text(strip=True) if soup.find("h1") else None)
    if not result.get("author"):
        for n in ["author","article:author"]:
            m = soup.find("meta", attrs={"name":n}) or soup.find("meta", property=n)
            if m and m.get("content"): result["author"]=m["content"].strip(); break
    if not result.get("published_date"):
        for n in ["article:published_time","datePublished"]:
            m = soup.find("meta", property=n) or soup.find("meta", attrs={"name":n})
            if m and m.get("content"): result["published_date"]=m["content"][:10]; break
    result["article_type"] = "opinion" if "/opinion" in url or "/editorial" in url else "news"
    return result

def extract_links(html, base_url, base_domain):
    soup = BeautifulSoup(html, "lxml")
    links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href.startswith("http"): href = urljoin(base_url, href)
        if base_domain in href and re.search(r'/\d{4,}', href):
            href = href.split("?")[0].split("#")[0]
            links.add(href)
    return links

def get_year(d):
    if not d: return None
    try: return int(d[:4])
    except: return None

def main():
    oid = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    sy = int(sys.argv[2]) if len(sys.argv) > 2 else 2000
    ey = int(sys.argv[3]) if len(sys.argv) > 3 else 2025
    max_arts = int(sys.argv[4]) if len(sys.argv) > 4 else 20000

    info = OUTLETS.get(oid)
    if not info:
        print(f"Unknown outlet ID: {oid}. Available: {list(OUTLETS.keys())}")
        return

    logger.info(f"Scraping {info['name']} (id={oid}) for {sy}-{ey}")

    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    session = requests.Session(); session.headers.update(HEADERS)
    base = info["base"]
    domain = base.replace("https://","").replace("http://","")

    cur = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?",(oid,)).fetchone()[0]
    logger.info(f"Current articles: {cur}")

    # Collect seeds
    seeds = set()
    for section in info["sections"]:
        url = f"{base}{section}"
        time.sleep(RATE)
        r = fetch_page(session, url)
        if r:
            links = extract_links(r.text, url, domain)
            seeds.update(links)
            logger.info(f"  Seed {section}: {len(links)} links")

    # RSS feeds
    rss_urls = [f"{base}/rssfeedstopstories.cms", f"{base}/feed", f"{base}/rss"]
    for rss in rss_urls:
        time.sleep(RATE)
        try:
            r = fetch_page(session, rss)
            if r:
                d = feedparser.parse(r.text)
                for e in d.entries:
                    l = e.get("link","")
                    if l and domain in l: seeds.add(l.split("?")[0])
        except: pass

    logger.info(f"Total seeds: {len(seeds)}")

    # BFS
    queue = deque(seeds)
    visited = set(seeds)
    new=dup=err=oor=0

    while queue and new < max_arts:
        url = queue.popleft()
        if exists(conn, url, oid): dup+=1; continue

        time.sleep(RATE)
        r = fetch_page(session, url)
        if not r: err+=1; continue

        # Discover more links
        for link in extract_links(r.text, url, domain):
            if link not in visited:
                visited.add(link); queue.append(link)

        art = extract(r.text, url)
        if not art: err+=1; continue

        year = get_year(art.get("published_date"))
        if year and (year < sy or year > ey): oor+=1; continue

        art["canonical_url"] = url
        aid = insert(conn, art, oid)
        if aid:
            new+=1
            logger.info(f"[{new}] {year or '?'} | {art.get('title','')[:70]}")
        else:
            dup+=1

        if (new+dup+err) % 50 == 0:
            logger.info(f"Progress: new={new} dup={dup} err={err} queue={len(queue)}")

    final = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?",(oid,)).fetchone()[0]
    logger.info(f"\nDONE: new={new} dup={dup} err={err} oor={oor} total={final}")
    conn.close()

if __name__ == "__main__":
    main()
