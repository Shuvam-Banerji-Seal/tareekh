"""Deep supplemental scraper for 2021-2023 gaps.

Focuses on:
- More outlet archives (deeper pagination)
- Additional Wayback domains
- Section-specific scraping
- Event keyword search on live sites
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import json
import time
import re
import logging
import gc
from datetime import datetime
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from trafilatura import extract as trafilatura_extract
from trafilatura.metadata import extract_metadata

from db_queue import enqueue_batch_to_shard

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

RATE_LIMIT = 2
MIN_BODY = 200
CDX_BASE = "https://web.archive.org/cdx/search/cdx"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

SHARD_MAP = {2021: 25, 2022: 26, 2023: 27}

# Additional domains for CDX (regional, specialized)
EXTRA_CDX_DOMAINS = [
    ("www.thequint.com", "the_quint"),
    ("www.asianage.com", "asian_age"),
    ("www.dailypioneer.com", "the_pioneer"),
    ("www.millenniumpost.in", "millennium_post"),
    ("www.greaterkashmir.com", "greater_kashmir"),
    ("www.kashmirtimes.com", "kashmir_times"),
    ("www.assamtribune.com", "assam_tribune"),
    ("www.sentinelassam.com", "sentinel"),
    ("www.thesangaiexpress.com", "sangai_express"),
    ("www.morungexpress.com", "morung_express"),
    ("www.nagalandpost.com", "nagaland_post"),
    ("www.mizorampost.com", "mizoram_post"),
    ("www.shillongtimes.com", "shillong_times"),
    ("www.eastmojo.com", "east_mojo"),
    ("www.northeasttoday.in", "northeast_now"),
    ("www.twocircles.net", "two_circles"),
    ("www.sabrangindia.com", "sabrang"),
    ("www.youthkiawaaz.com", "youth_ki_awaaz"),
    ("www.groundreport.in", "ground_report"),
    ("www.article-14.com", "article14"),
    ("www.theprobe.in", "the_probe"),
    ("www.thelogicalindian.com", "logical_indian"),
    ("www.factly.in", "factly"),
    ("www.indiaspend.com", "india_spend"),
    ("www.moneylife.in", "moneylife"),
    ("www.medianama.com", "medianama"),
    ("www.inc42.com", "inc42"),
    ("www.huffingtonpost.in", "huffpost_india"),
    ("www.bbc.com/hindi", "bbc_hindi"),
    ("www.openthemagazine.com", "open_magazine"),
    ("www.tehelka.com", "tehelka"),
    ("www.epw.in", "epw"),
    ("www.mainstreamweekly.net", "mainstream"),
    ("www.feminisminindia.com", "feminism_india"),
    ("www.thebetterindia.com", "better_india"),
    ("www.kafila.org", "kafila"),
    ("www.thecitizen.in", "the_citizen"),
    ("www.newsclick.in", "newsclick"),
    ("www.newslaundry.com", "newslaundry"),
    ("caravanmagazine.in", "caravan"),
    ("www.barandbench.com", "bar_and_bench"),
    ("www.livelaw.in", "livewire"),
    ("www.boomlive.in", "boom_live"),
    ("www.altnews.in", "alt_news"),
    ("www.countercurrents.org", "countercurrents"),
    ("frontline.in", "frontline"),
    ("www.outlookindia.com", "outlook"),
    ("www.deccanherald.com", "deccan_herald"),
    ("www.telegraphindia.com", "the_telegraph"),
    ("www.tribuneindia.com", "the_tribune"),
    ("www.thestatesman.com", "the_statesman"),
    ("www.dnaindia.com", "dna_india"),
    ("www.mid-day.com", "mid_day"),
    ("www.oneindia.com", "oneindia"),
    ("www.sify.com", "sify"),
    ("www.rediff.com", "rediff"),
    ("www.newindianexpress.com", "new_indian_express"),
    ("www.news18.com", "news18"),
    ("www.business-standard.com", "business_standard"),
    ("www.moneycontrol.com", "moneycontrol"),
    ("www.livemint.com", "livemint"),
    ("economictimes.indiatimes.com", "economic_times"),
    ("www.firstpost.com", "firstpost"),
    ("www.indiatoday.in", "india_today"),
    ("scroll.in", "scroll"),
    ("theprint.in", "the_print"),
    ("thewire.in", "the_wire"),
    ("www.ndtv.com", "ndtv"),
    ("www.hindustantimes.com", "hindustan_times"),
    ("indianexpress.com", "indian_express"),
    ("www.thehindu.com", "the_hindu"),
    ("timesofindia.indiatimes.com", "toi"),
]

# Deep section URLs for more pagination
DEEP_SECTIONS = {
    "toi": [
        "https://timesofindia.indiatimes.com/india",
        "https://timesofindia.indiatimes.com/world",
        "https://timesofindia.indiatimes.com/business",
        "https://timesofindia.indiatimes.com/sports",
        "https://timesofindia.indiatimes.com/opinion",
        "https://timesofindia.indiatimes.com/education",
        "https://timesofindia.indiatimes.com/etimes",
        "https://timesofindia.indiatimes.com/city",
    ],
    "the_hindu": [
        "https://www.thehindu.com/news/national/",
        "https://www.thehindu.com/news/international/",
        "https://www.thehindu.com/opinion/",
        "https://www.thehindu.com/editorial/",
        "https://www.thehindu.com/business/",
        "https://www.thehindu.com/sport/",
        "https://www.thehindu.com/sci-tech/",
        "https://www.thehindu.com/entertainment/",
    ],
    "indian_express": [
        "https://indianexpress.com/section/india/",
        "https://indianexpress.com/section/world/",
        "https://indianexpress.com/section/opinion/",
        "https://indianexpress.com/section/politics/",
        "https://indianexpress.com/section/explained/",
        "https://indianexpress.com/section/business/",
        "https://indianexpress.com/section/technology/",
        "https://indianexpress.com/section/sports/",
    ],
    "hindustan_times": [
        "https://www.hindustantimes.com/india-news",
        "https://www.hindustantimes.com/world-news",
        "https://www.hindustantimes.com/opinion",
        "https://www.hindustantimes.com/business",
        "https://www.hindustantimes.com/sports",
        "https://www.hindustantimes.com/education",
        "https://www.hindustantimes.com/cities",
        "https://www.hindustantimes.com/entertainment",
    ],
    "ndtv": [
        "https://www.ndtv.com/india-news",
        "https://www.ndtv.com/world-news",
        "https://www.ndtv.com/business",
        "https://www.ndtv.com/science",
        "https://www.ndtv.com/sports",
        "https://www.ndtv.com/opinion",
        "https://www.ndtv.com/entertainment",
        "https://www.ndtv.com/tech",
    ],
    "the_wire": [
        "https://thewire.in/politics",
        "https://thewire.in/india",
        "https://thewire.in/world",
        "https://thewire.in/economy",
        "https://thewire.in/science",
        "https://thewire.in/culture",
        "https://thewire.in/health",
        "https://thewire.in/education",
    ],
    "scroll": [
        "https://scroll.in/category/politics",
        "https://scroll.in/category/india",
        "https://scroll.in/category/world",
        "https://scroll.in/category/culture",
        "https://scroll.in/category/business-and-economy",
        "https://scroll.in/category/film-and-tv",
        "https://scroll.in/category/science-and-environment",
    ],
    "the_print": [
        "https://theprint.in/national",
        "https://theprint.in/politics",
        "https://theprint.in/opinion",
        "https://theprint.in/explained",
        "https://theprint.in/world",
        "https://theprint.in/economy",
        "https://theprint.in/defence",
        "https://theprint.in/health",
    ],
    "firstpost": [
        "https://www.firstpost.com/category/india",
        "https://www.firstpost.com/category/world",
        "https://www.firstpost.com/category/politics",
        "https://www.firstpost.com/category/business",
        "https://www.firstpost.com/category/tech",
        "https://www.firstpost.com/category/sports",
        "https://www.firstpost.com/category/entertainment",
    ],
    "india_today": [
        "https://www.indiatoday.in/india",
        "https://www.indiatoday.in/world",
        "https://www.indiatoday.in/business",
        "https://www.indiatoday.in/science",
        "https://www.indiatoday.in/opinion",
        "https://www.indiatoday.in/sports",
        "https://www.indiatoday.in/education",
    ],
    "economic_times": [
        "https://economictimes.indiatimes.com/news/economy",
        "https://economictimes.indiatimes.com/industry",
        "https://economictimes.indiatimes.com/markets",
        "https://economictimes.indiatimes.com/news/politics",
        "https://economictimes.indiatimes.com/opinion",
        "https://economictimes.indiatimes.com/tech",
    ],
    "livemint": [
        "https://www.livemint.com/politics",
        "https://www.livemint.com/industry",
        "https://www.livemint.com/markets",
        "https://www.livemint.com/companies",
        "https://www.livemint.com/opinion",
    ],
    "moneycontrol": [
        "https://www.moneycontrol.com/news/business",
        "https://www.moneycontrol.com/news/economy",
        "https://www.moneycontrol.com/news/markets",
        "https://www.moneycontrol.com/news/ipo",
    ],
    "the_quint": [
        "https://www.thequint.com/news-politics",
        "https://www.thequint.com/news-india",
        "https://www.thequint.com/tech",
        "https://www.thequint.com/news-world",
    ],
}


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch_url(session, url, retries=2, timeout=20):
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=timeout, allow_redirects=True)
            if resp.status_code == 200:
                return resp
        except:
            time.sleep(1)
    return None


def extract_article_data(html, url):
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

    author = meta.author if meta and meta.author else None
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
            "/gallery/", "/video/", "#", "javascript:"]
    if any(s in path for s in skip):
        return False
    return len(path) > 15 or re.search(r"/\d{5,}", url) or re.search(r"-\d{5,}$", url)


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
        "telegraphindia.com": "the_telegraph",
        "tribuneindia.com": "the_tribune",
        "outlookindia.com": "outlook",
        "newindianexpress.com": "new_indian_express",
        "news18.com": "news18",
        "moneycontrol.com": "moneycontrol",
        "business-standard.com": "business_standard",
        "dnaindia.com": "dna_india",
        "mid-day.com": "mid_day",
        "rediff.com": "rediff",
        "oneindia.com": "oneindia",
        "altnews.in": "alt_news",
        "newslaundry.com": "newslaundry",
        "caravanmagazine.in": "caravan",
        "frontline.in": "frontline",
        "countercurrents.org": "countercurrents",
        "boomlive.in": "boom_live",
        "barandbench.com": "bar_and_bench",
        "livelaw.in": "livewire",
        "newsclick.in": "newsclick",
        "thecitizen.in": "the_citizen",
        "thequint.com": "the_quint",
        "sabrangindia.com": "sabrang",
    }
    for key, slug in mapping.items():
        if key in domain:
            return slug
    return domain.replace(".", "_")


def is_target_date(date_str, target_year):
    if not date_str:
        return False
    try:
        return date_str[:4] == str(target_year)
    except:
        return False


# Strategy A: Deeper CDX with more URL patterns
def deep_cdx_scrape(session, target_year, seen_urls, target_count):
    """More aggressive CDX scraping with varied URL patterns."""
    articles = []
    patterns = [
        "*/news/*", "*/article/*", "*/story/*", "*/opinion/*",
        "*/india/*", "*/world/*", "*/politics/*", "*/business/*",
        "*/editorial/*", "*/column/*", "*/analysis/*", "*/feature/*",
    ]

    for domain, slug in EXTRA_CDX_DOMAINS:
        if len(articles) >= target_count:
            break

        for pattern in patterns:
            if len(articles) >= target_count:
                break

            cdx_url = (
                f"{CDX_BASE}?url={domain}/{pattern}"
                f"&from={target_year}0101&to={target_year}1231"
                f"&output=json&fl=timestamp,original,statuscode"
                f"&filter=statuscode:200"
                f"&limit=100&collapse=urlkey"
            )

            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(cdx_url, timeout=60)
                if resp.status_code != 200:
                    continue
                data = resp.json()
                if len(data) < 2:
                    continue
                entries = data[1:]
            except:
                continue

            for entry in entries:
                if len(articles) >= target_count:
                    break

                timestamp, original_url = entry[0], entry[1]
                if original_url in seen_urls:
                    continue
                if not is_article_url(original_url):
                    continue
                seen_urls.add(original_url)

                wb_url = f"https://web.archive.org/web/{timestamp}id_/{original_url}"
                time.sleep(RATE_LIMIT)
                try:
                    resp = session.get(wb_url, timeout=45)
                    if resp.status_code != 200:
                        continue
                except:
                    continue

                data = extract_article_data(resp.text, original_url)
                if not data:
                    continue

                date = data["published_date"]
                if not date:
                    date = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"
                if not is_target_date(date, target_year):
                    continue

                article = {
                    "canonical_url": original_url,
                    "title": data["title"],
                    "body_text": data["body_text"],
                    "published_date": date,
                    "outlet_slug": slug,
                    "source_type": "wayback",
                    "author": data.get("author"),
                    "word_count": data.get("word_count"),
                }
                articles.append(article)

                if len(articles) % 25 == 0:
                    logger.info(f"    [Deep CDX] {len(articles)} articles for {target_year}")

            gc.collect()

    return articles


# Strategy B: Deeper section pagination
def deep_section_scrape(session, target_year, seen_urls, target_count):
    """Scrape deeper into outlet section pages."""
    articles = []

    for slug, urls in DEEP_SECTIONS.items():
        if len(articles) >= target_count:
            break

        for section_url in urls:
            if len(articles) >= target_count:
                break

            for page in range(1, 100):
                if len(articles) >= target_count:
                    break

                # Try different pagination patterns
                if page == 1:
                    url = section_url
                elif "?" in section_url:
                    url = f"{section_url}&page={page}"
                elif section_url.endswith("/"):
                    url = f"{section_url}page/{page}/"
                else:
                    url = f"{section_url}/page/{page}/"

                time.sleep(RATE_LIMIT)
                resp = fetch_url(session, url, timeout=15)
                if not resp:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                base = f"https://{urlparse(section_url).netloc}"
                links = set()

                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if href.startswith("/"):
                        href = base + href
                    if base in href and is_article_url(href):
                        links.add(href.split("?")[0].split("#")[0])

                if not links:
                    break

                page_new = 0
                for link in links:
                    if len(articles) >= target_count:
                        break
                    if link in seen_urls:
                        continue
                    seen_urls.add(link)

                    time.sleep(RATE_LIMIT)
                    resp2 = fetch_url(session, link, timeout=15)
                    if not resp2:
                        continue

                    data = extract_article_data(resp2.text, link)
                    if not data:
                        continue

                    if data["published_date"] and not is_target_date(data["published_date"], target_year):
                        continue

                    if not data["published_date"]:
                        data["published_date"] = f"{target_year}-06-15"

                    article = {
                        "canonical_url": link,
                        "title": data["title"],
                        "body_text": data["body_text"],
                        "published_date": data["published_date"],
                        "outlet_slug": slug,
                        "source_type": "direct_scrape",
                        "author": data.get("author"),
                        "word_count": data.get("word_count"),
                    }
                    articles.append(article)
                    page_new += 1

                if page_new == 0:
                    break

                gc.collect()

    return articles


# Strategy C: Additional RSS feeds
def extra_rss_scrape(session, target_year, seen_urls, target_count):
    """More RSS feeds including section-specific ones."""
    import feedparser

    extra_feeds = [
        ("https://www.thehindu.com/news/national/feeder/default.rss", "the_hindu"),
        ("https://www.thehindu.com/news/international/feeder/default.rss", "the_hindu"),
        ("https://www.thehindu.com/business/feeder/default.rss", "the_hindu"),
        ("https://indianexpress.com/section/india/feed/", "indian_express"),
        ("https://indianexpress.com/section/world/feed/", "indian_express"),
        ("https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml", "hindustan_times"),
        ("https://www.hindustantimes.com/feeds/rss/world-news/rssfeed.xml", "hindustan_times"),
        ("https://timesofindia.indiatimes.com/rssfeeds/296589292.cms", "toi"),
        ("https://timesofindia.indiatimes.com/rssfeeds/-2128936835.cms", "toi"),
        ("https://thewire.in/politics/feed", "the_wire"),
        ("https://thewire.in/india/feed", "the_wire"),
        ("https://thewire.in/world/feed", "the_wire"),
        ("https://scroll.in/feed", "scroll"),
        ("https://theprint.in/feed", "the_print"),
        ("https://www.firstpost.com/feed", "firstpost"),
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
        ("https://feeds.feedburner.com/ndtvnews-latest", "ndtv"),
        ("https://feeds.feedburner.com/ndtvnews-top-stories", "ndtv"),
        ("https://feeds.feedburner.com/ndtvindia-latest", "ndtv"),
        ("https://www.moneycontrol.com/rss/business.xml", "moneycontrol"),
        ("https://www.deccanherald.com/rss/india.rss", "deccan_herald"),
        ("https://www.deccanherald.com/rss/world.rss", "deccan_herald"),
    ]

    articles = []

    for feed_url, slug in extra_feeds:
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

            published = entry.get("published", "") or entry.get("updated", "")
            date_str = None
            if published:
                for fmt in ["%a, %d %b %Y %H:%M:%S %z", "%Y-%m-%dT%H:%M:%S%z",
                            "%Y-%m-%d", "%B %d, %Y"]:
                    try:
                        dt = datetime.strptime(published.strip(), fmt)
                        date_str = dt.strftime("%Y-%m-%d")
                        break
                    except:
                        continue

            if date_str and not is_target_date(date_str, target_year):
                continue

            time.sleep(RATE_LIMIT)
            resp = fetch_url(session, url, timeout=15)
            if not resp:
                continue

            data = extract_article_data(resp.text, url)
            if not data:
                continue

            if not data["published_date"]:
                data["published_date"] = date_str or f"{target_year}-06-15"

            article = {
                "canonical_url": url,
                "title": data["title"],
                "body_text": data["body_text"],
                "published_date": data["published_date"],
                "outlet_slug": slug,
                "source_type": "rss",
                "author": data.get("author"),
                "word_count": data.get("word_count"),
            }
            articles.append(article)

    return articles


def scrape_year_deep(target_year, needed):
    """Run deep supplemental strategies for a year."""
    logger.info(f"\n{'='*70}")
    logger.info(f"DEEP SCRAPE FOR {target_year} (need ~{needed} more)")
    logger.info(f"{'='*70}")

    session = get_session()
    seen_urls = set()
    all_articles = []
    shard_id = SHARD_MAP[target_year]

    # Strategy A: Deep CDX
    logger.info(f"\n--- Deep CDX Scrape ---")
    remaining = needed - len(all_articles)
    if remaining > 0:
        articles = deep_cdx_scrape(session, target_year, seen_urls, remaining + 100)
        all_articles.extend(articles)
        logger.info(f"  Deep CDX: {len(articles)} articles")

    # Strategy B: Deep sections
    logger.info(f"\n--- Deep Section Scrape ---")
    remaining = needed - len(all_articles)
    if remaining > 0:
        articles = deep_section_scrape(session, target_year, seen_urls, remaining + 100)
        all_articles.extend(articles)
        logger.info(f"  Deep sections: {len(articles)} articles")

    # Strategy C: Extra RSS
    logger.info(f"\n--- Extra RSS Scrape ---")
    remaining = needed - len(all_articles)
    if remaining > 0:
        articles = extra_rss_scrape(session, target_year, seen_urls, remaining + 100)
        all_articles.extend(articles)
        logger.info(f"  Extra RSS: {len(articles)} articles")

    # Write to shard
    logger.info(f"\nWriting {len(all_articles)} articles to shard {shard_id}...")
    enqueue_batch_to_shard(all_articles, shard_id)

    logger.info(f"\n{target_year} DEEP SUMMARY:")
    logger.info(f"  Articles queued: {len(all_articles)}")
    logger.info(f"  Written to shard_{shard_id:03d}.jsonl")

    return len(all_articles)


def main():
    logger.info("Deep supplemental scrape for 2021, 2022, 2023")

    # Estimate how many more we need (with buffer)
    # After main script, we'll have some. This adds more.
    results = {}
    for year in [2021, 2022, 2023]:
        count = scrape_year_deep(year, 600)  # aim for 600 more per year
        results[year] = count

    logger.info(f"\n{'='*70}")
    logger.info("DEEP SCRAPE RESULTS:")
    for year, count in results.items():
        logger.info(f"  {year}: {count} articles queued")
    logger.info(f"{'='*70}")


if __name__ == "__main__":
    main()
