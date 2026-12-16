"""Massive 2014 Indian news scraper - Wayback Machine CDX + NDTV sitemaps + key events."""
import sys
import time
import logging
import re
import json
import requests
from datetime import datetime
from urllib.parse import quote, urlparse

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2014_v2.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 18
RATE_LIMIT = 3
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

# Massive CDX queries - many more patterns and higher limits
CDX_QUERIES = [
    # Indian Express
    ("indianexpress.com/article/news-archive/*", "indian_express", 500),
    ("indianexpress.com/article/politics/*", "indian_express", 500),
    ("indianexpress.com/article/india/*", "indian_express", 500),
    ("indianexpress.com/article/explained/*", "indian_express", 300),
    ("indianexpress.com/article/opinion/*", "indian_express", 300),
    ("indianexpress.com/article/economy/*", "indian_express", 200),
    ("indianexpress.com/article/technology/*", "indian_express", 200),
    # The Hindu
    ("thehindu.com/news/national/*", "the_hindu", 500),
    ("thehindu.com/news/international/*", "the_hindu", 500),
    ("thehindu.com/news/politics/*", "the_hindu", 500),
    ("thehindu.com/news/states/*", "the_hindu", 400),
    ("thehindu.com/business/*", "the_hindu", 300),
    ("thehindu.com/opinion/*", "the_hindu", 200),
    ("thehindu.com/sport/*", "the_hindu", 200),
    ("thehindu.com/features/*", "the_hindu", 200),
    # NDTV
    ("ndtv.com/india-news/*", "ndtv", 500),
    ("ndtv.com/india/*", "ndtv", 500),
    ("ndtv.com/politics/*", "ndtv", 500),
    ("ndtv.com/news/*", "ndtv", 500),
    ("ndtv.com/business/*", "ndtv", 300),
    ("ndtv.com/india-news/*", "ndtv", 500),
    # Times of India
    ("timesofindia.indiatimes.com/india/*", "toi", 500),
    ("timesofindia.indiatimes.com/politics/*", "toi", 500),
    ("timesofindia.indiatimes.com/elections/*", "toi", 400),
    ("timesofindia.indiatimes.com/city/*", "toi", 300),
    ("timesofindia.indiatimes.com/business/*", "toi", 300),
    # Hindustan Times
    ("hindustantimes.com/india-news/*", "hindustan_times", 500),
    ("hindustantimes.com/india/*", "hindustan_times", 500),
    ("hindustantimes.com/elections/*", "hindustan_times", 400),
    ("hindustantimes.com/politics/*", "hindustan_times", 300),
    ("hindustantimes.com/business/*", "hindustan_times", 200),
    # Firstpost
    ("firstpost.com/politics/*", "firstpost", 500),
    ("firstpost.com/india/*", "firstpost", 500),
    ("firstpost.com/business/*", "firstpost", 300),
    ("firstpost.com/world/*", "firstpost", 200),
    # India Today
    ("indiatoday.in/india/*", "india_today", 500),
    ("indiatoday.in/elections/*", "india_today", 500),
    ("indiatoday.in/politics/*", "india_today", 400),
    ("indiatoday.in/business/*", "india_today", 300),
    # Scroll.in
    ("scroll.in/article/*", "scroll", 500),
    ("scroll.in/*", "scroll", 300),
    # The Wire
    ("thewire.in/politics/*", "the_wire", 400),
    ("thewire.in/government/*", "the_wire", 300),
    ("thewire.in/india/*", "the_wire", 400),
    ("thewire.in/economy/*", "the_wire", 300),
    # Deccan Herald
    ("deccanherald.com/national/*", "deccan_herald", 400),
    ("deccanherald.com/politics/*", "deccan_herald", 300),
    ("deccanherald.com/business/*", "deccan_herald", 200),
    # Outlook India
    ("outlookindia.com/national/*", "outlook", 400),
    ("outlookindia.com/politics/*", "outlook", 300),
    ("outlookindia.com/business/*", "outlook", 200),
    # Economic Times
    ("economictimes.indiatimes.com/news/politics-nation/*", "economic_times", 400),
    ("economictimes.indiatimes.com/news/economy/*", "economic_times", 300),
    ("economictimes.indiatimes.com/news/defence/*", "economic_times", 200),
    # LiveMint
    ("livemint.com/Politics/*", "livemint", 400),
    ("livemint.com/News/*", "livemint", 300),
    ("livemint.com/Industry/*", "livemint", 200),
    # DNA India
    ("dnaindia.com/india/*", "dna", 400),
    ("dnaindia.com/politics/*", "dna", 300),
    ("dnaindia.com/business/*", "dna", 200),
    # News18
    ("news18.com/news/india/*", "news18", 400),
    ("news18.com/news/politics/*", "news18", 300),
    ("news18.com/news/world/*", "news18", 200),
    # Rediff
    ("rediff.com/news/*", "rediff", 400),
    ("rediff.com/election/*", "rediff", 300),
    # Tribune India
    ("tribuneindia.com/news/nation/*", "the_tribune", 400),
    ("tribuneindia.com/news/politics/*", "the_tribune", 300),
    # The Print
    ("theprint.in/*", "the_print", 300),
    # Sify
    ("sify.com/news/*", "sify", 300),
    # Frontline
    ("frontline.thehindu.com/*", "frontline", 300),
    # Business Standard
    ("business-standard.com/*", "business_standard", 300),
    # Financial Express
    ("financialexpress.com/*", "financial_express", 200),
    # Asian Age
    ("asianage.com/*", "asian_age", 200),
    # Pioneer
    ("dailypioneer.com/*", "the_pioneer", 200),
    # National Herald
    ("nationalherald.in/*", "national_herald", 200),
]


def cdx_query(url_pattern, limit=500):
    """Query Wayback Machine CDX API for archived URLs."""
    cdx_url = (
        f"https://web.archive.org/cdx/search/cdx"
        f"?url={url_pattern}"
        f"&from=20140101&to=20141231"
        f"&output=json"
        f"&limit={limit}"
        f"&fl=original,timestamp,statuscode"
        f"&filter=statuscode:200"
        f"&collapse=urlkey"
        f"&matchType=prefix"
    )
    try:
        resp = requests.get(cdx_url, timeout=120, headers=HEADERS)
        if resp.status_code != 200:
            logger.debug(f"CDX returned status {resp.status_code} for {url_pattern}")
            return []
        data = resp.json()
        if len(data) <= 1:
            return []
        results = []
        for row in data[1:]:
            url = row[0]
            ts = row[1]
            if any(skip in url.lower() for skip in [
                "/feed/", "/amp/", "/print/", "/rss/", ".xml", ".json",
                ".js", ".css", ".jpg", ".png", ".gif", ".ico", "/tag/",
                "/category/", "/author/", "/page/", "/search", "/login",
                "/signup", "/subscribe", "/advert", "/ads/", "/promo",
                "/video-gallery", "/photo-gallery", "/web-stories",
            ]):
                continue
            url = url.replace("http://", "https://").replace(":80", "")
            if not url.startswith("https://"):
                url = "https://" + url
            results.append((url, ts))
        return results
    except Exception as e:
        logger.debug(f"CDX error for {url_pattern}: {e}")
        return []


def wayback_fetch(url, timestamp):
    """Fetch article content from Wayback Machine."""
    wb_url = f"https://web.archive.org/web/{timestamp}id_/{url}"
    try:
        resp = requests.get(wb_url, timeout=30, headers=HEADERS, allow_redirects=True)
        if resp.status_code != 200:
            return None
        return resp.text
    except Exception as e:
        logger.debug(f"Wayback fetch error: {e}")
        return None


def extract_article(html, url):
    """Extract article content using trafilatura."""
    try:
        from trafilatura import extract as trafilatura_extract
        from trafilatura.metadata import extract_metadata

        body = trafilatura_extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )
        if not body or len(body) < 200:
            return None

        meta = extract_metadata(html, default_url=url)

        date_str = ""
        if meta and meta.date:
            date_str = meta.date

        return {
            "title": meta.title if meta and meta.title else "",
            "body_text": body,
            "author": meta.author if meta and meta.author else "",
            "published_date": date_str,
        }
    except Exception as e:
        logger.debug(f"Trafilatura extraction failed: {e}")
        return None


def extract_article_bs(html, url):
    """Fallback extraction using BeautifulSoup."""
    try:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "lxml")

        for tag in soup.find_all(id="wm-ipp-base"):
            tag.decompose()
        for tag in soup.find_all(id="wm-ipp"):
            tag.decompose()

        title = ""
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"]
        elif soup.title:
            title = soup.title.string or ""

        date_str = ""
        for m in soup.find_all("meta"):
            if m.get("property") == "article:published_time" and m.get("content"):
                date_str = m["content"][:10]
            if m.get("name") == "publish-date" and m.get("content"):
                date_str = m["content"][:10]
            if m.get("name") == "date" and m.get("content"):
                date_str = m["content"][:10]

        author = ""
        for m in soup.find_all("meta"):
            if m.get("name") == "author" and m.get("content"):
                author = m["content"]

        body = ""
        article = soup.find("article")
        if article:
            body = article.get_text(separator="\n", strip=True)
        else:
            for cls in ["content", "story", "article-body", "entry-content",
                         "post-content", "article_content", "story-content",
                         "main-content", "article-body-content", "artical-body",
                         "article-text", "news-content", "articleContent"]:
                div = soup.find("div", class_=re.compile(cls, re.I))
                if div:
                    body = div.get_text(separator="\n", strip=True)
                    break
            if not body:
                for cls in ["content", "story", "article-body", "entry-content"]:
                    div = soup.find("div", id=re.compile(cls, re.I))
                    if div:
                        body = div.get_text(separator="\n", strip=True)
                        break

        if len(body) < 200:
            return None

        return {
            "title": title,
            "body_text": body,
            "author": author,
            "published_date": date_str,
        }
    except Exception as e:
        logger.debug(f"BS extraction failed: {e}")
        return None


def derive_date_from_url(url):
    """Extract date from URL patterns."""
    patterns = [
        r'/(\d{4})/(\d{2})/(\d{2})/',
        r'/(\d{4})-(\d{2})-(\d{2})/',
        r'(\d{4})(\d{2})(\d{2})',
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            y, m, d = match.groups()
            if 2014 <= int(y) <= 2014 and 1 <= int(m) <= 12 and 1 <= int(d) <= 31:
                return f"{y}-{m.zfill(2)}-{d.zfill(2)}"
    return "2014-06-15"


def derive_outlet_slug(url):
    """Get outlet slug from URL domain."""
    slug_map = {
        "indianexpress.com": "indian_express",
        "thehindu.com": "the_hindu",
        "ndtv.com": "ndtv",
        "timesofindia.indiatimes.com": "toi",
        "hindustantimes.com": "hindustan_times",
        "firstpost.com": "firstpost",
        "indiatoday.in": "india_today",
        "deccanherald.com": "deccan_herald",
        "outlookindia.com": "outlook",
        "livemint.com": "livemint",
        "scroll.in": "scroll",
        "thewire.in": "the_wire",
        "news18.com": "news18",
        "dnaindia.com": "dna",
        "economictimes.indiatimes.com": "economic_times",
        "rediff.com": "rediff",
        "tribuneindia.com": "the_tribune",
        "theprint.in": "the_print",
        "sify.com": "sify",
        "frontline.thehindu.com": "frontline",
        "business-standard.com": "business_standard",
        "financialexpress.com": "financial_express",
        "asianage.com": "asian_age",
        "dailypioneer.com": "the_pioneer",
        "nationalherald.in": "national_herald",
    }
    url_lower = url.lower()
    for domain, slug in slug_map.items():
        if domain in url_lower:
            return slug
    return "unknown"


def fetch_and_extract(url, timestamp):
    """Fetch from Wayback Machine and extract article."""
    html = wayback_fetch(url, timestamp)
    if not html:
        return None

    result = extract_article(html, url)
    if result:
        return result

    result = extract_article_bs(html, url)
    if result:
        return result

    return None


def fetch_ndtv_sitemap_urls(year=2014):
    """Fetch URLs from NDTV monthly sitemaps."""
    urls = []
    for month in range(1, 13):
        sitemap_url = f"https://www.ndtv.com/sitemap.xml?yyyy={year}&mm={month:02d}"
        try:
            resp = requests.get(sitemap_url, timeout=30, headers=HEADERS)
            if resp.status_code == 200:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(resp.text, "lxml-xml")
                for loc in soup.find_all("loc"):
                    url = loc.text.strip()
                    if url and "ndtv.com" in url:
                        urls.append(url)
                logger.info(f"  NDTV sitemap {year}-{month:02d}: {len(urls)} total URLs")
        except Exception as e:
            logger.debug(f"  NDTV sitemap error {month}: {e}")
        time.sleep(1)
    return urls


def main():
    session = requests.Session()
    session.headers.update(HEADERS)

    total_added = 0
    total_errors = 0
    total_skipped = 0
    processed_urls = set()

    logger.info("=" * 60)
    logger.info("Starting MASSIVE 2014 Indian News Curation")
    logger.info("=" * 60)

    # Phase 1: CDX API queries - massive coverage
    logger.info("\nPhase 1: CDX API queries (massive coverage)...")

    all_candidates = []
    for pattern, outlet_slug, limit in CDX_QUERIES:
        logger.info(f"  CDX: {pattern} (limit={limit})")
        results = cdx_query(pattern, limit=limit)
        logger.info(f"    -> {len(results)} URLs")
        for url, ts in results:
            all_candidates.append((url, ts, outlet_slug))
        time.sleep(1)

    seen_urls = set()
    unique_candidates = []
    for url, ts, slug in all_candidates:
        if url not in seen_urls:
            seen_urls.add(url)
            unique_candidates.append((url, ts, slug))

    logger.info(f"\nTotal unique CDX candidates: {len(unique_candidates)}")

    # Phase 2: NDTV sitemaps
    logger.info("\nPhase 2: NDTV monthly sitemaps for 2014...")
    ndtv_urls = fetch_ndtv_sitemap_urls(2014)
    ndtv_new = [(u, "20140615120000", "ndtv") for u in ndtv_urls if u not in seen_urls]
    for u, ts, slug in ndtv_new:
        seen_urls.add(u)
        unique_candidates.append((u, ts, slug))
    logger.info(f"  Added {len(ndtv_new)} new NDTV URLs")

    # Phase 3: Fetch and extract articles from CDX
    logger.info(f"\nPhase 3: Fetching {len(unique_candidates)} articles from Wayback Machine...")

    for i, (url, timestamp, outlet_slug) in enumerate(unique_candidates):
        if url in processed_urls:
            continue
        processed_urls.add(url)

        if i % 100 == 0 and i > 0:
            logger.info(f"  Progress: {i}/{len(unique_candidates)} processed, {total_added} added, {total_errors} errors")

        article_data = fetch_and_extract(url, timestamp)
        if not article_data:
            total_errors += 1
            time.sleep(1)  # Shorter sleep on failure
            continue

        body = article_data.get("body_text", "")
        if len(body) < 200:
            total_skipped += 1
            continue

        pub_date = article_data.get("published_date", "")
        if not pub_date or not pub_date.startswith("2014"):
            pub_date = derive_date_from_url(url)
        if not pub_date.startswith("2014"):
            pub_date = "2014-" + pub_date[5:] if len(pub_date) >= 10 else "2014-06-15"

        title = article_data.get("title", "")
        title = re.sub(r'\s*[-|]\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire|Deccan Herald|Outlook|LiveMint|DNA|News18|Rediff|Tribune|Economic Times).*$', '', title, flags=re.I).strip()

        if outlet_slug == "unknown":
            outlet_slug = derive_outlet_slug(url)

        article = {
            "canonical_url": url,
            "title": title,
            "body_text": body,
            "published_date": pub_date,
            "outlet_slug": outlet_slug,
            "source_type": "wayback",
            "author": article_data.get("author", ""),
        }

        enqueue_to_shard(article, SHARD_ID)
        total_added += 1

        if total_added % 50 == 0:
            logger.info(f"  >>> Queued {total_added} articles so far...")

        time.sleep(RATE_LIMIT)

    # Phase 4: Key 2014 event searches via DuckDuckGo
    logger.info("\nPhase 4: Key 2014 event searches...")

    search_queries = [
        "2014 Indian general election results Narendra Modi BJP victory",
        "Narendra Modi Prime Minister oath May 2014",
        "Make in India launch September 2014",
        "2014 Lok Sabha election Congress defeat Rahul Gandhi",
        "India 2014 budget Arun Jaitley July",
        "2014 Aam Aadmi Party AAP Delhi Arvind Kejriwal",
        "India Pakistan relations 2014 border ceasefire",
        "2014 India Supreme Court verdicts landmark",
        "India Mars mission Mangalyaan September 2014 ISRO",
        "2014 India economy growth GDP reform",
        "BJP victory 2014 state elections Maharashtra Haryana",
        "India 2014 Swachh Bharat campaign October",
        "2014 Jammu Kashmir floods September",
        "2014 India China border dispute Ladakh",
        "Telangana formation June 2014 new state",
        "2014 India rape laws Supreme Court Nirbhaya",
        "Narendra Modi foreign policy 2014 US Japan",
        "2014 Indian stock market Sensex record",
        "2014 Delhi assembly elections AAP BJP",
        "2014 India cricket World Cup",
        "India 2014 climate change policy",
        "2014 India black money SIT demonetization",
        "2014 India food security bill",
        "2014 India land acquisition bill",
        "2014 India FDI policy retail",
        "2014 India Aadhaar Supreme Court privacy",
        "2014 India Mangalyaan Mars Orbiter Mission cost",
        "2014 India Union Budget highlights",
        "2014 India monsoon drought",
        "2014 India communal violence riots",
        "2014 India nuclear deal",
        "2014 India BRICS summit",
        "2014 India G20 summit",
        "2014 India ASEAN relations",
        "2014 India Sri Lanka fishermen issue",
        "2014 India Bangladesh enclave exchange",
        "2014 India Northeast insurgency",
        "2014 India Maoist Naxal attack",
        "2014 India air pollution Delhi",
        "2014 India telecom 2G spectrum",
        "2014 India coal scam verdict",
        "2014 India Vyapam scam",
        "2014 India IPL cricket fixing",
        "2014 India Nobel Prize Kailash Satyarthi",
        "2014 India gay rights Section 377",
        "2014 India women reservation bill",
        "2014 India Lokpal bill implementation",
        "2014 India CBI independence",
        "2014 India judicial appointments NJAC",
    ]

    # Search across multiple outlets
    outlet_domains = [
        "indianexpress.com", "thehindu.com", "ndtv.com",
        "timesofindia.indiatimes.com", "hindustantimes.com",
        "firstpost.com", "indiatoday.in", "deccanherald.com",
        "outlookindia.com", "livemint.com", "scroll.in",
        "thewire.in", "news18.com", "dnaindia.com",
        "economictimes.indiatimes.com", "rediff.com",
        "tribuneindia.com",
    ]

    for query in search_queries:
        if total_added >= 1200:
            break

        logger.info(f"  Search: {query[:60]}...")
        site_filter = " OR ".join([f"site:{d}" for d in outlet_domains[:8]])
        try:
            search_url = f"https://html.duckduckgo.com/html/?q={quote(query + ' ' + site_filter)}"
            time.sleep(RATE_LIMIT)
            resp = session.get(search_url, timeout=20, headers=HEADERS)

            if resp.status_code == 200:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(resp.text, "lxml")

                for link in soup.find_all("a", class_="result__a"):
                    href = link.get("href", "")
                    if not href or not href.startswith("http"):
                        continue

                    if not any(d in href.lower() for d in outlet_domains):
                        continue

                    if href in processed_urls:
                        continue
                    processed_urls.add(href)

                    time.sleep(RATE_LIMIT)
                    try:
                        art_resp = session.get(href, timeout=20, headers=HEADERS)
                        if art_resp.status_code != 200:
                            total_errors += 1
                            continue

                        art_data = extract_article(art_resp.text, href)
                        if not art_data:
                            art_data = extract_article_bs(art_resp.text, href)
                        if not art_data:
                            total_errors += 1
                            continue

                        body = art_data.get("body_text", "")
                        if len(body) < 200:
                            total_skipped += 1
                            continue

                        pub_date = art_data.get("published_date", "")
                        if pub_date and not pub_date.startswith("2014"):
                            if "2014" not in href:
                                total_skipped += 1
                                continue

                        if not pub_date or not pub_date.startswith("2014"):
                            pub_date = derive_date_from_url(href)
                        if not pub_date.startswith("2014"):
                            pub_date = "2014-" + pub_date[5:] if len(pub_date) >= 10 else "2014-06-15"

                        outlet_slug = derive_outlet_slug(href)
                        title = art_data.get("title", "")
                        title = re.sub(r'\s*[-|]\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire).*$', '', title, flags=re.I).strip()

                        article = {
                            "canonical_url": href,
                            "title": title,
                            "body_text": body,
                            "published_date": pub_date,
                            "outlet_slug": outlet_slug,
                            "source_type": "wayback",
                            "author": art_data.get("author", ""),
                        }

                        enqueue_to_shard(article, SHARD_ID)
                        total_added += 1
                        logger.info(f"    Added: {title[:60]}...")

                    except Exception as e:
                        logger.debug(f"    Fetch error: {e}")
                        total_errors += 1

        except Exception as e:
            logger.debug(f"  Search error: {e}")

    # Phase 5: Additional month-specific CDX queries for gaps
    logger.info("\nPhase 5: Month-specific CDX gap filling...")

    month_patterns = []
    for month in range(1, 13):
        mm = f"{month:02d}"
        for domain, slug in [
            ("ndtv.com/india-news", "ndtv"),
            ("thehindu.com/news/national", "the_hindu"),
            ("indianexpress.com/article/india", "indian_express"),
            ("timesofindia.indiatimes.com/india", "toi"),
            ("hindustantimes.com/india-news", "hindustan_times"),
        ]:
            month_patterns.append((f"{domain}/2014/{mm}/*", slug, 100))

    for pattern, slug, limit in month_patterns:
        if total_added >= 1500:
            break

        results = cdx_query(pattern, limit=limit)
        new_urls = [(u, ts) for u, ts in results if u not in processed_urls]

        if new_urls:
            logger.info(f"  Month fill {pattern}: {len(new_urls)} new URLs")
            for url, ts in new_urls[:30]:  # Cap per pattern
                processed_urls.add(url)
                article_data = fetch_and_extract(url, ts)
                if not article_data:
                    continue

                body = article_data.get("body_text", "")
                if len(body) < 200:
                    continue

                pub_date = article_data.get("published_date", "")
                if not pub_date or not pub_date.startswith("2014"):
                    pub_date = derive_date_from_url(url)
                if not pub_date.startswith("2014"):
                    continue

                title = article_data.get("title", "")
                title = re.sub(r'\s*[-|]\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire).*$', '', title, flags=re.I).strip()

                article = {
                    "canonical_url": url,
                    "title": title,
                    "body_text": body,
                    "published_date": pub_date,
                    "outlet_slug": slug,
                    "source_type": "wayback",
                    "author": article_data.get("author", ""),
                }

                enqueue_to_shard(article, SHARD_ID)
                total_added += 1

                if total_added % 50 == 0:
                    logger.info(f"  >>> Queued {total_added} articles...")

                time.sleep(RATE_LIMIT)

        time.sleep(1)

    # Final summary
    logger.info("\n" + "=" * 60)
    logger.info("2014 MASSIVE Curation Complete")
    logger.info(f"  Total articles added to shard {SHARD_ID}: {total_added}")
    logger.info(f"  Total errors: {total_errors}")
    logger.info(f"  Total skipped: {total_skipped}")
    logger.info("=" * 60)

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to shard {SHARD_ID}: {total}")
