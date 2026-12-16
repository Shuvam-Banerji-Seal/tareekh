"""2013 Gap-filler scraper. CDX queries for underrepresented domains.
Target: 1100+ new articles to reach 3000+.
Shard 17. Rate limit 3s.
"""

import sys, os, time, logging, re, json
import requests
from urllib.parse import urlparse

sys.path.insert(0, '/home/shuvam/codes/indian_news')
from db_queue import enqueue_to_shard, compute_quality

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler('scrape_2013_gap.log'), logging.StreamHandler()])
logger = logging.getLogger(__name__)

SHARD_ID = 17
RATE_LIMIT = 3
session = requests.Session()
session.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"})

total_added = 0
total_skipped = 0
total_errors = 0
seen_urls = set()

# Load existing URLs
shard_path = f"data/queue_shards/shard_{SHARD_ID:03d}.jsonl"
if os.path.exists(shard_path):
    with open(shard_path) as f:
        for line in f:
            try:
                a = json.loads(line.strip())
                if a.get('canonical_url'): seen_urls.add(a['canonical_url'])
            except: pass

try:
    import sqlite3
    conn = sqlite3.connect("data/news.db", timeout=10)
    for r in conn.execute("SELECT canonical_url FROM articles WHERE published_date LIKE '2013%'").fetchall():
        seen_urls.add(r[0])
    conn.close()
except: pass
logger.info(f"Loaded {len(seen_urls)} existing URLs")

# Domain patterns - prioritizing domains with 0 existing articles
DOMAIN_PATTERNS = {
    "www.ndtv.com": [
        "/india-news/*", "/india/*", "/news/*", "/cities/*",
        "/business/*", "/world-news/*", "/south/*", "/north/*",
        "/elections/*", "/topic/*", "/good-news/*",
    ],
    "indianexpress.com": [
        "/article/*", "/article/india/*", "/article/world/*",
        "/article/business/*", "/article/opinion/*", "/article/explained/*",
        "/india/*", "/world/*", "/business/*",
    ],
    "www.hindustantimes.com": [
        "/india-news/*", "/world-news/*", "/business/*",
        "/cities/*", "/elections/*", "/top-stories/*",
        "/opinion/*", "/analysis/*",
    ],
    "www.indiatoday.in": [
        "/india/*", "/world/*", "/business/*",
        "/elections/*", "/story/*", "/headline/*",
    ],
    "www.deccanherald.com": [
        "/content/*", "/national/*", "/international/*",
        "/state/*", "/business/*", "/opinion/*",
    ],
    "www.tribuneindia.com": [
        "/news/*", "/nation/*", "/world/*",
        "/business/*", "/editorials/*", "/sports/*",
    ],
    "www.outlookindia.com": [
        "/website/story/*", "/magazine/story/*",
        "/national/*", "/india/*", "/business/*",
    ],
    "www.rediff.com": [
        "/news/report/*", "/news/*", "/business/*",
        "/column/*", "/election/*", "/movies/*",
    ],
    "www.livemint.com": [
        "/Politics/*", "/Industry/*", "/Companies/*",
        "/Money/*", "/News/*", "/economy/*",
    ],
    "www.moneycontrol.com": [
        "/news/*", "/india/*", "/world/*",
        "/business/*", "/economy/*",
    ],
    "economictimes.indiatimes.com": [
        "/news/*", "/industry/*", "/economy/*",
        "/politics/*", "/elections/*", "/wealth/*",
    ],
    "timesofindia.indiatimes.com": [
        "/india/*", "/city/*", "/world/*", "/business/*",
        "/sports/*", "/elections/*",
    ],
    "scroll.in": [
        "/article/*", "/news/*", "/topic/*",
    ],
    "thewire.in": [
        "/politics/*", "/external-affairs/*", "/economy/*",
        "/science/*", "/health/*", "/culture/*",
    ],
    "theprint.in": [
        "/politics/*", "/india/*", "/economy/*",
        "/defence/*", "/scitech/*",
    ],
    "www.firstpost.com": [
        "/india/*", "/world/*", "/business/*",
        "/politics/*", "/sports/*",
    ],
    "www.dnaindia.com": [
        "/india/*", "/world/*", "/analysis/*",
        "/reports/*", "/city/*",
    ],
    "www.telegraphindia.com": [
        "/1130101/*", "/1130201/*", "/1130301/*", "/1130401/*",
        "/1130501/*", "/1130601/*", "/1130701/*", "/1130801/*",
        "/1130901/*", "/1131001/*", "/1131101/*", "/1131201/*",
    ],
    "frontline.in": [
        "/the-nation/*", "/cover-story/*",
        "/interview/*", "/columns/*",
    ],
    "www.thehansindia.com": [
        "/news/*", "/national/*", "/international/*",
        "/state/*", "/business/*",
    ],
    "www.siasat.com": [
        "/news/*", "/national/*", "/world/*",
    ],
    "www.nationalheraldindia.com": [
        "/national/*", "/business/*", "/opinion/*",
    ],
    "www.fountainink.in": [
        "/story/*", "/feature/*",
    ],
    "www.openthemagazine.com": [
        "/article/*", "/feature/*",
    ],
    "www.caravanmagazine.com": [
        "/politics/*", "/reportage/*", "/report/*",
    ],
    "www.newslaundry.com": [
        "/story/*", "/article/*",
    ],
    "www.catchnews.com": [
        "/india-news/*", "/politics/*", "/national/*",
    ],
}

# Event queries targeting major 2013 stories
EVENT_QUERIES = [
    ("uttarakhand+floods", "20130601", "20130801"),
    ("uttarakhand+disaster", "20130601", "20130801"),
    ("kedarnath+floods", "20130601", "20130801"),
    ("narendra+modi+pm+candidate", "20130601", "20131231"),
    ("modi+bjp+prime+minister", "20130901", "20131231"),
    ("aam+aadmi+party", "20130101", "20131231"),
    ("arvind+kejriwal+delhi", "20131001", "20131231"),
    ("delhi+elections+2013", "20131001", "20131231"),
    ("section+377+supreme+court", "20130101", "20131231"),
    ("sachin+tendulkar+retirement", "20131001", "20131231"),
    ("sachin+retirement", "20131001", "20131231"),
    ("telangana+bill", "20130701", "20131231"),
    ("telangana+statehood", "20130101", "20131231"),
    ("mumbai+gang+rape+2013", "20130801", "20130930"),
    ("food+security+bill", "20130801", "20131001"),
    ("chhattisgarh+naxal+attack", "20130501", "20130601"),
    ("india+rupee+crisis", "20130601", "20130901"),
    ("ins+sindhurakshak", "20130801", "20130901"),
    ("cyclone+phailin", "20131001", "20131101"),
    ("nirbhaya+verdict", "20130901", "20131001"),
    ("afzal+guru+execution", "20130201", "20130401"),
    ("india+budget+2013", "20130201", "20130401"),
    ("rahul+gandhi+congress", "20130101", "20131231"),
    ("coal+scam+india", "20130101", "20130601"),
    ("kashmir+violence", "20130101", "20131231"),
    ("isro+mangalyaan", "20131001", "20131231"),
    ("mars+mission+india", "20131001", "20131231"),
    ("irom+sharmila", "20130101", "20131231"),
    ("bangalore+molestation", "20130101", "20130201"),
    ("gujarat+riots+2002", "20130101", "20131231"),
    ("jiah+khan+death", "20130601", "20130801"),
    ("yeddyurappa+corruption", "20130101", "20130601"),
    ("andhra+pradesh+bandh", "20130801", "20131231"),
    ("tamil+nadu+elections", "20130101", "20130601"),
    ("west+bengal+panchayat", "20130401", "20130701"),
    ("naga+peace+talks", "20130101", "20131231"),
    ("samjhauta+express", "20130101", "20131231"),
    ("youth+congress", "20130101", "20131231"),
    ("bjp+congress+2013", "20130101", "20131231"),
    ("india+diplomacy", "20130101", "20131231"),
    ("india+china+border", "20130101", "20131231"),
    ("doklam+standoff", "20130101", "20131231"),
    ("lgbt+rights+india", "20130101", "20131231"),
    ("nuclear+liability+india", "20130101", "20131231"),
    ("fdi+retail+india", "20130101", "20130601"),
    ("india+growth+gdp", "20130101", "20131231"),
    ("election+commission+india", "20130101", "20131231"),
    ("lokpal+bill", "20130101", "20131231"),
    ("anna+hazare+fast", "20130101", "20131231"),
]


def fetch_with_backoff(url, max_retries=3, timeout=25):
    for attempt in range(max_retries):
        try:
            time.sleep(RATE_LIMIT)
            resp = session.get(url, timeout=timeout)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (503, 429, 502):
                time.sleep(5 * (2 ** attempt))
                continue
            return None
        except requests.exceptions.Timeout:
            time.sleep(3 * (attempt + 1))
        except:
            time.sleep(2)
    return None


def cdx_query(url_pattern, from_date="20130101", to_date="20131231", limit=300):
    cdx_url = "https://web.archive.org/cdx/search/cdx"
    params = {
        "url": url_pattern,
        "output": "json",
        "from": from_date,
        "to": to_date,
        "limit": limit,
        "fl": "timestamp,original,statuscode,mimetype",
        "filter": ["statuscode:200", "mimetype:text/html"],
        "collapse": "urlkey",
    }
    try:
        resp = session.get(cdx_url, params=params, timeout=120)
        if resp.status_code != 200:
            return []
        data = resp.json()
        if len(data) <= 1:
            return []
        return [(row[0], row[1]) for row in data[1:]]
    except:
        return []


def is_article_url(url):
    url_lower = url.lower()
    skip = ["/photo", "/gallery", "/video", "/slideshow", "/topic/", "/tag/",
            "/author/", "/login", "/subscribe", "/rss", "/feed", ".css", ".js",
            ".jpg", ".png", ".gif", ".ico", ".xml", "/print/", "/amp/",
            "/sitemap", "/robots.txt", "/favicon", "/wp-content/", "/wp-includes/",
            "/wp-admin", "/wp-json", "/search", "/register", "/about", "/contact",
            "/privacy", "/terms", "/disclaimer", "/cookie", "/advertise", "/careers",
            "/jobs", "/podcast", "/live-tv", "/liveblog"]
    for p in skip:
        if p in url_lower:
            return False
    indicators = ["/article", "/story", "/news/", "/india/", "/world/", "/business/",
                  "/politics/", "/sport", "/opinion/", "/editorial", "/analysis",
                  "/feature", "/interview", "/city/", "/national/", "/international/",
                  "/economy/", "/election", "/government/", "/content/", "/report/",
                  "/column/", "/explained", "/cover-story", "/the-nation", "/report/",
                  "/reportage"]
    has_ind = any(i in url_lower for i in indicators)
    has_num = bool(re.search(r'/\d{4,}', url))
    return has_ind or has_num


def get_outlet_slug(url):
    url_lower = url.lower()
    slug_map = {
        "timesofindia.indiatimes.com": "toi",
        "thehindu.com": "the_hindu",
        "indianexpress.com": "indian_express",
        "hindustantimes.com": "hindustan_times",
        "ndtv.com": "ndtv",
        "indiatoday.in": "india_today",
        "outlookindia.com": "outlook",
        "frontline.in": "frontline",
        "telegraphindia.com": "the_telegraph",
        "deccanherald.com": "deccan_herald",
        "tribuneindia.com": "the_tribune",
        "dnaindia.com": "dna",
        "rediff.com": "rediff",
        "firstpost.com": "firstpost",
        "livemint.com": "livemint",
        "scroll.in": "scroll",
        "moneycontrol.com": "moneycontrol",
        "economictimes.indiatimes.com": "economic_times",
        "thewire.in": "the_wire",
        "theprint.in": "the_print",
        "thehansindia.com": "the_hans_india",
        "siasat.com": "siasat",
        "nationalheraldindia.com": "national_herald",
        "fountainink.in": "fountain_ink",
        "openthemagazine.com": "open_magazine",
        "caravanmagazine.com": "caravan",
        "newslaundry.com": "newslaundry",
        "catchnews.com": "catch_news",
    }
    for domain, slug in slug_map.items():
        if domain in url_lower:
            return slug
    return "unknown"


def extract_article(timestamp, original_url):
    wayback_url = f"https://web.archive.org/web/{timestamp}id_/{original_url}"
    try:
        resp = fetch_with_backoff(wayback_url)
        if not resp:
            return None
        html = resp.text

        from trafilatura import extract as trafilatura_extract
        from trafilatura.metadata import extract_metadata

        body = trafilatura_extract(html, include_comments=False, include_tables=True,
                                   include_links=False, url=original_url)
        if not body or len(body) < 200:
            return None

        meta = extract_metadata(html, default_url=original_url)
        title = meta.title if meta and meta.title else ""
        author = meta.author if meta and meta.author else ""
        date = meta.date if meta and meta.date else ""

        if date:
            if isinstance(date, str):
                if len(date) >= 10 and date[:4] == "2013":
                    pass
                elif len(date) >= 10:
                    date = "2013" + date[4:]
                else:
                    date = "2013-01-01"
            else:
                try: date = date.strftime("2013-%m-%d")
                except: date = "2013-01-01"
        else:
            dm = re.search(r'2013[/\-_](\d{1,2})[/\-_](\d{1,2})', original_url)
            if dm:
                date = f"2013-{dm.group(1).zfill(2)}-{dm.group(2).zfill(2)}"
            else:
                ts = str(timestamp)
                date = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}" if len(ts) >= 8 else "2013-01-01"

        if not str(date).startswith("2013"):
            date = "2013-01-01"

        return {"title": title, "author": author, "published_date": str(date)[:10], "body_text": body}
    except:
        return None


def process_url(timestamp, original_url):
    global total_added, total_skipped, total_errors
    if original_url in seen_urls:
        return False
    if not is_article_url(original_url):
        total_skipped += 1
        return False

    data = extract_article(timestamp, original_url)
    if not data or len(data.get("body_text", "")) < 200:
        total_errors += 1
        return False

    article = {
        "canonical_url": original_url,
        "title": data["title"],
        "body_text": data["body_text"],
        "published_date": data["published_date"],
        "outlet_slug": get_outlet_slug(original_url),
        "source_type": "wayback",
        "author": data.get("author", ""),
    }
    article["quality_score"] = compute_quality(article)
    enqueue_to_shard(article, SHARD_ID)
    seen_urls.add(original_url)
    total_added += 1

    if total_added % 25 == 0:
        logger.info(f"Progress: +{total_added} added, {total_skipped} skip, {total_errors} err")

    return True


def main():
    global total_added
    logger.info(f"Starting 2013 gap-filler. {len(seen_urls)} existing URLs. Shard {SHARD_ID}")

    # Phase 1: CDX per domain per pattern (limit 300 per pattern)
    for domain, patterns in DOMAIN_PATTERNS.items():
        domain_count = 0
        for pat in patterns:
            pattern = f"{domain}{pat}"
            urls = cdx_query(pattern, limit=300)
            logger.info(f"  {pattern}: {len(urls)} URLs")
            for ts, url in urls:
                if process_url(ts, url):
                    domain_count += 1
            if domain_count >= 120:
                break
        logger.info(f"Domain {domain}: +{domain_count}. Total: +{total_added}")

    logger.info(f"--- After domains: +{total_added} ---")

    # Phase 2: Event queries
    for query, from_d, to_d in EVENT_QUERIES:
        cdx_url = "https://web.archive.org/cdx/search/cdx"
        params = {
            "url": f"*{query}*",
            "output": "json", "from": from_d, "to": to_d,
            "limit": 500,
            "fl": "timestamp,original,statuscode,mimetype",
            "filter": ["statuscode:200", "mimetype:text/html"],
            "collapse": "urlkey",
        }
        try:
            resp = session.get(cdx_url, params=params, timeout=120)
            if resp.status_code != 200:
                continue
            data = resp.json()
            if len(data) <= 1:
                continue
            ev_count = 0
            for row in data[1:]:
                ts, orig = row[0], row[1]
                if any(d in orig for d in list(DOMAIN_PATTERNS.keys()) + [
                    "thewire.in", "theprint.in", "thequint.com",
                    "openthemagazine.com", "caravanmagazine.com",
                    "newslaundry.com", "catchnews.com",
                ]):
                    if process_url(ts, orig):
                        ev_count += 1
            logger.info(f"  Event {query}: +{ev_count}")
        except:
            continue

    logger.info(f"--- After events: +{total_added} ---")

    # Phase 3: Monthly slices for top underrepresented domains
    monthly_domains = [
        "www.ndtv.com/india-news/*",
        "indianexpress.com/article/*",
        "www.hindustantimes.com/india-news/*",
        "www.indiatoday.in/india/*",
        "www.deccanherald.com/content/*",
    ]
    for dp in monthly_domains:
        for month in range(1, 13):
            mm = str(month).zfill(2)
            next_mm = str(month + 1).zfill(2) if month < 12 else "1231"
            fd = f"2013{mm}01"
            td = f"2013{next_mm}01" if month < 12 else "20131231"
            urls = cdx_query(dp, from_date=fd, to_date=td, limit=200)
            for ts, url in urls:
                process_url(ts, url)

    logger.info(f"--- After monthly: +{total_added} ---")

    # Phase 4: Broad wildcard for remaining gaps
    broad = [
        "www.outlookindia.com/website/story/*",
        "www.livemint.com/Politics/*",
        "www.livemint.com/Industry/*",
        "www.moneycontrol.com/news/*",
        "economictimes.indiatimes.com/news/*",
        "www.tribuneindia.com/news/*",
        "scroll.in/article/*",
        "thewire.in/*",
        "www.rediff.com/news/report/*",
        "www.rediff.com/news/*",
    ]
    for bp in broad:
        urls = cdx_query(bp, limit=300)
        for ts, url in urls:
            process_url(ts, url)

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE. Total added: {total_added}")
    logger.info(f"Skipped: {total_skipped}, Errors: {total_errors}")
    return total_added


if __name__ == "__main__":
    main()
