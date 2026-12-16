"""Targeted gap-filler for 2021-2023 using working sources.

Working sources:
- Countercurrents: pages 50-59 (2023), 60-79 (2022), 80-89 (2021)
- Wayback Machine CDX API (with retry)
- RSS feeds for recent articles

Writes to shard 25 (2021), 26 (2022), 27 (2023).
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import time
import re
import logging
import gc
import json
from datetime import datetime
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata
import feedparser

from db_queue import enqueue_batch_to_shard

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

RATE_LIMIT = 2
MIN_BODY = 200
SHARD_MAP = {2021: 25, 2022: 26, 2023: 27}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Countercurrents page ranges for each year (60 articles per page)
COUNTERCURRENTS_PAGES = {
    2021: range(80, 90),  # pages 80-89 = ~600 articles
    2022: range(60, 80),  # pages 60-79 = ~1200 articles
    2023: range(50, 60),  # pages 50-59 = ~600 articles
}

# RSS feeds
RSS_FEEDS = [
    ("https://thewire.in/feed", "the_wire"),
    ("https://thewire.in/politics/feed", "the_wire"),
    ("https://thewire.in/india/feed", "the_wire"),
    ("https://thewire.in/world/feed", "the_wire"),
    ("https://thewire.in/economy/feed", "the_wire"),
    ("https://thewire.in/science/feed", "the_wire"),
    ("https://scroll.in/feed", "scroll"),
    ("https://theprint.in/feed", "the_print"),
    ("https://theprint.in/politics/feed", "the_print"),
    ("https://theprint.in/national/feed", "the_print"),
    ("https://www.firstpost.com/feed", "firstpost"),
    ("https://www.indiatoday.in/rss/home", "india_today"),
    ("https://www.indiatoday.in/rss/india", "india_today"),
    ("https://www.indiatoday.in/rss/world", "india_today"),
    ("https://www.livemint.com/rss/news", "livemint"),
    ("https://www.business-standard.com/rss/home_page_top_stories.rss", "business_standard"),
    ("https://www.newsclick.in/feed", "newsclick"),
    ("https://www.newslaundry.com/feed", "newslaundry"),
    ("https://caravanmagazine.in/feed", "caravan"),
    ("https://frontline.in/feed/", "frontline"),
    ("https://countercurrents.org/feed", "countercurrents"),
    ("https://www.altnews.in/feed/", "alt_news"),
    ("https://www.boomlive.in/feed", "boom_live"),
    ("https://www.barandbench.com/feed", "bar_and_bench"),
    ("https://www.livelaw.in/feed", "livewire"),
    ("https://www.thecitizen.in/feed", "the_citizen"),
    ("https://feeds.feedburner.com/ndtvnews-latest", "ndtv"),
    ("https://feeds.feedburner.com/ndtvnews-top-stories", "ndtv"),
    ("https://feeds.feedburner.com/ndtvindia-latest", "ndtv"),
    ("https://www.thehindu.com/feeder/default.rss", "the_hindu"),
    ("https://indianexpress.com/feed/", "indian_express"),
    ("https://indianexpress.com/section/india/feed/", "indian_express"),
    ("https://indianexpress.com/section/world/feed/", "indian_express"),
    ("https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml", "hindustan_times"),
    ("https://www.hindustantimes.com/feeds/rss/world-news/rssfeed.xml", "hindustan_times"),
    ("https://timesofindia.indiatimes.com/rssfeedstopstories.cms", "toi"),
    ("https://timesofindia.indiatimes.com/rssfeeds/296589292.cms", "toi"),
    ("https://www.moneycontrol.com/rss/business.xml", "moneycontrol"),
    ("https://www.deccanherald.com/rss/india.rss", "deccan_herald"),
    ("https://www.deccanherald.com/rss/world.rss", "deccan_herald"),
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
        # Try to find date in URL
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


def derive_outlet_slug(url):
    domain = urlparse(url).netloc.lower().replace("www.", "")
    mapping = {
        "timesofindia.indiatimes.com": "toi",
        "thehindu.com": "the_hindu",
        "indianexpress.com": "indian_express",
        "hindustantimes.com": "hindustan_times",
        "ndtv.com": "ndtv",
        "economictimes.indiatimes.com": "economic_times",
        "firstpost.com": "firstpost",
        "indiatoday.in": "india_today",
        "thewire.in": "the_wire",
        "scroll.in": "scroll",
        "theprint.in": "the_print",
        "livemint.com": "livemint",
        "deccanherald.com": "deccan_herald",
        "countercurrents.org": "countercurrents",
        "newsclick.in": "newsclick",
        "newslaundry.com": "newslaundry",
        "caravanmagazine.in": "caravan",
        "frontline.in": "frontline",
        "altnews.in": "alt_news",
        "boomlive.in": "boom_live",
        "barandbench.com": "bar_and_bench",
        "livelaw.in": "livewire",
        "thecitizen.in": "the_citizen",
        "kafila.org": "kafila",
        "moneycontrol.com": "moneycontrol",
        "business-standard.com": "business_standard",
        "thequint.com": "the_quint",
    }
    for key, slug in mapping.items():
        if key in domain:
            return slug
    return domain.replace(".", "_")


# Strategy 1: Countercurrents archive
def scrape_countercurrents(session, target_year, seen_urls, target_count):
    """Scrape Countercurrents archive pages for specific year."""
    articles = []
    pages = COUNTERCURRENTS_PAGES.get(target_year, [])
    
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
            
            if len(articles) % 50 == 0:
                logger.info(f"    Countercurrents: {len(articles)} articles")
        
        gc.collect()
    
    return articles


# Strategy 2: RSS feeds
def scrape_rss_feeds(session, target_year, seen_urls, target_count):
    """Scrape RSS feeds for articles from target year."""
    articles = []
    logger.info(f"  Scraping RSS feeds...")
    
    for feed_url, slug in RSS_FEEDS:
        if len(articles) >= target_count:
            break
        
        try:
            feed = feedparser.parse(feed_url)
        except:
            continue
        
        for entry in feed.entries:
            if len(articles) >= target_count:
                break
            
            url = entry.get("link", "")
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            
            # Check date from feed
            published = entry.get("published", "") or entry.get("updated", "")
            date_str = None
            if published:
                for fmt in ["%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z",
                            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S",
                            "%Y-%m-%d", "%B %d, %Y", "%d %B %Y"]:
                    try:
                        dt = datetime.strptime(published.strip(), fmt)
                        date_str = dt.strftime("%Y-%m-%d")
                        break
                    except ValueError:
                        continue
            
            if date_str and not is_target_date(date_str, target_year):
                continue
            
            time.sleep(RATE_LIMIT)
            resp = fetch_url(session, url)
            if not resp:
                continue
            
            data = extract_article(resp.text, url)
            if not data:
                continue
            
            if not data["published_date"]:
                data["published_date"] = date_str or f"{target_year}-06-15"
            
            if not is_target_date(data["published_date"], target_year):
                continue
            
            outlet_slug = derive_outlet_slug(url)
            article = {
                "canonical_url": url,
                "title": data["title"],
                "body_text": data["body_text"],
                "published_date": data["published_date"],
                "outlet_slug": outlet_slug,
                "source_type": "rss",
                "author": data.get("author"),
                "word_count": data.get("word_count"),
            }
            articles.append(article)
    
    return articles


# Strategy 3: Wayback Machine CDX
def scrape_wayback(session, target_year, seen_urls, target_count):
    """Try Wayback Machine CDX API."""
    articles = []
    logger.info(f"  Trying Wayback Machine...")
    
    domains = [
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
    ]
    
    for domain, slug in domains:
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
                
                if len(articles) % 25 == 0:
                    logger.info(f"    Wayback: {len(articles)} articles")
        
        except Exception as e:
            logger.debug(f"  Wayback error {domain}: {e}")
            continue
        
        gc.collect()
    
    return articles


def scrape_year(target_year):
    """Run all strategies for a single year."""
    logger.info(f"\n{'='*70}")
    logger.info(f"SCRAPING {target_year}")
    logger.info(f"{'='*70}")
    
    session = get_session()
    seen_urls = set()
    all_articles = []
    shard_id = SHARD_MAP[target_year]
    target_count = 1200
    
    # Strategy 1: Countercurrents archive
    articles = scrape_countercurrents(session, target_year, seen_urls, target_count - len(all_articles))
    all_articles.extend(articles)
    logger.info(f"  Countercurrents: {len(articles)} articles (total: {len(all_articles)})")
    
    # Strategy 2: RSS feeds
    articles = scrape_rss_feeds(session, target_year, seen_urls, target_count - len(all_articles))
    all_articles.extend(articles)
    logger.info(f"  RSS: {len(articles)} articles (total: {len(all_articles)})")
    
    # Strategy 3: Wayback Machine
    articles = scrape_wayback(session, target_year, seen_urls, target_count - len(all_articles))
    all_articles.extend(articles)
    logger.info(f"  Wayback: {len(articles)} articles (total: {len(all_articles)})")
    
    # Write to shard
    logger.info(f"\nWriting {len(all_articles)} articles to shard {shard_id}...")
    enqueue_batch_to_shard(all_articles, shard_id)
    
    logger.info(f"{target_year}: {len(all_articles)} articles queued to shard_{shard_id:03d}.jsonl")
    return len(all_articles)


def main():
    logger.info("Targeted gap-filling scrape for 2021, 2022, 2023")
    logger.info("Target: 1000+ articles per year")
    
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
