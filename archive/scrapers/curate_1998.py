"""Curate 1998 Indian news articles - final batch."""
import sys
sys.path.insert(0, '/home/shuvam/codes/indian_news')

import requests
import time
import re
import logging
from datetime import datetime
from bs4 import BeautifulSoup
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("curate_1998.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

SHARD_ID = 2
RATE_LIMIT = 3
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
MIN_BODY_LEN = 100

# Additional archived URLs from 1998
ARCHIVED_URLS = [
    # Rediff March 1998
    ("http://www.rediff.com:80/news/1998/mar/02ap8.htm", "rediff", "1998-03-02"),
    ("http://www.rediff.com:80/news/1998/mar/03ap8.htm", "rediff", "1998-03-03"),
    ("http://www.rediff.com:80/news/1998/mar/04ap8.htm", "rediff", "1998-03-04"),
    ("http://www.rediff.com:80/news/1998/mar/05ap8.htm", "rediff", "1998-03-05"),
    ("http://www.rediff.com:80/news/1998/mar/06ap8.htm", "rediff", "1998-03-06"),
    ("http://www.rediff.com:80/news/1998/mar/07ap8.htm", "rediff", "1998-03-07"),
    ("http://www.rediff.com:80/news/1998/mar/08ap8.htm", "rediff", "1998-03-08"),
    ("http://www.rediff.com:80/news/1998/mar/09ap8.htm", "rediff", "1998-03-09"),
    ("http://www.rediff.com:80/news/1998/mar/10ap8.htm", "rediff", "1998-03-10"),
    ("http://www.rediff.com:80/news/1998/mar/11ap8.htm", "rediff", "1998-03-11"),
    ("http://www.rediff.com:80/news/1998/mar/12ap8.htm", "rediff", "1998-03-12"),
    ("http://www.rediff.com:80/news/1998/mar/13ap8.htm", "rediff", "1998-03-13"),
    ("http://www.rediff.com:80/news/1998/mar/14ap8.htm", "rediff", "1998-03-14"),
    ("http://www.rediff.com:80/news/1998/mar/15ap8.htm", "rediff", "1998-03-15"),
    ("http://www.rediff.com:80/news/1998/mar/16ap8.htm", "rediff", "1998-03-16"),
    ("http://www.rediff.com:80/news/1998/mar/17ap8.htm", "rediff", "1998-03-17"),
    ("http://www.rediff.com:80/news/1998/mar/18ap8.htm", "rediff", "1998-03-18"),
    ("http://www.rediff.com:80/news/1998/mar/19ap8.htm", "rediff", "1998-03-19"),
    ("http://www.rediff.com:80/news/1998/mar/20ap8.htm", "rediff", "1998-03-20"),
    # Rediff July 1998
    ("http://www.rediff.com:80/news/1998/jul/01spec.htm", "rediff", "1998-07-01"),
    ("http://www.rediff.com:80/news/1998/jul/02spec.htm", "rediff", "1998-07-02"),
    ("http://www.rediff.com:80/news/1998/jul/03spec.htm", "rediff", "1998-07-03"),
    ("http://www.rediff.com:80/news/1998/jul/04spec.htm", "rediff", "1998-07-04"),
    ("http://www.rediff.com:80/news/1998/jul/05spec.htm", "rediff", "1998-07-05"),
    ("http://www.rediff.com:80/news/1998/jul/06spec.htm", "rediff", "1998-07-06"),
    ("http://www.rediff.com:80/news/1998/jul/07spec.htm", "rediff", "1998-07-07"),
    ("http://www.rediff.com:80/news/1998/jul/08spec.htm", "rediff", "1998-07-08"),
    ("http://www.rediff.com:80/news/1998/jul/09spec.htm", "rediff", "1998-07-09"),
    ("http://www.rediff.com:80/news/1998/jul/10spec.htm", "rediff", "1998-07-10"),
    # Rediff September 1998
    ("http://www.rediff.com:80/news/1998/sep/01spec.htm", "rediff", "1998-09-01"),
    ("http://www.rediff.com:80/news/1998/sep/02spec.htm", "rediff", "1998-09-02"),
    ("http://www.rediff.com:80/news/1998/sep/03spec.htm", "rediff", "1998-09-03"),
    ("http://www.rediff.com:80/news/1998/sep/04spec.htm", "rediff", "1998-09-04"),
    ("http://www.rediff.com:80/news/1998/sep/05spec.htm", "rediff", "1998-09-05"),
    ("http://www.rediff.com:80/news/1998/sep/06spec.htm", "rediff", "1998-09-06"),
    ("http://www.rediff.com:80/news/1998/sep/07spec.htm", "rediff", "1998-09-07"),
    ("http://www.rediff.com:80/news/1998/sep/08spec.htm", "rediff", "1998-09-08"),
    ("http://www.rediff.com:80/news/1998/sep/09spec.htm", "rediff", "1998-09-09"),
    ("http://www.rediff.com:80/news/1998/sep/10spec.htm", "rediff", "1998-09-10"),
    # Rediff May 1998 - Pokhran test period
    ("http://www.rediff.com:80/news/1998/may/11nuc.htm", "rediff", "1998-05-11"),
    ("http://www.rediff.com:80/news/1998/may/12nuc.htm", "rediff", "1998-05-12"),
    ("http://www.rediff.com:80/news/1998/may/13nuc.htm", "rediff", "1998-05-13"),
    ("http://www.rediff.com:80/news/1998/may/14nuc.htm", "rediff", "1998-05-14"),
    ("http://www.rediff.com:80/news/1998/may/15nuc.htm", "rediff", "1998-05-15"),
    ("http://www.rediff.com:80/news/1998/may/16nuc.htm", "rediff", "1998-05-16"),
    ("http://www.rediff.com:80/news/1998/may/17nuc.htm", "rediff", "1998-05-17"),
    ("http://www.rediff.com:80/news/1998/may/18nuc.htm", "rediff", "1998-05-18"),
    ("http://www.rediff.com:80/news/1998/may/19nuc.htm", "rediff", "1998-05-19"),
    ("http://www.rediff.com:80/news/1998/may/20nuc.htm", "rediff", "1998-05-20"),
    ("http://www.rediff.com:80/news/1998/may/21nuc.htm", "rediff", "1998-05-21"),
    ("http://www.rediff.com:80/news/1998/may/22nuc.htm", "rediff", "1998-05-22"),
    ("http://www.rediff.com:80/news/1998/may/23nuc.htm", "rediff", "1998-05-23"),
    ("http://www.rediff.com:80/news/1998/may/24nuc.htm", "rediff", "1998-05-24"),
    ("http://www.rediff.com:80/news/1998/may/25nuc.htm", "rediff", "1998-05-25"),
    ("http://www.rediff.com:80/news/1998/may/26nuc.htm", "rediff", "1998-05-26"),
    ("http://www.rediff.com:80/news/1998/may/27nuc.htm", "rediff", "1998-05-27"),
    ("http://www.rediff.com:80/news/1998/may/28nuc.htm", "rediff", "1998-05-28"),
    ("http://www.rediff.com:80/news/1998/may/29nuc.htm", "rediff", "1998-05-29"),
    ("http://www.rediff.com:80/news/1998/may/30nuc.htm", "rediff", "1998-05-30"),
    ("http://www.rediff.com:80/news/1998/may/31nuc.htm", "rediff", "1998-05-31"),
    # Rediff May 1998 - test coverage
    ("http://www.rediff.com:80/news/1998/may/11test.htm", "rediff", "1998-05-11"),
    ("http://www.rediff.com:80/news/1998/may/12test.htm", "rediff", "1998-05-12"),
    ("http://www.rediff.com:80/news/1998/may/13test.htm", "rediff", "1998-05-13"),
    ("http://www.rediff.com:80/news/1998/may/14test.htm", "rediff", "1998-05-14"),
    ("http://www.rediff.com:80/news/1998/may/15test.htm", "rediff", "1998-05-15"),
    ("http://www.rediff.com:80/news/1998/may/16test.htm", "rediff", "1998-05-16"),
    ("http://www.rediff.com:80/news/1998/may/17test.htm", "rediff", "1998-05-17"),
    ("http://www.rediff.com:80/news/1998/may/18test.htm", "rediff", "1998-05-18"),
    ("http://www.rediff.com:80/news/1998/may/19test.htm", "rediff", "1998-05-19"),
    ("http://www.rediff.com:80/news/1998/may/20test.htm", "rediff", "1998-05-20"),
]


def fetch_article(session, original_url, timestamp="1998"):
    """Fetch article from Wayback Machine."""
    wb_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
    
    try:
        time.sleep(RATE_LIMIT)
        resp = session.get(wb_url, timeout=45, headers=HEADERS)
        if resp.status_code != 200:
            return None

        html = resp.text

        try:
            from trafilatura import extract as te
            from trafilatura.metadata import extract_metadata
            body = te(html, include_comments=False, include_tables=True, url=original_url)
            if body and len(body) >= MIN_BODY_LEN:
                meta = extract_metadata(html, default_url=original_url)
                return {
                    "body": body,
                    "title": meta.title if meta else "",
                    "author": meta.author if meta else "",
                    "date": meta.date if meta else "",
                }
        except Exception:
            pass

        soup = BeautifulSoup(html, "lxml")

        for div in soup.find_all("div", id=re.compile("wm-|__")):
            div.decompose()
        for script in soup.find_all("script"):
            script.decompose()

        title = ""
        author = ""
        date = ""

        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = og["content"]
        elif soup.title:
            title = soup.title.string or ""

        for m in soup.find_all("meta"):
            if m.get("name") == "author" and m.get("content"):
                author = m["content"]
            if m.get("property") == "article:published_time" and m.get("content"):
                date = m["content"][:10]
            if m.get("name") == "date" and m.get("content"):
                date = m["content"][:10]

        body = ""
        for selector in ["article", "div.story-content", "div.article-content",
                        "div.content", "div.story", "div.news-content",
                        "div.article-body", "div.main-content"]:
            if "." in selector:
                tag, cls = selector.split(".", 1)
                art = soup.find(tag, class_=re.compile(cls, re.I))
            else:
                art = soup.find(selector)
            if art:
                body = art.get_text(separator="\n", strip=True)
                if len(body) >= MIN_BODY_LEN:
                    break

        if len(body) < MIN_BODY_LEN:
            paragraphs = soup.find_all("p")
            body = "\n".join(p.get_text(strip=True) for p in paragraphs if len(p.get_text(strip=True)) > 30)

        if len(body) < MIN_BODY_LEN:
            for td in soup.find_all("td"):
                text = td.get_text(separator="\n", strip=True)
                if len(text) > len(body):
                    body = text

        if len(body) < MIN_BODY_LEN:
            return None

        return {"body": body, "title": title, "author": author, "date": date}

    except Exception as e:
        logger.debug(f"Extract error for {wb_url}: {e}")
        return None


def main():
    session = requests.Session()
    total_added = 0
    seen_urls = set()

    logger.info("=" * 60)
    logger.info("Starting 1998 Indian news article curation - final batch")
    logger.info("=" * 60)

    for original_url, slug, default_date in ARCHIVED_URLS:
        if original_url in seen_urls:
            continue
        seen_urls.add(original_url)

        logger.info(f"Fetching: {original_url}")

        data = fetch_article(session, original_url)
        if not data:
            continue

        body = data["body"]
        title = data["title"]
        author = data["author"]
        date = data["date"] or default_date

        if not date.startswith("1998"):
            date = default_date

        if len(body) < MIN_BODY_LEN:
            continue

        article = {
            'canonical_url': original_url,
            'title': title,
            'body_text': body,
            'published_date': date,
            'outlet_slug': slug,
            'source_type': 'wayback',
            'author': author
        }

        enqueue_to_shard(article, SHARD_ID)
        total_added += 1
        logger.info(f"  ADDED #{total_added}: {title[:50]}")

        if total_added >= 100:
            break

    logger.info("=" * 60)
    logger.info(f"TOTAL ARTICLES ADDED: {total_added}")
    logger.info("=" * 60)

    return total_added


if __name__ == "__main__":
    total = main()
    print(f"\nTotal articles added to queue: {total}")
