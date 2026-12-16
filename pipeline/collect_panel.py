"""Fill thin (outlet, year) cells so the corpus supports longitudinal analysis.

The corpus is lumpy: one Indian Express dump gives 2009 nearly 58,000 articles
while 2018 has 480. Comparing how coverage changes over time is meaningless on
that shape, so this walks the Wayback index outlet by outlet and year by year,
samples article URLs spread across the months, and fetches the real text.

Discovery does not depend on keywords, so unlike the topical collector this also
reaches the pre-2010 years where Indian news URLs are numeric rather than slugs.
"""

import argparse
import collections
import datetime
import json
import logging
import random
import re
import sqlite3
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from collect_topic_articles import (
    OutletResolver, INSERT_SQL, QUALITY_SQL, compute_hash, domain_of, extract,
    http_get, norm_url, parse_html,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler("collect_panel.log"), logging.StreamHandler()],
)
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"

# Outlet -> Wayback URL prefixes, pointed at each site's article paths.
# The index is returned in urlkey order and truncated at `limit`, so a single
# broad prefix samples only the alphabetically first sections. A first run with
# indianexpress.com/article returned nothing past /blogs/, giving a year made of
# motoring columns and opinion blogs. Each outlet therefore lists several section
# prefixes and the collector round-robins across them.
PANEL_OUTLETS = {
    "The Hindu": ["thehindu.com/news", "thehindu.com/opinion", "thehindu.com/business"],
    "Indian Express": ["indianexpress.com/article/india", "indianexpress.com/article/business",
                       "indianexpress.com/article/opinion", "indianexpress.com/article/cities",
                       "indianexpress.com/article/explained", "indianexpress.com/article/political-pulse"],
    "The Telegraph": ["telegraphindia.com/india", "telegraphindia.com/opinion"],
    "Deccan Herald": ["deccanherald.com/india", "deccanherald.com/national"],
    "The Tribune": ["tribuneindia.com/news/nation", "tribuneindia.com/news/punjab"],
    "NDTV": ["ndtv.com/india-news", "ndtv.com/opinion"],
    "Firstpost": ["firstpost.com/india", "firstpost.com/politics"],
    "Scroll": ["scroll.in/article", "scroll.in/latest"],
    "The Wire": ["thewire.in/politics", "thewire.in/rights", "thewire.in/communalism"],
    "The Quint": ["thequint.com/news", "thequint.com/voices"],
    "LiveMint": ["livemint.com/news", "livemint.com/politics"],
    "Business Standard": ["business-standard.com/article/economy-policy",
                          "business-standard.com/article/current-affairs",
                          "business-standard.com/article/politics"],
    "Financial Express": ["financialexpress.com/india-news", "financialexpress.com/economy"],
    "Outlook": ["outlookindia.com/national", "outlookindia.com/magazine"],
    "India Today": ["indiatoday.in/india", "indiatoday.in/story"],
    "News18": ["news18.com/news/india", "news18.com/news/politics"],
    "DNA": ["dnaindia.com/india", "dnaindia.com/analysis"],
    "Hindustan Times": ["hindustantimes.com/india-news", "hindustantimes.com/opinion"],
    "The New Indian Express": ["newindianexpress.com/nation", "newindianexpress.com/states"],
    "Moneycontrol": ["moneycontrol.com/news/india", "moneycontrol.com/news/business"],
    "The Print": ["theprint.in/india", "theprint.in/politics", "theprint.in/opinion"],
    "Rediff": ["rediff.com/news"],
    "The News Minute": ["thenewsminute.com/news", "thenewsminute.com/article"],
    "Newslaundry": ["newslaundry.com/20"],
    "OpIndia": ["opindia.com/20"],
    "Siasat": ["siasat.com/20"],
    "Greater Kashmir": ["greaterkashmir.com/news", "greaterkashmir.com/todays-paper"],
    "East Mojo": ["eastmojo.com/news", "eastmojo.com/assam"],
    "Onmanorama": ["onmanorama.com/news"],
    "Telangana Today": ["telanganatoday.com/news", "telanganatoday.com/telangana"],
    "The Federal": ["thefederal.com/news", "thefederal.com/states"],
    "Sabrang India": ["sabrangindia.in/article", "sabrangindia.in/20"],
    "Maktoob Media": ["maktoobmedia.com/india", "maktoobmedia.com/20"],
    "Two Circles": ["twocircles.net/20"],
    "Kashmir Times": ["kashmirtimes.com/news"],
    "The Hindu BusinessLine": ["thehindubusinessline.com/news", "thehindubusinessline.com/economy"],
}

# URL shapes that are listings, tags or media galleries rather than reporting.
NON_ARTICLE = re.compile(
    r"/(tag|tags|topic|topics|author|authors|about|profile|columnist|"
    r"category|categories|page|search|section|sections|lite|web-?stories|"
    r"photos?|videos?|gallery|galleries|live-?tv|livetv|podcast|newsletter|subscribe|"
    r"privacy|about-us|contact|sitemap|rss|feed|amp|epaper|horoscope|jobs|"
    r"brand-solutions|sponsored|advertorial)(/|$)", re.I
)
ARTICLE_HINT = re.compile(r"(\d{5,})|(/\d{4}/\d{2}/)|([a-z0-9]+-[a-z0-9]+-[a-z0-9]+)", re.I)


def looks_like_article(url):
    path = urllib.parse.urlsplit(url).path
    if len(path.strip("/")) < 12 or NON_ARTICLE.search(path):
        return False
    if path.rstrip("/").endswith((".jpg", ".png", ".gif", ".pdf", ".mp4", ".xml", ".css", ".js")):
        return False
    return bool(ARTICLE_HINT.search(path))


def cdx_year(prefix, year, limit=3000):
    """All archived article URLs for one outlet in one year, with capture month."""
    q = urllib.parse.urlencode([
        ("url", prefix), ("matchType", "prefix"), ("collapse", "urlkey"),
        ("output", "json"), ("limit", limit), ("fl", "timestamp,original"),
        ("from", f"{year}0101"), ("to", f"{year}1231"),
        ("filter", "statuscode:200"), ("filter", "mimetype:text/html"),
    ])
    # Wayback returns 504s in bursts; a cell is worth a couple of retries before
    # we write the year off as unavailable
    rows = None
    for attempt in range(3):
        try:
            body = http_get("http://web.archive.org/cdx/search/cdx?" + q, timeout=180)
        except Exception as e:
            logger.debug("cdx attempt %d failed for %s %s: %s", attempt + 1, prefix, year, e)
            time.sleep(5 * (attempt + 1))
            continue
        if not body.strip().startswith("["):
            time.sleep(5 * (attempt + 1))
            continue
        try:
            rows = json.loads(body)
            break
        except json.JSONDecodeError:
            time.sleep(5 * (attempt + 1))
    if not rows:
        return []
    out = []
    for row in rows[1:]:
        timestamp, original = row[0], row[1]
        if not looks_like_article(original):
            continue
        month = timestamp[4:6] if len(timestamp) >= 6 else "00"
        out.append((month, original, timestamp))
    return out


def spread_by_month(candidates, want):
    """Round-robin across months so a year is not represented by one week."""
    by_month = collections.defaultdict(list)
    for month, url, timestamp in candidates:
        by_month[month].append((url, timestamp))
    for urls in by_month.values():
        random.shuffle(urls)
    picked, months = [], sorted(by_month)
    while len(picked) < want and any(by_month[m] for m in months):
        for m in months:
            if by_month[m]:
                picked.append(by_month[m].pop())
                if len(picked) >= want:
                    break
    return picked


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", default="2016-2023", help="e.g. 2016-2023")
    ap.add_argument("--target", type=int, default=400, help="articles per outlet-year")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--outlets", help="comma-separated subset of outlet names")
    ap.add_argument("--max-cells", type=int, default=0)
    args = ap.parse_args()

    lo, hi = (int(x) for x in args.years.split("-")) if "-" in args.years else (
        int(args.years), int(args.years))
    wanted = set(o.strip() for o in args.outlets.split(",")) if args.outlets else None

    # SQLite in WAL mode takes one writer at a time. Running several collectors
    # against the same file to go faster does not work: the FTS triggers make
    # each insert slow enough that the others exceed even a five-minute busy
    # timeout and die with "database is locked", after having already written
    # part of a cell. Partition by database, not by process, or run one at a
    # time. The lock below makes the failure loud rather than silent.
    conn = sqlite3.connect(DB_PATH, timeout=300)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=300000")
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("COMMIT")
    except sqlite3.OperationalError:
        raise SystemExit(
            "another writer holds data/news.db. Only one collector may run at a "
            "time; stop the other one and re-run. Nothing has been written.")
    conn.execute("PRAGMA synchronous=NORMAL")
    resolver = OutletResolver(conn)

    existing = {
        norm_url(u) for (u,) in conn.execute(
            "SELECT canonical_url FROM articles WHERE canonical_url IS NOT NULL"
        )
    }
    have = collections.Counter()
    for outlet, year, count in conn.execute(
        """SELECT o.name, substr(a.published_date,1,4), COUNT(*)
           FROM articles a JOIN outlets o ON o.outlet_id = a.outlet_id
           WHERE a.is_complete = 1 AND a.published_date IS NOT NULL
           GROUP BY 1, 2"""
    ):
        if year and year.isdigit():
            have[(outlet, int(year))] = count

    cells = [
        (outlet, prefixes, year)
        for outlet, prefixes in PANEL_OUTLETS.items()
        for year in range(lo, hi + 1)
        if (not wanted or outlet in wanted) and have[(outlet, year)] < args.target
    ]
    cells.sort(key=lambda c: have[(c[0], c[2])])
    if args.max_cells:
        cells = cells[: args.max_cells]
    logger.info("%d outlet-year cells below the target of %d", len(cells), args.target)

    stats = collections.Counter()
    for outlet, prefixes, year in cells:
        need = args.target - have[(outlet, year)]
        found = []
        for prefix in prefixes:
            found.extend(cdx_year(prefix, year, limit=max(1500 // len(prefixes), 400)))
        fresh = [(m, u, ts) for m, u, ts in found if norm_url(u) not in existing]
        picked = spread_by_month(fresh, need)
        if not picked:
            logger.info("%-22s %d  no new URLs (%d archived, %d already held)",
                        outlet, year, len(found), len(found) - len(fresh))
            continue

        stored = 0
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for (url, _ts), data in zip(picked, pool.map(_grab, picked)):
                if not data:
                    continue
                outlet_id = resolver.resolve(url)
                if not outlet_id:
                    continue
                date = data["date"] or f"{year}-06-15"
                precision = "day" if data["date"] else "year"
                body = data["body"]
                cur = conn.execute(INSERT_SQL, (
                    norm_url(url), compute_hash(body), outlet_id, date, precision,
                    data["title"] or None, data["author"], body, "wayback",
                    datetime.datetime.now().isoformat(),
                    (data["language"] or "en")[:5], len(body.split()), 1, None,
                ))
                if cur.rowcount and cur.lastrowid:
                    conn.execute(
                        "UPDATE articles SET article_type='news' WHERE article_id=? AND article_type IS NULL",
                        (cur.lastrowid,))
                    conn.execute(QUALITY_SQL, (cur.lastrowid,))
                    existing.add(norm_url(url))
                    stored += 1
        conn.commit()
        stats[year] += stored
        stats["total"] += stored
        logger.info("%-22s %d  +%d stored (had %d, %d candidates)",
                    outlet, year, stored, have[(outlet, year)], len(picked))

    logger.info("panel pass done: %s", dict(stats))
    total = conn.execute("SELECT COUNT(*) FROM articles WHERE is_complete=1").fetchone()[0]
    logger.info("usable corpus: %d articles", total)
    conn.close()


def _grab(item):
    """Fetch an article, using the snapshot we already know exists.

    CDX handed us a capture timestamp, so when the live page is gone or refuses
    us there is no need to ask the availability API what it has - go straight to
    that capture.
    """
    url, timestamp = item
    try:
        data = extract(url)
        if data:
            return data
    except Exception:
        pass
    if not timestamp:
        return None
    try:
        return parse_html(http_get(
            f"https://web.archive.org/web/{timestamp}id_/{url}", timeout=45))
    except Exception:
        return None


if __name__ == "__main__":
    main()
