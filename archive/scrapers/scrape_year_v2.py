"""Per-year scraper using write queue. Scrapes all major outlets for a given year.

Usage: python3 scrape_year_v2.py <YEAR> <SHARD_ID>
"""

import sys
import os
import re
import time
import logging
import json
from datetime import datetime
from urllib.parse import urlparse, urljoin

import requests
import feedparser
import trafilatura
from trafilatura.settings import use_config
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_queue import enqueue_to_shard, compute_quality

YEAR = int(sys.argv[1]) if len(sys.argv) > 1 else 2024
SHARD_ID = int(sys.argv[2]) if len(sys.argv) > 2 else YEAR - 1996

LOG_DIR = "data/logs"
os.makedirs(LOG_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(f"{LOG_DIR}/year_{YEAR}_v2.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

trafilatura_config = use_config()
trafilatura_config.set("DEFAULT", "MIN_OUTPUT_SIZE", "200")

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "IndianNewsResearch/1.0 (Academic Research on Indian Media)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
})

RATE_LIMIT = 2.0
last_request = 0

def rate_limit():
    global last_request
    elapsed = time.time() - last_request
    if elapsed < RATE_LIMIT:
        time.sleep(RATE_LIMIT - elapsed)
    last_request = time.time()

def fetch(url, timeout=30, retries=3):
    rate_limit()
    for attempt in range(retries):
        try:
            resp = SESSION.get(url, timeout=timeout, allow_redirects=True)
            if resp.status_code == 200:
                return resp
            if resp.status_code == 429:
                wait = int(resp.headers.get("Retry-After", 10))
                time.sleep(wait)
                continue
            return None
        except Exception as e:
            time.sleep(2 ** attempt)
    return None

def extract_article(url, html=None):
    if html is None:
        resp = fetch(url)
        if not resp:
            return None
        html = resp.text
    if not html or len(html) < 500:
        return None
    try:
        result = trafilatura.bare_extraction(html, url=url, config=trafilatura_config,
            include_comments=False, include_tables=True, include_images=False, include_links=False)
    except:
        return None
    if not result:
        return None
    body = result.get("text", "")
    if not body or len(body) < 200:
        return None
    title = result.get("title", "")
    if not title:
        return None
    return {
        "canonical_url": url,
        "title": title,
        "subtitle": result.get("description", ""),
        "author": result.get("author", ""),
        "published_date": result.get("date", ""),
        "body_text": body,
        "language": "en",
        "source_type": "direct_scrape",
    }

def extract_links(html, base_url):
    links = set()
    try:
        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if not href or href.startswith(("#", "javascript", "mailto", "tel")):
                continue
            if href.startswith("/"):
                href = urljoin(base_url, href)
            elif not href.startswith("http"):
                continue
            if any(skip in href.lower() for skip in [
                "/tag/", "/category/", "/author/", "/page/", "/login",
                "/signup", "/subscribe", ".css", ".js", ".png", ".jpg",
            ]):
                continue
            if href.count("/") >= 4:
                links.add(href)
    except:
        pass
    return links

def has_year_indicator(url, date_str=""):
    ys = str(YEAR)
    sy = ys[2:]
    if f"/{ys}/" in url or f"/{ys}" in url:
        return True
    if re.search(rf"/{sy}/\d{{2}}/", url):
        return True
    if ys in date_str:
        return True
    return False

OUTLETS = [
    {"name": "The Wire", "slug": "the_wire", "base": "https://thewire.in",
     "sections": ["/politics", "/government", "/economy", "/science", "/culture", "/environment", "/health"],
     "rss": "https://thewire.in/feed"},
    {"name": "Scroll", "slug": "scroll", "base": "https://scroll.in",
     "sections": ["/politics", "/economy", "/environment", "/technology", "/culture"],
     "rss": "https://scroll.in/feed"},
    {"name": "Indian Express", "slug": "indian_express", "base": "https://indianexpress.com",
     "sections": ["/article/india/", "/article/explained/", "/article/opinion/"],
     "rss": "https://indianexpress.com/feed/"},
    {"name": "Hindustan Times", "slug": "hindustan_times", "base": "https://www.hindustantimes.com",
     "sections": ["/india-news/", "/world-news/", "/opinion/", "/columns/"],
     "rss": "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml"},
    {"name": "Times of India", "slug": "toi", "base": "https://timesofindia.indiatimes.com",
     "sections": ["/india", "/world", "/business", "/sports"],
     "rss": "https://timesofindia.indiatimes.com/rssfeedstopstories.cms"},
    {"name": "The Hindu", "slug": "the_hindu", "base": "https://www.thehindu.com",
     "sections": ["/news/national/", "/news/international/", "/opinion/", "/business/"],
     "rss": "https://www.thehindu.com/feeder/default.rss"},
    {"name": "NDTV", "slug": "ndtv", "base": "https://www.ndtv.com",
     "sections": ["/india-news", "/world-news", "/business", "/science"],
     "rss": "https://feeds.feedburner.com/ndtvnews-top-stories"},
    {"name": "Firstpost", "slug": "firstpost", "base": "https://www.firstpost.com",
     "sections": ["/politics", "/india", "/world", "/business"],
     "rss": "https://www.firstpost.com/feed"},
    {"name": "The Print", "slug": "the_print", "base": "https://theprint.in",
     "sections": ["/politics", "/india", "/opinion", "/economy"],
     "rss": "https://theprint.in/feed/"},
    {"name": "The Quint", "slug": "the_quint", "base": "https://www.thequint.com",
     "sections": ["/news/politics", "/news/india", "/news/world"],
     "rss": "https://www.thequint.com/feed"},
    {"name": "Alt News", "slug": "alt_news", "base": "https://www.altnews.in",
     "sections": ["/latest-news/", "/hindi/"],
     "rss": "https://www.altnews.in/feed/"},
    {"name": "Moneycontrol", "slug": "moneycontrol", "base": "https://www.moneycontrol.com",
     "sections": ["/news/business/", "/news/economy/"],
     "rss": "https://www.moneycontrol.com/rss/business.xml"},
    {"name": "Economic Times", "slug": "economic_times", "base": "https://economictimes.indiatimes.com",
     "sections": ["/news/economy", "/news/politics", "/news/india"],
     "rss": "https://economictimes.indiatimes.com/rssfeedstopstories.cms"},
    {"name": "Livemint", "slug": "livemint", "base": "https://www.livemint.com",
     "sections": ["/politics/", "/industry/", "/economy/"],
     "rss": "https://www.livemint.com/rss/news"},
    {"name": "Republic TV", "slug": "republic", "base": "https://www.republicworld.com",
     "sections": ["/india-news", "/world-news", "/politics"],
     "rss": "https://www.republicworld.com/feed"},
    {"name": "India Today", "slug": "india_today", "base": "https://www.indiatoday.in",
     "sections": ["/india", "/world", "/business"],
     "rss": "https://www.indiatoday.in/rss/home"},
    {"name": "ANI", "slug": "ani", "base": "https://aninews.in",
     "sections": ["/category/nationalnews/", "/category/worldnews/"],
     "rss": "https://aninews.in/feed/"},
    {"name": "Outlook", "slug": "outlook", "base": "https://www.outlookindia.com",
     "sections": ["/national/", "/international/", "/business/"],
     "rss": "https://www.outlookindia.com/rss"},
    {"name": "Frontline", "slug": "frontline", "base": "https://frontline.thehindu.com",
     "sections": ["/politics/", "/society/", "/world/"],
     "rss": "https://frontline.thehindu.com/feeder/default.rss"},
    {"name": "Caravan", "slug": "caravan", "base": "https://caravanmagazine.in",
     "sections": ["/politics", "/reportage"]},
    {"name": "Tribune", "slug": "tribune", "base": "https://www.tribuneindia.com",
     "sections": ["/news/nation/", "/news/punjab/", "/news/world/"],
     "rss": "https://www.tribuneindia.com/rss/nation.xml"},
    {"name": "Deccan Herald", "slug": "deccan_herald", "base": "https://www.deccanherald.com",
     "sections": ["/india/", "/world/", "/opinion/"],
     "rss": "https://www.deccanherald.com/rss/india.xml"},
    {"name": "Telegraph", "slug": "telegraph", "base": "https://www.telegraphindia.com",
     "sections": ["/india/", "/world/"],
     "rss": "https://www.telegraphindia.com/rss/nation.xml"},
    {"name": "Dainik Bhaskar", "slug": "dainik_bhaskar", "base": "https://www.bhaskar.com",
     "sections": ["/national/", "/state/"]},
    {"name": "ABP News", "slug": "abp_news", "base": "https://www.abplive.com",
     "sections": ["/news/india/", "/news/world/"],
     "rss": "https://www.abplive.com/feeds/india"},
    {"name": "Aaj Tak", "slug": "aaj_tak", "base": "https://www.aajtak.in",
     "sections": ["/india/", "/world/"]},
    {"name": "Rediff", "slug": "rediff", "base": "https://www.rediff.com",
     "sections": ["/news/", "/columns/"]},
    {"name": "Sify", "slug": "sify", "base": "https://www.sify.com",
     "sections": ["/news/"]},
    {"name": "OneIndia", "slug": "oneindia", "base": "https://www.oneindia.com",
     "sections": ["/india/", "/world/"]},
    {"name": "DNA India", "slug": "dna_india", "base": "https://www.dnaindia.com",
     "sections": ["/india/", "/world/"],
     "rss": "https://www.dnaindia.com/feeds/india.xml"},
    {"name": "National Herald", "slug": "national_herald", "base": "https://www.nationalheraldindia.com",
     "sections": ["/national/", "/international/"]},
    {"name": "Countercurrents", "slug": "countercurrents", "base": "https://countercurrents.org",
     "sections": ["/category/politics/"],
     "rss": "https://countercurrents.org/feed"},
    {"name": "Kafila", "slug": "kafila", "base": "https://kafila.online",
     "sections": ["/category/politics/"],
     "rss": "https://kafila.online/feed"},
    {"name": "LiveWire", "slug": "livewire", "base": "https://www.thelivemirror.com",
     "sections": ["/category/news/"],
     "rss": "https://www.thelivemirror.com/feed"},
    {"name": "Boom Live", "slug": "boom_live", "base": "https://www.boomlive.in",
     "sections": ["/fact-check/", "/news/"],
     "rss": "https://www.boomlive.in/feed"},
    {"name": "FactChecker", "slug": "factchecker", "base": "https://www.factchecker.in",
     "sections": ["/category/news/"],
     "rss": "https://www.factchecker.in/feed"},
    {"name": "India Today Hindi", "slug": "india_today_hindi", "base": "https://www.indiatoday.in/hindi",
     "sections": ["/india/", "/world/"]},
    {"name": "BBC Hindi", "slug": "bbc_hindi", "base": "https://www.bbc.com/hindi",
     "sections": ["/india/"]},
    {"name": "Dainik Jagran", "slug": "dainik_jagran", "base": "https://www.jagran.com",
     "sections": ["/national/", "/world/"]},
    {"name": "Amar Ujala", "slug": "amar_ujala", "base": "https://www.amarujala.com",
     "sections": ["/national/", "/world/"]},
    {"name": "Navbharat Times", "slug": "navbharat_times", "base": "https://navbharattimes.indiatimes.com",
     "sections": ["/india/", "/world/"]},
    {"name": "Patrika", "slug": "patrika", "base": "https://www.patrika.com",
     "sections": ["/national/", "/world/"]},
    {"name": "Prabhat Khabar", "slug": "prabhat_khabar", "base": "https://www.prabhatkhabar.com",
     "sections": ["/national/"]},
    {"name": "Rajasthan Patrika", "slug": "rajasthan_patrika", "base": "https://www.rajasthanpatrika.com",
     "sections": ["/national/"]},
    {"name": "Mathrubhumi", "slug": "mathrubhumi", "base": "https://www.mathrubhumi.com",
     "sections": ["/news/"],
     "rss": "https://www.mathrubhumi.com/rss/india.xml"},
    {"name": "Malayala Manorama", "slug": "malayala_manorama", "base": "https://www.manoramaonline.com",
     "sections": ["/news/"]},
    {"name": "Daily Thanthi", "slug": "daily_thanthi", "base": "https://www.dailythanthi.com",
     "sections": ["/news/"]},
    {"name": "Eenadu", "slug": "eenadu", "base": "https://www.eenadu.net",
     "sections": ["/national/"]},
    {"name": "Andhra Jyothy", "slug": "andhra_jyothy", "base": "https://www.andhrajyothy.com",
     "sections": ["/national/"]},
    {"name": "Sakshi", "slug": "sakshi", "base": "https://www.sakshi.com",
     "sections": ["/national/"]},
    {"name": "Prajavani", "slug": "prajavani", "base": "https://www.prajavani.net",
     "sections": ["/national/"]},
    {"name": "Gujarat Samachar", "slug": "gujarat_samachar", "base": "https://www.gujaratsamachar.com",
     "sections": ["/national/"]},
    {"name": "Divya Bhaskar", "slug": "divya_bhaskar", "base": "https://www.divyabhaskar.co.in",
     "sections": ["/national/"]},
    {"name": "Anandabazar Patrika", "slug": "anandabazar", "base": "https://www.anandabazar.com",
     "sections": ["/national/"]},
    {"name": "Lokmat", "slug": "lokmat", "base": "https://www.lokmat.com",
     "sections": ["/national/"],
     "rss": "https://www.lokmat.com/rss/national.xml"},
    {"name": "Sambad", "slug": "sambad", "base": "https://sambad.in",
     "sections": ["/national/"]},
    {"name": "Ajit", "slug": "ajit", "base": "https://www.ajitjalandhar.com",
     "sections": ["/national/"]},
    {"name": "The Statesman", "slug": "the_statesman", "base": "https://www.thestatesman.com",
     "sections": ["/india/", "/world/"],
     "rss": "https://www.thestatesman.com/rss/india.xml"},
    {"name": "Kashmir Times", "slug": "kashmir_times", "base": "https://kashmirtimes.com",
     "sections": ["/national/"]},
    {"name": "Greater Kashmir", "slug": "greater_kashmir", "base": "https://greaterkashmir.com",
     "sections": ["/national/"]},
    {"name": "The Pioneer", "slug": "the_pioneer", "base": "https://www.dailypioneer.com",
     "sections": ["/national/"],
     "rss": "https://www.dailypioneer.com/rss/national.xml"},
    {"name": "EPW", "slug": "epw", "base": "https://www.epw.in",
     "sections": ["/engage/"]},
    {"name": "Seminar", "slug": "seminar", "base": "https://www.india-seminar.com",
     "sections": ["/"]},
    {"name": "Open Magazine", "slug": "open_magazine", "base": "https://www.openthemagazine.com",
     "sections": ["/article/"]},
    {"name": "The Week", "slug": "the_week", "base": "https://www.theweek.in",
     "sections": ["/news/nation/", "/news/world/"],
     "rss": "https://www.theweek.in/feeds/news/national.xml"},
    {"name": "Swarajya", "slug": "swarajya", "base": "https://swarajyamag.com",
     "sections": ["/politics/", "/economy/"],
     "rss": "https://swarajyamag.com/feed"},
    {"name": "The Citizen", "slug": "the_citizen", "base": "https://www.thecitizen.in",
     "sections": ["/national/", "/politics/"],
     "rss": "https://www.thecitizen.in/feed"},
    {"name": "Sabrang", "slug": "sabrang", "base": "https://sabrangindia.in",
     "sections": ["/category/politics/"],
     "rss": "https://sabrangindia.in/feed"},
    {"name": "Mainstream Weekly", "slug": "mainstream", "base": "https://mainstreamweekly.net",
     "sections": ["/category/politics/"],
     "rss": "https://mainstreamweekly.net/feed"},
]


def scrape_rss(outlet):
    rss_url = outlet.get("rss")
    if not rss_url:
        return 0
    count = 0
    try:
        rate_limit()
        feed = feedparser.parse(rss_url)
        for entry in feed.entries:
            url = entry.get("link", "")
            if not url:
                continue
            date_str = entry.get("published", "") or entry.get("updated", "")
            if not has_year_indicator(url, date_str):
                continue
            title = entry.get("title", "")
            summary = entry.get("summary", "")
            article = {
                "canonical_url": url,
                "title": title,
                "subtitle": summary,
                "published_date": date_str,
                "outlet_slug": outlet["slug"],
                "source_type": "rss",
            }
            enqueue_to_shard(article, SHARD_ID)
            count += 1
    except Exception as e:
        logger.debug(f"RSS error for {outlet['name']}: {e}")
    return count


def scrape_sections(outlet):
    base = outlet["base"]
    count = 0
    for section in outlet.get("sections", []):
        url = base.rstrip("/") + section
        resp = fetch(url)
        if not resp:
            continue
        links = extract_links(resp.text, base)
        year_links = [l for l in links if has_year_indicator(l)]
        for link in year_links[:30]:
            article = extract_article(link)
            if article:
                article["outlet_slug"] = outlet["slug"]
                enqueue_to_shard(article, SHARD_ID)
                count += 1
    return count


def scrape_wayback(outlet):
    """Use Wayback Machine for historical years."""
    domain = urlparse(outlet["base"]).netloc
    year_str = str(YEAR)
    cdx_url = f"http://web.archive.org/cdx/search/cdx?url={domain}/*&output=json&from={year_str}0101&to={year_str}1231&filter=statuscode:200&limit=100&collapse=urlkey"
    count = 0
    try:
        rate_limit()
        resp = SESSION.get(cdx_url, timeout=30)
        if resp.status_code != 200:
            return 0
        data = resp.json()
        if len(data) <= 1:
            return 0
        for row in data[1:]:
            if len(row) < 3:
                continue
            original_url = row[2]
            if not original_url or "/tag/" in original_url or "/category/" in original_url:
                continue
            wb_url = f"http://web.archive.org/web/{row[1]}/{original_url}"
            article = extract_article(wb_url)
            if article:
                article["outlet_slug"] = outlet["slug"]
                article["source_type"] = "wayback"
                enqueue_to_shard(article, SHARD_ID)
                count += 1
    except Exception as e:
        logger.debug(f"Wayback error for {outlet['name']}: {e}")
    return count


def main():
    total = 0
    logger.info(f"=== Scraping year {YEAR} (shard {SHARD_ID}) ===")
    logger.info(f"Outlets: {len(OUTLETS)}")

    for outlet in OUTLETS:
        name = outlet["name"]
        outlet_count = 0

        # RSS
        rss_count = scrape_rss(outlet)
        outlet_count += rss_count

        # Section pages
        section_count = scrape_sections(outlet)
        outlet_count += section_count

        # Wayback for historical years
        if YEAR < 2018:
            wb_count = scrape_wayback(outlet)
            outlet_count += wb_count

        total += outlet_count
        if outlet_count > 0:
            logger.info(f"  {name}: {outlet_count} articles queued")

    logger.info(f"=== Year {YEAR} done: {total} total articles queued ===")


if __name__ == "__main__":
    main()
