"""2013 supplementary - fill remaining domain gaps."""
import sys, os, time, re, json, requests
sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard, compute_quality
import sqlite3, logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

SHARD_ID = 17
RATE_LIMIT = 3
session = requests.Session()
session.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"})

total_added = 0
seen_urls = set()

# Load existing
conn = sqlite3.connect("data/news.db", timeout=10)
for r in conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2013%'").fetchall():
    seen_urls.add(r[0])
conn.close()
shard_path = f"data/queue_shards/shard_{SHARD_ID:03d}.jsonl"
if os.path.exists(shard_path):
    with open(shard_path) as f:
        for line in f:
            try:
                a = json.loads(line.strip())
                if a.get('canonical_url'): seen_urls.add(a['canonical_url'])
            except: pass
logger.info(f"Existing URLs: {len(seen_urls)}")

# Domains with 0 coverage - use more aggressive URL patterns
GAP_DOMAINS = {
    "indianexpress.com": [
        "indianexpress.com/*",
    ],
    "www.indiatoday.in": [
        "indiatoday.in/*",
    ],
    "www.outlookindia.com": [
        "outlookindia.com/*",
    ],
    "www.tribuneindia.com": [
        "tribuneindia.com/*",
    ],
    "economictimes.indiatimes.com": [
        "economictimes.indiatimes.com/*",
    ],
    "www.moneycontrol.com": [
        "moneycontrol.com/*",
    ],
    "scroll.in": [
        "scroll.in/*",
    ],
    "thewire.in": [
        "thewire.in/*",
    ],
    "theprint.in": [
        "theprint.in/*",
    ],
    "www.firstpost.com": [
        "firstpost.com/*",
    ],
    "www.dnaindia.com": [
        "dnaindia.com/*",
    ],
    "www.telegraphindia.com": [
        "telegraphindia.com/*",
    ],
    "www.catchnews.com": [
        "catchnews.com/*",
    ],
    "www.newslaundry.com": [
        "newslaundry.com/*",
    ],
    "frontline.in": [
        "frontline.in/*",
    ],
}

def fetch_backoff(url, retries=3, timeout=25):
    for i in range(retries):
        try:
            time.sleep(RATE_LIMIT)
            r = session.get(url, timeout=timeout)
            if r.status_code == 200: return r
            if r.status_code in (503,429,502): time.sleep(5*(2**i)); continue
            return None
        except: time.sleep(3)
    return None

def cdx_query(pattern, fd="20130101", td="20131231", limit=300):
    try:
        r = session.get("https://web.archive.org/cdx/search/cdx", params={
            "url": pattern, "output": "json", "from": fd, "to": td,
            "limit": limit, "fl": "timestamp,original,statuscode,mimetype",
            "filter": ["statuscode:200","mimetype:text/html"], "collapse": "urlkey"
        }, timeout=120)
        if r.status_code != 200: return []
        d = r.json()
        return [(row[0],row[1]) for row in d[1:]] if len(d)>1 else []
    except: return []

def is_article(url):
    u = url.lower()
    skip = ["/photo","/gallery","/video","/slideshow","/topic/","/tag/","/author/",
            "/login","/subscribe","/rss","/feed",".css",".js",".jpg",".png",".gif",
            ".ico",".xml","/print/","/amp/","/sitemap","/robots","/favicon",
            "/wp-content","/wp-includes","/wp-admin","/wp-json","/search","/register",
            "/about","/contact","/privacy","/terms","/cookie","/advertise","/careers",
            "/jobs","/podcast","/live-tv","/liveblog"]
    for p in skip:
        if p in u: return False
    arts = ["/article","/story","/news/","/india/","/world/","/business/","/politics/",
            "/sport","/opinion/","/editorial","/analysis","/feature","/interview",
            "/city/","/national/","/international/","/economy/","/election","/content/",
            "/report/","/column/","/explained","/cover-story","/the-nation","/reportage"]
    return any(a in u for a in arts) or bool(re.search(r'/\d{4,}', url))

def slug(url):
    u = url.lower()
    m = {"timesofindia.indiatimes.com":"toi","thehindu.com":"the_hindu","indianexpress.com":"indian_express",
         "hindustantimes.com":"hindustan_times","ndtv.com":"ndtv","indiatoday.in":"india_today",
         "outlookindia.com":"outlook","frontline.in":"frontline","telegraphindia.com":"the_telegraph",
         "deccanherald.com":"deccan_herald","tribuneindia.com":"the_tribune","dnaindia.com":"dna",
         "rediff.com":"rediff","firstpost.com":"firstpost","livemint.com":"livemint","scroll.in":"scroll",
         "moneycontrol.com":"moneycontrol","economictimes.indiatimes.com":"economic_times",
         "thewire.in":"the_wire","theprint.in":"the_print","catchnews.com":"catch_news",
         "newslaundry.com":"newslaundry"}
    for d,s in m.items():
        if d in u: return s
    return "unknown"

def extract(ts, url):
    wb = f"https://web.archive.org/web/{ts}id_/{url}"
    try:
        r = fetch_backoff(wb)
        if not r: return None
        from trafilatura import extract as te
        from trafilatura.metadata import extract_metadata
        body = te(r.text, include_comments=False, include_tables=True, include_links=False, url=url)
        if not body or len(body)<200: return None
        meta = extract_metadata(r.text, default_url=url)
        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        date = meta.date if meta and meta.date else ""
        if date:
            if isinstance(date,str):
                if len(date)>=10 and date[:4]=="2013": pass
                elif len(date)>=10: date="2013"+date[4:]
                else: date="2013-01-01"
            else:
                try: date=date.strftime("2013-%m-%d")
                except: date="2013-01-01"
        else:
            dm=re.search(r'2013[/\-_](\d{1,2})[/\-_](\d{1,2})',url)
            if dm: date=f"2013-{dm.group(1).zfill(2)}-{dm.group(2).zfill(2)}"
            else:
                t=str(ts)
                date=f"{t[:4]}-{t[4:6]}-{t[6:8]}" if len(t)>=8 else "2013-01-01"
        if not str(date).startswith("2013"): date="2013-01-01"
        return {"title":title,"author":author,"published_date":str(date)[:10],"body_text":body}
    except: return None

def process(ts, url):
    global total_added
    if url in seen_urls or not is_article(url): return False
    d = extract(ts, url)
    if not d or len(d.get("body_text",""))<200: return False
    a = {"canonical_url":url,"title":d["title"],"body_text":d["body_text"],
         "published_date":d["published_date"],"outlet_slug":slug(url),
         "source_type":"wayback","author":d.get("author","")}
    a["quality_score"] = compute_quality(a)
    enqueue_to_shard(a, SHARD_ID)
    seen_urls.add(url)
    total_added += 1
    if total_added % 25 == 0:
        logger.info(f"+{total_added} added")
    return True

def main():
    global total_added
    logger.info(f"Supplementary 2013. {len(seen_urls)} existing")

    # Broad CDX queries for gap domains
    for domain, patterns in GAP_DOMAINS.items():
        dc = 0
        for pat in patterns:
            urls = cdx_query(pat, limit=300)
            logger.info(f"  {pat}: {len(urls)} URLs")
            for ts, url in urls:
                if process(ts, url): dc += 1
            if dc >= 100: break
        logger.info(f"Domain {domain}: +{dc}. Total: +{total_added}")

    # Event queries
    events = [
        ("uttarakhand+floods","20130601","20130801"),
        ("narendra+modi+pm+candidate","20130601","20131231"),
        ("aam+aadmi+party","20130101","20131231"),
        ("delhi+elections+2013","20131001","20131231"),
        ("section+377+supreme+court","20130101","20131231"),
        ("sachin+tendulkar+retirement","20131001","20131231"),
        ("telangana+bill","20130701","20131231"),
        ("cyclone+phailin","20131001","20131101"),
        ("nirbhaya+verdict","20130901","20131001"),
        ("isro+mangalyaan","20131001","20131231"),
        ("food+security+bill","20130801","20131001"),
        ("india+rupee+crisis","20130601","20130901"),
    ]
    for q,fd,td in events:
        try:
            r = session.get("https://web.archive.org/cdx/search/cdx", params={
                "url":f"*{q}*","output":"json","from":fd,"to":td,"limit":300,
                "fl":"timestamp,original,statuscode,mimetype",
                "filter":["statuscode:200","mimetype:text/html"],"collapse":"urlkey"
            }, timeout=120)
            if r.status_code!=200: continue
            d = r.json()
            if len(d)<=1: continue
            ec = 0
            for row in d[1:]:
                if process(row[0],row[1]): ec += 1
            logger.info(f"  Event {q}: +{ec}")
        except: continue

    logger.info(f"\nDONE. Total added: +{total_added}")

if __name__=="__main__":
    main()
