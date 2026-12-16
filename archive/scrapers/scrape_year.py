"""Per-year scraper using the write queue system.

Usage: python3 scrape_year.py <YEAR> [SHARD_ID]

Scrapes articles for a specific year from all major Indian news outlets.
Writes to queue shard instead of directly to DB.
"""

import sys
import os
import re
import time
import logging
import hashlib
from datetime import datetime

import requests
import trafilatura
from trafilatura.settings import use_config

# Add parent dir to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_queue import enqueue_to_shard, compute_quality

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(f"data/logs/year_{sys.argv[1] if len(sys.argv) > 1 else 'unknown'}.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

YEAR = int(sys.argv[1]) if len(sys.argv) > 1 else 2024
SHARD_ID = int(sys.argv[2]) if len(sys.argv) > 2 else YEAR - 1996  # auto-assign shard

trafilatura_config = use_config()
trafilatura_config.set("DEFAULT", "MIN_OUTPUT_SIZE", "200")
traflatura_config = trafilatura_config

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "IndianNewsResearch/1.0 (Academic Research; +https://indiannews.example.com)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
})

RATE_LIMIT = 2.0
last_request_time = 0


def rate_limit():
    global last_request_time
    elapsed = time.time() - last_request_time
    if elapsed < RATE_LIMIT:
        time.sleep(RATE_LIMIT - elapsed)
    last_request_time = time.time()


def fetch(url, timeout=30):
    """Fetch a URL with rate limiting and retries."""
    rate_limit()
    for attempt in range(3):
        try:
            resp = SESSION.get(url, timeout=timeout, allow_redirects=True)
            if resp.status_code == 200:
                return resp
            if resp.status_code == 429:
                wait = int(resp.headers.get("Retry-After", 10))
                logger.warning(f"Rate limited, waiting {wait}s")
                time.sleep(wait)
                continue
            if resp.status_code in (301, 302):
                continue
            logger.debug(f"HTTP {resp.status_code} for {url}")
            return None
        except Exception as e:
            logger.debug(f"Fetch error (attempt {attempt+1}): {e}")
            time.sleep(2 ** attempt)
    return None


def extract_article(url, html=None):
    """Extract article data from URL or HTML."""
    if html is None:
        resp = fetch(url)
        if not resp:
            return None
        html = resp.text

    if not html or len(html) < 500:
        return None

    try:
        result = trafilatura.bare_extraction(
            html,
            url=url,
            config=trafilatura_config,
            include_comments=False,
            include_tables=True,
            include_images=False,
            include_links=False,
        )
    except Exception as e:
        logger.debug(f"Trafilatura error: {e}")
        return None

    if not result:
        return None

    body = result.get("text", "")
    if not body or len(body) < 200:
        return None

    title = result.get("title", "")
    if not title:
        return None

    author = result.get("author", "")
    date_str = result.get("date", "")
    description = result.get("description", "")

    return {
        "canonical_url": url,
        "title": title,
        "subtitle": description,
        "author": author,
        "published_date": date_str,
        "body_text": body,
        "language": "en",
        "source_type": "direct_scrape",
    }


def extract_links_from_page(html, base_url):
    """Extract article links from an HTML page."""
    from bs4 import BeautifulSoup
    links = set()
    try:
        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if not href or href.startswith("#") or href.startswith("javascript"):
                continue
            if href.startswith("/"):
                href = base_url.rstrip("/") + href
            elif not href.startswith("http"):
                continue
            # Filter for article-like URLs
            if any(skip in href.lower() for skip in [
                "/tag/", "/category/", "/author/", "/page/",
                "/login", "/signup", "/subscribe", "/newsletter",
                ".css", ".js", ".png", ".jpg", ".gif", ".svg",
                "javascript:", "mailto:", "tel:",
            ]):
                continue
            # Must look like an article URL (has path segments)
            if href.count("/") >= 4:
                links.add(href)
    except:
        pass
    return links


def is_article_from_year(url, date_str=None, html=None):
    """Check if an article is from the target year."""
    year_str = str(YEAR)

    # Check date string
    if date_str and year_str in date_str:
        return True

    # Check URL for year
    if f"/{YEAR}/" in url or f"/{YEAR}" in url:
        return True

    # Check for year in URL patterns like /2024/01/ or /24/01/
    short_year = year_str[2:]
    if re.search(rf"/{short_year}/\d{{2}}/", url):
        return True

    # If no year indicator, might still be from that year
    return False


def get_outlet_configs():
    """Return outlet configurations for scraping."""
    return [
        {
            "name": "The Wire",
            "slug": "the_wire",
            "base_url": "https://thewire.in",
            "sections": ["/politics", "/government", "/economy", "/science", "/culture", "/environment", "/health", "/education", "/gender", "/human-rights"],
            "rss": "https://thewire.in/feed",
        },
        {
            "name": "Scroll",
            "slug": "scroll",
            "base_url": "https://scroll.in",
            "sections": ["/politics", "/economy", "/environment", "/technology", "/culture", "/sports"],
            "rss": "https://scroll.in/feed",
        },
        {
            "name": "Indian Express",
            "slug": "indian_express",
            "base_url": "https://indianexpress.com",
            "sections": ["/article/india/", "/article/explained/", "/article/opinion/"],
            "rss": "https://indianexpress.com/feed/",
        },
        {
            "name": "Hindustan Times",
            "slug": "hindustan_times",
            "base_url": "https://www.hindustantimes.com",
            "sections": ["/india-news/", "/world-news/", "/opinion/", "/columns/"],
            "rss": "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml",
        },
        {
            "name": "Times of India",
            "slug": "toi",
            "base_url": "https://timesofindia.indiatimes.com",
            "sections": ["/india", "/world", "/business", "/sports", "/science"],
            "rss": "https://timesofindia.indiatimes.com/rssfeedstopstories.cms",
        },
        {
            "name": "The Hindu",
            "slug": "the_hindu",
            "base_url": "https://www.thehindu.com",
            "sections": ["/news/national/", "/news/international/", "/opinion/", "/business/"],
            "rss": "https://www.thehindu.com/feeder/default.rss",
        },
        {
            "name": "NDTV",
            "slug": "ndtv",
            "base_url": "https://www.ndtv.com",
            "sections": ["/india-news", "/world-news", "/business", "/science", "/opinion"],
            "rss": "https://feeds.feedburner.com/ndtvnews-top-stories",
        },
        {
            "name": "Firstpost",
            "slug": "firstpost",
            "base_url": "https://www.firstpost.com",
            "sections": ["/politics", "/india", "/world", "/business", "/science-health"],
            "rss": "https://www.firstpost.com/feed",
        },
        {
            "name": "The Print",
            "slug": "the_print",
            "base_url": "https://theprint.in",
            "sections": ["/politics", "/india", "/opinion", "/economy", "/defence"],
            "rss": "https://theprint.in/feed/",
        },
        {
            "name": "The Quint",
            "slug": "the_quint",
            "base_url": "https://www.thequint.com",
            "sections": ["/news/politics", "/news/india", "/news/world", "/opinion"],
            "rss": "https://www.thequint.com/feed",
        },
        {
            "name": "Alt News",
            "slug": "alt_news",
            "base_url": "https://www.altnews.in",
            "sections": ["/latest-news/", "/hindi/"],
            "rss": "https://www.altnews.in/feed/",
        },
        {
            "name": "Moneycontrol",
            "slug": "moneycontrol",
            "base_url": "https://www.moneycontrol.com",
            "sections": ["/news/business/", "/news/economy/", "/news/politics/"],
            "rss": "https://www.moneycontrol.com/rss/business.xml",
        },
        {
            "name": "Economic Times",
            "slug": "economic_times",
            "base_url": "https://economictimes.indiatimes.com",
            "sections": ["/news/economy", "/news/politics", "/news/india", "/industry"],
            "rss": "https://economictimes.indiatimes.com/rssfeedstopstories.cms",
        },
        {
            "name": "Livemint",
            "slug": "livemint",
            "base_url": "https://www.livemint.com",
            "sections": ["/politics/", "/industry/", "/economy/"],
            "rss": "https://www.livemint.com/rss/news",
        },
        {
            "name": "Republic TV",
            "slug": "republic",
            "base_url": "https://www.republicworld.com",
            "sections": ["/india-news", "/world-news", "/politics"],
            "rss": "https://www.republicworld.com/feed",
        },
        {
            "name": "India Today",
            "slug": "india_today",
            "base_url": "https://www.indiatoday.in",
            "sections": ["/india", "/world", "/business", "/science"],
            "rss": "https://www.indiatoday.in/rss/home",
        },
        {
            "name": "ANI",
            "slug": "ani",
            "base_url": "https://aninews.in",
            "sections": ["/category/nationalnews/", "/category/worldnews/", "/category/sportsnews/"],
            "rss": "https://aninews.in/feed/",
        },
        {
            "name": "Outlook",
            "slug": "outlook",
            "base_url": "https://www.outlookindia.com",
            "sections": ["/national/", "/international/", "/business/"],
            "rss": "https://www.outlookindia.com/rss",
        },
        {
            "name": "Frontline",
            "slug": "frontline",
            "base_url": "https://frontline.thehindu.com",
            "sections": ["/politics/", "/society/", "/world/"],
            "rss": "https://frontline.thehindu.com/feeder/default.rss",
        },
        {
            "name": "Caravan",
            "slug": "caravan",
            "base_url": "https://caravanmagazine.in",
            "sections": ["/politics", "/reportage", "/report"],
        },
        {
            "name": "Tribune",
            "slug": "tribune",
            "base_url": "https://www.tribuneindia.com",
            "sections": ["/news/nation/", "/news/punjab/", "/news/world/"],
            "rss": "https://www.tribuneindia.com/rss/nation.xml",
        },
        {
            "name": "Deccan Herald",
            "slug": "deccan_herald",
            "base_url": "https://www.deccanherald.com",
            "sections": ["/india/", "/world/", "/opinion/"],
            "rss": "https://www.deccanherald.com/rss/india.xml",
        },
        {
            "name": "Telegraph",
            "slug": "telegraph",
            "base_url": "https://www.telegraphindia.com",
            "sections": ["/india/", "/world/", "/opinion/"],
            "rss": "https://www.telegraphindia.com/rss/nation.xml",
        },
        {
            "name": "Dainik Bhaskar",
            "slug": "dainik_bhaskar",
            "base_url": "https://www.bhaskar.com",
            "sections": ["/national/", "/state/"],
            "rss": "https://www.bhaskar.com/rss/national.xml",
        },
        {
            "name": "ABP News",
            "slug": "abp_news",
            "base_url": "https://www.abplive.com",
            "sections": ["/news/india/", "/news/world/"],
            "rss": "https://www.abplive.com/feeds/india",
        },
        {
            "name": "Aaj Tak",
            "slug": "aaj_tak",
            "base_url": "https://www.aajtak.in",
            "sections": ["/india/", "/world/"],
        },
    ]


def scrape_rss_for_year(outlet_config):
    """Scrape RSS feed for articles from target year."""
    rss_url = outlet_config.get("rss")
    if not rss_url:
        return []

    import feedparser

    articles = []
    try:
        rate_limit()
        feed = feedparser.parse(rss_url)
        for entry in feed.entries:
            url = entry.get("link", "")
            if not url:
                continue

            date_str = entry.get("published", "") or entry.get("updated", "")
            if str(YEAR) not in date_str and str(YEAR) not in url:
                continue

            title = entry.get("title", "")
            summary = entry.get("summary", "")

            articles.append({
                "canonical_url": url,
                "title": title,
                "subtitle": summary,
                "published_date": date_str,
                "outlet_slug": outlet_config["slug"],
                "source_type": "rss",
            })
    except Exception as e:
        logger.debug(f"RSS error for {outlet_config['name']}: {e}")

    return articles


def scrape_section_page(outlet_config, section_path):
    """Scrape a section page for article links."""
    base_url = outlet_config["base_url"]
    url = base_url.rstrip("/") + section_path

    resp = fetch(url)
    if not resp:
        return set()

    return extract_links_from_page(resp.text, base_url)


def scrape_year():
    """Main scraping function for the target year."""
    outlets = get_outlet_configs()
    total_inserted = 0
    total_fetched = 0

    logger.info(f"=== Scraping year {YEAR} ===")
    logger.info(f"Shard ID: {SHARD_ID}")
    logger.info(f"Outlets: {len(outlets)}")

    for outlet in outlets:
        outlet_name = outlet["name"]
        outlet_articles = 0

        logger.info(f"\n--- {outlet_name} ---")

        # 1. Try RSS first
        rss_articles = scrape_rss_for_year(outlet)
        for article in rss_articles:
            article["outlet_slug"] = outlet["slug"]
            enqueue_to_shard(article, SHARD_ID)
            outlet_articles += 1

        if rss_articles:
            logger.info(f"  RSS: {len(rss_articles)} articles queued")

        # 2. Scrape section pages
        for section in outlet.get("sections", []):
            links = scrape_section_page(outlet, section)
            year_links = [l for l in links if str(YEAR) in l or f"/{str(YEAR)[2:]}/" in l]

            for link in year_links[:50]:  # Limit per section
                article = extract_article(link)
                if article:
                    article["outlet_slug"] = outlet["slug"]
                    enqueue_to_shard(article, SHARD_ID)
                    outlet_articles += 1
                    total_fetched += 1

            if year_links:
                logger.info(f"  {section}: {len(year_links)} links found")

        total_inserted += outlet_articles
        logger.info(f"  {outlet_name} total: {outlet_articles} articles queued")

    logger.info(f"\n=== Year {YEAR} complete: {total_inserted} articles queued ===")
    return total_inserted


if __name__ == "__main__":
    scrape_year()
