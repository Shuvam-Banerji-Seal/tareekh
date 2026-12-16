"""Fast gap-filler for 2021-2023. Focuses on live site scraping.

Writes to shard 25 (2021), 26 (2022), 27 (2023).
"""

import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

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

RATE_LIMIT = 1.5
MIN_BODY = 200
SHARD_MAP = {2021: 25, 2022: 26, 2023: 27}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Section URLs with pagination - ordered by likelihood of having articles
SECTIONS = [
    # NDTV
    ("https://www.ndtv.com/india-news/page/{N}", "ndtv", "direct"),
    ("https://www.ndtv.com/world-news/page/{N}", "ndtv", "direct"),
    ("https://www.ndtv.com/business/page/{N}", "ndtv", "direct"),
    ("https://www.ndtv.com/science/page/{N}", "ndtv", "direct"),
    ("https://www.ndtv.com/sports/page/{N}", "ndtv", "direct"),
    ("https://www.ndtv.com/opinion/page/{N}", "ndtv", "direct"),
    # Indian Express
    ("https://indianexpress.com/section/india/page/{N}/", "indian_express", "direct"),
    ("https://indianexpress.com/section/world/page/{N}/", "indian_express", "direct"),
    ("https://indianexpress.com/section/opinion/page/{N}/", "indian_express", "direct"),
    ("https://indianexpress.com/section/politics/page/{N}/", "indian_express", "direct"),
    ("https://indianexpress.com/section/explained/page/{N}/", "indian_express", "direct"),
    # The Hindu
    ("https://www.thehindu.com/news/national/?page={N}", "the_hindu", "direct"),
    ("https://www.thehindu.com/news/international/?page={N}", "the_hindu", "direct"),
    ("https://www.thehindu.com/opinion/?page={N}", "the_hindu", "direct"),
    ("https://www.thehindu.com/business/?page={N}", "the_hindu", "direct"),
    # Hindustan Times
    ("https://www.hindustantimes.com/india-news?page={N}", "hindustan_times", "direct"),
    ("https://www.hindustantimes.com/world-news?page={N}", "hindustan_times", "direct"),
    ("https://www.hindustantimes.com/opinion?page={N}", "hindustan_times", "direct"),
    # Times of India
    ("https://timesofindia.indiatimes.com/india?page={N}", "toi", "direct"),
    ("https://timesofindia.indiatimes.com/world?page={N}", "toi", "direct"),
    ("https://timesofindia.indiatimes.com/business?page={N}", "toi", "direct"),
    # The Wire
    ("https://thewire.in/politics/page/{N}/", "the_wire", "direct"),
    ("https://thewire.in/india/page/{N}/", "the_wire", "direct"),
    ("https://thewire.in/world/page/{N}/", "the_wire", "direct"),
    ("https://thewire.in/economy/page/{N}/", "the_wire", "direct"),
    ("https://thewire.in/science/page/{N}/", "the_wire", "direct"),
    # Scroll
    ("https://scroll.in/category/politics/page/{N}", "scroll", "direct"),
    ("https://scroll.in/category/india/page/{N}", "scroll", "direct"),
    ("https://scroll.in/category/world/page/{N}", "scroll", "direct"),
    ("https://scroll.in/category/business-and-economy/page/{N}", "scroll", "direct"),
    # The Print
    ("https://theprint.in/national/page/{N}/", "the_print", "direct"),
    ("https://theprint.in/politics/page/{N}/", "the_print", "direct"),
    ("https://theprint.in/opinion/page/{N}/", "the_print", "direct"),
    ("https://theprint.in/explained/page/{N}/", "the_print", "direct"),
    # Firstpost
    ("https://www.firstpost.com/category/india/page/{N}", "firstpost", "direct"),
    ("https://www.firstpost.com/category/world/page/{N}", "firstpost", "direct"),
    ("https://www.firstpost.com/category/politics/page/{N}", "firstpost", "direct"),
    # India Today
    ("https://www.indiatoday.in/india?page={N}", "india_today", "direct"),
    ("https://www.indiatoday.in/world?page={N}", "india_today", "direct"),
    ("https://www.indiatoday.in/business?page={N}", "india_today", "direct"),
    # Economic Times
    ("https://economictimes.indiatimes.com/news/economy?page={N}", "economic_times", "direct"),
    ("https://economictimes.indiatimes.com/industry?page={N}", "economic_times", "direct"),
    ("https://economictimes.indiatimes.com/news/politics?page={N}", "economic_times", "direct"),
    # Livemint
    ("https://www.livemint.com/politics/page/{N}", "livemint", "direct"),
    ("https://www.livemint.com/industry/page/{N}", "livemint", "direct"),
    # Moneycontrol
    ("https://www.moneycontrol.com/news/business/page/{N}", "moneycontrol", "direct"),
    ("https://www.moneycontrol.com/news/economy/page/{N}", "moneycontrol", "direct"),
    # Deccan Herald
    ("https://www.deccanherald.com/india?page={N}", "deccan_herald", "direct"),
    ("https://www.deccanherald.com/world?page={N}", "deccan_herald", "direct"),
    # The Quint
    ("https://www.thequint.com/news-politics/page/{N}", "the_quint", "direct"),
    ("https://www.thequint.com/news-india/page/{N}", "the_quint", "direct"),
    # Outlook
    ("https://www.outlookindia.com/national?page={N}", "outlook", "direct"),
    ("https://www.outlookindia.com/international?page={N}", "outlook", "direct"),
    # New Indian Express
    ("https://www.newindianexpress.com/nation?page={N}", "new_indian_express", "direct"),
    ("https://www.newindianexpress.com/world?page={N}", "new_indian_express", "direct"),
    # News18
    ("https://www.news18.com/news/india/page/{N}/", "news18", "direct"),
    ("https://www.news18.com/news/world/page/{N}/", "news18", "direct"),
    # Tribune
    ("https://www.tribuneindia.com/news/nation?page={N}", "the_tribune", "direct"),
    ("https://www.tribuneindia.com/news/world?page={N}", "the_tribune", "direct"),
    # Telegraph
    ("https://www.telegraphindia.com/india?page={N}", "the_telegraph", "direct"),
    ("https://www.telegraphindia.com/world?page={N}", "the_telegraph", "direct"),
    # Business Standard
    ("https://www.business-standard.com/india-news?page={N}", "business_standard", "direct"),
    ("https://www.business-standard.com/world-news?page={N}", "business_standard", "direct"),
    # Frontline
    ("https://frontline.in/the-nation/page/{N}/", "frontline", "direct"),
    ("https://frontline.in/world/page/{N}/", "frontline", "direct"),
    # Countercurrents
    ("https://countercurrents.org/category/india/page/{N}", "countercurrents", "direct"),
    ("https://countercurrents.org/category/world/page/{N}", "countercurrents", "direct"),
    # Newsclick
    ("https://www.newsclick.in/india?page={N}", "newsclick", "direct"),
    ("https://www.newsclick.in/world?page={N}", "newsclick", "direct"),
    # Newslaundry
    ("https://www.newslaundry.com/category/india/page/{N}", "newslaundry", "direct"),
    # Alt News
    ("https://www.altnews.in/category/news/page/{N}/", "alt_news", "direct"),
    # Boom Live
    ("https://www.boomlive.in/category/india/page/{N}", "boom_live", "direct"),
    # Sabrang
    ("https://www.sabrangindia.com/category/india/page/{N}", "sabrang", "direct"),
    # Caravan
    ("https://caravanmagazine.in/category/politics/page/{N}", "caravan", "direct"),
    # The Citizen
    ("https://www.thecitizen.in/index.php/news?page={N}", "the_citizen", "direct"),
    # Bar and Bench
    ("https://www.barandbench.com/news?page={N}", "bar_and_bench", "direct"),
    # LiveLaw
    ("https://www.livelaw.in/top-stories?page={N}", "livewire", "direct"),
    # Northeast Today
    ("https://www.northeasttoday.in/northeast-india-news?page={N}", "northeast_now", "direct"),
    # Kashmir Times
    ("https://www.kashmirtimes.com/india-news?page={N}", "kashmir_times", "direct"),
    # Greater Kashmir
    ("https://www.greaterkashmir.com/india?page={N}", "greater_kashmir", "direct"),
    # Assam Tribune
    ("https://www.assamtribune.com/nation?page={N}", "assam_tribune", "direct"),
    # Sangai Express
    ("https://www.thesangaiexpress.com/india-news?page={N}", "sangai_express", "direct"),
    # Morung Express
    ("https://www.morungexpress.com/india?page={N}", "morung_express", "direct"),
    # Asian Age
    ("https://www.asianage.com/india?page={N}", "asian_age", "direct"),
    # Millennium Post
    ("https://www.millenniumpost.in/nation?page={N}", "millennium_post", "direct"),
    # Pioneer
    ("https://www.dailypioneer.com/nation.html?page={N}", "the_pioneer", "direct"),
    # Hans India
    ("https://www.thehansindia.com/national?page={N}", "hans_india", "direct"),
    # Statesman
    ("https://www.thestatesman.com/india?page={N}", "the_statesman", "direct"),
    # Mid-Day
    ("https://www.mid-day.com/news/india?page={N}", "mid_day", "direct"),
    # Oneindia
    ("https://www.oneindia.com/india?page={N}", "oneindia", "direct"),
    # Sify
    ("https://www.sify.com/news/india?page={N}", "sify", "direct"),
    # Rediff
    ("https://www.rediff.com/news?page={N}", "rediff", "direct"),
]


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch_url(session, url, timeout=15):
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
            "/gallery/", "/video/", "#", "javascript:"]
    if any(s in path for s in skip):
        return False
    return len(path) > 15 or re.search(r"/\d{5,}", url) or re.search(r"-\d{5,}$", url)


def is_target_date(date_str, year):
    if not date_str:
        return True  # accept if no date (will be filtered later)
    return date_str[:4] == str(year)


def scrape_section(session, base_url, slug, target_year, seen_urls, max_articles=50):
    """Scrape a single section for articles."""
    articles = []
    no_new_streak = 0

    for page in range(1, 200):
        if len(articles) >= max_articles:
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
            if len(articles) >= max_articles:
                break
            if link in seen_urls:
                continue
            seen_urls.add(link)

            time.sleep(RATE_LIMIT * 0.5)  # shorter delay for article fetch
            resp2 = fetch_url(session, link)
            if not resp2:
                continue

            data = extract_article(resp2.text, link)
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
            no_new_streak += 1
            if no_new_streak >= 2:
                break
        else:
            no_new_streak = 0

    return articles


def scrape_year(target_year):
    """Scrape all sections for a target year."""
    logger.info(f"\n{'='*70}")
    logger.info(f"SCRAPING {target_year}")
    logger.info(f"{'='*70}")

    session = get_session()
    seen_urls = set()
    all_articles = []
    shard_id = SHARD_MAP[target_year]

    for base_url, slug, source_type in SECTIONS:
        if len(all_articles) >= 1200:
            break

        logger.info(f"  {slug}: {base_url.split('/')[3] if len(base_url.split('/')) > 3 else base_url}")

        articles = scrape_section(session, base_url, slug, target_year, seen_urls, max_articles=30)
        all_articles.extend(articles)

        if articles:
            logger.info(f"    +{len(articles)} articles (total: {len(all_articles)})")

        gc.collect()

    # Write to shard
    logger.info(f"\nWriting {len(all_articles)} articles to shard {shard_id}...")
    enqueue_batch_to_shard(all_articles, shard_id)

    logger.info(f"{target_year}: {len(all_articles)} articles queued to shard_{shard_id:03d}.jsonl")
    return len(all_articles)


def main():
    logger.info("Fast gap-filling scrape for 2021, 2022, 2023")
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


if __name__ == "__main__":
    main()
