"""2014 scraper using Playwright - follows Google News /read/ redirects."""
import sys
import time
import logging
import re
import json
import asyncio

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2014_pw3.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 18
RATE_LIMIT = 2

OUTLET_SLUGS = {
    "thehindu.com": "the_hindu",
    "indianexpress.com": "indian_express",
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
    "caravanmagazine.in": "caravan",
    "thequint.com": "the_quint",
    "altnews.in": "alt_news",
    "boomlive.in": "boom_live",
    "newslaundry.com": "newslaundry",
    "thelogicalindian.com": "the_logical_indian",
}

# Google News search queries for 2014 India
GNEWS_QUERIES = [
    "India 2014 general election results",
    "Narendra Modi 2014 BJP victory",
    "India 2014 Lok Sabha",
    "Modi government 2014 India",
    "Make in India 2014 launch",
    "Swachh Bharat 2014 India",
    "Digital India 2014 programme",
    "India 2014 Union Budget",
    "Mangalyaan Mars 2014 India ISRO",
    "Telangana formation 2014 India",
    "Jammu Kashmir floods 2014 September",
    "India 2014 Supreme Court verdict",
    "BJP 2014 Maharashtra Haryana elections",
    "Congress 2014 defeat Lok Sabha",
    "Kejriwal AAP 2014 Delhi",
    "India Pakistan border 2014 ceasefire",
    "India China Ladakh 2014 standoff",
    "Nobel Prize Kailash Satyarthi 2014",
    "India stock market Sensex 2014",
    "Section 377 India 2014 Supreme Court",
    "Cyclone Hudhud 2014 Andhra Pradesh",
    "India foreign policy 2014 Modi",
    "Jan Dhan Yojana 2014 India",
    "NITI Aayog 2014 India Planning Commission",
    "Black money SIT 2014 India",
    "Land Acquisition Bill 2014 India",
    "Food Security Act 2014 India",
    "India BRICS summit 2014",
    "India Japan relations 2014 Modi visit",
    "India USA relations 2014 Obama Modi",
    "India 2014 Railway Budget",
    "India 2014 Economic Survey",
    "India FDI policy 2014 retail",
    "Solar power India 2014",
    "India telecom spectrum 2014 auction",
    "Coal scam India 2014 verdict",
    "Vyapam scam 2014 Madhya Pradesh",
    "IPL cricket 2014 India",
    "Asian Games 2014 India medals",
    "India 2014 climate change",
    "August 15 2014 Modi Red Fort speech",
    "Republic Day 2014 India parade",
    "India 2014 GDP growth rate",
    "RBI Raghuram Rajan 2014 monetary policy",
    "India 2014 defense deals Rafale",
    "India 2014 nuclear submarine INS",
    "India 2014 smart cities mission",
    "India 2014 Skill India",
    "India 2014 Clean Ganga mission",
    "India 2014 One Rank One Pension",
    "site:thehindu.com 2014 India",
    "site:indianexpress.com 2014 India",
    "site:hindustantimes.com 2014 India",
    "site:firstpost.com 2014 India",
    "site:indiatoday.in 2014 India",
    "site:scroll.in 2014 India",
    "site:thewire.in 2014 India",
    "site:deccanherald.com 2014 India",
    "site:news18.com 2014 India",
    "site:economictimes.indiatimes.com 2014 India",
    "site:livemint.com 2014 India",
    "site:outlookindia.com 2014 India",
    "site:dnaindia.com 2014 India",
    "site:rediff.com 2014 India",
    "site:tribuneindia.com 2014 India",
]


def derive_outlet_slug(url):
    url_lower = url.lower()
    for domain, slug in OUTLET_SLUGS.items():
        if domain in url_lower:
            return slug
    return "unknown"


def derive_date_from_url(url):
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


def extract_article(html, url):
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
                         "story__detail", "article__content", "content-area",
                         "article-content", "main-content-area", "article__body",
                         "story-content", "article-text-content"]:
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


async def get_gnews_article_links(page, query):
    """Get article redirect links from Google News search."""
    try:
        url = f"https://news.google.com/search?q={query.replace(' ', '%20')}&hl=en-IN&gl=IN&ceid=IN:en"
        await page.goto(url, timeout=30000, wait_until="domcontentloaded")
        await page.wait_for_timeout(5000)

        # Get all /read/ links
        links = await page.evaluate("""() => {
            const anchors = document.querySelectorAll('a[href*="/read/"]');
            const urls = [];
            for (const a of anchors) {
                const href = a.href;
                if (href && href.includes('/read/')) {
                    urls.push(href);
                }
            }
            return [...new Set(urls)];
        }""")

        return links
    except Exception as e:
        logger.debug(f"GNews link error: {e}")
        return []


async def follow_gnews_redirect(page, gnews_url):
    """Follow Google News redirect to get actual article URL."""
    try:
        await page.goto(gnews_url, timeout=20000, wait_until="domcontentloaded")
        await page.wait_for_timeout(3000)

        final_url = page.url

        # Check if we're still on Google News (redirect failed)
        if "news.google.com" in final_url:
            # Try to find the actual link in the page
            actual_link = await page.evaluate("""() => {
                // Look for the "Visit" or external link
                const links = document.querySelectorAll('a[href^="http"]');
                for (const a of links) {
                    const href = a.href;
                    if (!href.includes('news.google.com') && !href.includes('accounts.google.com')) {
                        return href;
                    }
                }
                return null;
            }""")
            if actual_link:
                return actual_link
            return None

        return final_url
    except Exception as e:
        return None


async def scrape_article_page(page, url):
    """Navigate to article and extract content."""
    try:
        await page.goto(url, timeout=20000, wait_until="domcontentloaded")
        await page.wait_for_timeout(2000)

        content = await page.content()

        art = extract_article(content, url)
        if art:
            return art

        art = extract_article_bs(content, url)
        return art
    except Exception as e:
        return None


async def main():
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 800}
        )
        page = await context.new_page()

        total_added = 0
        total_errors = 0
        total_skipped = 0
        processed_urls = set()

        logger.info("=" * 60)
        logger.info("Starting 2014 Scraper - Google News redirects")
        logger.info("=" * 60)

        for i, query in enumerate(GNEWS_QUERIES):
            logger.info(f"\n[{i+1}/{len(GNEWS_QUERIES)}] Query: {query}")

            # Get Google News redirect links
            gnews_links = await get_gnews_article_links(page, query)
            logger.info(f"  Found {len(gnews_links)} GNews links")

            for gnews_url in gnews_links[:20]:  # Limit per query
                # Follow redirect to actual article
                actual_url = await follow_gnews_redirect(page, gnews_url)

                if not actual_url or "news.google.com" in actual_url:
                    total_errors += 1
                    continue

                # Check if from known outlet
                slug = derive_outlet_slug(actual_url)
                if slug == "unknown":
                    total_skipped += 1
                    continue

                if actual_url in processed_urls:
                    continue
                processed_urls.add(actual_url)

                # Extract article
                art = await scrape_article_page(page, actual_url)
                if not art:
                    total_errors += 1
                    continue

                body = art.get("body_text", "")
                if len(body) < 200:
                    total_skipped += 1
                    continue

                # Check date - must be 2014
                pub_date = art.get("published_date", "")
                if not pub_date or "2014" not in pub_date:
                    pub_date = derive_date_from_url(actual_url)
                if not pub_date.startswith("2014"):
                    # Check URL for 2014
                    if "2014" not in actual_url:
                        total_skipped += 1
                        continue
                    pub_date = "2014-06-15"

                title = art.get("title", "")
                title = re.sub(r'\s*[-|]\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire|Deccan Herald|Outlook|LiveMint|DNA|News18|Rediff|Tribune|Economic Times|The Print|Business Standard|Financial Express|Frontline).*$', '', title, flags=re.I).strip()

                article = {
                    "canonical_url": actual_url,
                    "title": title,
                    "body_text": body,
                    "published_date": pub_date,
                    "outlet_slug": slug,
                    "source_type": "direct_scrape",
                    "author": art.get("author", ""),
                }

                enqueue_to_shard(article, SHARD_ID)
                total_added += 1

                if total_added % 25 == 0:
                    logger.info(f"  >>> Queued {total_added} articles so far...")

                await asyncio.sleep(RATE_LIMIT)

            await asyncio.sleep(2)

        # Phase 2: Direct news site scraping with Playwright
        logger.info(f"\n\nPhase 2: Direct news site scraping...")

        site_searches = [
            ("https://www.thehindu.com/news/", "the_hindu"),
            ("https://www.thehindu.com/news/national/", "the_hindu"),
            ("https://www.thehindu.com/news/politics/", "the_hindu"),
            ("https://www.thehindu.com/news/international/", "the_hindu"),
            ("https://indianexpress.com/section/india/", "indian_express"),
            ("https://indianexpress.com/section/politics/", "indian_express"),
            ("https://www.hindustantimes.com/india-news/", "hindustan_times"),
            ("https://www.hindustantimes.com/politics/", "hindustan_times"),
            ("https://www.firstpost.com/politics/", "firstpost"),
            ("https://www.firstpost.com/india/", "firstpost"),
            ("https://www.indiatoday.in/india", "india_today"),
            ("https://www.indiatoday.in/elections", "india_today"),
            ("https://scroll.in/topic/politics", "scroll"),
            ("https://thewire.in/politics", "the_wire"),
            ("https://thewire.in/government", "the_wire"),
            ("https://thewire.in/india", "the_wire"),
            ("https://www.deccanherald.com/national", "deccan_herald"),
            ("https://www.news18.com/news/india/", "news18"),
            ("https://economictimes.indiatimes.com/news/politics-nation/", "economic_times"),
            ("https://www.livemint.com/politics/", "livemint"),
            ("https://www.outlookindia.com/national/", "outlook"),
            ("https://www.dnaindia.com/india/", "dna"),
            ("https://www.rediff.com/news/", "rediff"),
            ("https://www.tribuneindia.com/news/nation/", "the_tribune"),
        ]

        for site_url, expected_slug in site_searches:
            logger.info(f"\n  Scraping: {site_url}")
            try:
                await page.goto(site_url, timeout=30000, wait_until="domcontentloaded")
                await page.wait_for_timeout(3000)

                # Find article links with 2014 in them
                links = await page.evaluate("""() => {
                    const anchors = document.querySelectorAll('a[href]');
                    const urls = [];
                    for (const a of anchors) {
                        let href = a.href;
                        if (href && href.includes('2014') && href.length > 50) {
                            urls.push(href);
                        }
                    }
                    return [...new Set(urls)];
                }""")

                logger.info(f"    Found {len(links)} 2014 links")

                for link in links[:30]:
                    if link in processed_urls:
                        continue
                    processed_urls.add(link)

                    slug = derive_outlet_slug(link)
                    if slug == "unknown":
                        slug = expected_slug

                    art = await scrape_article_page(page, link)
                    if not art:
                        continue

                    body = art.get("body_text", "")
                    if len(body) < 200:
                        continue

                    pub_date = art.get("published_date", "")
                    if not pub_date or "2014" not in pub_date:
                        pub_date = derive_date_from_url(link)
                    if not pub_date.startswith("2014"):
                        continue

                    title = art.get("title", "")
                    title = re.sub(r'\s*[-|]\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire|Deccan Herald|Outlook|LiveMint|DNA|News18|Rediff|Tribune|Economic Times|The Print|Business Standard|Financial Express|Frontline).*$', '', title, flags=re.I).strip()

                    article = {
                        "canonical_url": link,
                        "title": title,
                        "body_text": body,
                        "published_date": pub_date,
                        "outlet_slug": slug,
                        "source_type": "direct_scrape",
                        "author": art.get("author", ""),
                    }

                    enqueue_to_shard(article, SHARD_ID)
                    total_added += 1

                    if total_added % 25 == 0:
                        logger.info(f"  >>> Queued {total_added} articles so far...")

                    await asyncio.sleep(RATE_LIMIT)

            except Exception as e:
                logger.debug(f"    Site error: {e}")

            await asyncio.sleep(2)

        # Phase 3: Month-by-month archive scraping
        logger.info(f"\n\nPhase 3: Month-by-month archive scraping...")

        month_sites = [
            ("thehindu.com/news/national", "the_hindu"),
            ("thehindu.com/news/politics", "the_hindu"),
            ("indianexpress.com/section/india", "indian_express"),
            ("indianexpress.com/section/politics", "indian_express"),
            ("hindustantimes.com/india-news", "hindustan_times"),
            ("firstpost.com/india", "firstpost"),
            ("firstpost.com/politics", "firstpost"),
            ("indiatoday.in/india", "india_today"),
            ("scroll.in", "scroll"),
            ("thewire.in/india", "the_wire"),
            ("thewire.in/politics", "the_wire"),
            ("deccanherald.com/national", "deccan_herald"),
            ("news18.com/news/india", "news18"),
            ("economictimes.indiatimes.com/news/politics-nation", "economic_times"),
            ("livemint.com/Politics", "livemint"),
            ("outlookindia.com/national", "outlook"),
            ("dnaindia.com/india", "dna"),
            ("rediff.com/news", "rediff"),
            ("tribuneindia.com/news/nation", "the_tribune"),
            ("ndtv.com/india-news", "ndtv"),
            ("timesofindia.indiatimes.com/india", "toi"),
        ]

        for domain_path, slug in month_sites:
            for month in range(1, 13):
                if total_added >= 1500:
                    break

                mm = f"{month:02d}"

                # Try different URL patterns for monthly archives
                patterns = [
                    f"https://www.{domain_path}/2014/{mm}/",
                    f"https://{domain_path}/2014/{mm}/",
                    f"https://www.{domain_path}/2014/{mm}",
                    f"https://{domain_path}/2014/{mm}",
                ]

                for archive_url in patterns:
                    try:
                        resp = await page.goto(archive_url, timeout=15000, wait_until="domcontentloaded")
                        if page.url and "2014" in page.url and str(month) in page.url:
                            break
                    except:
                        continue

                await page.wait_for_timeout(2000)

                # Find article links
                links = await page.evaluate("""() => {
                    const anchors = document.querySelectorAll('a[href]');
                    const urls = [];
                    for (const a of anchors) {
                        let href = a.href;
                        if (href && href.length > 50 && !href.includes('google.com')) {
                            urls.push(href);
                        }
                    }
                    return [...new Set(urls)].slice(0, 30);
                }""")

                added_this_month = 0
                for link in links:
                    if link in processed_urls:
                        continue

                    slug_check = derive_outlet_slug(link)
                    if slug_check == "unknown" and domain_path.split(".")[0] not in link.lower():
                        continue

                    processed_urls.add(link)

                    art = await scrape_article_page(page, link)
                    if not art:
                        continue

                    body = art.get("body_text", "")
                    if len(body) < 200:
                        continue

                    pub_date = art.get("published_date", "")
                    if not pub_date or "2014" not in pub_date:
                        pub_date = derive_date_from_url(link)
                    if not pub_date.startswith("2014"):
                        continue

                    title = art.get("title", "")
                    title = re.sub(r'\s*[-|]\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire|Deccan Herald|Outlook|LiveMint|DNA|News18|Rediff|Tribune|Economic Times|The Print|Business Standard|Financial Express|Frontline).*$', '', title, flags=re.I).strip()

                    article = {
                        "canonical_url": link,
                        "title": title,
                        "body_text": body,
                        "published_date": pub_date,
                        "outlet_slug": slug,
                        "source_type": "direct_scrape",
                        "author": art.get("author", ""),
                    }

                    enqueue_to_shard(article, SHARD_ID)
                    total_added += 1
                    added_this_month += 1

                    if total_added % 25 == 0:
                        logger.info(f"  >>> Queued {total_added} articles so far...")

                    await asyncio.sleep(RATE_LIMIT)

                if added_this_month > 0:
                    logger.info(f"    {domain_path} {mm}: +{added_this_month}")

                await asyncio.sleep(1)

        await browser.close()

        logger.info("\n" + "=" * 60)
        logger.info("2014 Scraper Complete")
        logger.info(f"  Total articles added to shard {SHARD_ID}: {total_added}")
        logger.info(f"  Total errors: {total_errors}")
        logger.info(f"  Total skipped: {total_skipped}")
        logger.info("=" * 60)

        return total_added


if __name__ == "__main__":
    total = asyncio.run(main())
    print(f"\nTotal articles added to shard {SHARD_ID}: {total}")
