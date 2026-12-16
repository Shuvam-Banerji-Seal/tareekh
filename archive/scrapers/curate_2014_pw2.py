"""Massive 2014 Indian news scraper using Playwright for Google News + direct site scraping."""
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
        logging.FileHandler("curate_2014_pw2.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 18
RATE_LIMIT = 2

# Outlets mapping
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
    "thelogicalindian.com": "the_logical_indian",
    "newslaundry.com": "newslaundry",
    "thequint.com": "the_quint",
    "altnews.in": "alt_news",
    "boomlive.in": "boom_live",
}

# Google News search queries for 2014 India
GNEWS_QUERIES = [
    "India 2014 general election",
    "Narendra Modi 2014 BJP victory",
    "India 2014 Lok Sabha results",
    "Modi government 2014",
    "Make in India 2014",
    "Swachh Bharat 2014",
    "Digital India 2014",
    "India 2014 budget",
    "Mangalyaan Mars 2014 India",
    "India 2014 Telangana",
    "Jammu Kashmir floods 2014",
    "India 2014 Supreme Court",
    "BJP 2014 state elections",
    "Congress 2014 defeat",
    "Kejriwal AAP 2014",
    "India Pakistan 2014",
    "India China border 2014",
    "Nobel Prize India 2014",
    "India stock market 2014",
    "Section 377 India 2014",
    "India 2014 cyclone Hudhud",
    "India 2014 foreign policy",
    "India 2014 Jan Dhan",
    "India 2014 NITI Aayog",
    "India 2014 black money",
    "India 2014 land acquisition",
    "India 2014 food security",
    "India 2014 nuclear energy",
    "India 2014 climate change",
    "India 2014 BRICS",
    "India 2014 G20",
    "India 2014 ASEAN",
    "India 2014 Sri Lanka",
    "India 2014 Bangladesh",
    "India 2014 Nepal",
    "India 2014 Myanmar",
    "India 2014 Australia",
    "India 2014 Japan",
    "India 2014 USA",
    "India 2014 defense",
    "India 2014 railway budget",
    "India 2014 economic survey",
    "India 2014 FDI",
    "India 2014 solar energy",
    "India 2014 startup",
    "India 2014 telecom",
    "India 2014 coal scam",
    "India 2014 Vyapam",
    "India 2014 IPL cricket",
    "India 2014 Asian Games",
]

# Direct site archive URLs to scrape
ARCHIVE_URLS = [
    # The Hindu archives
    "https://www.thehindu.com/news/national/2014/",
    "https://www.thehindu.com/news/politics/2014/",
    "https://www.thehindu.com/news/international/2014/",
    "https://www.thehindu.com/news/states/2014/",
    "https://www.thehindu.com/business/2014/",
    "https://www.thehindu.com/opinion/2014/",
    # Indian Express archives
    "https://indianexpress.com/section/india/2014/",
    "https://indianexpress.com/section/politics/2014/",
    "https://indianexpress.com/section/explained/2014/",
    # Hindustan Times
    "https://www.hindustantimes.com/india-news/2014/",
    "https://www.hindustantimes.com/politics/2014/",
    # Scroll.in
    "https://scroll.in/article/2014",
    # The Wire
    "https://thewire.in/politics/2014",
    "https://thewire.in/government/2014",
    "https://thewire.in/india/2014",
    # Deccan Herald
    "https://www.deccanherald.com/national/2014",
    # India Today
    "https://www.indiatoday.in/india/2014",
    "https://www.indiatoday.in/elections/2014",
    # News18
    "https://www.news18.com/news/india/2014/",
    # Economic Times
    "https://economictimes.indiatimes.com/news/politics-nation/2014",
    # LiveMint
    "https://www.livemint.com/Politics/2014",
    # Outlook
    "https://www.outlookindia.com/national/2014",
    # DNA
    "https://www.dnaindia.com/india/2014",
    # Rediff
    "https://www.rediff.com/news/2014",
    # Tribune
    "https://www.tribuneindia.com/news/nation/2014",
    # Firstpost
    "https://www.firstpost.com/politics/2014",
    "https://www.firstpost.com/india/2014",
    # NDTV
    "https://www.ndtv.com/india-news/2014",
    "https://www.ndtv.com/india/2014",
    # Times of India
    "https://timesofindia.indiatimes.com/india/2014",
    "https://timesofindia.indiatimes.com/politics/2014",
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
                         "article-content", "main-content-area"]:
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


async def scrape_gnews_search(page, query, max_articles=30):
    """Scrape articles from Google News search."""
    articles = []
    try:
        url = f"https://news.google.com/search?q={query.replace(' ', '%20')}&hl=en-IN&gl=IN&ceid=IN:en"
        await page.goto(url, timeout=30000, wait_until="domcontentloaded")
        await page.wait_for_timeout(3000)

        # Get article links
        links = await page.evaluate("""() => {
            const articles = document.querySelectorAll('article');
            const urls = [];
            for (const article of articles) {
                const link = article.querySelector('a[href*="./articles"]');
                if (link) {
                    const href = link.getAttribute('href');
                    if (href) {
                        // Convert relative to absolute
                        const fullUrl = new URL(href, window.location.origin).href;
                        urls.push(fullUrl);
                    }
                }
            }
            return urls;
        }""")

        logger.info(f"    GNews found {len(links)} article links")

        for link in links[:max_articles]:
            try:
                # Navigate to the Google News article redirect
                await page.goto(link, timeout=20000, wait_until="domcontentloaded")
                await page.wait_for_timeout(2000)

                # Get the actual article URL
                final_url = page.url

                # Check if it's from a known outlet
                slug = derive_outlet_slug(final_url)
                if slug == "unknown":
                    continue

                # Get page content
                content = await page.content()

                # Extract article
                art = extract_article(content, final_url)
                if not art:
                    art = extract_article_bs(content, final_url)
                if not art:
                    continue

                body = art.get("body_text", "")
                if len(body) < 200:
                    continue

                # Check date
                pub_date = art.get("published_date", "")
                if not pub_date or "2014" not in pub_date:
                    pub_date = derive_date_from_url(final_url)
                if not pub_date.startswith("2014"):
                    # Check if URL has 2014
                    if "2014" not in final_url:
                        continue
                    pub_date = "2014-06-15"

                title = art.get("title", "")
                title = re.sub(r'\s*[-|]\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire|Deccan Herald|Outlook|LiveMint|DNA|News18|Rediff|Tribune|Economic Times|The Print|Business Standard|Financial Express|Frontline).*$', '', title, flags=re.I).strip()

                articles.append({
                    "canonical_url": final_url,
                    "title": title,
                    "body_text": body,
                    "published_date": pub_date,
                    "outlet_slug": slug,
                    "source_type": "direct_scrape",
                    "author": art.get("author", ""),
                })

                await asyncio.sleep(RATE_LIMIT)

            except Exception as e:
                logger.debug(f"    Article error: {e}")
                continue

    except Exception as e:
        logger.debug(f"  GNews search error: {e}")

    return articles


async def scrape_archive_page(page, archive_url, expected_slug, max_articles=50):
    """Scrape articles from a news site archive page."""
    articles = []
    try:
        await page.goto(archive_url, timeout=30000, wait_until="domcontentloaded")
        await page.wait_for_timeout(3000)

        # Find article links
        links = await page.evaluate("""(archiveUrl) => {
            const links = [];
            const anchors = document.querySelectorAll('a[href]');
            for (const a of anchors) {
                let href = a.getAttribute('href');
                if (!href) continue;
                // Make absolute
                if (href.startsWith('/')) {
                    href = new URL(href, archiveUrl).origin + href;
                } else if (!href.startsWith('http')) {
                    href = new URL(href, archiveUrl).href;
                }
                // Filter for article links (long paths, date patterns)
                if (href.length > 50 && (href.includes('2014') || href.match(/\\d{4}\\/\\d{2}\\/\\d{2}/))) {
                    links.push(href);
                }
            }
            return [...new Set(links)];
        }""", archive_url)

        logger.info(f"    Archive found {len(links)} links")

        for link in links[:max_articles]:
            try:
                slug = derive_outlet_slug(link)
                if slug == "unknown":
                    slug = expected_slug

                await page.goto(link, timeout=20000, wait_until="domcontentloaded")
                await page.wait_for_timeout(2000)

                content = await page.content()

                art = extract_article(content, link)
                if not art:
                    art = extract_article_bs(content, link)
                if not art:
                    continue

                body = art.get("body_text", "")
                if len(body) < 200:
                    continue

                pub_date = art.get("published_date", "")
                if not pub_date or "2014" not in pub_date:
                    pub_date = derive_date_from_url(link)
                if not pub_date.startswith("2014"):
                    if "2014" not in link:
                        continue
                    pub_date = "2014-06-15"

                title = art.get("title", "")
                title = re.sub(r'\s*[-|]\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire|Deccan Herald|Outlook|LiveMint|DNA|News18|Rediff|Tribune|Economic Times|The Print|Business Standard|Financial Express|Frontline).*$', '', title, flags=re.I).strip()

                articles.append({
                    "canonical_url": link,
                    "title": title,
                    "body_text": body,
                    "published_date": pub_date,
                    "outlet_slug": slug,
                    "source_type": "direct_scrape",
                    "author": art.get("author", ""),
                })

                await asyncio.sleep(RATE_LIMIT)

            except Exception as e:
                logger.debug(f"    Article error: {e}")
                continue

    except Exception as e:
        logger.debug(f"  Archive error: {e}")

    return articles


async def scrape_monthly_sitemap(page, domain, year, month, slug):
    """Try to scrape monthly sitemap."""
    mm = f"{month:02d}"
    sitemap_url = f"https://www.{domain}/sitemap.xml?yyyy={year}&mm={mm}"
    articles = []

    try:
        await page.goto(sitemap_url, timeout=20000, wait_until="domcontentloaded")
        content = await page.content()

        # Parse XML for URLs
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(content, "lxml-xml")

        urls = []
        for loc in soup.find_all("loc"):
            url = loc.text.strip()
            if url and domain in url:
                urls.append(url)

        logger.info(f"    Sitemap {domain} {year}-{mm}: {len(urls)} URLs")

        for url in urls[:30]:
            try:
                await page.goto(url, timeout=20000, wait_until="domcontentloaded")
                await page.wait_for_timeout(2000)

                page_content = await page.content()
                art = extract_article(page_content, url)
                if not art:
                    art = extract_article_bs(page_content, url)
                if not art:
                    continue

                body = art.get("body_text", "")
                if len(body) < 200:
                    continue

                pub_date = art.get("published_date", "")
                if not pub_date or "2014" not in pub_date:
                    pub_date = derive_date_from_url(url)
                if not pub_date.startswith("2014"):
                    continue

                title = art.get("title", "")
                title = re.sub(r'\s*[-|]\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire).*$', '', title, flags=re.I).strip()

                articles.append({
                    "canonical_url": url,
                    "title": title,
                    "body_text": body,
                    "published_date": pub_date,
                    "outlet_slug": slug,
                    "source_type": "direct_scrape",
                    "author": art.get("author", ""),
                })

                await asyncio.sleep(RATE_LIMIT)

            except Exception as e:
                continue

    except Exception as e:
        logger.debug(f"  Sitemap error: {e}")

    return articles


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
        processed_urls = set()

        logger.info("=" * 60)
        logger.info("Starting 2014 Scraper - Playwright Google News + Archives")
        logger.info("=" * 60)

        # Phase 1: Google News searches
        logger.info(f"\nPhase 1: Google News searches ({len(GNEWS_QUERIES)} queries)...")

        for i, query in enumerate(GNEWS_QUERIES):
            logger.info(f"  [{i+1}/{len(GNEWS_QUERIES)}] GNews: {query}")
            articles = await scrape_gnews_search(page, query)

            for art in articles:
                url = art["canonical_url"]
                if url in processed_urls:
                    continue
                processed_urls.add(url)

                enqueue_to_shard(art, SHARD_ID)
                total_added += 1

                if total_added % 25 == 0:
                    logger.info(f"  >>> Queued {total_added} articles so far...")

            logger.info(f"    -> {len(articles)} articles extracted")
            await asyncio.sleep(2)

        # Phase 2: Direct archive page scraping
        logger.info(f"\nPhase 2: Archive page scraping ({len(ARCHIVE_URLS)} pages)...")

        for i, archive_url in enumerate(ARCHIVE_URLS):
            slug = derive_outlet_slug(archive_url)
            if slug == "unknown":
                # Try to derive from URL
                for domain, s in OUTLET_SLUGS.items():
                    if domain in archive_url:
                        slug = s
                        break

            logger.info(f"  [{i+1}/{len(ARCHIVE_URLS)}] Archive: {archive_url}")
            articles = await scrape_archive_page(page, archive_url, slug)

            for art in articles:
                url = art["canonical_url"]
                if url in processed_urls:
                    continue
                processed_urls.add(url)

                enqueue_to_shard(art, SHARD_ID)
                total_added += 1

                if total_added % 25 == 0:
                    logger.info(f"  >>> Queued {total_added} articles so far...")

            logger.info(f"    -> {len(articles)} articles extracted")
            await asyncio.sleep(2)

        # Phase 3: Monthly sitemaps
        logger.info(f"\nPhase 3: Monthly sitemaps...")

        sitemap_domains = [
            ("thehindu.com", "the_hindu"),
            ("indianexpress.com", "indian_express"),
            ("hindustantimes.com", "hindustan_times"),
            ("ndtv.com", "ndtv"),
            ("timesofindia.indiatimes.com", "toi"),
            ("deccanherald.com", "deccan_herald"),
            ("livemint.com", "livemint"),
            ("dnaindia.com", "dna"),
            ("tribuneindia.com", "the_tribune"),
            ("outlookindia.com", "outlook"),
        ]

        for domain, slug in sitemap_domains:
            for month in range(1, 13):
                logger.info(f"  Sitemap: {domain} 2014-{month:02d}")
                articles = await scrape_monthly_sitemap(page, domain, 2014, month, slug)

                for art in articles:
                    url = art["canonical_url"]
                    if url in processed_urls:
                        continue
                    processed_urls.add(url)

                    enqueue_to_shard(art, SHARD_ID)
                    total_added += 1

                    if total_added % 25 == 0:
                        logger.info(f"  >>> Queued {total_added} articles so far...")

                logger.info(f"    -> {len(articles)} articles extracted")
                await asyncio.sleep(1)

        # Phase 4: Additional targeted searches
        logger.info(f"\nPhase 4: Targeted outlet searches...")

        outlet_searches = [
            ("site:thehindu.com 2014 India election", "the_hindu"),
            ("site:indianexpress.com 2014 Modi government", "indian_express"),
            ("site:hindustantimes.com 2014 India politics", "hindustan_times"),
            ("site:firstpost.com 2014 India news", "firstpost"),
            ("site:indiatoday.in 2014 India election", "india_today"),
            ("site:scroll.in 2014 India", "scroll"),
            ("site:thewire.in 2014 India", "the_wire"),
            ("site:deccanherald.com 2014 India", "deccan_herald"),
            ("site:news18.com 2014 India", "news18"),
            ("site:economictimes.indiatimes.com 2014 India", "economic_times"),
            ("site:livemint.com 2014 India", "livemint"),
            ("site:outlookindia.com 2014 India", "outlook"),
            ("site:dnaindia.com 2014 India", "dna"),
            ("site:rediff.com 2014 India", "rediff"),
            ("site:tribuneindia.com 2014 India", "the_tribune"),
        ]

        for query, expected_slug in outlet_searches:
            logger.info(f"  Outlet search: {query}")
            articles = await scrape_gnews_search(page, query)

            for art in articles:
                url = art["canonical_url"]
                if url in processed_urls:
                    continue
                processed_urls.add(url)

                # Override slug if we know the outlet
                if derive_outlet_slug(url) == "unknown":
                    art["outlet_slug"] = expected_slug

                enqueue_to_shard(art, SHARD_ID)
                total_added += 1

                if total_added % 25 == 0:
                    logger.info(f"  >>> Queued {total_added} articles so far...")

            logger.info(f"    -> {len(articles)} articles extracted")
            await asyncio.sleep(2)

        await browser.close()

        logger.info("\n" + "=" * 60)
        logger.info("2014 Playwright Curation Complete")
        logger.info(f"  Total articles added to shard {SHARD_ID}: {total_added}")
        logger.info("=" * 60)

        return total_added


if __name__ == "__main__":
    total = asyncio.run(main())
    print(f"\nTotal articles added to shard {SHARD_ID}: {total}")
