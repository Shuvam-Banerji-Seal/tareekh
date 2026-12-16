"""2014 scraper using Playwright for Wayback Machine CDX API."""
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
        logging.FileHandler("curate_2014_pw.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 18
RATE_LIMIT = 3

# CDX queries with patterns
CDX_QUERIES = [
    ("thehindu.com/news/national/*", "the_hindu", 500),
    ("thehindu.com/news/politics/*", "the_hindu", 500),
    ("thehindu.com/news/international/*", "the_hindu", 500),
    ("thehindu.com/news/states/*", "the_hindu", 400),
    ("thehindu.com/business/*", "the_hindu", 300),
    ("indianexpress.com/article/india/*", "indian_express", 500),
    ("indianexpress.com/article/politics/*", "indian_express", 500),
    ("indianexpress.com/article/news-archive/*", "indian_express", 500),
    ("indianexpress.com/article/explained/*", "indian_express", 300),
    ("ndtv.com/india-news/*", "ndtv", 500),
    ("ndtv.com/india/*", "ndtv", 500),
    ("ndtv.com/politics/*", "ndtv", 500),
    ("timesofindia.indiatimes.com/india/*", "toi", 500),
    ("timesofindia.indiatimes.com/politics/*", "toi", 500),
    ("timesofindia.indiatimes.com/elections/*", "toi", 400),
    ("hindustantimes.com/india-news/*", "hindustan_times", 500),
    ("hindustantimes.com/india/*", "hindustan_times", 500),
    ("hindustantimes.com/politics/*", "hindustan_times", 400),
    ("firstpost.com/politics/*", "firstpost", 500),
    ("firstpost.com/india/*", "firstpost", 500),
    ("indiatoday.in/india/*", "india_today", 500),
    ("indiatoday.in/elections/*", "india_today", 500),
    ("scroll.in/article/*", "scroll", 500),
    ("thewire.in/politics/*", "the_wire", 400),
    ("thewire.in/government/*", "the_wire", 400),
    ("thewire.in/india/*", "the_wire", 400),
    ("deccanherald.com/national/*", "deccan_herald", 400),
    ("deccanherald.com/politics/*", "deccan_herald", 300),
    ("outlookindia.com/national/*", "outlook", 400),
    ("outlookindia.com/politics/*", "outlook", 300),
    ("economictimes.indiatimes.com/news/politics-nation/*", "economic_times", 400),
    ("economictimes.indiatimes.com/news/economy/*", "economic_times", 300),
    ("livemint.com/Politics/*", "livemint", 400),
    ("livemint.com/News/*", "livemint", 300),
    ("dnaindia.com/india/*", "dna", 400),
    ("dnaindia.com/politics/*", "dna", 300),
    ("news18.com/news/india/*", "news18", 400),
    ("news18.com/news/politics/*", "news18", 300),
    ("rediff.com/news/*", "rediff", 400),
    ("tribuneindia.com/news/nation/*", "the_tribune", 400),
    ("sify.com/news/*", "sify", 300),
    ("frontline.thehindu.com/*", "frontline", 300),
    ("business-standard.com/*", "business_standard", 300),
]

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
    "sify.com": "sify",
    "frontline.thehindu.com": "frontline",
    "business-standard.com": "business_standard",
}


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

        # Remove wayback toolbar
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
        return None


async def cdx_query_playwright(page, url_pattern, limit=500):
    """Query CDX API using Playwright browser."""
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
        await page.goto(cdx_url, timeout=60000, wait_until="networkidle")
        content = await page.content()

        # Extract JSON from page
        import json
        # Find JSON array in the content
        match = re.search(r'\[.*\]', content, re.DOTALL)
        if not match:
            return []

        data = json.loads(match.group())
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


async def wayback_fetch_playwright(page, url, timestamp):
    """Fetch article from Wayback Machine using Playwright."""
    wb_url = f"https://web.archive.org/web/{timestamp}id_/{url}"
    try:
        await page.goto(wb_url, timeout=30000, wait_until="domcontentloaded")
        await page.wait_for_timeout(2000)
        content = await page.content()
        return content
    except Exception as e:
        return None


async def main():
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = await context.new_page()

        total_added = 0
        total_errors = 0
        total_skipped = 0
        processed_urls = set()

        logger.info("=" * 60)
        logger.info("Starting 2014 Scraper via Playwright + Wayback Machine")
        logger.info("=" * 60)

        # Phase 1: CDX API queries
        logger.info("\nPhase 1: CDX API queries via Playwright...")

        all_candidates = []
        for pattern, outlet_slug, limit in CDX_QUERIES:
            logger.info(f"  CDX: {pattern} (limit={limit})")
            results = await cdx_query_playwright(page, pattern, limit)
            logger.info(f"    -> {len(results)} URLs")
            for url, ts in results:
                all_candidates.append((url, ts, outlet_slug))
            await asyncio.sleep(2)

        # Deduplicate
        seen_urls = set()
        unique_candidates = []
        for url, ts, slug in all_candidates:
            if url not in seen_urls:
                seen_urls.add(url)
                unique_candidates.append((url, ts, slug))

        logger.info(f"\nTotal unique CDX candidates: {len(unique_candidates)}")

        # Phase 2: Fetch and extract
        logger.info(f"\nPhase 2: Fetching {len(unique_candidates)} articles...")

        for i, (url, timestamp, outlet_slug) in enumerate(unique_candidates):
            if url in processed_urls:
                continue
            processed_urls.add(url)

            if i % 100 == 0 and i > 0:
                logger.info(f"  Progress: {i}/{len(unique_candidates)} processed, {total_added} added")

            html = await wayback_fetch_playwright(page, url, timestamp)
            if not html:
                total_errors += 1
                await asyncio.sleep(1)
                continue

            article_data = extract_article(html, url)
            if not article_data:
                article_data = extract_article_bs(html, url)
            if not article_data:
                total_errors += 1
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

            await asyncio.sleep(RATE_LIMIT)

        # Phase 3: Month-specific gap filling
        logger.info("\nPhase 3: Month-specific gap filling...")

        for month in range(1, 13):
            if total_added >= 1500:
                break

            mm = f"{month:02d}"
            for domain, slug in [
                ("thehindu.com/news/national", "the_hindu"),
                ("indianexpress.com/article/india", "indian_express"),
                ("timesofindia.indiatimes.com/india", "toi"),
                ("hindustantimes.com/india-news", "hindustan_times"),
                ("ndtv.com/india-news", "ndtv"),
            ]:
                pattern = f"{domain}/2014/{mm}/*"
                results = await cdx_query_playwright(page, pattern, 100)
                new_urls = [(u, ts) for u, ts in results if u not in processed_urls]

                if new_urls:
                    logger.info(f"  Month fill {pattern}: {len(new_urls)} new URLs")
                    for url, ts in new_urls[:20]:
                        processed_urls.add(url)

                        html = await wayback_fetch_playwright(page, url, ts)
                        if not html:
                            continue

                        article_data = extract_article(html, url)
                        if not article_data:
                            article_data = extract_article_bs(html, url)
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

                        await asyncio.sleep(RATE_LIMIT)

                await asyncio.sleep(1)

        await browser.close()

        logger.info("\n" + "=" * 60)
        logger.info("2014 Playwright Curation Complete")
        logger.info(f"  Total articles added to shard {SHARD_ID}: {total_added}")
        logger.info(f"  Total errors: {total_errors}")
        logger.info(f"  Total skipped: {total_skipped}")
        logger.info("=" * 60)

        return total_added


if __name__ == "__main__":
    total = asyncio.run(main())
    print(f"\nTotal articles added to shard {SHARD_ID}: {total}")
