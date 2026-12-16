"""Fast gap-filler for 2021-2023. Writes incrementally to shards.

Uses Countercurrents archives (60 articles/page) + Wayback CDX.
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import time
import re
import logging
import gc
import json
import os
from datetime import datetime
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

RATE_LIMIT = 1.5
MIN_BODY = 200
SHARD_DIR = "data/queue_shards"
SHARD_MAP = {2021: 25, 2022: 26, 2023: 27}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Countercurrents page ranges for each year
COUNTERCURRENTS_PAGES = {
    2021: range(80, 90),
    2022: range(60, 80),
    2023: range(50, 60),
}

# Wayback domains
WAYBACK_DOMAINS = [
    ("ndtv.com", "ndtv"),
    ("thehindu.com", "the_hindu"),
    ("indianexpress.com", "indian_express"),
    ("hindustantimes.com", "hindustan_times"),
    ("timesofindia.indiatimes.com", "toi"),
    ("thewire.in", "the_wire"),
    ("scroll.in", "scroll"),
    ("theprint.in", "the_print"),
    ("firstpost.com", "firstpost"),
    ("indiatoday.in", "india_today"),
    ("economictimes.indiatimes.com", "economic_times"),
    ("livemint.com", "livemint"),
    ("deccanherald.com", "deccan_herald"),
    ("telegraphindia.com", "the_telegraph"),
    ("tribuneindia.com", "the_tribune"),
    ("outlookindia.com", "outlook"),
    ("newindianexpress.com", "new_indian_express"),
    ("news18.com", "news18"),
    ("moneycontrol.com", "moneycontrol"),
    ("business-standard.com", "business_standard"),
]


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch_url(session, url, timeout=20):
    try:
        resp = session.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code == 200:
            return resp
    except:
        pass
    return None


def extract_article(html, url):
    body = trafilatura_extract(html, include_comments=False, include_tables=True,
                               include_links=False, url=url)
    if not body or len(body) < MIN_BODY:
        return None

    meta = extract_metadata(html, default_url=url)
    soup = BeautifulSoup(html, "lxml")

    title = None
    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        title = og["content"].strip()
    elif meta and meta.title:
        title = meta.title
    elif soup.find("h1"):
        title = soup.find("h1").get_text(strip=True)

    author = None
    if meta and meta.author:
        author = meta.author
    else:
        for atag in ["author", "article:author"]:
            m = soup.find("meta", attrs={"name": atag}) or soup.find("meta", property=atag)
            if m and m.get("content"):
                author = m["content"].strip()
                break

    date = None
    if meta and meta.date:
        date = meta.date[:10]
    else:
        for tag in ["article:published_time", "datePublished"]:
            m = soup.find("meta", property=tag) or soup.find("meta", attrs={"name": tag})
            if m and m.get("content"):
                date = m["content"][:10]
                break

    if not date:
        m = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", url)
        if m:
            date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    return {
        "title": title,
        "author": author,
        "body_text": body,
        "published_date": date,
        "word_count": len(body.split()),
    }


def is_article_url(url):
    path = urlparse(url).path.lower()
    if path.count("/") < 2:
        return False
    skip = ["/tag/", "/category/", "/author/", "/page/", "/search", "/login",
            "/subscribe", "/about", "/contact", "/privacy", "/terms", "/rss",
            "/feed", "/wp-admin", "/static/", "/css/", "/js/", "/images/",
            "/gallery/", "/video/", "#", "javascript:", ".jpg", ".png", ".gif"]
    if any(s in path for s in skip):
        return False
    return len(path) > 20 or re.search(r"/\d{5,}", url) or re.search(r"-\d{5,}$", url)


def is_target_date(date_str, year):
    if not date_str:
        return True
    return date_str[:4] == str(year)


def write_to_shard(article, shard_id):
    """Write a single article to shard file."""
    os.makedirs(SHARD_DIR, exist_ok=True)
    shard_path = os.path.join(SHARD_DIR, f"shard_{shard_id:03d}.jsonl")
    line = json.dumps(article, ensure_ascii=False, default=str) + "\n"
    with open(shard_path, "a", encoding="utf-8") as f:
        f.write(line)


def write_batch_to_shard(articles, shard_id):
    """Write a batch of articles to shard file."""
    os.makedirs(SHARD_DIR, exist_ok=True)
    shard_path = os.path.join(SHARD_DIR, f"shard_{shard_id:03d}.jsonl")
    lines = [json.dumps(a, ensure_ascii=False, default=str) for a in articles]
    block = "\n".join(lines) + "\n"
    with open(shard_path, "a", encoding="utf-8") as f:
        f.write(block)


# Strategy 1: Countercurrents archive
def scrape_countercurrents(session, target_year, seen_urls, target_count):
    """Scrape Countercurrents archive pages for specific year."""
    articles = []
    pages = COUNTERCURRENTS_PAGES.get(target_year, [])
    shard_id = SHARD_MAP[target_year]
    
    logger.info(f"  Countercurrents: pages {pages[0]}-{pages[-1]} for {target_year}")
    
    for page in pages:
        if len(articles) >= target_count:
            break
        
        url = f"https://countercurrents.org/category/india/page/{page}"
        time.sleep(RATE_LIMIT)
        
        resp = fetch_url(session, url)
        if not resp:
            continue
        
        soup = BeautifulSoup(resp.text, "lxml")
        
        # Find article links
        for a in soup.find_all("a", href=True):
            if len(articles) >= target_count:
                break
            
            href = a["href"]
            if not is_article_url(href):
                continue
            if "countercurrents.org" not in href:
                continue
            if href in seen_urls:
                continue
            seen_urls.add(href)
            
            time.sleep(RATE_LIMIT * 0.5)
            resp2 = fetch_url(session, href)
            if not resp2:
                continue
            
            data = extract_article(resp2.text, href)
            if not data:
                continue
            
            if not is_target_date(data["published_date"], target_year):
                continue
            
            if not data["published_date"]:
                data["published_date"] = f"{target_year}-06-15"
            
            article = {
                "canonical_url": href,
                "title": data["title"],
                "body_text": data["body_text"],
                "published_date": data["published_date"],
                "outlet_slug": "countercurrents",
                "source_type": "direct_scrape",
                "author": data.get("author"),
                "word_count": data.get("word_count"),
            }
            articles.append(article)
            
            # Write incrementally every 25 articles
            if len(articles) % 25 == 0:
                write_batch_to_shard(articles[-25:], shard_id)
                logger.info(f"    Countercurrents: {len(articles)} articles")
        
        gc.collect()
    
    # Write remaining articles
    if articles:
        write_batch_to_shard(articles, shard_id)
    
    return articles


# Strategy 2: Wayback Machine CDX
def scrape_wayback(session, target_year, seen_urls, target_count):
    """Try Wayback Machine CDX API."""
    articles = []
    shard_id = SHARD_MAP[target_year]
    logger.info(f"  Trying Wayback Machine...")
    
    for domain, slug in WAYBACK_DOMAINS:
        if len(articles) >= target_count:
            break
        
        try:
            cdx_url = (
                f"https://web.archive.org/cdx/search/cdx?url={domain}/*"
                f"&from={target_year}0101&to={target_year}1231"
                f"&output=json&fl=timestamp,original,statuscode"
                f"&filter=statuscode:200"
                f"&limit=100&collapse=urlkey"
            )
            
            time.sleep(RATE_LIMIT * 2)
            resp = session.get(cdx_url, timeout=60)
            if resp.status_code != 200:
                continue
            
            data = resp.json()
            if len(data) < 2:
                continue
            
            entries = data[1:]
            article_entries = [e for e in entries if len(e) >= 2 and is_article_url(e[1])]
            
            for entry in article_entries[:50]:
                if len(articles) >= target_count:
                    break
                
                timestamp, original_url = entry[0], entry[1]
                if original_url in seen_urls:
                    continue
                seen_urls.add(original_url)
                
                wb_url = f"https://web.archive.org/web/{timestamp}id_/{original_url}"
                time.sleep(RATE_LIMIT)
                resp2 = session.get(wb_url, timeout=45)
                if resp2.status_code != 200:
                    continue
                
                data2 = extract_article(resp2.text, original_url)
                if not data2:
                    continue
                
                date = data2["published_date"]
                if not date:
                    date = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"
                
                if not is_target_date(date, target_year):
                    continue
                
                article = {
                    "canonical_url": original_url,
                    "title": data2["title"],
                    "body_text": data2["body_text"],
                    "published_date": date,
                    "outlet_slug": slug,
                    "source_type": "wayback",
                    "author": data2.get("author"),
                    "word_count": data2.get("word_count"),
                }
                articles.append(article)
                
                # Write incrementally
                if len(articles) % 10 == 0:
                    write_batch_to_shard(articles[-10:], shard_id)
                    logger.info(f"    Wayback: {len(articles)} articles")
        
        except Exception as e:
            logger.debug(f"  Wayback error {domain}: {e}")
            continue
        
        gc.collect()
    
    # Write remaining
    if articles:
        write_batch_to_shard(articles, shard_id)
    
    return articles


def scrape_year(target_year):
    """Run all strategies for a single year."""
    logger.info(f"\n{'='*70}")
    logger.info(f"SCRAPING {target_year}")
    logger.info(f"{'='*70}")
    
    session = get_session()
    seen_urls = set()
    all_articles = []
    target_count = 1200
    
    # Strategy 1: Countercurrents archive
    articles = scrape_countercurrents(session, target_year, seen_urls, target_count - len(all_articles))
    all_articles.extend(articles)
    logger.info(f"  Countercurrents: {len(articles)} articles (total: {len(all_articles)})")
    
    # Strategy 2: Wayback Machine
    articles = scrape_wayback(session, target_year, seen_urls, target_count - len(all_articles))
    all_articles.extend(articles)
    logger.info(f"  Wayback: {len(articles)} articles (total: {len(all_articles)})")
    
    logger.info(f"{target_year}: {len(all_articles)} articles queued")
    return len(all_articles)


def main():
    logger.info("Fast gap-filling scrape for 2021, 2022, 2023")
    logger.info("Target: 1000+ articles per year")
    
    # Clean existing shards
    for shard_id in SHARD_MAP.values():
        shard_path = os.path.join(SHARD_DIR, f"shard_{shard_id:03d}.jsonl")
        if os.path.exists(shard_path):
            os.remove(shard_path)
    
    results = {}
    for year in [2021, 2022, 2023]:
        count = scrape_year(year)
        results[year] = count
    
    logger.info(f"\n{'='*70}")
    logger.info("RESULTS:")
    for year, count in results.items():
        logger.info(f"  {year}: {count} articles queued")
    logger.info(f"{'='*70}")
    logger.info("Run 'python3 db_queue.py' to consume the queue.")


if __name__ == "__main__":
    main()
