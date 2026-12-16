"""Curate 1999 articles - Phase 6: Gap-filling for missing months."""
import json, time, logging, re, sys
import requests
from bs4 import BeautifulSoup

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
logger = logging.getLogger("curate_1999_p6")

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
RATE = 4.0
SHARD_ID = 3
session = requests.Session()
session.headers.update(HEADERS)
total_added = 0

# Try to fetch articles for missing months using known working timestamps
# We know these timestamps work: 19990508, 19991009, 19991010, 19991011, 19991012, 19991013, 19991111, 19991117, 19991118, 19991127, 19991128, 19991129
# Let's try different URL patterns for missing months

GAP_FILL_URLS = [
    # May 1999 - Kargil War (use Oct timestamps)
    ("http://www.rediff.com/news/1999/may/01kash.htm", "rediff", "1999-05-01", "19991009"),
    ("http://www.rediff.com/news/1999/may/05kargil.htm", "rediff", "1999-05-05", "19991009"),
    ("http://www.rediff.com/news/1999/may/10kargil.htm", "rediff", "1999-05-10", "19991009"),
    ("http://www.rediff.com/news/1999/may/15kargil.htm", "rediff", "1999-05-15", "19991009"),
    ("http://www.rediff.com/news/1999/may/20kargil.htm", "rediff", "1999-05-20", "19991009"),
    ("http://www.rediff.com/news/1999/may/25kargil.htm", "rediff", "1999-05-25", "19991009"),
    # June 1999 - Kargil War
    ("http://www.rediff.com/news/1999/jun/01kargil.htm", "rediff", "1999-06-01", "19991009"),
    ("http://www.rediff.com/news/1999/jun/05kargil.htm", "rediff", "1999-06-05", "19991009"),
    ("http://www.rediff.com/news/1999/jun/10kargil.htm", "rediff", "1999-06-10", "19991009"),
    ("http://www.rediff.com/news/1999/jun/15kargil.htm", "rediff", "1999-06-15", "19991009"),
    ("http://www.rediff.com/news/1999/jun/20kargil.htm", "rediff", "1999-06-20", "19991009"),
    ("http://www.rediff.com/news/1999/jun/25kargil.htm", "rediff", "1999-06-25", "19991009"),
    # July 1999 - Kargil War end
    ("http://www.rediff.com/news/1999/jul/01kargil.htm", "rediff", "1999-07-01", "19991009"),
    ("http://www.rediff.com/news/1999/jul/05kargil.htm", "rediff", "1999-07-05", "19991009"),
    ("http://www.rediff.com/news/1999/jul/10kargil.htm", "rediff", "1999-07-10", "19991009"),
    ("http://www.rediff.com/news/1999/jul/15kargil.htm", "rediff", "1999-07-15", "19991009"),
    ("http://www.rediff.com/news/1999/jul/20kargil.htm", "rediff", "1999-07-20", "19991009"),
    ("http://www.rediff.com/news/1999/jul/25kargil.htm", "rediff", "1999-07-25", "19991009"),
    # September 1999 - Elections
    ("http://www.rediff.com/news/1999/sep/01elect.htm", "rediff", "1999-09-01", "19991009"),
    ("http://www.rediff.com/news/1999/sep/05elect.htm", "rediff", "1999-09-05", "19991009"),
    ("http://www.rediff.com/news/1999/sep/10elect.htm", "rediff", "1999-09-10", "19991009"),
    ("http://www.rediff.com/news/1999/sep/15elect.htm", "rediff", "1999-09-15", "19991009"),
    ("http://www.rediff.com/news/1999/sep/20elect.htm", "rediff", "1999-09-20", "19991009"),
    # October 1999 - Elections
    ("http://www.rediff.com/news/1999/oct/05elect.htm", "rediff", "1999-10-05", "19991009"),
    ("http://www.rediff.com/news/1999/oct/10elect.htm", "rediff", "1999-10-10", "19991009"),
    ("http://www.rediff.com/news/1999/oct/15elect.htm", "rediff", "1999-10-15", "19991009"),
    # December 1999 - IC-814 hijacking
    ("http://www.rediff.com/news/1999/dec/25hijack.htm", "rediff", "1999-12-25", "19991129"),
    ("http://www.rediff.com/news/1999/dec/26hijack.htm", "rediff", "1999-12-26", "19991129"),
    ("http://www.rediff.com/news/1999/dec/27hijack.htm", "rediff", "1999-12-27", "19991129"),
    ("http://www.rediff.com/news/1999/dec/28hijack.htm", "rediff", "1999-12-28", "19991129"),
    ("http://www.rediff.com/news/1999/dec/29hijack.htm", "rediff", "1999-12-29", "19991129"),
    ("http://www.rediff.com/news/1999/dec/30hijack.htm", "rediff", "1999-12-30", "19991129"),
    ("http://www.rediff.com/news/1999/dec/31hijack.htm", "rediff", "1999-12-31", "19991129"),
    # February 1999 - Lahore bus trip
    ("http://www.rediff.com/news/1999/feb/15bus.htm", "rediff", "1999-02-15", "19990508"),
    ("http://www.rediff.com/news/1999/feb/20vajpayee.htm", "rediff", "1999-02-20", "19990508"),
    # March 1999 - No-confidence motion
    ("http://www.rediff.com/news/1999/mar/10vote.htm", "rediff", "1999-03-10", "19990508"),
    ("http://www.rediff.com/news/1999/mar/15election.htm", "rediff", "1999-03-15", "19990508"),
    ("http://www.rediff.com/news/1999/mar/20bjp.htm", "rediff", "1999-03-20", "19990508"),
    # More Kargil-specific URLs
    ("http://www.rediff.com/news/1999/may/08infiltration.htm", "rediff", "1999-05-08", "19990508"),
    ("http://www.rediff.com/news/1999/may/12war.htm", "rediff", "1999-05-12", "19990508"),
    ("http://www.rediff.com/news/1999/may/18kargil.htm", "rediff", "1999-05-18", "19990508"),
    ("http://www.rediff.com/news/1999/may/22war.htm", "rediff", "1999-05-22", "19990508"),
    ("http://www.rediff.com/news/1999/may/26war.htm", "rediff", "1999-05-26", "19990508"),
    ("http://www.rediff.com/news/1999/jun/02kargil.htm", "rediff", "1999-06-02", "19990508"),
    ("http://www.rediff.com/news/1999/jun/05war.htm", "rediff", "1999-06-05", "19990508"),
    ("http://www.rediff.com/news/1999/jun/08kargil.htm", "rediff", "1999-06-08", "19990508"),
    ("http://www.rediff.com/news/1999/jun/12war.htm", "rediff", "1999-06-12", "19990508"),
    ("http://www.rediff.com/news/1999/jun/15war.htm", "rediff", "1999-06-15", "19990508"),
    ("http://www.rediff.com/news/1999/jun/20kargil.htm", "rediff", "1999-06-20", "19990508"),
    ("http://www.rediff.com/news/1999/jun/25war.htm", "rediff", "1999-06-25", "19990508"),
    ("http://www.rediff.com/news/1999/jul/02kargil.htm", "rediff", "1999-07-02", "19990508"),
    ("http://www.rediff.com/news/1999/jul/05war.htm", "rediff", "1999-07-05", "19990508"),
    ("http://www.rediff.com/news/1999/jul/08kargil.htm", "rediff", "1999-07-08", "19990508"),
    ("http://www.rediff.com/news/1999/jul/12war.htm", "rediff", "1999-07-12", "19990508"),
    ("http://www.rediff.com/news/1999/jul/15kargil.htm", "rediff", "1999-07-15", "19990508"),
    ("http://www.rediff.com/news/1999/jul/20victory.htm", "rediff", "1999-07-20", "19990508"),
    ("http://www.rediff.com/news/1999/jul/25kargil.htm", "rediff", "1999-07-25", "19990508"),
]


def extract_article(html, url):
    try:
        from trafilatura import extract as te
        body = te(html, include_comments=False, include_tables=True, url=url)
        if body and len(body) >= 100:
            from trafilatura.metadata import extract_metadata
            meta = extract_metadata(html, default_url=url)
            return {"body": body, "title": (meta.title or "") if meta else "", "author": (meta.author or "") if meta else "", "date": (meta.date or "") if meta else ""}
    except:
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
    body = art.get_text(separator="\n", strip=True) if art else soup.get_text(separator="\n", strip=True)
    lines = [l.strip() for l in body.split("\n") if l.strip() and len(l.strip()) > 20]
    return {"body": "\n".join(lines), "title": title, "author": author, "date": date}


def fetch_and_enqueue(url, slug, fallback_date, timestamp):
    global total_added
    wb_url = f"https://web.archive.org/web/{timestamp}/{url}"
    logger.info(f"Fetching: {wb_url}")

    try:
        time.sleep(RATE)
        resp = session.get(wb_url, timeout=45, allow_redirects=True)
        if resp.status_code != 200:
            logger.warning(f"HTTP {resp.status_code}")
            return False
        html = resp.text
    except Exception as e:
        logger.error(f"Fetch error: {e}")
        return False

    data = extract_article(html, url)
    if data is None:
        data = {"body": "", "title": "", "author": "", "date": ""}
    if not data.get("body") or len(data["body"]) < 100:
        return False

    pub_date = (data.get("date") or "").strip() or fallback_date or "1999-06-15"
    if len(pub_date) == 4:
        pub_date = "1999-06-15"
    elif len(pub_date) == 7:
        pub_date += "-15"

    title = (data.get("title") or "").strip()
    if not title or len(title) < 5:
        title = url.split("/")[-1].replace(".htm", "").replace("_", " ").replace("-", " ").title()
    title = re.sub(r'\s*\|\s*(Wayback Machine|Internet Archive).*', '', title)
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
    logger.info(f"[{total_added}] Added: {title[:80]} | {pub_date}")
    return True


def main():
    global total_added
    logger.info("=" * 60)
    logger.info("Phase 6: Gap-filling for missing months")
    logger.info("=" * 60)

    for url, slug, date, ts in GAP_FILL_URLS:
        if total_added >= 40:
            break
        fetch_and_enqueue(url, slug, fallback_date=date, timestamp=ts)

    logger.info(f"Phase 6 total: {total_added}")
    print(f"\nPhase 6 articles added: {total_added}")

if __name__ == "__main__":
    main()
