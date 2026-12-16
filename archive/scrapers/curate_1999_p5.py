"""Curate 1999 articles - Phase 5: Outlook India and more Rediff."""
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
logger = logging.getLogger("curate_1999_p5")

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
RATE = 5.0
SHARD_ID = 3
session = requests.Session()
session.headers.update(HEADERS)
total_added = 0

# Outlook India articles from CDX
OUTLOOK_URLS = [
    ("https://web.archive.org/web/19991128161746/http://www.outlookindia.com:80/19991108/affairsrl9.htm", "outlook", "1999-11-08"),
    ("https://web.archive.org/web/19991128173712/http://www.outlookindia.com:80/19991108/businessrl3.htm", "outlook", "1999-11-08"),
    ("https://web.archive.org/web/19991128184141/http://www.outlookindia.com:80/19991115/cinema2.htm", "outlook", "1999-11-15"),
    ("https://web.archive.org/web/19991128203350/http://www.outlookindia.com:80/19991115/family.htm", "outlook", "1999-11-15"),
    ("https://web.archive.org/web/19991128215449/http://www.outlookindia.com:80/19991115/great2.htm", "outlook", "1999-11-15"),
    ("https://web.archive.org/web/19991128232155/http://www.outlookindia.com:80/19991115/great3.htm", "outlook", "1999-11-15"),
    ("https://web.archive.org/web/19991129011308/http://www.outlookindia.com:80/19991115/great4.htm", "outlook", "1999-11-15"),
    ("https://web.archive.org/web/19991129020359/http://www.outlookindia.com:80/19991115/great5.htm", "outlook", "1999-11-15"),
    ("https://web.archive.org/web/19991129034045/http://www.outlookindia.com:80/19991115/letter.htm", "outlook", "1999-11-15"),
    ("https://web.archive.org/web/19991127074502/http://www.outlookindia.com:80/19991115/orissa1.htm", "outlook", "1999-11-15"),
    ("https://web.archive.org/web/19991127091056/http://www.outlookindia.com:80/19991115/photo2.htm", "outlook", "1999-11-15"),
]

# Rediff election articles with known timestamps from CDX
REDIFF_ELECTION_URLS = [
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


def fetch_and_enqueue(wb_url, slug, fallback_date=None):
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

    orig_url = re.sub(r'https://web\.archive\.org/web/\d+/', '', wb_url)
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
    logger.info("Phase 5: Outlook India + Rediff elections")
    logger.info("=" * 60)

    # Outlook India
    for wb_url, slug, date in OUTLOOK_URLS:
        fetch_and_enqueue(wb_url, slug, fallback_date=date)

    logger.info(f"After Outlook: {total_added}")

    # Rediff elections
    for wb_url, slug, date in REDIFF_ELECTION_URLS:
        fetch_and_enqueue(wb_url, slug, fallback_date=date)

    logger.info(f"Phase 5 total: {total_added}")
    print(f"\nPhase 5 articles added: {total_added}")

if __name__ == "__main__":
    main()
