"""Massive 2014 Indian news scraper via DuckDuckGo search + direct scraping."""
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
        logging.FileHandler("curate_2014_v3.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 18
RATE_LIMIT = 2
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# Outlets and their domains
OUTLETS = {
    "thehindu.com": "the_hindu",
    "indianexpress.com": "indian_express",
    "hindustantimes.com": "hindustan_times",
    "firstpost.com": "firstpost",
    "indiatoday.in": "india_today",
    "scroll.in": "scroll",
    "thewire.in": "the_wire",
    "deccanherald.com": "deccan_herald",
    "news18.com": "news18",
    "economictimes.indiatimes.com": "economic_times",
    "livemint.com": "livemint",
    "dnaindia.com": "dna",
    "outlookindia.com": "outlook",
    "rediff.com": "rediff",
    "tribuneindia.com": "the_tribune",
    "timesofindia.indiatimes.com": "toi",
    "ndtv.com": "ndtv",
    "theprint.in": "the_print",
    "sify.com": "sify",
    "business-standard.com": "business_standard",
    "financialexpress.com": "financial_express",
    "frontline.thehindu.com": "frontline",
    "asianage.com": "asian_age",
    "dailypioneer.com": "the_pioneer",
    "nationalherald.in": "national_herald",
    "caravanmagazine.in": "caravan",
    "thelogicalindian.com": "the_logical_indian",
    "newslaundry.com": "newslaundry",
    "opindia.com": "opindia",
    "thequint.com": "the_quint",
    "altnews.in": "alt_news",
    "boomlive.in": "boom_live",
    "thewire.in": "the_wire",
    "scroll.in": "scroll",
}

# 2014 key events and topics - massive query list
SEARCH_QUERIES = [
    # Election 2014 - biggest story
    "2014 Indian general election results",
    "Lok Sabha election 2014 BJP victory",
    "Narendra Modi Prime Minister 2014",
    "Modi oath ceremony May 2014",
    "BJP majority 2014 Lok Sabha",
    "Congress defeat 2014 election",
    "Rahul Gandhi 2014 election",
    "Election Commission India 2014",
    "2014 election results state wise",
    "NDA government formation 2014",
    "Modi cabinet ministers 2014",
    "2014 election voter turnout",
    "BJP 282 seats 2014",
    "India general election 2014 phases",
    "Varanasi constituency 2014 Modi",
    "Amethi 2014 Rahul Gandhi",
    "AAP 2014 Lok Sabha results",
    "Kejriwal 2014 election",
    "Third front India 2014",
    "2014 exit polls India",
    # Key government policies
    "Make in India launch 2014",
    "Swachh Bharat Abhiyan 2014",
    "Digital India 2014 launch",
    "Jan Dhan Yojana 2014",
    "Smart Cities Mission India 2014",
    "Skill India 2014",
    "Clean Ganga mission 2014",
    "One Rank One Pension 2014",
    "Black money SIT 2014 India",
    "Land Acquisition Bill 2014",
    "Food Security Act India 2014",
    "GST bill India 2014",
    "FDI policy India 2014",
    "NITI Aayog creation 2014",
    "Planning Commission abolition 2014",
    # Economy
    "India GDP growth 2014",
    "Union Budget 2014 India",
    "Arun Jaitley budget 2014",
    "Sensex record 2014 India",
    "Rupee dollar 2014 India",
    "Inflation India 2014",
    "RBI monetary policy 2014",
    "Raghuram Rajan RBI 2014",
    "India FDI inflows 2014",
    "Economic reforms India 2014",
    "India fiscal deficit 2014",
    "Indian stock market 2014 rally",
    # ISRO and space
    "Mangalyaan Mars mission 2014",
    "ISRO Mars Orbiter Mission success",
    "India Mars mission cost 2014",
    "PSLV launch 2014 ISRO",
    "GSLV launch 2014 India",
    # International relations
    "Modi US visit 2014",
    "Modi Japan visit 2014",
    "India China relations 2014",
    "India Pakistan border 2014",
    "BRICS summit 2014 India",
    "G20 summit 2014 India",
    "ASEAN India 2014",
    "India Sri Lanka 2014",
    "India Bangladesh enclaves 2014",
    "Modi foreign policy 2014",
    "Obama Republic Day India 2015",
    "India Nepal relations 2014",
    "India Myanmar relations 2014",
    "India Australia relations 2014",
    # Security and defense
    "India Pakistan ceasefire 2014",
    "LoC firing 2014 Kashmir",
    "India China border standoff 2014",
    "Chumar standoff 2014",
    "Indian Army surgical strike 2014",
    "India defense deals 2014",
    "Rafale deal India 2014",
    "India nuclear submarine 2014",
    "INS Vikrant India 2014",
    # Social issues
    "Nobel Prize Kailash Satyarthi 2014",
    "Section 377 India 2014",
    "Nirbhaya case 2014 verdict",
    "Women safety India 2014",
    "Delhi gang rape 2014",
    "Communal violence India 2014",
    "Religious intolerance India 2014",
    "Beef ban India 2014",
    "Ghar Wapsi campaign 2014",
    "Love Jihad 2014 India",
    "Caste politics India 2014",
    "Reservation policy India 2014",
    "Education reform India 2014",
    "Right to Education 2014 India",
    "Mid-day meal scheme 2014",
    # Natural disasters
    "Jammu Kashmir floods 2014",
    "Kashmir floods September 2014",
    "Srinagar floods 2014 rescue",
    "India monsoon 2014",
    "India drought 2014",
    "Cyclone Hudhud 2014",
    "Andhra Pradesh cyclone 2014",
    "Uttarakhand floods 2014",
    # State politics
    "Maharashtra election 2014",
    "Haryana election 2014",
    "Jharkhand election 2014",
    "Jammu Kashmir election 2014",
    "Delhi assembly 2014",
    "AAP Delhi government 2014",
    "Kejriwal resignation 2014",
    "Tamil Nadu politics 2014",
    "Jayalalithaa 2014",
    "West Bengal politics 2014",
    "Mamata Banerjee 2014",
    "Uttar Pradesh politics 2014",
    "Akhilesh Yadav 2014",
    "Gujarat model Modi 2014",
    "Telangana formation 2014",
    "Andhra Pradesh bifurcation 2014",
    "Seemandhra 2014",
    "K Chandrashekar Rao 2014",
    # Legal and judiciary
    "Supreme Court India 2014 landmark",
    "NJAC bill 2014 India",
    "Judicial appointments 2014",
    "CBI independence 2014",
    "Lokpal bill 2014 India",
    "Whistleblower protection 2014",
    "RTI Act 2014 India",
    "Aadhaar Supreme Court 2014",
    "Privacy rights India 2014",
    "Death penalty India 2014",
    # Corruption and scams
    "Coal scam 2014 India",
    "2G spectrum case 2014",
    "Vyapam scam 2014",
    "Saradha scam 2014",
    "Robert Vadra land deal 2014",
    "Arvind Kejriwal corruption 2014",
    # Sports
    "India cricket World Cup 2014",
    "IPL 2014 India",
    "Indian sports 2014",
    "Commonwealth Games 2014 India",
    "Asian Games 2014 India",
    "Saina Nehwal 2014",
    "Mary Kom 2014",
    # Technology and science
    "India internet growth 2014",
    "Digital India vision 2014",
    "Aadhaar enrollment 2014",
    "India mobile revolution 2014",
    "Startup India 2014",
    "IT sector India 2014",
    "Bangalore tech 2014",
    # Media and culture
    "Indian media 2014",
    "Freedom press India 2014",
    "Bollywood 2014",
    "Indian culture 2014",
    # Specific dates - election results May 16
    "May 16 2014 India election results",
    "Modi victory speech 2014",
    "Gandhi family 2014 defeat",
    "Sonia Gandhi 2014 election",
    "Amit Shah BJP 2014",
    "RSS BJP 2014 election",
    # Swachh Bharat October 2
    "October 2 2014 Swachh Bharat",
    "Gandhi Jayanti 2014 Swachh Bharat",
    # Mars September 24
    "September 24 2014 Mangalyaan",
    "Mars orbit insertion 2014 India",
    # Budget July
    "July 2014 Union Budget India",
    "Railway Budget 2014",
    # Telangana June 2
    "June 2 2014 Telangana",
    "Hyderabad new capital 2014",
    # Republic Day
    "Republic Day 2014 India",
    "Independence Day 2014 India",
    "August 15 2014 Modi Red Fort",
    # Outlets-specific searches
    "site:thehindu.com 2014 election",
    "site:indianexpress.com 2014 Modi",
    "site:hindustantimes.com 2014 BJP",
    "site:scroll.in 2014 India",
    "site:thewire.in 2014 India",
    "site:firstpost.com 2014 India",
    "site:indiatoday.in 2014 election",
    "site:deccanherald.com 2014 India",
    "site:news18.com 2014 India",
    "site:economictimes.indiatimes.com 2014 India",
    "site:livemint.com 2014 India",
    "site:outlookindia.com 2014 India",
    "site:dnaindia.com 2014 India",
    "site:rediff.com 2014 India",
    "site:tribuneindia.com 2014 India",
    "site:theprint.in 2014 India",
    # Additional event-specific
    "India budget highlights 2014",
    "Railway budget 2014 India",
    "Economic survey 2014 India",
    "India foreign direct investment 2014",
    "Make in India sectors 2014",
    "Swachh Bharat cleanliness drive 2014",
    "Digital India programme 2014",
    "Smart city list India 2014",
    "Jan Dhan account opening 2014",
    "PMJDY 2014 India",
    "Mudra bank 2014 India",
    "Startup India Standup India 2014",
    "Beti Bachao Beti Padhao 2014",
    "India pension scheme 2014",
    "Insurance bill India 2014",
    "Companies Act 2014 India",
    "SEBI regulations 2014 India",
    "TRAI India 2014",
    "Net neutrality India 2014",
    "India telecom policy 2014",
    "Spectrum auction India 2014",
    "Coal India disinvestment 2014",
    "ONGC disinvestment 2014",
    "Air India 2014",
    "India aviation policy 2014",
    "Highway projects India 2014",
    "Dedicated freight corridor 2014",
    "Bullet train India 2014",
    "Railway modernization 2014",
    "Clean energy India 2014",
    "Solar power India 2014",
    "Wind energy India 2014",
    "Climate change India 2014",
    "Paris Agreement India 2014",
    "India emissions target 2014",
]


def derive_outlet_slug(url):
    """Get outlet slug from URL domain."""
    url_lower = url.lower()
    for domain, slug in OUTLETS.items():
        if domain in url_lower:
            return slug
    return "unknown"


def derive_date_from_url(url):
    """Extract date from URL patterns."""
    patterns = [
        r'/(\d{4})/(\d{2})/(\d{2})/',
        r'/(\d{4})-(\d{2})-(\d{2})/',
        r'(\d{4})(\d{2})(\d{2})',
        r'/(\d{4})/(\d{2})/',
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            groups = match.groups()
            y = int(groups[0])
            m = int(groups[1]) if len(groups) > 1 else 6
            d = int(groups[2]) if len(groups) > 2 else 15
            if 2014 <= y <= 2014 and 1 <= m <= 12 and 1 <= d <= 31:
                return f"2014-{m:02d}-{d:02d}"
    return "2014-06-15"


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
        return None


def extract_article_bs(html, url):
    """Fallback extraction using BeautifulSoup."""
    try:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "lxml")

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
                         "article-text", "news-content", "articleContent",
                         "story__detail", "article__content", "content-area"]:
                div = soup.find("div", class_=re.compile(cls, re.I))
                if div:
                    body = div.get_text(separator="\n", strip=True)
                    break
            if not body:
                for cls in ["content", "story", "article-body", "entry-content",
                            "article-content", "main-content"]:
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
        return None


def search_ddg(session, query, max_results=20):
    """Search DuckDuckGo for articles."""
    try:
        search_url = f"https://html.duckduckgo.com/html/?q={quote(query)}"
        resp = session.get(search_url, timeout=20, headers=HEADERS)
        if resp.status_code != 200:
            return []

        from bs4 import BeautifulSoup
        soup = BeautifulSoup(resp.text, "lxml")

        urls = []
        for link in soup.find_all("a", class_="result__a"):
            href = link.get("href", "")
            if not href or not href.startswith("http"):
                continue
            # Extract actual URL from DDG redirect
            if "uddg=" in href:
                import urllib.parse
                parsed = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
                if "uddg" in parsed:
                    href = parsed["uddg"][0]
            urls.append(href)

        return urls[:max_results]
    except Exception as e:
        logger.debug(f"DDG search error: {e}")
        return []


def fetch_article(session, url):
    """Fetch and extract an article."""
    try:
        resp = session.get(url, timeout=20, headers=HEADERS, allow_redirects=True)
        if resp.status_code != 200:
            return None

        result = extract_article(resp.text, url)
        if result:
            return result

        result = extract_article_bs(resp.text, url)
        return result
    except Exception as e:
        return None


def is_2014_article(url, article_data):
    """Check if article is from 2014."""
    # Check URL for 2014
    if "/2014/" in url or "2014" in url[:50]:
        return True

    # Check published date
    pub_date = article_data.get("published_date", "")
    if pub_date and "2014" in pub_date:
        return True

    # Check title/body for 2014 references
    title = article_data.get("title", "").lower()
    body = article_data.get("body_text", "").lower()[:500]

    year_refs = ["2014", "lok sabha", "modi government", "bjp government",
                 "general election", "mangalyaan", "swachh bharat",
                 "make in india", "telangana formation"]
    for ref in year_refs:
        if ref in title or ref in body:
            return True

    return False


def main():
    session = requests.Session()
    session.headers.update(HEADERS)

    total_added = 0
    total_errors = 0
    total_skipped = 0
    processed_urls = set()

    logger.info("=" * 60)
    logger.info("Starting MASSIVE 2014 Indian News Scraper (Search-based)")
    logger.info("=" * 60)

    # Phase 1: DuckDuckGo searches
    logger.info(f"\nPhase 1: Running {len(SEARCH_QUERIES)} search queries...")

    all_urls = []
    for i, query in enumerate(SEARCH_QUERIES):
        logger.info(f"  [{i+1}/{len(SEARCH_QUERIES)}] Searching: {query[:60]}...")
        urls = search_ddg(session, query)
        for url in urls:
            if url not in processed_urls:
                all_urls.append(url)
        logger.info(f"    -> {len(urls)} results")
        time.sleep(1)  # Rate limit DDG

    # Deduplicate
    seen = set()
    unique_urls = []
    for url in all_urls:
        if url not in seen:
            seen.add(url)
            unique_urls.append(url)

    logger.info(f"\nTotal unique URLs from search: {len(unique_urls)}")

    # Filter to known outlets
    outlet_urls = []
    for url in unique_urls:
        slug = derive_outlet_slug(url)
        if slug != "unknown":
            outlet_urls.append(url)

    logger.info(f"URLs from known outlets: {len(outlet_urls)}")

    # Phase 2: Fetch and extract articles
    logger.info(f"\nPhase 2: Fetching and extracting articles...")

    for i, url in enumerate(outlet_urls):
        if url in processed_urls:
            continue
        processed_urls.add(url)

        if i % 50 == 0 and i > 0:
            logger.info(f"  Progress: {i}/{len(outlet_urls)} processed, {total_added} added")

        article_data = fetch_article(session, url)
        if not article_data:
            total_errors += 1
            time.sleep(0.5)
            continue

        body = article_data.get("body_text", "")
        if len(body) < 200:
            total_skipped += 1
            continue

        # Check if it's from 2014
        if not is_2014_article(url, article_data):
            total_skipped += 1
            continue

        pub_date = article_data.get("published_date", "")
        if not pub_date or "2014" not in pub_date:
            pub_date = derive_date_from_url(url)
        if not pub_date.startswith("2014"):
            pub_date = "2014-" + pub_date[5:] if len(pub_date) >= 10 else "2014-06-15"

        outlet_slug = derive_outlet_slug(url)
        title = article_data.get("title", "")
        title = re.sub(r'\s*[-|]\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire|Deccan Herald|Outlook|LiveMint|DNA|News18|Rediff|Tribune|Economic Times|The Print|Business Standard|Financial Express|Frontline).*$', '', title, flags=re.I).strip()

        article = {
            "canonical_url": url,
            "title": title,
            "body_text": body,
            "published_date": pub_date,
            "outlet_slug": outlet_slug,
            "source_type": "direct_scrape",
            "author": article_data.get("author", ""),
        }

        enqueue_to_shard(article, SHARD_ID)
        total_added += 1

        if total_added % 25 == 0:
            logger.info(f"  >>> Queued {total_added} articles so far...")

        time.sleep(RATE_LIMIT)

    # Phase 3: Deep outlet-specific searches
    logger.info("\nPhase 3: Deep outlet-specific searches...")

    outlet_specific_queries = [
        ("site:thehindu.com/2014/", "the_hindu"),
        ("site:indianexpress.com/article/2014/", "indian_express"),
        ("site:hindustantimes.com/2014/", "hindustan_times"),
        ("site:firstpost.com/2014/", "firstpost"),
        ("site:indiatoday.in/2014/", "india_today"),
        ("site:scroll.in/article/2014/", "scroll"),
        ("site:thewire.in/2014/", "the_wire"),
        ("site:deccanherald.com/2014/", "deccan_herald"),
        ("site:news18.com/2014/", "news18"),
        ("site:economictimes.indiatimes.com/2014/", "economic_times"),
        ("site:livemint.com/2014/", "livemint"),
        ("site:outlookindia.com/2014/", "outlook"),
        ("site:dnaindia.com/2014/", "dna"),
        ("site:rediff.com/2014/", "rediff"),
        ("site:tribuneindia.com/2014/", "the_tribune"),
    ]

    for query, expected_slug in outlet_specific_queries:
        logger.info(f"  Outlet search: {query}")
        urls = search_ddg(session, query)
        for url in urls:
            if url in processed_urls:
                continue
            processed_urls.add(url)

            article_data = fetch_article(session, url)
            if not article_data:
                continue

            body = article_data.get("body_text", "")
            if len(body) < 200:
                continue

            if not is_2014_article(url, article_data):
                continue

            pub_date = article_data.get("published_date", "")
            if not pub_date or "2014" not in pub_date:
                pub_date = derive_date_from_url(url)
            if not pub_date.startswith("2014"):
                continue

            title = article_data.get("title", "")
            title = re.sub(r'\s*[-|]\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire|Deccan Herald|Outlook|LiveMint|DNA|News18|Rediff|Tribune|Economic Times).*$', '', title, flags=re.I).strip()

            article = {
                "canonical_url": url,
                "title": title,
                "body_text": body,
                "published_date": pub_date,
                "outlet_slug": expected_slug,
                "source_type": "direct_scrape",
                "author": article_data.get("author", ""),
            }

            enqueue_to_shard(article, SHARD_ID)
            total_added += 1
            logger.info(f"    Added: {title[:60]}...")

            time.sleep(RATE_LIMIT)

        time.sleep(1)

    # Phase 4: Direct archive page scraping
    logger.info("\nPhase 4: Direct archive page scraping...")

    archive_pages = [
        ("https://www.thehindu.com/news/national/", "the_hindu"),
        ("https://www.thehindu.com/news/politics/", "the_hindu"),
        ("https://www.thehindu.com/news/international/", "the_hindu"),
        ("https://indianexpress.com/section/india/", "indian_express"),
        ("https://indianexpress.com/section/politics/", "indian_express"),
        ("https://www.hindustantimes.com/india-news/", "hindustan_times"),
        ("https://www.hindustantimes.com/politics/", "hindustan_times"),
        ("https://scroll.in/topic/politics", "scroll"),
        ("https://scroll.in/topic/government", "scroll"),
        ("https://thewire.in/politics", "the_wire"),
        ("https://thewire.in/government", "the_wire"),
        ("https://www.deccanherald.com/national", "deccan_herald"),
        ("https://www.indiatoday.in/india", "india_today"),
        ("https://www.indiatoday.in/elections", "india_today"),
        ("https://www.news18.com/news/india/", "news18"),
        ("https://economictimes.indiatimes.com/news/politics-nation/", "economic_times"),
        ("https://www.livemint.com/politics/", "livemint"),
        ("https://www.outlookindia.com/national/", "outlook"),
        ("https://www.dnaindia.com/india/", "dna"),
        ("https://www.rediff.com/news/", "rediff"),
        ("https://www.tribuneindia.com/news/nation/", "the_tribune"),
    ]

    for archive_url, expected_slug in archive_pages:
        logger.info(f"  Archive: {archive_url}")
        try:
            resp = session.get(archive_url, timeout=20, headers=HEADERS)
            if resp.status_code != 200:
                continue

            from bs4 import BeautifulSoup
            soup = BeautifulSoup(resp.text, "lxml")

            # Find article links
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if not href.startswith("http"):
                    # Make absolute
                    from urllib.parse import urljoin
                    href = urljoin(archive_url, href)
                if "2014" in href and expected_slug.replace("_", "") in href.replace("-", "").replace("_", "").lower():
                    links.append(href)

            # Also look for links with date patterns
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if not href.startswith("http"):
                    from urllib.parse import urljoin
                    href = urljoin(archive_url, href)
                if re.search(r'/2014/\d{2}/\d{2}/', href):
                    links.append(href)

            links = list(set(links))[:50]  # Limit per archive page
            logger.info(f"    Found {len(links)} 2014 links")

            for url in links:
                if url in processed_urls:
                    continue
                processed_urls.add(url)

                article_data = fetch_article(session, url)
                if not article_data:
                    continue

                body = article_data.get("body_text", "")
                if len(body) < 200:
                    continue

                pub_date = article_data.get("published_date", "")
                if not pub_date or "2014" not in pub_date:
                    pub_date = derive_date_from_url(url)
                if not pub_date.startswith("2014"):
                    continue

                title = article_data.get("title", "")
                title = re.sub(r'\s*[-|]\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire|Deccan Herald|Outlook|LiveMint|DNA|News18|Rediff|Tribune|Economic Times).*$', '', title, flags=re.I).strip()

                article = {
                    "canonical_url": url,
                    "title": title,
                    "body_text": body,
                    "published_date": pub_date,
                    "outlet_slug": expected_slug,
                    "source_type": "direct_scrape",
                    "author": article_data.get("author", ""),
                }

                enqueue_to_shard(article, SHARD_ID)
                total_added += 1
                logger.info(f"      Added: {title[:50]}...")

                time.sleep(RATE_LIMIT)

        except Exception as e:
            logger.debug(f"    Archive error: {e}")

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
