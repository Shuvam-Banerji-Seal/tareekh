"""Fast 2014 scraper - parallel Playwright contexts + requests fallback."""
import sys
import time
import logging
import re
import json
import asyncio
import requests

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2014_fast.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 18
RATE_LIMIT = 1

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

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

# All queries in one list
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
    "NITI Aayog 2014 India",
    "Black money SIT 2014 India",
    "Land Acquisition Bill 2014 India",
    "Food Security Act 2014 India",
    "India BRICS summit 2014",
    "India Japan 2014 Modi",
    "India USA 2014 Obama",
    "India 2014 Railway Budget",
    "India 2014 GDP growth",
    "RBI Raghuram Rajan 2014",
    "India 2014 defense deals",
    "India 2014 smart cities",
    "August 15 2014 Modi Red Fort",
    "Republic Day 2014 India",
    "India 2014 coal scam",
    "Vyapam scam 2014 India",
    "IPL cricket 2014 India",
    "Asian Games 2014 India",
    "India 2014 climate change",
    "India 2014 nuclear energy",
    "India 2014 solar power",
    "India 2014 telecom spectrum",
    "India 2014 FDI retail",
    "India 2014 economic reform",
    "India 2014 One Rank One Pension",
    "India 2014 Clean Ganga",
    "India 2014 Skill India",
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


def fetch_with_requests(url):
    """Fast HTTP fetch with requests."""
    try:
        resp = requests.get(url, timeout=15, headers=HEADERS, allow_redirects=True)
        if resp.status_code != 200:
            return None, None
        return resp.text, resp.url
    except:
        return None, None


async def get_gnews_links(page, query):
    """Get article links from Google News search."""
    try:
        url = f"https://news.google.com/search?q={query.replace(' ', '%20')}&hl=en-IN&gl=IN&ceid=IN:en"
        await page.goto(url, timeout=25000, wait_until="domcontentloaded")
        await page.wait_for_timeout(3000)

        links = await page.evaluate("""() => {
            const anchors = document.querySelectorAll('a[href*="/read/"]');
            const urls = [];
            for (const a of anchors) {
                if (a.href.includes('/read/')) {
                    urls.push(a.href);
                }
            }
            return [...new Set(urls)];
        }""")

        return links
    except Exception as e:
        logger.debug(f"GNews error: {e}")
        return []


async def resolve_gnews_link(page, gnews_url):
    """Follow Google News redirect to get actual URL."""
    try:
        await page.goto(gnews_url, timeout=15000, wait_until="domcontentloaded")
        await page.wait_for_timeout(2000)

        final_url = page.url
        if "news.google.com" in final_url:
            actual = await page.evaluate("""() => {
                const links = document.querySelectorAll('a[href^="http"]');
                for (const a of links) {
                    if (!a.href.includes('news.google.com') && !a.href.includes('accounts.google.com')) {
                        return a.href;
                    }
                }
                return null;
            }""")
            return actual
        return final_url
    except:
        return None


def process_article(url, body, art_data):
    """Process and enqueue an article."""
    slug = derive_outlet_slug(url)
    if slug == "unknown":
        return False

    pub_date = art_data.get("published_date", "")
    if not pub_date or "2014" not in pub_date:
        pub_date = derive_date_from_url(url)
    if not pub_date.startswith("2014"):
        if "2014" not in url:
            return False
        pub_date = "2014-06-15"

    title = art_data.get("title", "")
    title = re.sub(r'\s*[-|]\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire|Deccan Herald|Outlook|LiveMint|DNA|News18|Rediff|Tribune|Economic Times|The Print|Business Standard|Financial Express|Frontline).*$', '', title, flags=re.I).strip()

    article = {
        "canonical_url": url,
        "title": title,
        "body_text": body,
        "published_date": pub_date,
        "outlet_slug": slug,
        "source_type": "direct_scrape",
        "author": art_data.get("author", ""),
    }

    enqueue_to_shard(article, SHARD_ID)
    return True


async def main():
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

        # Create multiple contexts for parallel processing
        contexts = []
        for _ in range(3):
            ctx = await browser.new_context(
                user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                viewport={"width": 1280, "height": 800}
            )
            contexts.append(ctx)

        total_added = 0
        total_errors = 0
        total_skipped = 0
        processed_urls = set()

        logger.info("=" * 60)
        logger.info("Starting FAST 2014 Scraper")
        logger.info("=" * 60)

        # Phase 1: Google News search with parallel redirect resolution
        logger.info(f"\nPhase 1: Google News ({len(GNEWS_QUERIES)} queries)...")

        for i, query in enumerate(GNEWS_QUERIES):
            logger.info(f"\n[{i+1}/{len(GNEWS_QUERIES)}] Query: {query}")

            page = await contexts[0].new_page()
            gnews_links = await get_gnews_links(page, query)
            await page.close()

            logger.info(f"  Found {len(gnews_links)} GNews links")

            # Resolve redirects in parallel (3 at a time)
            for batch_start in range(0, min(len(gnews_links), 30), 3):
                batch = gnews_links[batch_start:batch_start+3]

                # Resolve redirects in parallel
                tasks = []
                for gnews_url in batch:
                    async def resolve(url):
                        pg = await contexts[0].new_page()
                        result = await resolve_gnews_link(pg, url)
                        await pg.close()
                        return result
                    tasks.append(resolve(gnews_url))

                resolved_urls = await asyncio.gather(*tasks, return_exceptions=True)

                for resolved_url in resolved_urls:
                    if isinstance(resolved_url, Exception) or not resolved_url:
                        total_errors += 1
                        continue

                    if "news.google.com" in resolved_url:
                        continue

                    slug = derive_outlet_slug(resolved_url)
                    if slug == "unknown":
                        total_skipped += 1
                        continue

                    if resolved_url in processed_urls:
                        continue
                    processed_urls.add(resolved_url)

                    # Try requests first (faster)
                    html, final_url = fetch_with_requests(resolved_url)
                    if not html:
                        # Fallback to Playwright
                        pg = await contexts[1].new_page()
                        try:
                            await pg.goto(resolved_url, timeout=15000, wait_until="domcontentloaded")
                            await pg.wait_for_timeout(1500)
                            html = await pg.content()
                            final_url = pg.url
                        except:
                            html = None
                        finally:
                            await pg.close()

                    if not html:
                        total_errors += 1
                        continue

                    art = extract_article(html, final_url or resolved_url)
                    if not art:
                        art = extract_article_bs(html, final_url or resolved_url)
                    if not art:
                        total_errors += 1
                        continue

                    body = art.get("body_text", "")
                    if len(body) < 200:
                        total_skipped += 1
                        continue

                    if process_article(final_url or resolved_url, body, art):
                        total_added += 1
                        if total_added % 25 == 0:
                            logger.info(f"  >>> Queued {total_added} articles so far...")
                    else:
                        total_skipped += 1

                    await asyncio.sleep(RATE_LIMIT)

            await asyncio.sleep(1)

        # Phase 2: Direct site scraping
        logger.info(f"\n\nPhase 2: Direct site scraping...")

        sites_to_scrape = [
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
            ("https://www.ndtv.com/india-news", "ndtv"),
            ("https://timesofindia.indiatimes.com/india", "toi"),
        ]

        for site_url, expected_slug in sites_to_scrape:
            logger.info(f"\n  Scraping: {site_url}")
            page = await contexts[0].new_page()
            try:
                await page.goto(site_url, timeout=25000, wait_until="domcontentloaded")
                await page.wait_for_timeout(2000)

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

                for link in links[:40]:
                    if link in processed_urls:
                        continue
                    processed_urls.add(link)

                    html, final_url = fetch_with_requests(link)
                    if not html:
                        continue

                    art = extract_article(html, final_url or link)
                    if not art:
                        art = extract_article_bs(html, final_url or link)
                    if not art:
                        continue

                    body = art.get("body_text", "")
                    if len(body) < 200:
                        continue

                    slug = derive_outlet_slug(link)
                    if slug == "unknown":
                        slug = expected_slug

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
            finally:
                await page.close()

            await asyncio.sleep(1)

        # Phase 3: Monthly archive scraping
        logger.info(f"\n\nPhase 3: Monthly archives...")

        month_domains = [
            ("thehindu.com/news/national", "the_hindu"),
            ("thehindu.com/news/politics", "the_hindu"),
            ("indianexpress.com/section/india", "indian_express"),
            ("hindustantimes.com/india-news", "hindustan_times"),
            ("firstpost.com/india", "firstpost"),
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

        for domain_path, slug in month_domains:
            for month in range(1, 13):
                if total_added >= 1500:
                    break

                mm = f"{month:02d}"
                archive_url = f"https://www.{domain_path}/2014/{mm}/"

                page = await contexts[0].new_page()
                try:
                    await page.goto(archive_url, timeout=15000, wait_until="domcontentloaded")
                    await page.wait_for_timeout(1500)

                    links = await page.evaluate("""() => {
                        const anchors = document.querySelectorAll('a[href]');
                        const urls = [];
                        for (const a of anchors) {
                            let href = a.href;
                            if (href && href.length > 50 && !href.includes('google.com')) {
                                urls.push(href);
                            }
                        }
                        return [...new Set(urls)].slice(0, 20);
                    }""")

                    added_month = 0
                    for link in links:
                        if link in processed_urls:
                            continue
                        processed_urls.add(link)

                        html, final_url = fetch_with_requests(link)
                        if not html:
                            continue

                        art = extract_article(html, final_url or link)
                        if not art:
                            art = extract_article_bs(html, final_url or link)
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
                        added_month += 1

                        if total_added % 25 == 0:
                            logger.info(f"  >>> Queued {total_added} articles so far...")

                        await asyncio.sleep(RATE_LIMIT)

                    if added_month > 0:
                        logger.info(f"    {domain_path} {mm}: +{added_month}")

                except Exception as e:
                    pass
                finally:
                    await page.close()

                await asyncio.sleep(0.5)

        for ctx in contexts:
            await ctx.close()
        await browser.close()

        logger.info("\n" + "=" * 60)
        logger.info("2014 FAST Scraper Complete")
        logger.info(f"  Total articles added to shard {SHARD_ID}: {total_added}")
        logger.info(f"  Total errors: {total_errors}")
        logger.info(f"  Total skipped: {total_skipped}")
        logger.info("=" * 60)

        return total_added


if __name__ == "__main__":
    total = asyncio.run(main())
    print(f"\nTotal articles added to shard {SHARD_ID}: {total}")
