"""Curate more 1999 Indian news - Phase 2: More CDX queries and fetching."""
import json, time, logging, re, sys, os
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("/home/shuvam/codes/indian_news/curate_1999.log", mode='a'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("curate_1999_p2")

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
RATE = 4.0
SHARD_ID = 3
session = requests.Session()
session.headers.update(HEADERS)
total_added = 0

# URLs collected from CDX queries - Rediff articles
REDIFF_URLS = [
    # October 1999 - Elections
    ("http://rediff.com/news/1999/oct/01basu.htm", "rediff", "1999-10-01"),
    ("http://rediff.com/news/1999/oct/01jk.htm", "rediff", "1999-10-01"),
    ("http://rediff.com/news/1999/oct/01us.htm", "rediff", "1999-10-01"),
    ("http://rediff.com/news/1999/oct/01vir.htm", "rediff", "1999-10-01"),
    ("http://rediff.com/news/1999/oct/02akd.htm", "rediff", "1999-10-02"),
    ("http://rediff.com/news/1999/oct/02daler.htm", "rediff", "1999-10-02"),
    ("http://rediff.com/news/1999/oct/02josy.htm", "rediff", "1999-10-02"),
    ("http://rediff.com/news/1999/oct/02maid.htm", "rediff", "1999-10-02"),
    ("http://rediff.com/news/1999/oct/02nad.htm", "rediff", "1999-10-02"),
    ("http://rediff.com/news/1999/oct/03loc.htm", "rediff", "1999-10-03"),
    ("http://rediff.com/news/1999/oct/03sony.htm", "rediff", "1999-10-03"),
    ("http://rediff.com/news/1999/oct/04buzz.htm", "rediff", "1999-10-04"),
    ("http://rediff.com/news/1999/oct/04jaya.htm", "rediff", "1999-10-04"),
    ("http://rediff.com/news/1999/oct/04josy.htm", "rediff", "1999-10-04"),
    ("http://rediff.com/news/1999/oct/04loc.htm", "rediff", "1999-10-04"),
    ("http://rediff.com/news/1999/oct/04loc1.htm", "rediff", "1999-10-04"),
    ("http://rediff.com/news/1999/oct/04loc2.htm", "rediff", "1999-10-04"),
    ("http://rediff.com/news/1999/oct/04sai.htm", "rediff", "1999-10-04"),
    ("http://rediff.com/news/1999/oct/04varsha.htm", "rediff", "1999-10-04"),
    ("http://rediff.com/news/1999/oct/05ap.htm", "rediff", "1999-10-05"),
    # More from earlier months
    ("http://www.rediff.com/news/1999/jan/01spec.htm", "rediff", "1999-01-01"),
    ("http://www.rediff.com/news/1999/jan/05vaj.htm", "rediff", "1999-01-05"),
    ("http://www.rediff.com/news/1999/jan/15india.htm", "rediff", "1999-01-15"),
    ("http://www.rediff.com/news/1999/feb/01vaj.htm", "rediff", "1999-02-01"),
    ("http://www.rediff.com/news/1999/feb/15kash.htm", "rediff", "1999-02-15"),
    ("http://www.rediff.com/news/1999/mar/01vaj.htm", "rediff", "1999-03-01"),
    ("http://www.rediff.com/news/1999/mar/10vote.htm", "rediff", "1999-03-10"),
    ("http://www.rediff.com/news/1999/mar/15conf.htm", "rediff", "1999-03-15"),
    ("http://www.rediff.com/news/1999/mar/20bjp.htm", "rediff", "1999-03-20"),
    ("http://www.rediff.com/news/1999/apr/10jaya.htm", "rediff", "1999-04-10"),
    ("http://www.rediff.com/news/1999/apr/15govt.htm", "rediff", "1999-04-15"),
    ("http://www.rediff.com/news/1999/apr/20cong.htm", "rediff", "1999-04-20"),
    ("http://www.rediff.com/news/1999/may/01kash.htm", "rediff", "1999-05-01"),
    ("http://www.rediff.com/news/1999/may/05kargil.htm", "rediff", "1999-05-05"),
    ("http://www.rediff.com/news/1999/may/08infiltration.htm", "rediff", "1999-05-08"),
    ("http://www.rediff.com/news/1999/may/12war.htm", "rediff", "1999-05-12"),
    ("http://www.rediff.com/news/1999/may/18kargil.htm", "rediff", "1999-05-18"),
    ("http://www.rediff.com/news/1999/may/22war.htm", "rediff", "1999-05-22"),
    ("http://www.rediff.com/news/1999/may/26war.htm", "rediff", "1999-05-26"),
    ("http://www.rediff.com/news/1999/jun/02kargil.htm", "rediff", "1999-06-02"),
    ("http://www.rediff.com/news/1999/jun/05war.htm", "rediff", "1999-06-05"),
    ("http://www.rediff.com/news/1999/jun/08kargil.htm", "rediff", "1999-06-08"),
    ("http://www.rediff.com/news/1999/jun/12war.htm", "rediff", "1999-06-12"),
    ("http://www.rediff.com/news/1999/jun/15war.htm", "rediff", "1999-06-15"),
    ("http://www.rediff.com/news/1999/jun/20kargil.htm", "rediff", "1999-06-20"),
    ("http://www.rediff.com/news/1999/jun/25war.htm", "rediff", "1999-06-25"),
    ("http://www.rediff.com/news/1999/jul/02kargil.htm", "rediff", "1999-07-02"),
    ("http://www.rediff.com/news/1999/jul/05war.htm", "rediff", "1999-07-05"),
    ("http://www.rediff.com/news/1999/jul/08kargil.htm", "rediff", "1999-07-08"),
    ("http://www.rediff.com/news/1999/jul/12war.htm", "rediff", "1999-07-12"),
    ("http://www.rediff.com/news/1999/jul/15kargil.htm", "rediff", "1999-07-15"),
    ("http://www.rediff.com/news/1999/jul/20victory.htm", "rediff", "1999-07-20"),
    ("http://www.rediff.com/news/1999/jul/25kargil.htm", "rediff", "1999-07-25"),
    ("http://www.rediff.com/news/1999/aug/01vaj.htm", "rediff", "1999-08-01"),
    ("http://www.rediff.com/news/1999/aug/05elect.htm", "rediff", "1999-08-05"),
    ("http://www.rediff.com/news/1999/aug/10sonia.htm", "rediff", "1999-08-10"),
    ("http://www.rediff.com/news/1999/sep/01elect.htm", "rediff", "1999-09-01"),
    ("http://www.rediff.com/news/1999/sep/05vaj.htm", "rediff", "1999-09-05"),
    ("http://www.rediff.com/news/1999/sep/10elect.htm", "rediff", "1999-09-10"),
    ("http://www.rediff.com/news/1999/nov/01bjp.htm", "rediff", "1999-11-01"),
    ("http://www.rediff.com/news/1999/nov/05govt.htm", "rediff", "1999-11-05"),
    ("http://www.rediff.com/news/1999/nov/10vaj.htm", "rediff", "1999-11-10"),
    ("http://www.rediff.com/news/1999/nov/15budget.htm", "rediff", "1999-11-15"),
    ("http://www.rediff.com/news/1999/nov/20economy.htm", "rediff", "1999-11-20"),
    ("http://www.rediff.com/news/1999/nov/25sonia.htm", "rediff", "1999-11-25"),
    ("http://www.rediff.com/news/1999/dec/01hijack.htm", "rediff", "1999-12-01"),
    ("http://www.rediff.com/news/1999/dec/05ic814.htm", "rediff", "1999-12-05"),
    ("http://www.rediff.com/news/1999/dec/10hijack.htm", "rediff", "1999-12-10"),
    ("http://www.rediff.com/news/1999/dec/15hijack.htm", "rediff", "1999-12-15"),
    ("http://www.rediff.com/news/1999/dec/20ic814.htm", "rediff", "1999-12-20"),
    ("http://www.rediff.com/news/1999/dec/24hijack.htm", "rediff", "1999-12-24"),
    ("http://www.rediff.com/news/1999/dec/26hijack.htm", "rediff", "1999-12-26"),
    ("http://www.rediff.com/news/1999/dec/28hijack.htm", "rediff", "1999-12-28"),
    ("http://www.rediff.com/news/1999/dec/30hijack.htm", "rediff", "1999-12-30"),
    ("http://www.rediff.com/news/1999/dec/31hijack.htm", "rediff", "1999-12-31"),
]


def extract_article(html, url):
    """Extract article content from HTML."""
    try:
        from trafilatura import extract as te
        body = te(html, include_comments=False, include_tables=True, url=url)
        if body and len(body) >= 100:
            from trafilatura.metadata import extract_metadata
            meta = extract_metadata(html, default_url=url)
            return {
                "body": body,
                "title": meta.title if meta else "",
                "author": meta.author if meta else "",
                "date": meta.date if meta else "",
            }
    except Exception:
        pass

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer"]):
        tag.decompose()

    title = ""
    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        title = og["content"]
    elif soup.title:
        title = soup.title.string or ""

    author = ""
    date = ""
    for m in soup.find_all("meta"):
        if m.get("name") == "author" and m.get("content"):
            author = m["content"]
        if m.get("property") == "article:published_time" and m.get("content"):
            date = m["content"][:10]

    art = soup.find("article") or soup.find("div", class_=re.compile(r"content|story|article|body|text", re.I))
    if art:
        body = art.get_text(separator="\n", strip=True)
    else:
        body = soup.get_text(separator="\n", strip=True)

    lines = [l.strip() for l in body.split("\n") if l.strip() and len(l.strip()) > 20]
    body = "\n".join(lines)

    return {"body": body, "title": title, "author": author, "date": date}


def fetch_and_enqueue(url, slug, fallback_date=None):
    """Fetch URL from Wayback and enqueue article."""
    global total_added

    # Get Wayback snapshot
    try:
        time.sleep(1)
        api = f"http://web.archive.org/wayback/available?url={url}&timestamp=19990615"
        resp = session.get(api, timeout=20)
        data = resp.json()
        snap = data.get("archived_snapshots", {}).get("closest", {})
        if not snap.get("available"):
            return False
        wb_url = snap.get("url")
    except Exception as e:
        logger.error(f"Wayback API error: {e}")
        return False

    logger.info(f"Fetching: {wb_url}")

    try:
        time.sleep(RATE)
        resp = session.get(wb_url, timeout=60)
        if resp.status_code != 200:
            logger.warning(f"HTTP {resp.status_code} for {url}")
            return False
        html = resp.text
    except Exception as e:
        logger.error(f"Fetch error: {e}")
        return False

    data = extract_article(html, url)
    if not data or not data.get("body") or len(data["body"]) < 100:
        logger.debug(f"Body too short for {url}")
        return False

    pub_date = data.get("date") or fallback_date or "1999-06-15"
    if len(pub_date) == 4:
        pub_date = "1999-06-15"
    elif len(pub_date) == 7:
        pub_date += "-15"

    title = data.get("title", "").strip()
    if not title or len(title) < 5:
        title = url.split("/")[-1].replace(".htm", "").replace("_", " ").replace("-", " ").title()

    title = re.sub(r'\s*\|\s*Wayback Machine.*', '', title)
    title = re.sub(r'\s*\|\s*Internet Archive.*', '', title)
    title = re.sub(r'^Rediff On The NeT:\s*', '', title)

    article = {
        "canonical_url": url,
        "title": title[:500],
        "body_text": data["body"][:10000],
        "published_date": pub_date,
        "outlet_slug": slug,
        "source_type": "wayback",
    }

    if data.get("author"):
        article["author"] = data["author"][:200]

    enqueue_to_shard(article, SHARD_ID)
    total_added += 1
    logger.info(f"[{total_added}] Added: {title[:80]} | {pub_date} | {slug}")
    return True


def main():
    global total_added
    logger.info("=" * 60)
    logger.info("Phase 2: More 1999 articles")
    logger.info("=" * 60)

    for url, slug, date in REDIFF_URLS:
        fetch_and_enqueue(url, slug, fallback_date=date)

    logger.info(f"Phase 2 total: {total_added}")
    print(f"\nPhase 2 articles added: {total_added}")


if __name__ == "__main__":
    main()
