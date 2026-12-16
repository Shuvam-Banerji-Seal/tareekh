"""Scrape 1997 Indian news articles from live site archives and Wayback Machine."""
import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import json
import time
import logging
import re
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin
from db_queue import enqueue_to_shard

LOG_PATH = "/home/shuvam/codes/indian_news/data/logs/curate_1997.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("curate_1997")

RATE_LIMIT = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
SHARD_ID = 1
MIN_BODY_LEN = 100

total_added = 0
total_skipped = 0
seen_urls = set()


def fetch_page(url, max_retries=2):
    for attempt in range(max_retries):
        try:
            time.sleep(RATE_LIMIT)
            resp = requests.get(url, timeout=30, headers=HEADERS)
            if resp.status_code == 200:
                return resp.text
            if resp.status_code in (503, 429):
                time.sleep(10 * (2 ** attempt))
                continue
            return None
        except Exception as e:
            logger.debug(f"Fetch error {url}: {e}")
            if attempt < max_retries - 1:
                time.sleep(5)
    return None


def extract_article_content(html, url):
    """Extract article content using trafilatura with BS4 fallback."""
    try:
        from trafilatura import extract as te
        from trafilatura.metadata import extract_metadata

        body = te(html, include_comments=False, include_tables=True, url=url)
        if not body or len(body) < MIN_BODY_LEN:
            return None

        meta = extract_metadata(html, default_url=url)
        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        date = meta.date if meta and meta.date else ""

        return {"title": title, "body": body, "author": author, "date": date}
    except Exception as e:
        logger.debug(f"Trafilatura error: {e}")

    # BS4 fallback
    try:
        soup = BeautifulSoup(html, "lxml")
        for tag in soup.find_all(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()

        title = ""
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"]
        elif soup.title:
            title = soup.title.get_text(strip=True)

        author = ""
        date = ""
        for m in soup.find_all("meta"):
            if m.get("name") == "author" and m.get("content"):
                author = m["content"]
            if m.get("property") == "article:published_time" and m.get("content"):
                date = m["content"][:10]

        art = soup.find("article") or soup.find("div", class_=re.compile(r"content|story|article|body"))
        if art:
            body = art.get_text(separator="\n", strip=True)
        else:
            body = soup.get_text(separator="\n", strip=True)

        if not body or len(body) < MIN_BODY_LEN:
            return None

        return {"title": title, "body": body, "author": author, "date": date}
    except:
        return None


def enqueue_article(url, title, body, date, slug, author=None):
    global total_added
    if url in seen_urls:
        return False
    seen_urls.add(url)

    if not body or len(body) < MIN_BODY_LEN:
        return False

    article = {
        'canonical_url': url,
        'title': title[:500] if title else "",
        'body_text': body,
        'published_date': date if date else "1997-01-01",
        'outlet_slug': slug,
        'source_type': 'wayback',
        'author': author,
    }
    enqueue_to_shard(article, SHARD_ID)
    total_added += 1

    if total_added % 10 == 0:
        logger.info(f"[PROGRESS] {total_added} articles enqueued")
    return True


def scrape_ie_archive():
    """Scrape Indian Express 1997 archive."""
    global total_skipped
    logger.info("=== Scraping Indian Express 1997 Archive ===")

    months = range(1, 13)
    for month in months:
        month_str = f"{month:02d}"
        logger.info(f"  IE month: 1997/{month_str}")

        # Get days in this month
        days_in_month = {1:31, 2:28, 3:31, 4:30, 5:31, 6:30, 7:31, 8:31, 9:30, 10:31, 11:30, 12:31}
        for day in range(1, days_in_month[month] + 1):
            day_str = f"{day:02d}"
            day_url = f"https://indianexpress.com/archive/1997/{month_str}/{day_str}/"

            html = fetch_page(day_url)
            if not html:
                continue

            soup = BeautifulSoup(html, "lxml")
            article_urls = set()
            for a in soup.find_all("a"):
                href = a.get("href", "")
                if "news-archive/" in href:
                    full_url = urljoin("https://indianexpress.com", href)
                    article_urls.add(full_url)

            if not article_urls:
                continue

            logger.info(f"    {month_str}/{day_str}: {len(article_urls)} articles")

            for art_url in article_urls:
                if art_url in seen_urls:
                    continue

                art_html = fetch_page(art_url)
                if not art_html:
                    total_skipped += 1
                    continue

                data = extract_article_content(art_html, art_url)
                if not data:
                    total_skipped += 1
                    continue

                date = data["date"] if data["date"] else f"1997-{month_str}-{day_str}"
                enqueue_article(art_url, data["title"], data["body"], date, "indian_express", data["author"])


def scrape_thehindu_archive():
    """Scrape The Hindu 1997 archive."""
    global total_skipped
    logger.info("=== Scraping The Hindu 1997 Archive ===")

    # The Hindu uses a date-based archive: /todays-paper/YYYY-MM-DD
    # Also check: /news/national/, /opinion/editorial/ etc.
    # Try fetching dated pages from 1997

    months = range(1, 13)
    days_in_month = {1:31, 2:28, 3:31, 4:30, 5:31, 6:30, 7:31, 8:31, 9:30, 10:31, 11:30, 12:31}

    for month in months:
        month_str = f"{month:02d}"
        for day in range(1, days_in_month[month] + 1, 3):  # Every 3 days to be faster
            day_str = f"{day:02d}"
            date_str = f"1997-{month_str}-{day_str}"

            # Try various URL patterns
            urls_to_try = [
                f"https://www.thehindu.com/todays-paper/{date_str}/",
                f"https://www.thehindu.com/archive/{date_str}/",
                f"https://www.thehindu.com/news/{date_str}/",
            ]

            for url in urls_to_try:
                html = fetch_page(url)
                if not html or len(html) < 1000:
                    continue

                soup = BeautifulSoup(html, "lxml")
                article_links = set()
                for a in soup.find_all("a"):
                    href = a.get("href", "")
                    if href and "/article/" in href and "thehindu.com" in href:
                        article_links.add(href)
                    elif href and "/news/" in href and date_str in href:
                        article_links.add(urljoin("https://www.thehindu.com", href))

                if article_links:
                    logger.info(f"    {date_str}: {len(article_links)} links from {url}")
                    for art_url in list(article_links)[:20]:
                        if art_url in seen_urls:
                            continue
                        art_html = fetch_page(art_url)
                        if not art_html:
                            total_skipped += 1
                            continue
                        data = extract_article_content(art_html, art_url)
                        if data:
                            enqueue_article(art_url, data["title"], data["body"],
                                          data["date"] or date_str, "the_hindu", data["author"])
                        else:
                            total_skipped += 1
                    break  # Found articles from one pattern, skip others


def scrape_toi_archive():
    """Scrape Times of India 1997 archive."""
    global total_skipped
    logger.info("=== Scraping Times of India 1997 Archive ===")

    # TOI archive: /archive/year/month/day
    months = range(1, 13)
    days_in_month = {1:31, 2:28, 3:31, 4:30, 5:31, 6:30, 7:31, 8:31, 9:30, 10:31, 11:30, 12:31}

    for month in months:
        month_str = f"{month:02d}"
        for day in range(1, days_in_month[month] + 1, 2):
            day_str = f"{day:02d}"
            url = f"https://timesofindia.indiatimes.com/{day_str}/{month_str}/1997cms"

            html = fetch_page(url)
            if not html:
                continue

            soup = BeautifulSoup(html, "lxml")
            links = set()
            for a in soup.find_all("a"):
                href = a.get("href", "")
                if href and ("/articleshow/" in href or "/articleshowlive/" in href):
                    full = urljoin("https://timesofindia.indiatimes.com", href)
                    links.add(full)

            if links:
                logger.info(f"    TOI {month_str}/{day_str}: {len(links)} articles")
                for art_url in list(links)[:15]:
                    if art_url in seen_urls:
                        continue
                    art_html = fetch_page(art_url)
                    if not art_html:
                        total_skipped += 1
                        continue
                    data = extract_article_content(art_html, art_url)
                    if data:
                        enqueue_article(art_url, data["title"], data["body"],
                                      data["date"] or f"1997-{month_str}-{day_str}", "toi", data["author"])
                    else:
                        total_skipped += 1


def scrape_rediff_archive():
    """Scrape Rediff 1997 archive."""
    global total_skipped
    logger.info("=== Scraping Rediff 1997 Archive ===")

    # Rediff news archive patterns
    sections = [
        "http://www.rediff.com/news/",
        "http://www.rediff.com/news/report/",
        "http://www.rediff.com/news/column/",
        "http://www.rediff.com/news/slide-show/",
        "http://www.rediff.com/business/",
        "http://www.rediff.com/cricket/",
    ]

    for section_url in sections:
        html = fetch_page(section_url)
        if not html:
            continue

        soup = BeautifulSoup(html, "lxml")
        links = set()
        for a in soup.find_all("a"):
            href = a.get("href", "")
            if href and "rediff.com" in href and ("/news/" in href or "/1997/" in href):
                links.add(href)

        logger.info(f"  Rediff {section_url}: {len(links)} links")


def scrape_outlook_archive():
    """Scrape Outlook India 1997 archive."""
    global total_skipped
    logger.info("=== Scraping Outlook 1997 Archive ===")

    sections = [
        "https://www.outlookindia.com/national/",
        "https://www.outlookindia.com/archives/",
        "https://www.outlookindia.com/website/story/politics/",
    ]

    for section_url in sections:
        html = fetch_page(section_url)
        if not html:
            continue

        soup = BeautifulSoup(html, "lxml")
        links = set()
        for a in soup.find_all("a"):
            href = a.get("href", "")
            if href and "1997" in href:
                full = urljoin("https://www.outlookindia.com", href)
                links.add(full)

        if links:
            logger.info(f"  Outlook {section_url}: {len(links)} 1997 links")
            for art_url in list(links)[:20]:
                if art_url in seen_urls:
                    continue
                art_html = fetch_page(art_url)
                if not art_html:
                    total_skipped += 1
                    continue
                data = extract_article_content(art_html, art_url)
                if data:
                    enqueue_article(art_url, data["title"], data["body"],
                                  data["date"] or "1997-01-01", "outlook", data["author"])
                else:
                    total_skipped += 1


def scrape_ndtv_archive():
    """Scrape NDTV 1997 archive."""
    global total_skipped
    logger.info("=== Scraping NDTV 1997 Archive ===")

    # NDTV archive patterns
    urls = [
        "https://www.ndtv.com/india-news/archives/1997",
        "https://www.ndtv.com/news/archives/1997",
        "https://archives.ndtv.com/articles/1997",
    ]

    for url in urls:
        html = fetch_page(url)
        if not html:
            continue

        soup = BeautifulSoup(html, "lxml")
        links = set()
        for a in soup.find_all("a"):
            href = a.get("href", "")
            if href and "1997" in href and "ndtv" in href:
                links.add(href)

        if links:
            logger.info(f"  NDTV {url}: {len(links)} links")


def scrape_wayback_fallback():
    """Use Wayback Machine as fallback for sites without live archives."""
    global total_skipped
    logger.info("=== Wayback Machine Fallback ===")

    # Try fetching known 1997 timestamps for major sites
    wayback_urls = [
        # TOI
        ("https://web.archive.org/web/19970601120000if_/http://www.timesofindia.com/", "toi"),
        ("https://web.archive.org/web/19971015120000if_/http://www.timesofindia.com/", "toi"),
        ("https://web.archive.org/web/19971201120000if_/http://www.timesofindia.com/", "toi"),
        # The Hindu
        ("https://web.archive.org/web/19970601120000if_/http://www.thehindu.com/", "the_hindu"),
        ("https://web.archive.org/web/19971015120000if_/http://www.thehindu.com/", "the_hindu"),
        # NDTV
        ("https://web.archive.org/web/19970601120000if_/http://www.ndtv.com/", "ndtv"),
        ("https://web.archive.org/web/19971015120000if_/http://www.ndtv.com/", "ndtv"),
        # Rediff
        ("https://web.archive.org/web/19970601120000if_/http://www.rediff.com/", "rediff"),
        ("https://web.archive.org/web/19971015120000if_/http://www.rediff.com/", "rediff"),
        # HT
        ("https://web.archive.org/web/19970601120000if_/http://www.hindustantimes.com/", "hindustan_times"),
        ("https://web.archive.org/web/19971015120000if_/http://www.hindustantimes.com/", "hindustan_times"),
        # Outlook
        ("https://web.archive.org/web/19970601120000if_/http://www.outlookindia.com/", "outlook"),
        # Deccan Herald
        ("https://web.archive.org/web/19970601120000if_/http://www.deccanherald.com/", "deccan_herald"),
        # Tribune
        ("https://web.archive.org/web/19970601120000if_/http://www.tribuneindia.com/", "the_tribune"),
        # Sify
        ("https://web.archive.org/web/19970601120000if_/http://www.sify.com/", "sify"),
    ]

    for wb_url, slug in wayback_urls:
        logger.info(f"  Wayback: {slug} - {wb_url}")
        html = fetch_page(wb_url, max_retries=1)
        if not html:
            continue

        soup = BeautifulSoup(html, "lxml")

        # Extract links from homepage
        links = set()
        base_domain = wb_url.split("if_/")[1] if "if_/" in wb_url else ""
        for a in soup.find_all("a"):
            href = a.get("href", "")
            if href and not href.startswith("#") and not href.startswith("javascript"):
                if href.startswith("/"):
                    href = base_domain.rstrip("/") + href
                elif not href.startswith("http"):
                    href = base_domain.rstrip("/") + "/" + href
                links.add(href)

        if links:
            logger.info(f"    Found {len(links)} links on homepage")
            # Try fetching a few linked pages
            for link in list(links)[:10]:
                wb_link = f"https://web.archive.org/web/19970601120000if_/{link}"
                if wb_link in seen_urls:
                    continue
                page_html = fetch_page(wb_link, max_retries=1)
                if not page_html:
                    total_skipped += 1
                    continue
                data = extract_article_content(page_html, link)
                if data and len(data["body"]) >= MIN_BODY_LEN:
                    enqueue_article(link, data["title"], data["body"],
                                  data["date"] or "1997-06-01", slug, data["author"])
                else:
                    total_skipped += 1


def main():
    logger.info("=" * 60)
    logger.info("Starting 1997 Indian News Article Scrape")
    logger.info("=" * 60)

    # Priority 1: Indian Express has the best 1997 archive
    scrape_ie_archive()

    # Priority 2: Try The Hindu
    scrape_thehindu_archive()

    # Priority 3: Try TOI
    scrape_toi_archive()

    # Priority 4: Try other outlets
    scrape_outlook_archive()
    scrape_ndtv_archive()

    # Priority 5: Wayback Machine fallback
    scrape_wayback_fallback()

    logger.info("\n" + "=" * 60)
    logger.info(f"SCRAPE COMPLETE")
    logger.info(f"Total articles enqueued: {total_added}")
    logger.info(f"Total skipped: {total_skipped}")
    logger.info("=" * 60)

    print(f"\nTotal articles added to queue: {total_added}")


if __name__ == "__main__":
    main()
