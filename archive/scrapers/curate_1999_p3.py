"""Curate 1999 articles - Phase 3: Direct fetch with CDX timestamps."""
import json, time, logging, re, sys, os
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
logger = logging.getLogger("curate_1999_p3")

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
RATE = 5.0
SHARD_ID = 3
session = requests.Session()
session.headers.update(HEADERS)
total_added = 0

# Direct wayback URLs with known timestamps from CDX
# Format: (wayback_url, slug, date)
WAYBACK_URLS = [
    # October 1999 - Elections
    ("https://web.archive.org/web/19991013035051/http://rediff.com:80/news/1999/oct/01basu.htm", "rediff", "1999-10-01"),
    ("https://web.archive.org/web/19991013042503/http://rediff.com:80/news/1999/oct/01jk.htm", "rediff", "1999-10-01"),
    ("https://web.archive.org/web/19991013050905/http://rediff.com:80/news/1999/oct/01us.htm", "rediff", "1999-10-01"),
    ("https://web.archive.org/web/19991013053437/http://rediff.com:80/news/1999/oct/01vir.htm", "rediff", "1999-10-01"),
    ("https://web.archive.org/web/19991013061800/http://rediff.com:80/news/1999/oct/02akd.htm", "rediff", "1999-10-02"),
    ("https://web.archive.org/web/19991013071055/http://rediff.com:80/news/1999/oct/02daler.htm", "rediff", "1999-10-02"),
    ("https://web.archive.org/web/19991013074945/http://rediff.com:80/news/1999/oct/02josy.htm", "rediff", "1999-10-02"),
    ("https://web.archive.org/web/19991013081957/http://rediff.com:80/news/1999/oct/02maid.htm", "rediff", "1999-10-02"),
    ("https://web.archive.org/web/19991013091549/http://rediff.com:80/news/1999/oct/02nad.htm", "rediff", "1999-10-02"),
    ("https://web.archive.org/web/19991013103633/http://rediff.com:80/news/1999/oct/03loc.htm", "rediff", "1999-10-03"),
    ("https://web.archive.org/web/19991013111855/http://rediff.com:80/news/1999/oct/03sony.htm", "rediff", "1999-10-03"),
    ("https://web.archive.org/web/19991013114255/http://rediff.com:80/news/1999/oct/04buzz.htm", "rediff", "1999-10-04"),
    ("https://web.archive.org/web/19991013123914/http://rediff.com:80/news/1999/oct/04jaya.htm", "rediff", "1999-10-04"),
    ("https://web.archive.org/web/19991013133412/http://rediff.com:80/news/1999/oct/04josy.htm", "rediff", "1999-10-04"),
    ("https://web.archive.org/web/19991013135059/http://rediff.com:80/news/1999/oct/04loc.htm", "rediff", "1999-10-04"),
    ("https://web.archive.org/web/19991013144224/http://rediff.com:80/news/1999/oct/04loc1.htm", "rediff", "1999-10-04"),
    ("https://web.archive.org/web/19991012023519/http://rediff.com:80/news/1999/oct/04loc2.htm", "rediff", "1999-10-04"),
    ("https://web.archive.org/web/19991012035410/http://rediff.com:80/news/1999/oct/04sai.htm", "rediff", "1999-10-04"),
    ("https://web.archive.org/web/19991012045610/http://rediff.com:80/news/1999/oct/04varsha.htm", "rediff", "1999-10-04"),
    ("https://web.archive.org/web/19991012053208/http://rediff.com:80/news/1999/oct/05ap.htm", "rediff", "1999-10-05"),
    # April 1999 - Political crisis
    ("https://web.archive.org/web/19990508153643/http://www.rediff.com:80/news/1999/apr/01trust.htm", "rediff", "1999-04-01"),
    ("https://web.archive.org/web/19991010170718/http://www.rediff.com:80/news/1999/apr/01us.htm", "rediff", "1999-04-01"),
    ("https://web.archive.org/web/19991118161600/http://www.rediff.com:80/news/1999/apr/01vaj.htm", "rediff", "1999-04-01"),
    ("https://web.archive.org/web/19990508155625/http://www.rediff.com:80/news/1999/apr/01varsha.htm", "rediff", "1999-04-01"),
    ("https://web.archive.org/web/19991010204005/http://www.rediff.com:80/news/1999/apr/01weath.htm", "rediff", "1999-04-01"),
    ("https://web.archive.org/web/19990508162922/http://www.rediff.com:80/news/1999/apr/03aiadmk.htm", "rediff", "1999-04-03"),
    ("https://web.archive.org/web/19990508163938/http://www.rediff.com:80/news/1999/apr/03ap.htm", "rediff", "1999-04-03"),
    ("https://web.archive.org/web/19991118202412/http://www.rediff.com:80/news/1999/apr/03bjp.htm", "rediff", "1999-04-03"),
    ("https://web.archive.org/web/19991010234037/http://www.rediff.com:80/news/1999/apr/03fern.htm", "rediff", "1999-04-03"),
    ("https://web.archive.org/web/19991011011608/http://www.rediff.com:80/news/1999/apr/03insat.htm", "rediff", "1999-04-03"),
    ("https://web.archive.org/web/19991011021108/http://www.rediff.com:80/news/1999/apr/03jaya.htm", "rediff", "1999-04-03"),
    ("https://web.archive.org/web/19991011031220/http://www.rediff.com:80/news/1999/apr/03jaya1.htm", "rediff", "1999-04-03"),
    ("https://web.archive.org/web/19991011033119/http://www.rediff.com:80/news/1999/apr/03jaya2.htm", "rediff", "1999-04-03"),
    ("https://web.archive.org/web/19991011053741/http://www.rediff.com:80/news/1999/apr/03oris.htm", "rediff", "1999-04-03"),
    ("https://web.archive.org/web/19991111091029/http://www.rediff.com:80/news/1999/apr/03pak.htm", "rediff", "1999-04-03"),
    ("https://web.archive.org/web/19991011083057/http://www.rediff.com:80/news/1999/apr/03tmc.htm", "rediff", "1999-04-03"),
    ("https://web.archive.org/web/19991011095638/http://www.rediff.com:80/news/1999/apr/05admk.htm", "rediff", "1999-04-05"),
    ("https://web.archive.org/web/19991011113933/http://www.rediff.com:80/news/1999/apr/05admk1.htm", "rediff", "1999-04-05"),
    ("https://web.archive.org/web/19991111153228/http://www.rediff.com:80/news/1999/apr/05cong.htm", "rediff", "1999-04-05"),
    # Election coverage August 1999
    ("https://web.archive.org/web/19991012205102/http://rediff.com:80/election/1999/aug/16abv.htm", "rediff", "1999-08-16"),
    ("https://web.archive.org/web/19991012215448/http://rediff.com:80/election/1999/aug/16akd.htm", "rediff", "1999-08-16"),
    ("https://web.archive.org/web/19991012230916/http://rediff.com:80/election/1999/aug/16inter.htm", "rediff", "1999-08-16"),
    ("https://web.archive.org/web/19991012235723/http://rediff.com:80/election/1999/aug/16seshan.htm", "rediff", "1999-08-16"),
    ("https://web.archive.org/web/19991013003841/http://rediff.com:80/election/1999/aug/16tara.htm", "rediff", "1999-08-16"),
    ("https://web.archive.org/web/19991013013931/http://rediff.com:80/election/1999/aug/17abv.htm", "rediff", "1999-08-17"),
    ("https://web.archive.org/web/19991013030159/http://rediff.com:80/election/1999/aug/17akd.htm", "rediff", "1999-08-17"),
    ("https://web.archive.org/web/19991013035017/http://rediff.com:80/election/1999/aug/17bjpu.htm", "rediff", "1999-08-17"),
    ("https://web.archive.org/web/19991013042012/http://rediff.com:80/election/1999/aug/17cms.htm", "rediff", "1999-08-17"),
    ("https://web.archive.org/web/19991013051319/http://rediff.com:80/election/1999/aug/17man.htm", "rediff", "1999-08-17"),
    ("https://web.archive.org/web/19991013053902/http://rediff.com:80/election/1999/aug/17notif.htm", "rediff", "1999-08-17"),
    ("https://web.archive.org/web/19991013063140/http://rediff.com:80/election/1999/aug/17sesh.htm", "rediff", "1999-08-17"),
    ("https://web.archive.org/web/19991013071349/http://rediff.com:80/election/1999/aug/17tmc.htm", "rediff", "1999-08-17"),
    ("https://web.archive.org/web/19991013073311/http://rediff.com:80/election/1999/aug/18abv.htm", "rediff", "1999-08-18"),
    ("https://web.archive.org/web/19991013083221/http://rediff.com:80/election/1999/aug/18akd.htm", "rediff", "1999-08-18"),
    ("https://web.archive.org/web/19991013090620/http://rediff.com:80/election/1999/aug/18allah.htm", "rediff", "1999-08-18"),
    ("https://web.archive.org/web/19991013100312/http://rediff.com:80/election/1999/aug/18ap.htm", "rediff", "1999-08-18"),
    ("https://web.archive.org/web/19991013103058/http://rediff.com:80/election/1999/aug/18arun.htm", "rediff", "1999-08-18"),
    ("https://web.archive.org/web/19991013115634/http://rediff.com:80/election/1999/aug/18jaipal.htm", "rediff", "1999-08-18"),
    ("https://web.archive.org/web/19991013123911/http://rediff.com:80/election/1999/aug/18karu.htm", "rediff", "1999-08-18"),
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


def fetch_and_enqueue(wb_url, slug, fallback_date=None):
    """Fetch Wayback URL directly and enqueue article."""
    global total_added

    logger.info(f"Fetching: {wb_url}")

    try:
        time.sleep(RATE)
        resp = session.get(wb_url, timeout=60)
        if resp.status_code != 200:
            logger.warning(f"HTTP {resp.status_code}")
            return False
        html = resp.text
    except Exception as e:
        logger.error(f"Fetch error: {e}")
        return False

    # Extract original URL from wayback URL
    orig_url = re.sub(r'https://web\.archive\.org/web/\d+/', '', wb_url)

    data = extract_article(html, orig_url)
    if not data or not data.get("body") or len(data["body"]) < 100:
        logger.debug(f"Body too short")
        return False

    pub_date = data.get("date") or fallback_date or "1999-06-15"
    if len(pub_date) == 4:
        pub_date = "1999-06-15"
    elif len(pub_date) == 7:
        pub_date += "-15"

    title = data.get("title", "").strip()
    if not title or len(title) < 5:
        title = orig_url.split("/")[-1].replace(".htm", "").replace("_", " ").replace("-", " ").title()

    title = re.sub(r'\s*\|\s*Wayback Machine.*', '', title)
    title = re.sub(r'\s*\|\s*Internet Archive.*', '', title)
    title = re.sub(r'^Rediff On The NeT:\s*', '', title)

    article = {
        "canonical_url": orig_url,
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
    logger.info("Phase 3: Direct Wayback fetch")
    logger.info("=" * 60)

    for wb_url, slug, date in WAYBACK_URLS:
        fetch_and_enqueue(wb_url, slug, fallback_date=date)

    logger.info(f"Phase 3 total: {total_added}")
    print(f"\nPhase 3 articles added: {total_added}")


if __name__ == "__main__":
    main()
