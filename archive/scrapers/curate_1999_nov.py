"""Curate November 1999 Rediff articles."""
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
logger = logging.getLogger("curate_1999_nov")

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
RATE = 5.0
SHARD_ID = 3
session = requests.Session()
session.headers.update(HEADERS)
total_added = 0

NOVEMBER_URLS = [
    ("https://web.archive.org/web/19991127075400/http://www.rediff.com:80/news/1999/nov/01inter.htm", "rediff", "1999-11-01"),
    ("https://web.archive.org/web/19991127092801/http://www.rediff.com:80/news/1999/nov/01keral.htm", "rediff", "1999-11-01"),
    ("https://web.archive.org/web/19991127105250/http://www.rediff.com:80/news/1999/nov/01mamta.htm", "rediff", "1999-11-01"),
    ("https://web.archive.org/web/19991127120946/http://www.rediff.com:80/news/1999/nov/01monu.htm", "rediff", "1999-11-01"),
    ("https://web.archive.org/web/19991127154342/http://www.rediff.com:80/news/1999/nov/01pak2.htm", "rediff", "1999-11-01"),
    ("https://web.archive.org/web/19991127170514/http://www.rediff.com:80/news/1999/nov/01pope.htm", "rediff", "1999-11-01"),
    ("https://web.archive.org/web/19991127184853/http://www.rediff.com:80/news/1999/nov/01storm1.htm", "rediff", "1999-11-01"),
    ("https://web.archive.org/web/19991127200001/http://www.rediff.com:80/news/1999/nov/01storm2.htm", "rediff", "1999-11-01"),
    ("https://web.archive.org/web/19991127211749/http://www.rediff.com:80/news/1999/nov/01storm3.htm", "rediff", "1999-11-01"),
    ("https://web.archive.org/web/19991127224750/http://www.rediff.com:80/news/1999/nov/01storm4.htm", "rediff", "1999-11-01"),
    ("https://web.archive.org/web/19991128014722/http://www.rediff.com:80/news/1999/nov/01us2.htm", "rediff", "1999-11-01"),
    ("https://web.archive.org/web/19991128033711/http://www.rediff.com:80/news/1999/nov/01varsha.htm", "rediff", "1999-11-01"),
    ("https://web.archive.org/web/19991128053756/http://www.rediff.com:80/news/1999/nov/01vhp.htm", "rediff", "1999-11-01"),
    ("https://web.archive.org/web/19991128101755/http://www.rediff.com:80/news/1999/nov/02nuke.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991128112838/http://www.rediff.com:80/news/1999/nov/02oris.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991128125838/http://www.rediff.com:80/news/1999/nov/02pak.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991128141932/http://www.rediff.com:80/news/1999/nov/02pak1.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991128154708/http://www.rediff.com:80/news/1999/nov/02poll.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991128171003/http://www.rediff.com:80/news/1999/nov/02pope.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991128191944/http://www.rediff.com:80/news/1999/nov/02pope1.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991128204421/http://www.rediff.com:80/news/1999/nov/02russia.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991128220607/http://www.rediff.com:80/news/1999/nov/02sonia.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991128232831/http://www.rediff.com:80/news/1999/nov/02soroor.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991129004948/http://www.rediff.com:80/news/1999/nov/02storm.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991129021457/http://www.rediff.com:80/news/1999/nov/02storm2.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991129033823/http://www.rediff.com:80/news/1999/nov/02tas.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991129050324/http://www.rediff.com:80/news/1999/nov/02ulfa.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991127074715/http://www.rediff.com:80/news/1999/nov/02un.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991127110006/http://www.rediff.com:80/news/1999/nov/02us.htm", "rediff", "1999-11-02"),
    ("https://web.archive.org/web/19991127122445/http://www.rediff.com:80/news/1999/nov/02us1.htm", "rediff", "1999-11-02"),
]


def extract_article(html, url):
    try:
        from trafilatura import extract as te
        body = te(html, include_comments=False, include_tables=True, url=url)
        if body and len(body) >= 100:
            from trafilatura.metadata import extract_metadata
            meta = extract_metadata(html, default_url=url)
            return {"body": body, "title": meta.title if meta else "", "author": meta.author if meta else "", "date": meta.date if meta else ""}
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
        logger.debug(f"Body too short")
        return False

    pub_date = data.get("date") or fallback_date or "1999-11-01"
    if len(pub_date) == 4:
        pub_date = "1999-11-01"
    elif len(pub_date) == 7:
        pub_date += "-01"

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
    logger.info("Fetching November 1999 articles...")

    for wb_url, slug, date in NOVEMBER_URLS:
        fetch_and_enqueue(wb_url, slug, fallback_date=date)

    logger.info(f"November total: {total_added}")
    print(f"\nNovember articles added: {total_added}")

if __name__ == "__main__":
    main()
