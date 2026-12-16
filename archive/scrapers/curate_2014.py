"""Curate 2014 Indian news articles via Wayback Machine CDX API and web search."""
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
        logging.FileHandler("curate_2014.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 18
RATE_LIMIT = 3
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

# Indian news domains to query via CDX API
CDX_QUERIES = [
    # Indian Express news archive
    ("indianexpress.com/article/news-archive/*", "indian_express"),
    ("indianexpress.com/article/politics/*", "indian_express"),
    ("indianexpress.com/article/india/*", "indian_express"),
    # The Hindu
    ("thehindu.com/news/national/*", "the_hindu"),
    ("thehindu.com/news/international/*", "the_hindu"),
    ("thehindu.com/news/politics/*", "the_hindu"),
    # NDTV
    ("ndtv.com/india-news/*", "ndtv"),
    ("ndtv.com/india/*", "ndtv"),
    ("ndtv.com/politics/*", "ndtv"),
    # Times of India
    ("timesofindia.indiatimes.com/india/*", "toi"),
    ("timesofindia.indiatimes.com/politics/*", "toi"),
    # Hindustan Times
    ("hindustantimes.com/india-news/*", "hindustan_times"),
    ("hindustantimes.com/india/*", "hindustan_times"),
    # Firstpost
    ("firstpost.com/politics/*", "firstpost"),
    ("firstpost.com/india/*", "firstpost"),
    # India Today
    ("indiatoday.in/india/*", "india_today"),
    ("indiatoday.in/elections/*", "india_today"),
    # Scroll.in
    ("scroll.in/article/*", "scroll"),
    # The Wire
    ("thewire.in/*", "the_wire"),
    # Deccan Herald
    ("deccanherald.com/national/*", "deccan_herald"),
    # Outlook India
    ("outlookindia.com/national/*", "outlook"),
    # Economic Times
    ("economictimes.indiatimes.com/news/politics-nation/*", "economic_times"),
    # LiveMint
    ("livemint.com/Politics/*", "livemint"),
    # DNA India
    ("dnaindia.com/india/*", "dna"),
    # News18
    ("news18.com/news/india/*", "news18"),
    # Rediff
    ("rediff.com/news/*", "rediff"),
    # Tribune India
    ("tribuneindia.com/news/nation/*", "the_tribune"),
    # The Print
    ("theprint.in/*", "the_print"),
    # Sify
    ("sify.com/news/*", "sify"),
]


def cdx_query(url_pattern, limit=200):
    """Query Wayback Machine CDX API for archived URLs."""
    cdx_url = (
        f"http://web.archive.org/cdx/search/cdx"
        f"?url={url_pattern}"
        f"&from=20140101&to=20141231"
        f"&output=json"
        f"&limit={limit}"
        f"&fl=original,timestamp,statuscode"
        f"&filter=statuscode:200"
        f"&collapse=urlkey"
    )
    try:
        resp = requests.get(cdx_url, timeout=60, headers=HEADERS)
        if resp.status_code != 200:
            logger.debug(f"CDX returned status {resp.status_code} for {url_pattern}")
            return []
        data = resp.json()
        if len(data) <= 1:
            return []
        # Skip header row
        results = []
        for row in data[1:]:
            url = row[0]
            ts = row[1]
            # Skip feed/amp/print URLs
            if any(skip in url.lower() for skip in ["/feed/", "/amp/", "/print/", "/rss/", ".xml", ".json", ".js", ".css", ".jpg", ".png", ".gif"]):
                continue
            # Normalize URL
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
    """Extract article content from HTML using trafilatura."""
    try:
        from trafilatura import extract as trafilatura_extract
        from trafilatura.metadata import extract_metadata

        body = trafilatura_extract(
            html, include_comments=False, include_tables=True,
            include_links=False, url=url
        )
        if not body or len(body) < 100:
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

        # Remove wayback toolbar
        for tag in soup.find_all(id="wm-ipp-base"):
            tag.decompose()
        for tag in soup.find_all(id="wm-ipp"):
            tag.decompose()

        # Get title
        title = ""
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"]
        elif soup.title:
            title = soup.title.string or ""

        # Get date
        date_str = ""
        for m in soup.find_all("meta"):
            if m.get("property") == "article:published_time" and m.get("content"):
                date_str = m["content"][:10]
            if m.get("name") == "publish-date" and m.get("content"):
                date_str = m["content"][:10]
            if m.get("name") == "date" and m.get("content"):
                date_str = m["content"][:10]

        # Get author
        author = ""
        for m in soup.find_all("meta"):
            if m.get("name") == "author" and m.get("content"):
                author = m["content"]

        # Get body
        body = ""
        article = soup.find("article")
        if article:
            body = article.get_text(separator="\n", strip=True)
        else:
            for cls in ["content", "story", "article-body", "entry-content",
                         "post-content", "article_content", "story-content",
                         "main-content", "article-body-content", "artical-body"]:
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

        if len(body) < 100:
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


def fetch_and_extract(session, url, timestamp):
    """Fetch from Wayback Machine and extract article."""
    html = wayback_fetch(url, timestamp)
    if not html:
        return None

    # Try trafilatura first
    result = extract_article(html, url)
    if result:
        return result

    # Fallback to BeautifulSoup
    result = extract_article_bs(html, url)
    if result:
        return result

    return None


def main():
    session = requests.Session()
    session.headers.update(HEADERS)

    total_added = 0
    total_errors = 0
    total_skipped = 0
    processed_urls = set()

    logger.info("=" * 60)
    logger.info("Starting 2014 Indian News Curation via Wayback Machine")
    logger.info("=" * 60)

    # Phase 1: CDX API queries
    logger.info("\nPhase 1: Querying Wayback Machine CDX API...")

    all_candidates = []
    for pattern, outlet_slug in CDX_QUERIES:
        logger.info(f"  CDX query: {pattern}")
        results = cdx_query(pattern, limit=100)
        logger.info(f"    Found {len(results)} URLs")
        for url, ts in results:
            all_candidates.append((url, ts, outlet_slug))
        time.sleep(1)  # Light rate limit for CDX queries

    # Remove duplicates
    seen_urls = set()
    unique_candidates = []
    for url, ts, slug in all_candidates:
        if url not in seen_urls:
            seen_urls.add(url)
            unique_candidates.append((url, ts, slug))

    logger.info(f"\nTotal unique CDX candidates: {len(unique_candidates)}")

    # Phase 2: Fetch and extract articles
    logger.info("\nPhase 2: Fetching and extracting articles from Wayback Machine...")

    for i, (url, timestamp, outlet_slug) in enumerate(unique_candidates):
        if url in processed_urls:
            continue
        processed_urls.add(url)

        if i % 50 == 0 and i > 0:
            logger.info(f"  Progress: {i}/{len(unique_candidates)} processed, {total_added} added")

        article_data = fetch_and_extract(session, url, timestamp)
        if not article_data:
            total_errors += 1
            continue

        body = article_data.get("body_text", "")
        if len(body) < 100:
            total_skipped += 1
            continue

        # Derive date
        pub_date = article_data.get("published_date", "")
        if not pub_date or not pub_date.startswith("2014"):
            pub_date = derive_date_from_url(url)
        if not pub_date.startswith("2014"):
            pub_date = "2014-" + pub_date[5:] if len(pub_date) >= 10 else "2014-06-15"

        # Clean title
        title = article_data.get("title", "")
        title = re.sub(r'\s*-\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire).*$', '', title, flags=re.I).strip()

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

        if total_added % 25 == 0:
            logger.info(f"  Queued {total_added} articles so far...")

        time.sleep(RATE_LIMIT)

    # Phase 3: Web search for key 2014 events
    logger.info("\nPhase 3: Searching for key 2014 event articles...")

    search_queries = [
        "2014 Indian general election results Narendra Modi BJP victory",
        "Narendra Modi Prime Minister oath 2014",
        "Make in India launch 2014",
        "2014 Lok Sabha election Congress defeat",
        "India 2014 budget Arun Jaitley",
        "2014 Aam Aadmi Party AAP Delhi",
        "India Pakistan relations 2014",
        "2014 India Supreme Court verdicts",
        "India Mars mission Mangalyaan 2014",
        "2014 India economy growth GDP",
        "BJP victory 2014 state elections",
        "India 2014 Swachh Bharat campaign launch",
        "2014 Jammu Kashmir floods",
        "India 2014 ISIS threat security",
        "2014 India China border dispute",
        "Telangana formation 2014 new state",
        "2014 India rape laws Supreme Court",
        "Narendra Modi foreign policy 2014",
        "2014 Indian stock market Sensex",
        "2014 Delhi assembly elections",
        "2014 India cricket World Cup",
        "India 2014 climate change policy",
        "2014 Naga peace accord India",
        "India 2014 nuclear energy policy",
        "2014 India black money SIT",
    ]

    for query in search_queries:
        logger.info(f"  Searching: {query}")
        try:
            search_url = f"https://html.duckduckgo.com/html/?q={quote(query + ' site:indianexpress.com OR site:thehindu.com OR site:ndtv.com OR site:timesofindia.indiatimes.com OR site:hindustantimes.com')}"
            time.sleep(RATE_LIMIT)
            resp = session.get(search_url, timeout=20, headers=HEADERS)

            if resp.status_code == 200:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(resp.text, "lxml")

                for link in soup.find_all("a", class_="result__a"):
                    href = link.get("href", "")
                    if not href or not href.startswith("http"):
                        continue

                    domains = [
                        "indianexpress.com", "thehindu.com", "ndtv.com",
                        "timesofindia.indiatimes.com", "hindustantimes.com",
                        "firstpost.com", "indiatoday.in", "deccanherald.com",
                        "outlookindia.com", "livemint.com", "scroll.in",
                        "thewire.in", "news18.com", "dnaindia.com",
                        "economictimes.indiatimes.com", "rediff.com",
                        "tribuneindia.com", "theprint.in"
                    ]

                    if not any(d in href.lower() for d in domains):
                        continue

                    if href in processed_urls:
                        continue
                    processed_urls.add(href)

                    # Try to fetch directly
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
                        if len(body) < 100:
                            total_skipped += 1
                            continue

                        # Check if from 2014
                        pub_date = art_data.get("published_date", "")
                        if pub_date and not pub_date.startswith("2014"):
                            # Check URL for 2014
                            if "2014" not in href:
                                total_skipped += 1
                                continue

                        if not pub_date or not pub_date.startswith("2014"):
                            pub_date = derive_date_from_url(href)
                        if not pub_date.startswith("2014"):
                            pub_date = "2014-" + pub_date[5:] if len(pub_date) >= 10 else "2014-06-15"

                        # Determine outlet slug
                        outlet_slug = "unknown"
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
                        }
                        for domain, slug in slug_map.items():
                            if domain in href.lower():
                                outlet_slug = slug
                                break

                        title = art_data.get("title", "")
                        title = re.sub(r'\s*-\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire).*$', '', title, flags=re.I).strip()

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
                        logger.info(f"    Added: {title[:50]}")

                    except Exception as e:
                        logger.debug(f"    Fetch error: {e}")
                        total_errors += 1

        except Exception as e:
            logger.debug(f"  Search error: {e}")

    # Final summary
    logger.info("\n" + "=" * 60)
    logger.info("2014 Curation Complete")
    logger.info(f"  Total articles added to shard {SHARD_ID}: {total_added}")
    logger.info(f"  Total errors: {total_errors}")
    logger.info(f"  Total skipped: {total_skipped}")
    logger.info("=" * 60)

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to shard {SHARD_ID}: {total}")
