"""Curate 1999 articles - Phase 4: Direct wayback fetches with guessed timestamps."""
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
logger = logging.getLogger("curate_1999_p4")

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
RATE = 5.0
SHARD_ID = 3
session = requests.Session()
session.headers.update(HEADERS)
total_added = 0

# Use common wayback timestamps from 1999
# Format: (original_url, slug, date, timestamp_prefix)
# We'll try multiple timestamps for each URL
ARTICLES_TO_FETCH = [
    # Kargil War coverage - May-July 1999
    ("http://www.rediff.com/news/1999/may/03kargil.htm", "rediff", "1999-05-03"),
    ("http://www.rediff.com/news/1999/may/06kargil.htm", "rediff", "1999-05-06"),
    ("http://www.rediff.com/news/1999/may/09kargil.htm", "rediff", "1999-05-09"),
    ("http://www.rediff.com/news/1999/may/12kargil.htm", "rediff", "1999-05-12"),
    ("http://www.rediff.com/news/1999/may/15kargil.htm", "rediff", "1999-05-15"),
    ("http://www.rediff.com/news/1999/may/18kargil.htm", "rediff", "1999-05-18"),
    ("http://www.rediff.com/news/1999/may/21kargil.htm", "rediff", "1999-05-21"),
    ("http://www.rediff.com/news/1999/may/24kargil.htm", "rediff", "1999-05-24"),
    ("http://www.rediff.com/news/1999/may/27kargil.htm", "rediff", "1999-05-27"),
    ("http://www.rediff.com/news/1999/may/30kargil.htm", "rediff", "1999-05-30"),
    ("http://www.rediff.com/news/1999/jun/02kargil.htm", "rediff", "1999-06-02"),
    ("http://www.rediff.com/news/1999/jun/05kargil.htm", "rediff", "1999-06-05"),
    ("http://www.rediff.com/news/1999/jun/08kargil.htm", "rediff", "1999-06-08"),
    ("http://www.rediff.com/news/1999/jun/11kargil.htm", "rediff", "1999-06-11"),
    ("http://www.rediff.com/news/1999/jun/14kargil.htm", "rediff", "1999-06-14"),
    ("http://www.rediff.com/news/1999/jun/17kargil.htm", "rediff", "1999-06-17"),
    ("http://www.rediff.com/news/1999/jun/20kargil.htm", "rediff", "1999-06-20"),
    ("http://www.rediff.com/news/1999/jun/23kargil.htm", "rediff", "1999-06-23"),
    ("http://www.rediff.com/news/1999/jun/26kargil.htm", "rediff", "1999-06-26"),
    ("http://www.rediff.com/news/1999/jun/29kargil.htm", "rediff", "1999-06-29"),
    ("http://www.rediff.com/news/1999/jul/02kargil.htm", "rediff", "1999-07-02"),
    ("http://www.rediff.com/news/1999/jul/05kargil.htm", "rediff", "1999-07-05"),
    ("http://www.rediff.com/news/1999/jul/08kargil.htm", "rediff", "1999-07-08"),
    ("http://www.rediff.com/news/1999/jul/11kargil.htm", "rediff", "1999-07-11"),
    ("http://www.rediff.com/news/1999/jul/14kargil.htm", "rediff", "1999-07-14"),
    ("http://www.rediff.com/news/1999/jul/17kargil.htm", "rediff", "1999-07-17"),
    ("http://www.rediff.com/news/1999/jul/20kargil.htm", "rediff", "1999-07-20"),
    ("http://www.rediff.com/news/1999/jul/23kargil.htm", "rediff", "1999-07-23"),
    ("http://www.rediff.com/news/1999/jul/26kargil.htm", "rediff", "1999-07-26"),
    # Election coverage - Sep-Oct 1999
    ("http://www.rediff.com/news/1999/sep/05elect.htm", "rediff", "1999-09-05"),
    ("http://www.rediff.com/news/1999/sep/10elect.htm", "rediff", "1999-09-10"),
    ("http://www.rediff.com/news/1999/sep/15elect.htm", "rediff", "1999-09-15"),
    ("http://www.rediff.com/news/1999/sep/20elect.htm", "rediff", "1999-09-20"),
    ("http://www.rediff.com/news/1999/sep/25elect.htm", "rediff", "1999-09-25"),
    ("http://www.rediff.com/news/1999/oct/05elect.htm", "rediff", "1999-10-05"),
    ("http://www.rediff.com/news/1999/oct/10elect.htm", "rediff", "1999-10-10"),
    # IC-814 hijacking - December 1999
    ("http://www.rediff.com/news/1999/dec/25hijack.htm", "rediff", "1999-12-25"),
    ("http://www.rediff.com/news/1999/dec/26hijack.htm", "rediff", "1999-12-26"),
    ("http://www.rediff.com/news/1999/dec/27hijack.htm", "rediff", "1999-12-27"),
    ("http://www.rediff.com/news/1999/dec/28hijack.htm", "rediff", "1999-12-28"),
    ("http://www.rediff.com/news/1999/dec/29hijack.htm", "rediff", "1999-12-29"),
    ("http://www.rediff.com/news/1999/dec/30hijack.htm", "rediff", "1999-12-30"),
    ("http://www.rediff.com/news/1999/dec/31hijack.htm", "rediff", "1999-12-31"),
    ("http://www.rediff.com/news/1999/dec/24hijack.htm", "rediff", "1999-12-24"),
    ("http://www.rediff.com/news/1999/dec/23hijack.htm", "rediff", "1999-12-23"),
    # Political events
    ("http://www.rediff.com/news/1999/feb/15bus.htm", "rediff", "1999-02-15"),
    ("http://www.rediff.com/news/1999/feb/20vajpayee.htm", "rediff", "1999-02-20"),
    ("http://www.rediff.com/news/1999/mar/10noconfidence.htm", "rediff", "1999-03-10"),
    ("http://www.rediff.com/news/1999/mar/15election.htm", "rediff", "1999-03-15"),
    ("http://www.rediff.com/news/1999/apr/05jaya.htm", "rediff", "1999-04-05"),
    ("http://www.rediff.com/news/1999/apr/10election.htm", "rediff", "1999-04-10"),
    ("http://www.rediff.com/news/1999/apr/15collapse.htm", "rediff", "1999-04-15"),
    ("http://www.rediff.com/news/1999/apr/20election.htm", "rediff", "1999-04-20"),
    ("http://www.rediff.com/news/1999/apr/25election.htm", "rediff", "1999-04-25"),
    ("http://www.rediff.com/news/1999/apr/30election.htm", "rediff", "1999-04-30"),
]

# Common wayback timestamps to try for 1999
TIMESTAMPS = [
    "19990508", "19991009", "19991010", "19991011", "19991012",
    "19991013", "19991111", "19991117", "19991118", "19991127",
    "19991128", "19991129", "19991201", "19991202", "19991203",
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


def try_fetch_with_timestamps(url, slug, fallback_date):
    """Try multiple timestamps to fetch a URL from Wayback."""
    global total_added

    for ts in TIMESTAMPS:
        wb_url = f"https://web.archive.org/web/{ts}/{url}"
        try:
            time.sleep(2)  # Shorter delay between attempts
            resp = session.get(wb_url, timeout=30, allow_redirects=True)
            if resp.status_code == 200 and len(resp.text) > 1000:
                # Check if we got actual content (not a redirect page)
                if "Wayback Machine" not in resp.text[:500] or "has been saved" in resp.text[:500]:
                    return process_response(resp.text, url, slug, fallback_date)
        except:
            continue

    return False


def process_response(html, orig_url, slug, fallback_date):
    """Process fetched HTML and enqueue article."""
    global total_added

    data = extract_article(html, orig_url)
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
        title = orig_url.split("/")[-1].replace(".htm", "").replace("_", " ").replace("-", " ").title()
    title = re.sub(r'\s*\|\s*(Wayback Machine|Internet Archive).*', '', title)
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
    logger.info(f"[{total_added}] Added: {title[:80]} | {pub_date}")
    return True


def main():
    global total_added
    logger.info("=" * 60)
    logger.info("Phase 4: Direct wayback fetches")
    logger.info("=" * 60)

    for url, slug, date in ARTICLES_TO_FETCH:
        if total_added >= 30:  # Limit per run
            break
        logger.info(f"Trying: {url}")
        try_fetch_with_timestamps(url, slug, fallback_date=date)

    logger.info(f"Phase 4 total: {total_added}")
    print(f"\nPhase 4 articles added: {total_added}")

if __name__ == "__main__":
    main()
