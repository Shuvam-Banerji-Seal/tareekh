"""Gap-filler using Google News, direct site scraping, and Wayback fallback.

Targets 2021, 2022, 2023 with 1000+ articles per year.
Writes to shard 25 (2021), 26 (2022), 27 (2023).
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import time
import re
import logging
import gc
import json
from datetime import datetime, timedelta
from urllib.parse import urlparse, quote_plus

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
    "Accept-Language": "en-US,en;q=0.9",
}

# Key search terms for each year
SEARCH_TERMS = {
    2021: [
        "India COVID second wave 2021",
        "India farmers protest 2021",
        "Bengal elections 2021 results",
        "Pegasus spyware India 2021",
        "India vaccination campaign 2021",
        "India oxygen shortage 2021",
        "Tokyo Olympics India 2021",
        "India China Ladakh 2021",
        "Farm laws repeal India 2021",
        "Delta variant India 2021",
        "Uttarakhand flood 2021",
        "Lakhimpur Kheri 2021",
        "India economy recovery 2021",
        "COP26 India 2021",
        "India Pakistan ceasefire 2021",
        "Central Vista project 2021",
        "Supreme Court India 2021",
        "Rahul Gandhi 2021",
        "PM Modi 2021",
        "BJP 2021",
        "Congress party 2021",
        "Indian politics 2021",
        "India news 2021",
        "Indian economy 2021",
        "India foreign policy 2021",
    ],
    2022: [
        "India hijab controversy Karnataka 2022",
        "Agnipath scheme India 2022",
        "BJP wins UP elections 2022",
        "Russia Ukraine war India 2022",
        "Gyanvapi mosque survey 2022",
        "Maharashtra political crisis 2022",
        "Shiv Sena split 2022",
        "Rahul Gandhi Bharat Jodo 2022",
        "Delhi liquor policy 2022",
        "India 5G launch 2022",
        "Digital rupee India 2022",
        "Heatwave India 2022",
        "Morbi bridge collapse 2022",
        "Assam floods 2022",
        "Sedition law India 2022",
        "India G20 presidency 2022",
        "Nupur Sharma controversy 2022",
        "Hate speech India 2022",
        "ED raids India 2022",
        "Kashi Vishwanath corridor 2022",
        "India defense exports 2022",
        "Uniform civil code 2022",
        "Supreme Court India 2022",
        "Indian politics 2022",
        "India news 2022",
    ],
    2023: [
        "Manipur violence 2023",
        "Chandrayaan 3 moon landing 2023",
        "G20 summit Delhi 2023",
        "Wrestlers protest India 2023",
        "Rahul Gandhi disqualification 2023",
        "Congress wins Karnataka 2023",
        "Article 370 Supreme Court 2023",
        "Same sex marriage India 2023",
        "Adani Hindenburg crisis 2023",
        "Odisha train accident 2023",
        "India Canada diplomatic row 2023",
        "Israel Hamas war India 2023",
        "Parliament special session 2023",
        "New parliament building 2023",
        "Digital personal data bill 2023",
        "India Middle East corridor 2023",
        "Uttarakhand tunnel rescue 2023",
        "Cricket World Cup India 2023",
        "Madhya Pradesh elections 2023",
        "Rajasthan elections 2023",
        "Telangana elections 2023",
        "Chhattisgarh elections 2023",
        "Mizoram elections 2023",
        "Supreme Court India 2023",
        "Indian politics 2023",
        "India news 2023",
        "Indian economy 2023",
    ],
}

# RSS feeds that work well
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
    ("https://www.kafila.org/feed", "kafila"),
    ("https://www.feminisminindia.com/feed", "feminism_india"),
    ("https://www.thebetterindia.com/feed", "better_india"),
    ("https://www.indiaspend.com/feed", "india_spend"),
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
    ("https://www.asianage.com/rss/india", "asian_age"),
    ("https://www.millenniumpost.in/rss/nation", "millennium_post"),
    ("https://www.dailypioneer.com/rss/nation.xml", "the_pioneer"),
    ("https://www.thehansindia.com/rss/national", "hans_india"),
    ("https://www.thestatesman.com/rss/india", "the_statesman"),
    ("https://www.mid-day.com/rss/national", "mid_day"),
    ("https://www.oneindia.com/rss/india", "oneindia"),
    ("https://www.sify.com/rss/india", "sify"),
    ("https://www.rediff.com/rss/india", "rediff"),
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
    return len(path) > 15 or re.search(r"/\d{5,}", url) or re.search(r"-\d{5,}$", url)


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
        "kafila.org": "kafila",
        "feminisminindia.com": "feminism_india",
        "thebetterindia.com": "better_india",
        "indiaspend.com": "india_spend",
        "asianage.com": "asian_age",
        "millenniumpost.in": "millennium_post",
        "dailypioneer.com": "the_pioneer",
        "thehansindia.com": "hans_india",
        "thestatesman.com": "the_statesman",
    }
    for key, slug in mapping.items():
        if key in domain:
            return slug
    return domain.replace(".", "_")


# Strategy 1: RSS Feed Archives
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

            if len(articles) % 50 == 0:
                logger.info(f"    RSS: {len(articles)} articles")

    return articles


# Strategy 2: Google News Search
def scrape_google_news(session, target_year, seen_urls, target_count):
    """Search Google News for articles from target year."""
    articles = []
    terms = SEARCH_TERMS.get(target_year, [])
    logger.info(f"  Searching Google News...")

    for term in terms:
        if len(articles) >= target_count:
            break

        # Use Google News search with date range
        start_date = f"{target_year}-01-01"
        end_date = f"{target_year}-12-31"
        query = f"{term} site:ndtv.com OR site:thehindu.com OR site:indianexpress.com OR site:hindustantimes.com OR site:timesofindia.indiatimes.com"

        # Try different search approaches
        search_urls = [
            f"https://www.google.com/search?q={quote_plus(query)}&tbs=cdr:1,cd_min:{start_date},cd_max:{end_date}&num=20",
            f"https://news.google.com/search?q={quote_plus(term)}&hl=en-IN&gl=IN&ceid=IN:en",
        ]

        for search_url in search_urls:
            if len(articles) >= target_count:
                break

            time.sleep(RATE_LIMIT)
            resp = fetch_url(session, search_url)
            if not resp:
                continue

            soup = BeautifulSoup(resp.text, "lxml")
            links = set()

            for a in soup.find_all("a", href=True):
                href = a["href"]
                if href.startswith("/url?q="):
                    href = href.split("/url?q=")[1].split("&")[0]
                if is_article_url(href):
                    links.add(href.split("?")[0].split("#")[0])

            for link in links:
                if len(articles) >= target_count:
                    break
                if link in seen_urls:
                    continue
                seen_urls.add(link)

                time.sleep(RATE_LIMIT)
                resp2 = fetch_url(session, link)
                if not resp2:
                    continue

                data = extract_article(resp2.text, link)
                if not data:
                    continue

                if not is_target_date(data["published_date"], target_year):
                    continue

                outlet_slug = derive_outlet_slug(link)
                article = {
                    "canonical_url": link,
                    "title": data["title"],
                    "body_text": data["body_text"],
                    "published_date": data["published_date"],
                    "outlet_slug": outlet_slug,
                    "source_type": "direct_scrape",
                    "author": data.get("author"),
                    "word_count": data.get("word_count"),
                }
                articles.append(article)

                if len(articles) % 25 == 0:
                    logger.info(f"    Google: {len(articles)} articles")

    return articles


# Strategy 3: Direct Archive Scraping with date verification
def scrape_direct_archives(session, target_year, seen_urls, target_count):
    """Scrape archive pages from major outlets, checking dates."""
    articles = []
    logger.info(f"  Scraping direct archives...")

    # Section URLs with pagination
    sections = [
        # The Wire - good archive pages
        ("https://thewire.in/india/page/{N}/", "the_wire"),
        ("https://thewire.in/politics/page/{N}/", "the_wire"),
        ("https://thewire.in/world/page/{N}/", "the_wire"),
        ("https://thewire.in/economy/page/{N}/", "the_wire"),
        ("https://thewire.in/science/page/{N}/", "the_wire"),
        ("https://thewire.in/culture/page/{N}/", "the_wire"),
        # Scroll
        ("https://scroll.in/category/india/page/{N}", "scroll"),
        ("https://scroll.in/category/politics/page/{N}", "scroll"),
        ("https://scroll.in/category/world/page/{N}", "scroll"),
        ("https://scroll.in/category/business-and-economy/page/{N}", "scroll"),
        # The Print
        ("https://theprint.in/national/page/{N}/", "the_print"),
        ("https://theprint.in/politics/page/{N}/", "the_print"),
        ("https://theprint.in/opinion/page/{N}/", "the_print"),
        ("https://theprint.in/explained/page/{N}/", "the_print"),
        # Firstpost
        ("https://www.firstpost.com/category/india/page/{N}", "firstpost"),
        ("https://www.firstpost.com/category/world/page/{N}", "firstpost"),
        ("https://www.firstpost.com/category/politics/page/{N}", "firstpost"),
        # Alt News
        ("https://www.altnews.in/category/news/page/{N}/", "alt_news"),
        ("https://www.altnews.in/fact-check/page/{N}/", "alt_news"),
        # Boom Live
        ("https://www.boomlive.in/category/india/page/{N}", "boom_live"),
        # Newsclick
        ("https://www.newsclick.in/india/page/{N}", "newsclick"),
        ("https://www.newsclick.in/world/page/{N}", "newsclick"),
        # Newslaundry
        ("https://www.newslaundry.com/category/india/page/{N}", "newslaundry"),
        # Countercurrents
        ("https://countercurrents.org/category/india/page/{N}", "countercurrents"),
        ("https://countercurrents.org/category/world/page/{N}", "countercurrents"),
        # Frontline
        ("https://frontline.in/the-nation/page/{N}/", "frontline"),
        ("https://frontline.in/world/page/{N}/", "frontline"),
        # Caravan
        ("https://caravanmagazine.in/category/politics/page/{N}", "caravan"),
        # The Citizen
        ("https://www.thecitizen.in/index.php/news/page/{N}", "the_citizen"),
        # Bar and Bench
        ("https://www.barandbench.com/news/page/{N}", "bar_and_bench"),
        # LiveLaw
        ("https://www.livelaw.in/top-stories/page/{N}", "livewire"),
        # Kafila
        ("https://www.kafila.org/page/{N}", "kafila"),
        # Sabrang
        ("https://www.sabrangindia.com/category/india/page/{N}", "sabrang"),
        # Youth Ki Awaaz
        ("https://www.youthkiawaaz.com/category/india/page/{N}", "youth_ki_awaaz"),
        # Feminism India
        ("https://www.feminisminindia.com/category/india/page/{N}", "feminism_india"),
        # Better India
        ("https://www.thebetterindia.com/category/india/page/{N}", "better_india"),
        # India Spend
        ("https://www.indiaspend.com/category/india/page/{N}", "india_spend"),
    ]

    for base_url, slug in sections:
        if len(articles) >= target_count:
            break

        no_new_streak = 0
        for page in range(1, 200):
            if len(articles) >= target_count:
                break

            url = base_url.replace("{N}", str(page))
            time.sleep(RATE_LIMIT)

            resp = fetch_url(session, url)
            if not resp:
                break

            soup = BeautifulSoup(resp.text, "lxml")
            base = f"https://{urlparse(base_url).netloc}"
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

                time.sleep(RATE_LIMIT * 0.5)
                resp2 = fetch_url(session, link)
                if not resp2:
                    continue

                data = extract_article(resp2.text, link)
                if not data:
                    continue

                if not is_target_date(data["published_date"], target_year):
                    continue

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

                if len(articles) % 25 == 0:
                    logger.info(f"    Direct: {len(articles)} articles")

            if page_new == 0:
                no_new_streak += 1
                if no_new_streak >= 2:
                    break
            else:
                no_new_streak = 0

    return articles


# Strategy 4: Wayback Machine with retry
def scrape_wayback(session, target_year, seen_urls, target_count):
    """Try Wayback Machine CDX API with retry."""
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
        ("economictimes.indiatimes.com", "economic_times"),
        ("livemint.com", "livemint"),
        ("deccanherald.com", "deccan_herald"),
        ("telegraphindia.com", "the_telegraph"),
        ("tribuneindia.com", "the_tribune"),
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
                f"&limit=200&collapse=urlkey"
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

            for entry in article_entries[:100]:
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

    # Strategy 1: RSS Feeds
    articles = scrape_rss_feeds(session, target_year, seen_urls, target_count - len(all_articles))
    all_articles.extend(articles)
    logger.info(f"  RSS: {len(articles)} articles (total: {len(all_articles)})")

    # Strategy 2: Google News
    articles = scrape_google_news(session, target_year, seen_urls, target_count - len(all_articles))
    all_articles.extend(articles)
    logger.info(f"  Google: {len(articles)} articles (total: {len(all_articles)})")

    # Strategy 3: Direct Archives
    articles = scrape_direct_archives(session, target_year, seen_urls, target_count - len(all_articles))
    all_articles.extend(articles)
    logger.info(f"  Direct: {len(articles)} articles (total: {len(all_articles)})")

    # Strategy 4: Wayback Machine
    articles = scrape_wayback(session, target_year, seen_urls, target_count - len(all_articles))
    all_articles.extend(articles)
    logger.info(f"  Wayback: {len(articles)} articles (total: {len(all_articles)})")

    # Write to shard
    logger.info(f"\nWriting {len(all_articles)} articles to shard {shard_id}...")
    enqueue_batch_to_shard(all_articles, shard_id)

    logger.info(f"{target_year}: {len(all_articles)} articles queued to shard_{shard_id:03d}.jsonl")
    return len(all_articles)


def main():
    logger.info("Gap-filling scrape for 2021, 2022, 2023")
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
