"""1998 Indian news scraper via Wayback Machine CDX API - resilient version.

Carefully spaced queries to avoid CDX rate limiting.
"""
import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import re
import json
import sqlite3
import logging
import random
from datetime import datetime
from urllib.parse import urlparse
from db_queue import enqueue_to_shard, compute_quality

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("scrape_1998_massive.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 2
FETCH_DELAY = 4
CDX_DELAY = 18  # Much longer delay between CDX queries
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
MIN_BODY_LEN = 100
DB_PATH = '/home/shuvam/codes/indian_news/data/news.db'
CDX_API = "http://web.archive.org/cdx/search/cdx"
MAX_RETRIES = 3

DOMAIN_SLUGS = {
    "timesofindia.indiatimes.com": "toi",
    "www.thehindu.com": "the_hindu",
    "thehindu.com": "the_hindu",
    "indianexpress.com": "indian_express",
    "www.indianexpress.com": "indian_express",
    "www.hindustantimes.com": "hindustan_times",
    "hindustantimes.com": "hindustan_times",
    "ndtv.com": "ndtv",
    "www.ndtv.com": "ndtv",
    "rediff.com": "rediff",
    "www.rediff.com": "rediff",
    "www.outlookindia.com": "outlook",
    "outlookindia.com": "outlook",
    "indiatoday.in": "india_today",
    "www.indiatoday.in": "india_today",
    "indiatoday.intoday.in": "india_today",
    "www.deccanherald.com": "deccan_herald",
    "deccanherald.com": "deccan_herald",
    "www.tribuneindia.com": "the_tribune",
    "tribuneindia.com": "the_tribune",
    "www.thestatesman.net": "the_statesman",
    "thestatesman.net": "the_statesman",
    "telegraphindia.com": "the_telegraph",
    "www.telegraphindia.com": "the_telegraph",
    "economictimes.indiatimes.com": "economic_times",
    "www.moneycontrol.com": "moneycontrol",
    "www.dnaindia.com": "dna",
    "dnaindia.com": "dna",
    "www.dailypioneer.com": "the_pioneer",
    "dailypioneer.com": "the_pioneer",
    "sify.com": "sify",
    "www.sify.com": "sify",
    "tehelka.com": "tehelka",
    "www.tehelka.com": "tehelka",
}

# Month-by-month queries for domains that need it
CDX_QUERIES = [
    # Rediff - month by month
    ("www.rediff.com", "/news/1998/jan/", 300),
    ("www.rediff.com", "/news/1998/feb/", 300),
    ("www.rediff.com", "/news/1998/mar/", 300),
    ("www.rediff.com", "/news/1998/apr/", 300),
    ("www.rediff.com", "/news/1998/may/", 300),
    ("www.rediff.com", "/news/1998/jun/", 300),
    ("www.rediff.com", "/news/1998/jul/", 300),
    ("www.rediff.com", "/news/1998/aug/", 300),
    ("www.rediff.com", "/news/1998/sep/", 300),
    ("www.rediff.com", "/news/1998/oct/", 300),
    ("www.rediff.com", "/news/1998/nov/", 300),
    ("www.rediff.com", "/news/1998/dec/", 300),
    # Deccan Herald
    ("www.deccanherald.com", "/deccanherald/", 300),
    # The Hindu
    ("www.thehindu.com", "/hindu/", 300),
    # Indian Express
    ("indianexpress.com", "/ie/daily/", 300),
    ("www.indianexpress.com", "/ie/daily/", 300),
    # Hindustan Times
    ("www.hindustantimes.com", "/HT/", 300),
    # Outlook India
    ("www.outlookindia.com", "/articles/", 300),
    ("www.outlookindia.com", "/full/", 300),
    # Tribune India
    ("www.tribuneindia.com", "/1998/", 300),
    # The Statesman
    ("www.thestatesman.net", "/", 200),
    # Telegraph India
    ("www.telegraphindia.com", "/101998/", 300),
    ("telegraphindia.com", "/101998/", 300),
    ("www.telegraphindia.com", "/11998/", 300),
    # Economic Times
    ("economictimes.indiatimes.com", "/articleshow/", 300),
    # NDTV
    ("www.ndtv.com", "/ndtv/", 300),
    # DNA India
    ("www.dnaindia.com", "/news/", 200),
    # Daily Pioneer
    ("www.dailypioneer.com", "/", 200),
    # Sify
    ("sify.com", "/news/", 300),
    # India Today
    ("indiatoday.intoday.in", "/", 200),
    # TOI
    ("timesofindia.indiatimes.com", "/articleshow/", 300),
    # Moneycontrol
    ("www.moneycontrol.com", "/news/", 200),
]


def get_existing_urls():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    rows = conn.execute(
        "SELECT canonical_url FROM articles WHERE published_date LIKE '1998%'"
    ).fetchall()
    conn.close()
    urls = set()
    for (url,) in rows:
        if url:
            urls.add(url)
            urls.add(url.replace("http://", "https://"))
            urls.add(url.replace("https://", "http://"))
    return urls


def query_cdx(domain, section="", limit=300):
    url_pattern = f"{domain}{section}*"
    params = {
        "url": url_pattern,
        "output": "json",
        "from": "19980101",
        "to": "19981231",
        "filter": "statuscode:200",
        "limit": limit,
        "collapse": "urlkey",
    }
    for attempt in range(MAX_RETRIES):
        try:
            resp = requests.get(CDX_API, params=params, timeout=180, headers=HEADERS)
            if resp.status_code == 200 and resp.text.strip():
                data = resp.json()
                if not data or len(data) < 2:
                    return []
                # Header: [urlkey, timestamp, original, mimetype, statuscode, digest, length]
                results = []
                for row in data[1:]:
                    if len(row) >= 4:
                        urlkey, ts, orig, mime = row[0], row[1], row[2], row[3]
                        if "text/html" in mime or mime == "-":
                            skip_exts = ('.jpg','.jpeg','.png','.gif','.css','.js','.ico',
                                         '.xml','.json','.pdf','.zip','.gz','.mp3','.mp4')
                            if any(orig.lower().endswith(ext) for ext in skip_exts):
                                continue
                            p = urlparse(orig).path
                            if p in ('','/','/index.html','/index.htm','/index.php'):
                                continue
                            results.append((ts, orig))
                return results
            elif resp.status_code in (504, 429):
                wait = (attempt + 1) * 60 + random.randint(20, 40)
                logger.warning(f"CDX {resp.status_code} for {url_pattern}, waiting {wait}s")
                time.sleep(wait)
            else:
                logger.warning(f"CDX {resp.status_code} for {url_pattern}")
                return []
        except requests.exceptions.ConnectionError:
            wait = (attempt + 1) * 90 + random.randint(20, 40)
            logger.warning(f"CDX connection error for {url_pattern}, waiting {wait}s")
            time.sleep(wait)
        except Exception as e:
            logger.error(f"CDX error: {e}")
            time.sleep(60)
    return []


def fetch_and_extract(session, original_url, timestamp):
    wb_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
    try:
        resp = session.get(wb_url, timeout=60, headers=HEADERS)
        if resp.status_code != 200:
            return None
        html = resp.text
        if len(html) < 500:
            return None

        try:
            from trafilatura import extract as te
            from trafilatura.metadata import extract_metadata
            body = te(html, include_comments=False, include_tables=True, url=original_url)
            if body and len(body) >= MIN_BODY_LEN:
                meta = extract_metadata(html, default_url=original_url)
                return {"body": body, "title": meta.title if meta and meta.title else "",
                        "author": meta.author if meta and meta.author else "",
                        "date": meta.date if meta and meta.date else ""}
        except Exception:
            pass

        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "lxml")
        for div in soup.find_all("div", id=re.compile("wm-|__")):
            div.decompose()
        for s in soup.find_all("script"):
            s.decompose()

        title = ""
        author = ""
        date = ""
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"]
        elif soup.title:
            title = soup.title.string or ""
        for m in soup.find_all("meta"):
            if m.get("name") == "author" and m.get("content"):
                author = m["content"]
            if m.get("property") == "article:published_time" and m.get("content"):
                date = m["content"][:10]
            if m.get("name") == "date" and m.get("content"):
                date = m["content"][:10]

        body = ""
        for sel in ["article", "div.story-content", "div.article-content",
                    "div.content", "div.story", "div.news-content",
                    "div.article-body", "div.main-content", "td.content"]:
            if "." in sel:
                tag, cls = sel.split(".", 1)
                art = soup.find(tag, class_=re.compile(cls, re.I))
            else:
                art = soup.find(sel)
            if art:
                body = art.get_text(separator="\n", strip=True)
                if len(body) >= MIN_BODY_LEN:
                    break
        if len(body) < MIN_BODY_LEN:
            ps = soup.find_all("p")
            body = "\n".join(p.get_text(strip=True) for p in ps if len(p.get_text(strip=True)) > 30)
        if len(body) < MIN_BODY_LEN:
            for td in soup.find_all("td"):
                t = td.get_text(separator="\n", strip=True)
                if len(t) > len(body):
                    body = t
        if len(body) < MIN_BODY_LEN:
            return None
        return {"body": body, "title": title, "author": author, "date": date}
    except Exception as e:
        logger.debug(f"Extract error: {e}")
        return None


def derive_slug(url):
    domain = urlparse(url).netloc.lower()
    if domain in DOMAIN_SLUGS:
        return DOMAIN_SLUGS[domain]
    clean = domain.replace("www.", "")
    if clean in DOMAIN_SLUGS:
        return DOMAIN_SLUGS[clean]
    return clean.replace(".", "_")


def derive_date_from_url(url):
    m = re.search(r'/1998/(\w{3})/(\d{1,2})', url.lower())
    if m:
        months = {'jan':'01','feb':'02','mar':'03','apr':'04','may':'05','jun':'06',
                  'jul':'07','aug':'08','sep':'09','oct':'10','nov':'11','dec':'12'}
        mon = m.group(1)[:3].lower()
        if mon in months:
            return f"1998-{months[mon]}-{int(m.group(2)):02d}"
    m = re.search(r'/1998(\d{2})(\d{2})', url)
    if m:
        return f"1998-{m.group(1)}-{m.group(2)}"
    return ""


def main():
    session = requests.Session()
    existing_urls = get_existing_urls()
    logger.info(f"Loaded {len(existing_urls)} existing 1998 URLs from DB")

    total_added = 0
    total_fetched = 0
    total_skipped = 0
    seen_urls = set()
    all_cdx = []

    # PHASE 1: Collect CDX URLs
    logger.info("PHASE 1: Collecting CDX URLs")
    for i, (domain, section, limit) in enumerate(CDX_QUERIES):
        label = f"{domain}{section}"
        logger.info(f"[{i+1}/{len(CDX_QUERIES)}] CDX: {label}")

        results = query_cdx(domain, section, limit)
        logger.info(f"  -> {len(results)} URLs")

        for ts, url in results:
            norm = url.rstrip("/")
            if norm in seen_urls:
                continue
            seen_urls.add(norm)
            if norm not in existing_urls:
                alt = norm.replace("http://","https://") if norm.startswith("http://") else norm.replace("https://","http://")
                if alt not in existing_urls:
                    all_cdx.append((ts, url))

        delay = CDX_DELAY + random.uniform(2, 5)
        logger.info(f"  Sleeping {delay:.0f}s...")
        time.sleep(delay)

    logger.info(f"PHASE 1 done: {len(all_cdx)} new URLs to fetch")

    # Save for resume
    with open("cdx_urls_1998_v2.jsonl", "w") as f:
        for ts, url in all_cdx:
            f.write(json.dumps({"ts": ts, "url": url}) + "\n")

    # PHASE 2: Fetch articles
    logger.info("PHASE 2: Fetching articles")
    for ts, original_url in all_cdx:
        if total_added >= 1500:
            break

        time.sleep(FETCH_DELAY + random.uniform(0, 1))

        data = fetch_and_extract(session, original_url, ts)
        total_fetched += 1

        if not data or len(data["body"]) < MIN_BODY_LEN:
            total_skipped += 1
            continue

        date = data["date"]
        if not date or not date.startswith("1998"):
            date = derive_date_from_url(original_url)
        if not date or not date.startswith("1998"):
            date = "1998-01-01"

        slug = derive_slug(original_url)
        article = {
            'canonical_url': original_url.rstrip("/"),
            'title': data["title"][:500],
            'body_text': data["body"],
            'published_date': date,
            'outlet_slug': slug,
            'source_type': 'wayback',
            'author': data["author"][:200] if data["author"] else "",
        }
        enqueue_to_shard(article, SHARD_ID)
        total_added += 1

        if total_added % 25 == 0:
            logger.info(f"PROGRESS: {total_added} added, {total_fetched} fetched, {total_skipped} skipped")

    logger.info(f"DONE: {total_added} added, {total_fetched} fetched, {total_skipped} skipped")
    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to queue: {total}")
