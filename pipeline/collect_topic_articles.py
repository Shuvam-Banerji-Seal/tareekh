"""Collect complete articles for tracked events, Indian and international.

Two discovery paths:
  * GDELT DOC 2.0 for coverage from 2017 on, which reaches foreign outlets and so
    is how the "how is India seen from outside" topics get filled;
  * the WordPress REST API on outlets that expose it, which returns exact
    publication dates and reaches back further than GDELT.

Discovered URLs are fetched and parsed with trafilatura, so each stored article
has real body text, title, author and date rather than a stub. Outlets that are
new to the database are created, tagged with the country they publish from, so
domestic and foreign coverage can be told apart.
"""

import argparse
import collections
import datetime
import hashlib
import json
import logging
import queue
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import trafilatura

from topics_catalog import TOPICS

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler("collect_topics.log"), logging.StreamHandler()],
)
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
from pacing import UA  # noqa: E402  (the crawler names itself; see pacing.py)
GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_MIN_INTERVAL = 6.0
MIN_BODY_CHARS = 400

# Domains we expect to meet, so new outlets get a sensible country and type.
FOREIGN_DOMAINS = {
    "bbc.com": ("BBC", "GB"), "bbc.co.uk": ("BBC", "GB"),
    "theguardian.com": ("The Guardian", "GB"), "reuters.com": ("Reuters", "GB"),
    "nytimes.com": ("The New York Times", "US"), "washingtonpost.com": ("The Washington Post", "US"),
    "aljazeera.com": ("Al Jazeera", "QA"), "dw.com": ("Deutsche Welle", "DE"),
    "france24.com": ("France 24", "FR"), "apnews.com": ("Associated Press", "US"),
    "cnn.com": ("CNN", "US"), "time.com": ("TIME", "US"),
    "economist.com": ("The Economist", "GB"), "ft.com": ("Financial Times", "GB"),
    "scmp.com": ("South China Morning Post", "HK"), "dawn.com": ("Dawn", "PK"),
    "nikkei.com": ("Nikkei Asia", "JP"), "abc.net.au": ("ABC News Australia", "AU"),
    "cbc.ca": ("CBC", "CA"), "globalnews.ca": ("Global News", "CA"),
    "npr.org": ("NPR", "US"), "bloomberg.com": ("Bloomberg", "US"),
    "wsj.com": ("The Wall Street Journal", "US"), "thediplomat.com": ("The Diplomat", "US"),
    "foreignpolicy.com": ("Foreign Policy", "US"), "newsweek.com": ("Newsweek", "US"),
    "independent.co.uk": ("The Independent", "GB"), "telegraph.co.uk": ("The Telegraph UK", "GB"),
    "nbcnews.com": ("NBC News", "US"), "cbsnews.com": ("CBS News", "US"),
    "arabnews.com": ("Arab News", "SA"), "gulfnews.com": ("Gulf News", "AE"),
    "straitstimes.com": ("The Straits Times", "SG"), "channelnewsasia.com": ("CNA", "SG"),
    "rfi.fr": ("RFI", "FR"), "euronews.com": ("Euronews", "FR"),
    "thestar.com": ("Toronto Star", "CA"), "voanews.com": ("Voice of America", "US"),
}

# Outlets whose WordPress REST API answers search queries. Deliberately spans the
# spectrum (OpIndia and Siasat cover communal stories from opposite directions),
# so a topic does not end up represented by only one editorial view.
WP_OUTLETS = ["theprint.in", "altnews.in", "opindia.com", "siasat.com", "tribuneindia.com"]

# Outlets with slug-bearing URLs, where the Wayback index can be filtered by
# keyword directly. Numeric-URL outlets (BBC, older Indian sites) are no use here.
CDX_PREFIXES = [
    # Indian
    "scroll.in/article", "thewire.in", "thequint.com", "thenewsminute.com",
    "thehindu.com/news", "indianexpress.com/article", "newslaundry.com",
    "caravanmagazine.in", "deccanherald.com/india", "telegraphindia.com/india",
    "outlookindia.com", "sabrangindia.in", "maktoobmedia.com", "twocircles.net",
    "clarionindia.net", "article-14.com", "thecitizen.in", "countercurrents.org",
    "indiatoday.in/india", "ndtv.com/india-news", "news18.com/news/india",
    "firstpost.com/india", "livemint.com/news", "hindustantimes.com/india-news",
    # International: how India is reported from outside
    "aljazeera.com/news", "reuters.com/world/india", "dw.com/en",
    "france24.com/en", "scmp.com/news", "dawn.com/news", "thediplomat.com",
    "foreignpolicy.com", "apnews.com/article", "npr.org/sections",
    "cbc.ca/news", "globalnews.ca/news", "abc.net.au/news",
    "straitstimes.com/asia", "channelnewsasia.com/news", "voanews.com",
    "euronews.com", "independent.co.uk/news/world/asia", "time.com",
    "newsweek.com", "arabnews.com", "gulfnews.com", "middleeasteye.net",
]


def norm_url(url):
    """Drop tracking noise so the same article is not stored twice."""
    try:
        p = urllib.parse.urlsplit(url)
    except ValueError:
        return url
    query = urllib.parse.urlencode(
        [(k, v) for k, v in urllib.parse.parse_qsl(p.query)
         if not k.lower().startswith(("utm_", "fbclid", "gclid"))]
    )
    path = p.path.rstrip("/") or "/"
    return urllib.parse.urlunsplit((p.scheme or "https", p.netloc.lower(), path, query, ""))


def domain_of(url):
    host = urllib.parse.urlsplit(url).netloc.lower()
    return re.sub(r"^(www|amp|m)\.", "", host)


def compute_hash(text):
    return hashlib.sha256(re.sub(r"\s+", " ", text.strip().lower()).encode()).hexdigest()


def http_get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


class Gdelt:
    """GDELT asks for one request per five seconds and means it."""

    def __init__(self, interval=GDELT_MIN_INTERVAL):
        self.interval = interval
        self.last = 0.0
        self.blocked = 0

    def search(self, query, start, end, maxrecords=250):
        params = urllib.parse.urlencode({
            "query": f'{query} sourcelang:english',
            "mode": "artlist", "maxrecords": maxrecords, "format": "json",
            "startdatetime": start.strftime("%Y%m%d000000"),
            "enddatetime": end.strftime("%Y%m%d235959"),
            "sort": "hybridrel",
        })
        for attempt in range(4):
            wait = self.interval - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.time()
            try:
                body = http_get(f"{GDELT_URL}?{params}", timeout=60)
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    self.blocked += 1
                    time.sleep(30 * (attempt + 1))
                    continue
                return []
            except Exception:
                return []
            if not body.lstrip().startswith("{"):
                self.blocked += 1
                time.sleep(30 * (attempt + 1))
                continue
            try:
                return json.loads(body).get("articles", [])
            except json.JSONDecodeError:
                return []
        return []


def wp_search(domain, query, window, per_page=50, max_pages=4):
    """WordPress REST search; returns (url, iso_date) pairs inside the window."""
    out = []
    for page in range(1, max_pages + 1):
        params = urllib.parse.urlencode({
            "search": query, "per_page": per_page, "page": page,
            "_fields": "link,date", "orderby": "relevance",
        })
        try:
            body = http_get(f"https://{domain}/wp-json/wp/v2/posts?{params}", timeout=30)
            posts = json.loads(body)
        except Exception:
            break
        if not isinstance(posts, list) or not posts:
            break
        for p in posts:
            date = (p.get("date") or "")[:10]
            if date and window[0] <= date <= window[1]:
                out.append((p["link"], date, None))
        if len(posts) < per_page:
            break
    return out


def parse_html(downloaded):
    """Turn fetched HTML into an article dict, or None if there is no real body."""
    if not downloaded:
        return None
    try:
        data = trafilatura.extract(
            downloaded, output_format="json", with_metadata=True,
            include_comments=False, include_tables=False,
        )
    except Exception:
        return None
    if not data:
        return None
    try:
        meta = json.loads(data)
    except json.JSONDecodeError:
        return None
    body = (meta.get("text") or "").strip()
    if len(body) < MIN_BODY_CHARS:
        return None
    return {
        "title": (meta.get("title") or "").strip()[:500],
        "body": body,
        "author": (meta.get("author") or "").strip()[:200] or None,
        "date": (meta.get("date") or "")[:10] or None,
        "language": meta.get("language") or "en",
    }


def extract(url):
    """Fetch and parse an article; returns None when there is no real body."""
    downloaded = None
    try:
        # our own fetch first: several outlets 403 trafilatura's default agent
        downloaded = http_get(url, timeout=30)
    except Exception:
        downloaded = None
    if not downloaded:
        try:
            downloaded = trafilatura.fetch_url(url)
        except Exception:
            downloaded = None
    if not downloaded:
        try:
            api = "https://archive.org/wayback/available?url=" + urllib.parse.quote(url, safe="")
            snap = (json.loads(http_get(api, timeout=25)).get("archived_snapshots") or {}).get("closest") or {}
            if snap.get("available"):
                raw = re.sub(r"/(\d{14})/", r"/\1id_/", snap["url"], count=1)
                downloaded = http_get(raw, timeout=40)
        except Exception:
            return None
    if not downloaded:
        return None
    try:
        data = trafilatura.extract(
            downloaded, output_format="json", with_metadata=True,
            include_comments=False, include_tables=False,
        )
    except Exception:
        return None
    if not data:
        return None
    try:
        meta = json.loads(data)
    except json.JSONDecodeError:
        return None
    body = (meta.get("text") or "").strip()
    if len(body) < MIN_BODY_CHARS:
        return None
    return {
        "title": (meta.get("title") or "").strip()[:500],
        "body": body,
        "author": (meta.get("author") or "").strip()[:200] or None,
        "date": (meta.get("date") or "")[:10] or None,
        "language": meta.get("language") or "en",
    }


class OutletResolver:
    def __init__(self, conn):
        self.conn = conn
        self.by_domain = {}
        for outlet_id, name, base_url in conn.execute(
            "SELECT outlet_id, name, base_url FROM outlets"
        ):
            if base_url:
                self.by_domain.setdefault(domain_of(base_url), outlet_id)
            slug = re.sub(r"[^a-z0-9]", "", (name or "").lower())
            if slug:
                self.by_domain.setdefault(f"{slug}.com", outlet_id)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(outlets)")}
        if "country" not in cols:
            conn.execute("ALTER TABLE outlets ADD COLUMN country TEXT")
            conn.commit()
            logger.info("added column outlets.country")
        conn.execute("UPDATE outlets SET country='IN' WHERE country IS NULL")
        conn.commit()

    def resolve(self, url):
        domain = domain_of(url)
        if domain in self.by_domain:
            return self.by_domain[domain]
        name, country = FOREIGN_DOMAINS.get(domain, (None, None))
        if not name:
            name = domain.split(".")[0].replace("-", " ").title()
            country = "IN" if domain.endswith((".in", ".co.in")) else "XX"
        slug = re.sub(r"[^a-z0-9]+", "-", domain).strip("-")[:60]
        try:
            cur = self.conn.execute(
                """INSERT INTO outlets (name, slug, type, language, base_url, country, notes)
                   VALUES (?,?,?,?,?,?,?)""",
                (name[:100], slug, "digital", "en", f"https://{domain}", country,
                 "added by collect_topic_articles"),
            )
            outlet_id = cur.lastrowid
        except sqlite3.IntegrityError:
            row = self.conn.execute(
                "SELECT outlet_id FROM outlets WHERE slug = ? OR name = ?", (slug, name[:100])
            ).fetchone()
            outlet_id = row[0] if row else None
        if outlet_id:
            self.by_domain[domain] = outlet_id
        return outlet_id


INSERT_SQL = """
INSERT OR IGNORE INTO articles
    (canonical_url, content_hash, outlet_id, published_date, published_date_precision,
     title, author, body_text, source_type, collection_date, language, word_count,
     is_complete, quality_score)
VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
"""

QUALITY_SQL = """
UPDATE articles SET quality_score = ROUND(
    (CASE WHEN word_count >= 500 THEN 0.3 WHEN word_count >= 200 THEN 0.2
          WHEN word_count >= 100 THEN 0.1 ELSE 0.0 END) +
    (CASE WHEN author IS NOT NULL AND author != '' THEN 0.2 ELSE 0.0 END) +
    (CASE WHEN published_date_precision = 'exact' THEN 0.2
          WHEN published_date_precision = 'day' THEN 0.15
          WHEN published_date_precision = 'month' THEN 0.05 ELSE 0.0 END) +
    (CASE WHEN is_complete = 1 THEN 0.15 ELSE 0.0 END) +
    (CASE WHEN article_type IN ('opinion','editorial','analysis') THEN 0.15
          WHEN article_type = 'news' THEN 0.1 ELSE 0.05 END), 2)
WHERE article_id = ?
"""


def upsert_topics(conn):
    ids = {}
    for t in TOPICS:
        conn.execute(
            """INSERT INTO topics (name, category, start_date, end_date, description)
               VALUES (?,?,?,?,?)
               ON CONFLICT(name) DO UPDATE SET
                 category=excluded.category, start_date=excluded.start_date,
                 end_date=excluded.end_date, description=excluded.description""",
            (t["name"], t["category"], t["start"], t["end"], t["description"]),
        )
    conn.commit()
    for name, topic_id in conn.execute("SELECT name, topic_id FROM topics"):
        ids[name] = topic_id
    logger.info("topics table now holds %d events", len(ids))
    return ids


def month_slices(start, end, months=3):
    cur = datetime.date.fromisoformat(start)
    last = min(datetime.date.fromisoformat(end), datetime.date.today())
    while cur <= last:
        nxt = cur
        for _ in range(months):
            nxt = (nxt.replace(day=1) + datetime.timedelta(days=32)).replace(day=1)
        yield cur, min(nxt - datetime.timedelta(days=1), last)
        cur = nxt


def cdx_search(prefix, keyword, start_year, end_year, limit=400):
    """Wayback index lookup for slug URLs containing a keyword."""
    slug = re.sub(r"[^a-z0-9]+", "-", keyword.lower()).strip("-")
    if len(slug) < 4:
        return []
    q = urllib.parse.urlencode([
        ("url", prefix), ("matchType", "prefix"), ("collapse", "urlkey"),
        ("output", "json"), ("limit", limit),
        ("from", str(start_year)), ("to", str(end_year)),
        ("filter", "statuscode:200"),
        ("filter", f"urlkey:.*{re.escape(slug).replace('-', '.')}.*"),
    ])
    try:
        body = http_get("http://web.archive.org/cdx/search/cdx?" + q, timeout=120)
    except Exception:
        return []
    if not body.strip().startswith("["):
        return []
    try:
        rows = json.loads(body)
    except json.JSONDecodeError:
        return []
    out = []
    for row in rows[1:]:
        timestamp, original = row[1], row[2]
        if original.endswith(("/amp", "/amp/")) or "/amp/" in original:
            continue
        date = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}" if len(timestamp) >= 8 else None
        # keep the capture id: Reuters, Telegraph and most foreign outlets refuse
        # direct fetches, but their archived copy is right here
        out.append((original, date, timestamp))
    return out


def spread_by_outlet(candidates, cap):
    """Take candidates round-robin across domains.

    Discovery returns whole outlets at a time, so a naive head-of-list cut can
    leave a topic represented entirely by one newsroom.
    """
    by_domain = collections.defaultdict(list)
    for url, hint in candidates:
        by_domain[domain_of(url)].append((url, hint))
    out, domains = [], sorted(by_domain, key=lambda d: -len(by_domain[d]))
    while len(out) < cap and any(by_domain[d] for d in domains):
        for d in domains:
            if by_domain[d]:
                out.append(by_domain[d].pop(0))
                if len(out) >= cap:
                    break
    return out


def _safe_call(fn, args):
    try:
        return fn(*args)
    except Exception:
        return []


def discover(topic, gdelt=None, gdelt_from=datetime.date(2017, 1, 1)):
    """Return candidate (url, hint_date) pairs for one topic."""
    found = {}
    start = datetime.date.fromisoformat(topic["start"])
    end = min(datetime.date.fromisoformat(topic["end"]), datetime.date.today())
    window = (topic["start"], topic["end"])

    # each lookup is an independent network call; run them together or a single
    # slow Wayback query holds up the whole topic
    jobs = [
        (wp_search, (domain, keyword, window))
        for domain in WP_OUTLETS for keyword in topic["keywords"][:3]
    ] + [
        (cdx_search, (prefix, keyword, start.year, end.year))
        for prefix in CDX_PREFIXES for keyword in topic["keywords"][:3]
    ]
    with ThreadPoolExecutor(max_workers=24) as pool:
        for pairs in pool.map(lambda j: _safe_call(*j), jobs):
            for url, date, timestamp in pairs:
                found.setdefault(norm_url(url), (date, timestamp))

    if gdelt and end >= gdelt_from:
        for lo, hi in month_slices(max(start, gdelt_from).isoformat(), end.isoformat(), months=12):
            for art in gdelt.search(f'"{topic["keywords"][0]}"', lo, hi):
                url = art.get("url")
                if not url:
                    continue
                seen = art.get("seendate", "")
                hint = f"{seen[:4]}-{seen[4:6]}-{seen[6:8]}" if len(seen) >= 8 else None
                found.setdefault(norm_url(url), (hint, None))
    return list(found.items())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--topics", help="comma-separated topic names (default: all)")
    ap.add_argument("--max-per-topic", type=int, default=400)
    ap.add_argument("--discover-only", action="store_true")
    ap.add_argument("--use-gdelt", action="store_true", help="also query GDELT (slow, heavily throttled)")
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH, timeout=300)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    topic_ids = upsert_topics(conn)
    resolver = OutletResolver(conn)
    gdelt = Gdelt() if args.use_gdelt else None

    wanted = set(n.strip() for n in args.topics.split(",")) if args.topics else None
    todo = [t for t in TOPICS if not wanted or t["name"] in wanted]

    existing = {
        norm_url(u) for (u,) in conn.execute(
            "SELECT canonical_url FROM articles WHERE canonical_url IS NOT NULL"
        )
    }
    logger.info("%d topics to collect; %d URLs already in the corpus", len(todo), len(existing))

    stats = collections.Counter()
    for topic in todo:
        fresh = [(u, d) for u, d in discover(topic, gdelt) if u not in existing]
        candidates = spread_by_outlet(fresh, args.max_per_topic)
        logger.info("%-42s %4d new candidate URLs", topic["name"], len(candidates))
        stats["candidates"] += len(candidates)
        if args.discover_only or not candidates:
            continue

        results = queue.Queue()

        def work(item):
            url, hint = item
            hint_date, timestamp = hint if isinstance(hint, tuple) else (hint, None)
            data = None
            try:
                data = extract(url)
            except Exception:
                data = None
            if not data and timestamp:
                # the outlet blocked us, but CDX already told us a capture exists
                try:
                    data = parse_html(http_get(
                        f"https://web.archive.org/web/{timestamp}id_/{url}", timeout=45))
                except Exception:
                    data = None
            if not data:
                return None
            data["url"] = url
            data["hint_date"] = hint_date
            return data

        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for data in pool.map(work, candidates):
                if data:
                    results.put(data)

        inserted = 0
        now = datetime.datetime.now().isoformat()
        while not results.empty():
            data = results.get()
            outlet_id = resolver.resolve(data["url"])
            if not outlet_id:
                continue
            date = data["date"] or data["hint_date"]
            precision = "day" if date else None
            body = data["body"]
            cur = conn.execute(
                INSERT_SQL,
                (
                    data["url"], compute_hash(body), outlet_id, date, precision,
                    data["title"] or None, data["author"], body, "direct_scrape", now,
                    data["language"][:5] if data["language"] else "en",
                    len(body.split()), 1, None,
                ),
            )
            if cur.lastrowid and cur.rowcount:
                article_id = cur.lastrowid
                conn.execute(
                    "UPDATE articles SET article_type='news' WHERE article_id=? AND article_type IS NULL",
                    (article_id,),
                )
                conn.execute(QUALITY_SQL, (article_id,))
                conn.execute(
                    "INSERT OR REPLACE INTO article_topics (article_id, topic_id, relevance_score) VALUES (?,?,?)",
                    (article_id, topic_ids[topic["name"]], 1.0),
                )
                existing.add(data["url"])
                inserted += 1
        conn.commit()
        stats["inserted"] += inserted
        logger.info("%-42s %4d articles stored", topic["name"], inserted)

    logger.info("done: %s (gdelt throttle events: %d)", dict(stats), gdelt.blocked if gdelt else 0)
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    logger.info("corpus now holds %d articles", total)
    conn.close()


if __name__ == "__main__":
    main()
