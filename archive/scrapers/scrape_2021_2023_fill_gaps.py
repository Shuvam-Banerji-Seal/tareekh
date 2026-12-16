"""Fill article gaps for 2021, 2022, 2023 using multiple strategies.

Strategies:
1. Wayback Machine CDX API for all major Indian news domains
2. NDTV sitemap: https://www.ndtv.com/sitemap.xml?yyyy=YYYY&mm=MM
3. Direct archive pages from all outlets
4. RSS feed archives
5. Key events search via Wayback

Writes to shard queue (shard 25=2021, 26=2022, 27=2023).
"""

import sys
import os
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

from db_queue import enqueue_to_shard, enqueue_batch_to_shard

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

RATE_LIMIT = 2
MIN_BODY = 200
CDX_BASE = "https://web.archive.org/cdx/search/cdx"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Shard IDs per year
SHARD_MAP = {2021: 25, 2022: 26, 2023: 27}

# Major Indian news domains for CDX queries
CDX_DOMAINS = [
    ("timesofindia.indiatimes.com", "toi"),
    ("www.thehindu.com", "the_hindu"),
    ("indianexpress.com", "indian_express"),
    ("www.hindustantimes.com", "hindustan_times"),
    ("www.ndtv.com", "ndtv"),
    ("economictimes.indiatimes.com", "economic_times"),
    ("www.firstpost.com", "firstpost"),
    ("www.indiatoday.in", "india_today"),
    ("thewire.in", "the_wire"),
    ("scroll.in", "scroll"),
    ("theprint.in", "the_print"),
    ("www.livemint.com", "livemint"),
    ("www.deccanherald.com", "deccan_herald"),
    ("www.telegraphindia.com", "the_telegraph"),
    ("www.tribuneindia.com", "the_tribune"),
    ("www.outlookindia.com", "outlook"),
    ("www.newindianexpress.com", "new_indian_express"),
    ("www.news18.com", "news18"),
    ("www.moneycontrol.com", "moneycontrol"),
    ("www.business-standard.com", "business_standard"),
    ("www.dnaindia.com", "dna_india"),
    ("www.mid-day.com", "mid_day"),
    ("www.rediff.com", "rediff"),
    ("www.sify.com", "sify"),
    ("www.oneindia.com", "oneindia"),
    ("www.thestatesman.com", "the_statesman"),
    ("www.altnews.in", "alt_news"),
    ("www.newslaundry.com", "newslaundry"),
    ("caravanmagazine.in", "caravan"),
    ("frontline.thehindu.com", "frontline"),
    ("countercurrents.org", "countercurrents"),
    ("www.boomlive.in", "boom_live"),
    ("www.barandbench.com", "bar_and_bench"),
    ("www.livelaw.in", "livewire"),
    ("www.newsclick.in", "newsclick"),
    ("www.thecitizen.in", "the_citizen"),
    ("www.kafila.org", "kafila"),
    ("www.feminisminindia.com", "feminism_india"),
    ("www.thebetterindia.com", "better_india"),
    ("www.indiaspend.com", "india_spend"),
    ("www.asianage.com", "asian_age"),
    ("www.dailypioneer.com", "the_pioneer"),
    ("www.millenniumpost.in", "millennium_post"),
    ("www.northeasttoday.in", "northeast_now"),
    ("www.sentinelassam.com", "sentinel"),
    ("www.assamtribune.com", "assam_tribune"),
    ("www.thesangaiexpress.com", "sangai_express"),
    ("www.morungexpress.com", "morung_express"),
    ("www.kashmirtimes.com", "kashmir_times"),
    ("www.greaterkashmir.com", "greater_kashmir"),
]

# Key events for targeted searching
KEY_EVENTS = {
    2021: [
        "covid-second-wave-india",
        "farmers-protest-delhi",
        "bengal-elections-2021",
        "pegasus-spyware-india",
        "oxygen-shortage-india",
        "vaccination-campaign-india",
        "west-bengal-assembly-election",
        "farm-laws-repeal",
        "delta-variant-india",
        "tokyo-olympics-india",
        "afghanistan-taliban-2021",
        "uttarakhand-flash-flood",
        "cyclone-yaas",
        "cyclone-tauktae",
        "farmer-protest-singhu-border",
        "lakhimpur-kheri-violence",
        "kashmir-delimitation",
        "india-pakistan-ceasefire",
        "up-panchayat-elections",
        "supreme-court-farm-laws",
        "central-vista-project",
        "love-jihad-laws",
        "isro-commercial-launch",
        "digital-india-mission",
        "atmanirbhar-bharat",
        "india-china-standoff-ladakh",
        "quad-summit-2021",
        "cop26-glasgow-india",
        "economy-gdp-recovery",
        "second-covid-lockdown",
    ],
    2022: [
        "hijab-controversy-karnataka",
        "agnipath-scheme-military",
        "bjp-wins-uttar-pradesh",
        "russia-ukraine-war-india",
        "supreme-court-nupur-sharma",
        "hate-speech-cases-india",
        "ed-raids-opposition",
        "mohan-bhagwat-mosque-visit",
        "population-bill-india",
        "sedition-law-suspended",
        "india-semiconductor-mission",
        "g20-presidency-india",
        "chandrayaan-3-preparation",
        "kashi-vishwanath-corridor",
        "gyanvapi-mosque-survey",
        "maharashtra-political-crisis",
        "shiv-sena-split",
        "delhi-liquor-policy-scam",
        "rahul-gandhi-bharat-jodo",
        "uttarakhand-uniform-civil-code",
        "free-food-grain-scheme",
        "digital-rupee-launch",
        "5g-launch-india",
        "monkeypox-india",
        "heatwave-india-2022",
        "assam-floods-2022",
        "morbi-bridge-collapse",
        "jammu-kashmir-targeted-killings",
        "amrit-bharat-station-scheme",
        "india-defense-exports",
        "manipur-violence-beginnings",
        "afghanistan-women-protests",
    ],
    2023: [
        "manipur-violence-ethnic",
        "chandrayaan-3-moon-landing",
        "g20-summit-delhi",
        "wrestlers-protest-jantar-mantar",
        "rahul-gandhi-disqualification",
        "congress-wins-karnataka",
        "uniform-civil-code-bill",
        "article-370-supreme-court",
        "same-sex-marriage-verdict",
        "chandrayaan-3-vikram-lander",
        "adani-hindenburg-crisis",
        "railway-accident-odisha",
        "manipur-video-viral",
        "delhi-excise-policy-ed",
        "bharat-jodo-nyay-yatra",
        "india-canada-diplomatic-row",
        "israel-hamas-war-india",
        "chandrayaan-3-pragyan-rover",
        "lok-sabha-no-confidence-motion",
        "india-lunar-mission",
        "delhi-riots-2023",
        "uttarakhand-tunnel-rescue",
        "india-australia-cricket-world-cup",
        "parliament-special-session",
        "new-parliament-building",
        "tribal-welfare-schemes",
        "digital-personal-data-bill",
        "india-middle-east-corridor",
        "india-us-defense-deal",
        "mizoram-elections-2023",
        "madhya-pradesh-elections-2023",
        "rajasthan-elections-2023",
        "chhattisgarh-elections-2023",
        "telangana-elections-2023",
    ],
}

# Direct archive URLs per outlet (archive pages that list articles)
ARCHIVE_URLS = {
    "toi": [
        "https://timesofindia.indiatimes.com/india",
        "https://timesofindia.indiatimes.com/world",
        "https://timesofindia.indiatimes.com/business",
        "https://timesofindia.indiatimes.com/opinion",
    ],
    "the_hindu": [
        "https://www.thehindu.com/news/national/",
        "https://www.thehindu.com/news/international/",
        "https://www.thehindu.com/opinion/",
        "https://www.thehindu.com/business/",
    ],
    "indian_express": [
        "https://indianexpress.com/section/india/",
        "https://indianexpress.com/section/world/",
        "https://indianexpress.com/section/opinion/",
        "https://indianexpress.com/section/politics/",
    ],
    "hindustan_times": [
        "https://www.hindustantimes.com/india-news",
        "https://www.hindustantimes.com/world-news",
        "https://www.hindustantimes.com/opinion",
    ],
    "ndtv": [
        "https://www.ndtv.com/india-news",
        "https://www.ndtv.com/world-news",
        "https://www.ndtv.com/business",
        "https://www.ndtv.com/opinion",
    ],
    "the_wire": [
        "https://thewire.in/politics",
        "https://thewire.in/india",
        "https://thewire.in/world",
        "https://thewire.in/economy",
    ],
    "scroll": [
        "https://scroll.in/category/politics",
        "https://scroll.in/category/india",
        "https://scroll.in/category/world",
    ],
    "the_print": [
        "https://theprint.in/national",
        "https://theprint.in/politics",
        "https://theprint.in/opinion",
    ],
    "firstpost": [
        "https://www.firstpost.com/category/india",
        "https://www.firstpost.com/category/world",
        "https://www.firstpost.com/category/politics",
    ],
    "india_today": [
        "https://www.indiatoday.in/india",
        "https://www.indiatoday.in/world",
        "https://www.indiatoday.in/business",
    ],
    "economic_times": [
        "https://economictimes.indiatimes.com/news/economy",
        "https://economictimes.indiatimes.com/industry",
        "https://economictimes.indiatimes.com/news/politics",
    ],
    "livemint": [
        "https://www.livemint.com/politics",
        "https://www.livemint.com/industry",
    ],
    "moneycontrol": [
        "https://www.moneycontrol.com/news/business",
        "https://www.moneycontrol.com/news/economy",
    ],
}

# RSS feeds
RSS_FEEDS = [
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
    ("https://thewire.in/feed", "the_wire"),
    ("https://thewire.in/politics/feed", "the_wire"),
    ("https://thewire.in/india/feed", "the_wire"),
    ("https://scroll.in/feed", "scroll"),
    ("https://theprint.in/feed", "the_print"),
    ("https://www.firstpost.com/feed", "firstpost"),
    ("https://www.indiatoday.in/rss/home", "india_today"),
    ("https://www.indiatoday.in/rss/india", "india_today"),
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
]


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch_url(session, url, retries=2, timeout=30):
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=timeout, allow_redirects=True)
            if resp.status_code == 200:
                return resp
            elif resp.status_code in (503, 429):
                time.sleep(2 ** (attempt + 1))
                continue
        except Exception as e:
            logger.debug(f"Fetch error {url}: {e}")
            time.sleep(1)
    return None


def extract_article_data(html, url):
    """Extract article content from HTML."""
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
        for tag in ["article:published_time", "datePublished", "publish-date"]:
            m = soup.find("meta", property=tag) or soup.find("meta", attrs={"name": tag})
            if m and m.get("content"):
                date = m["content"][:10]
                break
        if not date:
            time_tag = soup.find("time")
            if time_tag and time_tag.get("datetime"):
                date = time_tag["datetime"][:10]

    # Extract date from URL if not found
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
    """Check if URL looks like an article."""
    path = urlparse(url).path.lower()
    if path.count("/") < 2:
        return False

    skip = ["/tag/", "/category/", "/author/", "/page/", "/search", "/login",
            "/register", "/subscribe", "/about", "/contact", "/privacy", "/terms",
            "/rss", "/feed", "/wp-admin", "/wp-content", "/wp-includes",
            "/static/", "/css/", "/js/", "/images/", "/img/", "/photo/",
            "/gallery/", "/video/", "#", "javascript:"]
    if any(s in path for s in skip):
        return False

    # Must have meaningful path
    if len(path) > 15:
        return True
    if re.search(r"/\d{5,}", url):
        return True
    if re.search(r"-\d{5,}$", url):
        return True
    return False


def derive_outlet_slug(url):
    """Derive outlet slug from URL."""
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
        "kafila.org": "kafila",
        "feminisminindia.com": "feminism_india",
        "thebetterindia.com": "better_india",
        "indiaspend.com": "india_spend",
        "thequint.com": "the_quint",
        "sabrangindia.com": "sabrang",
    }
    for key, slug in mapping.items():
        if key in domain:
            return slug
    return domain.replace(".", "_")


def is_target_date(date_str, target_year):
    """Check if date is in the target year."""
    if not date_str:
        return False
    try:
        return date_str[:4] == str(target_year)
    except:
        return False


def process_url(session, url, target_year, outlet_slug=None):
    """Fetch and extract article from URL."""
    time.sleep(RATE_LIMIT)
    resp = fetch_url(session, url)
    if not resp:
        return None

    data = extract_article_data(resp.text, url)
    if not data:
        return None

    # Check date
    if data["published_date"] and not is_target_date(data["published_date"], target_year):
        return None

    # If no date found, use the target year (will be corrected later)
    if not data["published_date"]:
        data["published_date"] = f"{target_year}-06-15"  # placeholder

    if not outlet_slug:
        outlet_slug = derive_outlet_slug(url)

    return {
        "canonical_url": url,
        "title": data["title"],
        "body_text": data["body_text"],
        "published_date": data["published_date"],
        "outlet_slug": outlet_slug,
        "source_type": "direct_scrape",
        "author": data.get("author"),
        "word_count": data.get("word_count"),
    }


# ===== STRATEGY 1: Wayback Machine CDX API =====
def scrape_wayback_cdx(session, target_year, seen_urls, stats):
    """Query CDX API for archived URLs from major Indian news domains."""
    articles = []
    shard_id = SHARD_MAP[target_year]

    for domain, slug in CDX_DOMAINS:
        if len(articles) >= 800:  # limit per strategy
            break

        logger.info(f"  CDX: {domain} ({slug}) - {target_year}")

        # Query CDX for this year
        cdx_url = (
            f"{CDX_BASE}?url={domain}/*"
            f"&from={target_year}0101&to={target_year}1231"
            f"&output=json&fl=timestamp,original,statuscode,mimetype"
            f"&filter=statuscode:200&filter=mimetype:text/html"
            f"&limit=300&collapse=urlkey"
        )

        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(cdx_url, timeout=60)
            if resp.status_code != 200:
                logger.debug(f"  CDX HTTP {resp.status_code} for {domain}")
                continue
            data = resp.json()
            if len(data) < 2:
                continue
            entries = data[1:]  # skip header
        except Exception as e:
            logger.debug(f"  CDX error {domain}: {e}")
            continue

        # Filter for article URLs
        article_entries = [e for e in entries if len(e) >= 2 and is_article_url(e[1])]
        logger.info(f"    Found {len(article_entries)} article candidates")

        for entry in article_entries[:200]:  # limit per domain
            if len(articles) >= 800:
                break

            timestamp, original_url = entry[0], entry[1]

            if original_url in seen_urls:
                continue
            seen_urls.add(original_url)

            # Fetch from Wayback
            wb_url = f"https://web.archive.org/web/{timestamp}id_/{original_url}"
            time.sleep(RATE_LIMIT)
            try:
                resp = session.get(wb_url, timeout=45)
                if resp.status_code != 200:
                    stats["errors"] += 1
                    continue
            except Exception as e:
                stats["errors"] += 1
                continue

            data = extract_article_data(resp.text, original_url)
            if not data:
                stats["too_short"] += 1
                continue

            # Use timestamp date if article has no date
            date = data["published_date"]
            if not date:
                date = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"

            if not is_target_date(date, target_year):
                stats["wrong_year"] += 1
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
            stats["new"] += 1

            if stats["new"] % 50 == 0:
                logger.info(f"    [CDX] {stats['new']} new articles for {target_year}")

        gc.collect()

    return articles


# ===== STRATEGY 2: NDTV Sitemap =====
def scrape_ndtv_sitemap(session, target_year, seen_urls, stats):
    """Scrape NDTV sitemap for specific year/month."""
    articles = []
    slug = "ndtv"

    for month in range(1, 13):
        if len(articles) >= 400:
            break

        sitemap_url = f"https://www.ndtv.com/sitemap.xml?yyyy={target_year}&mm={month:02d}"
        logger.info(f"  NDTV sitemap: {target_year}-{month:02d}")

        time.sleep(RATE_LIMIT)
        resp = fetch_url(session, sitemap_url, timeout=30)
        if not resp:
            continue

        # Extract URLs from sitemap
        urls = re.findall(r'<loc>(.*?)</loc>', resp.text)
        if not urls:
            urls = re.findall(r'<loc><!\[CDATA\[(.*?)\]\]></loc>', resp.text)

        article_urls = [u for u in urls if is_article_url(u)]
        logger.info(f"    Found {len(article_urls)} URLs")

        for url in article_urls[:150]:  # limit per month
            if len(articles) >= 400:
                break
            if url in seen_urls:
                continue
            seen_urls.add(url)

            article = process_url(session, url, target_year, slug)
            if article:
                articles.append(article)
                stats["new"] += 1

                if stats["new"] % 20 == 0:
                    logger.info(f"    [NDTV] {stats['new']} new articles")

        gc.collect()

    return articles


# ===== STRATEGY 3: Direct Archive Pages =====
def scrape_direct_archives(session, target_year, seen_urls, stats):
    """Scrape direct archive pages from all outlets."""
    articles = []

    for slug, urls in ARCHIVE_URLS.items():
        if len(articles) >= 600:
            break

        for base_url in urls:
            if len(articles) >= 600:
                break

            logger.info(f"  Archive: {slug} - {base_url}")

            # Try paginated archive
            for page in range(1, 50):
                if len(articles) >= 600:
                    break

                # Different pagination patterns
                if "?" in base_url:
                    url = f"{base_url}&page={page}"
                else:
                    url = f"{base_url}page/{page}/"

                time.sleep(RATE_LIMIT)
                resp = fetch_url(session, url, timeout=15)
                if not resp:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = set()
                base = f"https://{urlparse(base_url).netloc}"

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
                    if len(articles) >= 600:
                        break
                    if link in seen_urls:
                        continue
                    seen_urls.add(link)

                    article = process_url(session, link, target_year, slug)
                    if article:
                        articles.append(article)
                        stats["new"] += 1
                        page_new += 1

                if page_new == 0:
                    break  # no new articles on this page

                gc.collect()

    return articles


# ===== STRATEGY 4: RSS Feed Archives =====
def scrape_rss_feeds(session, target_year, seen_urls, stats):
    """Scrape RSS feeds for articles from target year."""
    import feedparser

    articles = []

    for feed_url, slug in RSS_FEEDS:
        if len(articles) >= 400:
            break

        logger.info(f"  RSS: {slug} - {feed_url}")

        try:
            feed = feedparser.parse(feed_url)
        except Exception as e:
            logger.debug(f"  RSS parse error: {e}")
            continue

        for entry in feed.entries:
            if len(articles) >= 400:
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
                            "%Y-%m-%d", "%B %d, %Y"]:
                    try:
                        dt = datetime.strptime(published.strip(), fmt)
                        date_str = dt.strftime("%Y-%m-%d")
                        break
                    except ValueError:
                        continue

            if date_str and not is_target_date(date_str, target_year):
                continue

            article = process_url(session, url, target_year, slug)
            if article:
                # Use RSS date if article has no date
                if not article["published_date"] or article["published_date"] == f"{target_year}-06-15":
                    if date_str:
                        article["published_date"] = date_str

                articles.append(article)
                stats["new"] += 1

        gc.collect()

    return articles


# ===== STRATEGY 5: Key Events =====
def scrape_key_events(session, target_year, seen_urls, stats):
    """Search for key events via Wayback Machine."""
    articles = []
    events = KEY_EVENTS.get(target_year, [])

    for event in events:
        if len(articles) >= 300:
            break

        logger.info(f"  Event: {event}")

        # Search CDX for event-related URLs across all domains
        for domain, slug in CDX_DOMAINS[:15]:  # top 15 domains
            if len(articles) >= 300:
                break

            search_term = event.replace("-", "%20")
            cdx_url = (
                f"{CDX_BASE}?url={domain}/*{event}*"
                f"&from={target_year}0101&to={target_year}1231"
                f"&output=json&fl=timestamp,original,statuscode"
                f"&filter=statuscode:200"
                f"&limit=50&collapse=urlkey"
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
            except Exception as e:
                continue

            for entry in entries[:30]:
                if len(articles) >= 300:
                    break

                timestamp, original_url = entry[0], entry[1]
                if original_url in seen_urls:
                    continue
                seen_urls.add(original_url)

                # Fetch from Wayback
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
                stats["new"] += 1

    return articles


def scrape_year(target_year):
    """Run all strategies for a single year."""
    logger.info(f"\n{'='*70}")
    logger.info(f"SCRAPING YEAR {target_year}")
    logger.info(f"{'='*70}")

    session = get_session()
    seen_urls = set()
    all_articles = []
    shard_id = SHARD_MAP[target_year]

    stats = {"new": 0, "errors": 0, "too_short": 0, "wrong_year": 0}

    # Strategy 1: Wayback CDX
    logger.info(f"\n--- Strategy 1: Wayback CDX ---")
    articles = scrape_wayback_cdx(session, target_year, seen_urls, stats)
    all_articles.extend(articles)
    logger.info(f"  CDX: {len(articles)} articles")

    # Strategy 2: NDTV Sitemap
    logger.info(f"\n--- Strategy 2: NDTV Sitemap ---")
    articles = scrape_ndtv_sitemap(session, target_year, seen_urls, stats)
    all_articles.extend(articles)
    logger.info(f"  NDTV sitemap: {len(articles)} articles")

    # Strategy 3: Direct Archives
    logger.info(f"\n--- Strategy 3: Direct Archives ---")
    articles = scrape_direct_archives(session, target_year, seen_urls, stats)
    all_articles.extend(articles)
    logger.info(f"  Direct archives: {len(articles)} articles")

    # Strategy 4: RSS Feeds
    logger.info(f"\n--- Strategy 4: RSS Feeds ---")
    articles = scrape_rss_feeds(session, target_year, seen_urls, stats)
    all_articles.extend(articles)
    logger.info(f"  RSS feeds: {len(articles)} articles")

    # Strategy 5: Key Events
    logger.info(f"\n--- Strategy 5: Key Events ---")
    articles = scrape_key_events(session, target_year, seen_urls, stats)
    all_articles.extend(articles)
    logger.info(f"  Key events: {len(articles)} articles")

    # Write all to shard queue
    logger.info(f"\nWriting {len(all_articles)} articles to shard {shard_id}...")
    enqueue_batch_to_shard(all_articles, shard_id)

    logger.info(f"\n{target_year} SUMMARY:")
    logger.info(f"  Total articles queued: {len(all_articles)}")
    logger.info(f"  Errors: {stats['errors']}")
    logger.info(f"  Too short: {stats['too_short']}")
    logger.info(f"  Wrong year: {stats['wrong_year']}")
    logger.info(f"  Written to shard_{shard_id:03d}.jsonl")

    return len(all_articles)


def main():
    logger.info("Starting gap-filling scrape for 2021, 2022, 2023")
    logger.info("Targets: 1000+ articles per year")
    logger.info("Shards: 25 (2021), 26 (2022), 27 (2023)")

    results = {}
    for year in [2021, 2022, 2023]:
        count = scrape_year(year)
        results[year] = count

    logger.info(f"\n{'='*70}")
    logger.info("FINAL RESULTS:")
    for year, count in results.items():
        logger.info(f"  {year}: {count} articles queued (shard {SHARD_MAP[year]})")
    logger.info(f"{'='*70}")
    logger.info("Run 'python3 db_queue.py' to consume the queue into the database.")


if __name__ == "__main__":
    main()
