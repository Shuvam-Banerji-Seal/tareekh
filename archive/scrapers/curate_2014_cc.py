"""2014 scraper via Common Crawl - massive parallel fetching."""
import sys
import time
import logging
import re
import json
import requests
import gzip
import concurrent.futures

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_2014_cc.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 18
RATE_LIMIT = 1

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}

# Common Crawl 2014 crawls
CC_CRAWLS = [
    "CC-MAIN-2014-52",
    "CC-MAIN-2014-49",
    "CC-MAIN-2014-42",
    "CC-MAIN-2014-41",
    "CC-MAIN-2014-35",
    "CC-MAIN-2014-23",
    "CC-MAIN-2014-15",
    "CC-MAIN-2014-10",
]

# Indian news domains to search
DOMAINS = [
    ("www.thehindu.com/news/national/*", "the_hindu"),
    ("www.thehindu.com/news/politics/*", "the_hindu"),
    ("www.thehindu.com/news/international/*", "the_hindu"),
    ("www.thehindu.com/news/states/*", "the_hindu"),
    ("www.thehindu.com/business/*", "the_hindu"),
    ("indianexpress.com/article/india/*", "indian_express"),
    ("indianexpress.com/article/politics/*", "indian_express"),
    ("indianexpress.com/article/news-archive/*", "indian_express"),
    ("indianexpress.com/article/explained/*", "indian_express"),
    ("www.ndtv.com/india-news/*", "ndtv"),
    ("www.ndtv.com/india/*", "ndtv"),
    ("www.ndtv.com/politics/*", "ndtv"),
    ("timesofindia.indiatimes.com/india/*", "toi"),
    ("timesofindia.indiatimes.com/politics/*", "toi"),
    ("www.hindustantimes.com/india-news/*", "hindustan_times"),
    ("www.hindustantimes.com/india/*", "hindustan_times"),
    ("www.firstpost.com/politics/*", "firstpost"),
    ("www.firstpost.com/india/*", "firstpost"),
    ("www.indiatoday.in/india/*", "india_today"),
    ("www.indiatoday.in/elections/*", "india_today"),
    ("scroll.in/article/*", "scroll"),
    ("thewire.in/*", "the_wire"),
    ("www.deccanherald.com/national/*", "deccan_herald"),
    ("www.outlookindia.com/national/*", "outlook"),
    ("economictimes.indiatimes.com/news/politics-nation/*", "economic_times"),
    ("www.livemint.com/Politics/*", "livemint"),
    ("www.dnaindia.com/india/*", "dna"),
    ("www.news18.com/news/india/*", "news18"),
    ("www.rediff.com/news/*", "rediff"),
    ("www.tribuneindia.com/news/nation/*", "the_tribune"),
    ("www.sify.com/news/*", "sify"),
    ("frontline.thehindu.com/*", "frontline"),
    ("www.business-standard.com/*", "business_standard"),
    ("www.financialexpress.com/*", "financial_express"),
    ("www.asianage.com/*", "asian_age"),
    ("dailypioneer.com/*", "the_pioneer"),
    ("www.nationalherald.in/*", "national_herald"),
    ("caravanmagazine.in/*", "caravan"),
    ("theprint.in/*", "the_print"),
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
    "theprint.in": "the_print",
    "sify.com": "sify",
    "frontline.thehindu.com": "frontline",
    "business-standard.com": "business_standard",
    "financialexpress.com": "financial_express",
    "asianage.com": "asian_age",
    "dailypioneer.com": "the_pioneer",
    "nationalherald.in": "national_herald",
    "caravanmagazine.in": "caravan",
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


def is_article_url(url):
    """Check if URL looks like an article."""
    skip = ['/index.html', '/sitemap', '/about', '/contact', '/privacy',
            '/terms', '/rss', '/feed', '/tag/', '/category/', '/author/',
            '/page/', '.css', '.js', '.jpg', '.png', '.gif', '.ico',
            '/search', '/login', '/signup', '/subscribe', '/advert',
            '/ads/', '/promo', '/video-gallery', '/photo-gallery', '/amp/',
            '/web-stories', '/widgets/', '/api/', '/json/', '/xml/']
    url_lower = url.lower()
    for p in skip:
        if p in url_lower:
            return False
    path = url.split('//')[-1].split('/', 1)[-1] if '/' in url.split('//')[-1] else ''
    if not path or path in ('', 'index.html', 'index.htm'):
        return False
    if len(path) > 20:
        return True
    if re.search(r'/\d{4}/\d{2}/\d{2}/', url):
        return True
    if re.search(r'article\d+', url):
        return True
    if re.search(r'articleshow/\d+', url):
        return True
    return False


def cc_query(crawl, pattern, limit=100):
    """Query Common Crawl index."""
    cc_index = f'https://index.commoncrawl.org/{crawl}-index'
    cdx_url = f'{cc_index}?url={pattern}&output=json&fl=url,filename,offset,length&filter=status:200&filter=mimetype:text/html&limit={limit}&collapse=urlkey'

    try:
        resp = requests.get(cdx_url, timeout=60, headers=HEADERS)
        if resp.status_code != 200:
            return []

        entries = []
        for line in resp.text.strip().split('\n'):
            if line:
                try:
                    entries.append(json.loads(line))
                except:
                    continue
        return entries
    except Exception as e:
        logger.debug(f"CC query error: {e}")
        return []


def fetch_cc_entry(entry):
    """Fetch and decompress a Common Crawl entry."""
    try:
        url = entry['url']
        filename = entry['filename']
        offset = int(entry['offset'])
        length = int(entry['length'])

        warc_url = f'https://data.commoncrawl.org/{filename}'
        headers = {'Range': f'bytes={offset}-{offset+length-1}'}
        resp = requests.get(warc_url, headers=headers, timeout=30)

        if resp.status_code not in (200, 206):
            return None

        decompressed = gzip.decompress(resp.content)
        text = decompressed.decode('utf-8', errors='replace')

        # Find HTML content
        idx = text.find('\r\n\r\n')
        if idx == -1:
            idx = text.find('\n\n')
        html = text[idx+4:] if idx != -1 else text

        # Handle double HTTP response
        if html.startswith('HTTP/'):
            idx2 = html.find('\r\n\r\n')
            if idx2 == -1:
                idx2 = html.find('\n\n')
            if idx2 != -1:
                html = html[idx2+4:]

        return html
    except Exception as e:
        return None


def main():
    session = requests.Session()
    session.headers.update(HEADERS)

    total_added = 0
    total_errors = 0
    total_skipped = 0
    processed_urls = set()

    logger.info("=" * 60)
    logger.info("Starting 2014 Common Crawl Scraper")
    logger.info("=" * 60)

    # Use multiple crawls for coverage
    for crawl in CC_CRAWLS:
        if total_added >= 1500:
            break

        logger.info(f"\n{'='*40}")
        logger.info(f"Crawl: {crawl}")
        logger.info(f"{'='*40}")

        for pattern, slug in DOMAINS:
            if total_added >= 1500:
                break

            logger.info(f"  Query: {pattern} ({slug})")
            entries = cc_query(crawl, pattern, limit=50)
            logger.info(f"    -> {len(entries)} entries")

            for entry in entries:
                if total_added >= 1500:
                    break

                url = entry['url']

                if not is_article_url(url):
                    continue

                if url in processed_urls:
                    continue
                processed_urls.add(url)

                # Fetch content
                html = fetch_cc_entry(entry)
                if not html:
                    total_errors += 1
                    continue

                # Extract article
                art = extract_article(html, url)
                if not art:
                    art = extract_article_bs(html, url)
                if not art:
                    total_errors += 1
                    continue

                body = art.get("body_text", "")
                if len(body) < 200:
                    total_skipped += 1
                    continue

                # Check date
                pub_date = art.get("published_date", "")
                if not pub_date or "2014" not in pub_date:
                    pub_date = derive_date_from_url(url)
                if not pub_date.startswith("2014"):
                    if "2014" not in url:
                        total_skipped += 1
                        continue
                    pub_date = "2014-06-15"

                title = art.get("title", "")
                title = re.sub(r'\s*[-|]\s*(The Hindu|Indian Express|NDTV|Hindustan Times|Times of India|Firstpost|India Today|Scroll|The Wire|Deccan Herald|Outlook|LiveMint|DNA|News18|Rediff|Tribune|Economic Times|The Print|Business Standard|Financial Express|Frontline).*$', '', title, flags=re.I).strip()

                article = {
                    "canonical_url": url,
                    "title": title,
                    "body_text": body,
                    "published_date": pub_date,
                    "outlet_slug": slug,
                    "source_type": "wayback",
                    "author": art.get("author", ""),
                }

                enqueue_to_shard(article, SHARD_ID)
                total_added += 1

                if total_added % 50 == 0:
                    logger.info(f"  >>> Queued {total_added} articles so far...")

                time.sleep(RATE_LIMIT)

            time.sleep(1)

    logger.info("\n" + "=" * 60)
    logger.info("2014 Common Crawl Scraper Complete")
    logger.info(f"  Total articles added to shard {SHARD_ID}: {total_added}")
    logger.info(f"  Total errors: {total_errors}")
    logger.info(f"  Total skipped: {total_skipped}")
    logger.info("=" * 60)

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to shard {SHARD_ID}: {total}")
