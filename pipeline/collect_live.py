"""Fill (outlet, year) cells from publishers' own date sitemaps, fetched live.

The archive collector (collect_era.py) is bounded by what the Wayback Machine
will serve this host: about one request every 1.5 s, after it refused us
outright on 2 October 2026 at three a second. For 2010-2023 the panel is thin
for exactly the outlets that still publish complete date sitemaps of their own
back catalogue, found on 2 October by reading each site's robots.txt:

  The Times of India  /staticsitemap/toi/news/<YYYY>-<Month>-<part>.xml  2000-2026
  Economic Times      /etstatic/sitemaps/et/news/<YYYY>-<Month>-<part>.xml 2001-2026
  Hindustan Times     /sitemap/<month>-<YYYY>.xml                         2002-2026
  The Indian Express  /sitemap.xml?yyyy=<Y>&mm=<M>&dd=<D>                daily
  New Indian Express  /sitemap/sitemap-daily-<YYYY-MM-DD>.xml             2013-2026
  Deccan Herald       /sitemap/sitemap-daily-<YYYY-MM-DD>.xml             2010-2026

A 2016 monthly part lists 7,000-10,000 article URLs, each with the publisher's
publication date. Each site is a separate host with its own budget (one request
a second, pacing.LIVE_INTERVAL), so the four run in parallel at no cost to the
archive, and robots.txt allows the article paths on all four.

Choices made for provenance and safety:

  * The publication date is, in order, the URL's date, the sitemap's
    publication_date (the publisher's own machine statement), the printed
    dateline, then metadata other than a 1 January placeholder.
  * Every fetch refuses a redirect to a different page (pacing.same_page): an
    old URL that now lands on a section front is not stored under its own URL.
  * Fetching never takes the database lock. Accepted stories are appended to
    data/ecir/live/staging/<run>.jsonl; `--ingest` writes staged stories under
    data/.writer.lock and marks the file done. The fetcher tries a
    non-blocking ingest after each cell, and the ECIR loop runs --ingest every
    cycle, so neither the fetchers nor the archive loop waits on the other.
  * The same quality gates as the archive collector apply (collect_era.
    reject_reason: length, decoy and index titles, language, legacy fonts).

Touch data/ecir/STOP to stop after the current cell.
"""

import argparse
import calendar
import collections
import datetime
import fcntl
import glob
import json
import logging
import os
import random
import re
import sqlite3
import sys
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor

import ftfy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collect_era import (QUALITY_SQL, choose_date, clean_url, compute_hash,  # noqa: E402
                         date_from_url, dedupe_key, parse_html, plausible, reject_reason,
                         settle_title, spread_by_month)
from datelines import dateline, html_text  # noqa: E402
from flag_nonarticle_rows import SPONSORED_URL  # noqa: E402
from titles import drop_title_echo  # noqa: E402
from pacing import UA_TOKEN, Redirected, http_get, robots_for  # noqa: E402

DB_PATH = "data/news.db"
LOCK_PATH = "data/.writer.lock"
STATE_DIR = "data/ecir/live"
STAGING = os.path.join(STATE_DIR, "staging")
STOP_FILE = "data/ecir/STOP"
CELL_LOG = os.path.join(STATE_DIR, "live_cells.jsonl")
PARSER_VERSION = "collect_live/4"

MONTHS = [calendar.month_name[m] for m in range(1, 13)]
SOURCES = {
    "toi": dict(
        name="The Times of India", host="timesofindia.indiatimes.com", years=(2001, 2026),
        index="https://timesofindia.indiatimes.com/staticsitemap/toi/news/sitemap-index.xml",
        child=r"/news/(\d{4})-([A-Za-z]+)-\d+\.xml$", keep=r"/articleshow/\d+\.cms$"),
    "economic_times": dict(
        name="Economic Times", host="economictimes.indiatimes.com", years=(2001, 2026),
        index="https://economictimes.indiatimes.com/etstatic/sitemaps/et/news/sitemap-index.xml",
        child=r"/news/(\d{4})-([A-Za-z]+)-\d+\.xml$", keep=r"/articleshow/\d+\.cms$"),
    "hindustan_times": dict(
        name="Hindustan Times", host="www.hindustantimes.com", years=(2002, 2026),
        index="https://www.hindustantimes.com/sitemap/index.xml",
        child=r"/sitemap/([a-z]+)-(\d{4})\.xml$",
        keep=r"(?:/story-[A-Za-z0-9]+\.html|-\d{6,}\.html|/article1-\d+\.aspx)$"),
    # daily sitemaps reaching back further than their indexes list (probed
    # 2 October: NIE from 2013, DH from 2010, 190-570 URLs a day)
    "new_indian_express": dict(
        name="The New Indian Express", host="www.newindianexpress.com", years=(2013, 2026),
        daily="https://www.newindianexpress.com/sitemap/sitemap-daily-{Y}-{M:02d}-{D:02d}.xml",
        keep=r"newindianexpress\.com/(?!galleries/|videos?/|live/)[a-z0-9/-]+/\d{4}/[A-Z][a-z]{2}/\d{2}/[^/?#]+$"),
    "deccan_herald": dict(
        name="Deccan Herald", host="www.deccanherald.com", years=(2010, 2026),
        daily="https://www.deccanherald.com/sitemap/sitemap-daily-{Y}-{M:02d}-{D:02d}.xml",
        keep=r"deccanherald\.com/(?!videos?/|photos?/|dh-galleries/|multimedia/)[a-z0-9/-]+-\d{5,}(?:\.html)?$"),
    "indian_express": dict(
        # daily sitemaps exist from 2009; every 2008 day returns 404
        name="The Indian Express", host="indianexpress.com", years=(2009, 2026),
        daily="https://indianexpress.com/sitemap.xml?yyyy={Y}&mm={M:02d}&dd={D:02d}",
        keep=r"/article/[a-z0-9-]+/(?:[a-z0-9-]+/)*[a-z0-9-]+-?\d*/?$"),
}

URL_BLOCK = re.compile(r"<url>(.*?)</url>", re.S | re.I)
LOC = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<\s\]]+)", re.I)
PUBDATE = re.compile(r"<(?:news:publication_date|lastmod)>\s*([0-9]{4}-[0-9]{2}-[0-9]{2})", re.I)

os.makedirs(STAGING, exist_ok=True)
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True,
    handlers=[logging.FileHandler(os.path.join(STATE_DIR, "collect_live.log")), logging.StreamHandler()])
logger = logging.getLogger("collect_live")


def stop_requested():
    return os.path.exists(STOP_FILE)


# ------------------------------------------------------------------ sitemaps
def child_sitemaps(src):
    """{(year, month): [child sitemap URLs]} from a source's index."""
    out = collections.defaultdict(list)
    body = http_get(src["index"], timeout=60)
    for loc in LOC.findall(body):
        m = re.search(src["child"], loc)
        if not m:
            continue
        a, b = m.groups()
        year, mon = (int(a), b) if a.isdigit() else (int(b), a)
        names = [n.lower() for n in MONTHS]
        if mon.lower() not in names:
            continue
        out[(year, names.index(mon.lower()) + 1)].append(loc)
    return out


def read_sitemap(url):
    """[(article_url, sitemap_date or None)] from one sitemap."""
    body = http_get(url, timeout=90)
    rows = []
    blocks = URL_BLOCK.findall(body)
    for blk in blocks or [body]:
        locs = LOC.findall(blk)
        if not locs:
            continue
        d = PUBDATE.search(blk)
        rows.append((locs[0].strip(), d.group(1) if d else None))
    return rows


DAILY_RE = re.compile(r"yyyy=(\d{4})&mm=(\d{1,2})&dd=(\d{1,2})|sitemap-daily-(\d{4})-(\d{2})-(\d{2})")
MONTHLY_RE = [re.compile(r"/(\d{4})-([A-Za-z]+)-\d+\.xml$"), re.compile(r"/sitemap/([a-z]+)-(\d{4})\.xml$")]


def sitemap_period(sm_url):
    """("day", "YYYY-MM-DD") or ("month", "YYYY-MM") that a sitemap files its
    entries under, or None."""
    m = DAILY_RE.search(sm_url or "")
    if m:
        y, mo, d = [g for g in m.groups() if g]
        return "day", f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"
    names = [n.lower() for n in MONTHS]
    for pat in MONTHLY_RE:
        m = pat.search(sm_url or "")
        if m:
            a, b = m.groups()
            year, mon = (a, b) if a.isdigit() else (b, a)
            if mon.lower() in names:
                return "month", f"{int(year):04d}-{names.index(mon.lower()) + 1:02d}"
    return None


def page_date_in_period(cands, lastmod, sm_url):
    """The earliest page date that falls inside the sitemap's period and no
    later than lastmod (an article cannot be published after it was last
    modified), or None."""
    ok = [d[:10] for d in cands if d and within_period(d, sm_url) and d[5:10] != "01-01"
          and (not lastmod or d[:10] <= lastmod[:10])]
    return min(ok) if ok else None


def page_confirms(notes, stored):
    """Whether a story's stored date was confirmed by its own page: the collector
    took the day from the page (date_source sitemap+page), or the stored day is a
    monthly sitemap's lastmod and a page date inside the month is that same day.
    Notes written before the sitemap+page rule (collect_live/1-3) still say
    "sitemap" for the second kind (round-23 review, 2 November 2026)."""
    if notes.get("date_source") == "sitemap+page":
        return True
    period = sitemap_period(notes.get("sitemap"))
    if not (period and period[0] == "month" and notes.get("date_source") == "sitemap"):
        return False
    lastmod = (notes.get("sitemap_date") or "")[:10]
    if not lastmod or (stored or "")[:10] != lastmod:
        return False
    page = page_date_in_period([notes.get("printed_date"), notes.get("meta_date")], lastmod, notes.get("sitemap"))
    return page == lastmod


def sitemap_evidence(lastmod, sm_url):
    """The publication date a sitemap entry supports, or None.

    Every publisher here gives only <lastmod>, which for an article edited
    later is the edit, not the publication: 74 of 6,993 Hindustan Times entries
    filed under March 2016 carry a later lastmod. The filing is the statement
    that counts. A daily sitemap dates its entries to its day; a monthly one
    vouches for lastmod only when lastmod falls inside its month."""
    period = sitemap_period(sm_url)
    if not period:
        return None
    kind, value = period
    if kind == "day":
        return value
    return lastmod if lastmod and lastmod[:7] == value else None


def within_period(date, sm_url):
    period = sitemap_period(sm_url)
    if not period or not date:
        return False
    kind, value = period
    return date[:10] == value if kind == "day" else date[:7] == value


def sitemaps_for_year(src, year, child_index, rng):
    """Sitemaps to read for one year, one per month where possible."""
    if "daily" in src:
        days = []
        for m in range(1, 13):
            last = calendar.monthrange(year, m)[1]
            for d in rng.sample(range(1, last + 1), 2):
                days.append(src["daily"].format(Y=year, M=m, D=d))
        return days
    picks = []
    for m in range(1, 13):
        parts = child_index.get((year, m), [])
        if parts:
            picks.append(rng.choice(parts))
    return picks


# --------------------------------------------------------------------- clean
# Page furniture trafilatura keeps, seen in the 2 October validation: Indian
# Express's "4 min readPuneUpdated: Jan 14, 2016 12:09 PM IST" header and
# "First published on" line, Economic Times's ePaper and "Read More News on"
# footers. Whole lines only.
FURNITURE = re.compile(
    r"^(?:\d+ min read.*|first published on:?.*|updated:? .*\bIST\.?|read more news on\.?|"
    r".*\bread the ET ePaper online\.?|\(?catch all the .* updates on .*)$", re.I)
# byline fragments: ET's author field is "SECTIONS <headline words>", TOI's
# carries the date ("TNN; Mar 4", "TNN; Updated Apr")
BYLINE_JUNK = re.compile(
    r"^(?:sections\b.*|updated\b.*|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?(?: \d{1,2})?)$",
    re.I)


def clean_body(body):
    # the publishers' own pages can be mis-encoded: TOI serves its 2004 archive
    # as "Andhra Pradeshâ€™s"; fix_encoding reverses that and nothing else
    body = ftfy.fix_encoding(body or "")
    lines = []
    for line in body.split("\n"):
        line = re.sub(r"[ \t]+", " ", line).strip()
        if line and not FURNITURE.match(line):
            lines.append(line)
    return "\n".join(lines)


def clean_author(author):
    parts = [p.strip() for p in (author or "").split(";")]
    keep = [p for p in parts if len(p) >= 3 and not BYLINE_JUNK.match(p)]
    return "; ".join(dict.fromkeys(keep)) or None


# --------------------------------------------------------------------- fetch
def fetch_story(item):
    """(record, None) for an accepted story, or (None, reason)."""
    url, sm_date, slug, sm_url = item
    try:
        raw = http_get(url, timeout=30, check_redirect=True)
    except Redirected:
        return None, "redirected"
    except urllib.error.HTTPError as e:
        return None, f"http_{e.code}"
    except Exception:
        return None, "fetch_failed"
    data = parse_html(raw)
    if not data:
        return None, "no_body"
    data["body"] = clean_body(data["body"])
    data["author"] = clean_author(data.get("author"))
    if data.get("title"):
        data["title"] = ftfy.fix_encoding(data["title"])
    settle_title(data, raw, url)
    data["body"] = drop_title_echo(data.get("title"), data["body"])
    reason = reject_reason(url, data)
    if reason:
        return None, reason
    printed = dateline(html_text(raw))[0]
    from_url = date_from_url(url)
    if from_url and plausible(from_url):
        date, prec, src = from_url, "day", "url"
    elif sm_date and plausible(sm_date):
        date, prec, src = sm_date, "day", "sitemap"
        # On a monthly sitemap lastmod inside the month can still be an edit a
        # few days on (2,697 such dates were checked against TOI's article
        # numbers on 3 October), so it bounds the date from above: the page's
        # own date wins when it falls in the month and no later than lastmod.
        period = sitemap_period(sm_url)
        if period and period[0] == "month":
            page = page_date_in_period([printed, (data.get("date") or "")[:10]], sm_date, sm_url)
            if page:
                date, src = page, "sitemap+page"
    else:
        date, prec, src = choose_date(url, data.get("date"), printed,
                                      not_after=datetime.date.today().isoformat())
        # the publisher filed the story under a period; a page date outside it
        # is an update or a header date, not the publication
        if date and not within_period(date, sm_url):
            date, prec, src = None, None, None
    body = data["body"]
    return {
        "slug": slug, "url": clean_url(url), "key": dedupe_key(url), "title": data.get("title") or None,
        "author": data.get("author"), "body": body, "date": date, "precision": prec,
        "date_source": src, "sitemap_date": sm_date, "printed_date": printed,
        "meta_date": (data.get("date") or "")[:10] or None, "title_source": data.get("title_source"),
        "language": (data.get("language") or "en")[:5],
        "fetched_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }, None


# -------------------------------------------------------------------- ingest
def redate(r):
    """Apply the sitemap evidence rule to a record (staged or from provenance)."""
    if date_from_url(r["url"]):
        return
    ev = sitemap_evidence(r.get("sitemap_date"), r.get("sitemap"))
    if ev:
        r["date"], r["precision"], r["date_source"] = ev, "day", "sitemap"
        period = sitemap_period(r.get("sitemap"))
        if period and period[0] == "month":
            page = page_date_in_period([r.get("printed_date"), r.get("meta_date")], ev, r.get("sitemap"))
            if page:
                r["date"], r["date_source"] = page, "sitemap+page"
        return
    for cand, how in ((r.get("printed_date"), "dateline"), (r.get("meta_date"), "metadata")):
        if cand and within_period(cand, r.get("sitemap")) and cand[5:10] != "01-01":
            r["date"], r["precision"], r["date_source"] = cand[:10], "day", how
            return
    r["date"], r["precision"], r["date_source"] = None, None, None


def fix_ingested_dates(dry_run=False):
    """Re-date stories already ingested, from their provenance notes."""
    conn = sqlite3.connect(DB_PATH, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    run = "collect_live-redate-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    now = datetime.datetime.now().isoformat(timespec="seconds")
    changes = []
    for aid, url, d, notes in conn.execute(
            """SELECT a.article_id, a.canonical_url, a.published_date, p.notes FROM provenance p
               JOIN articles a USING(article_id) WHERE p.parser_version LIKE 'collect_live/%'"""):
        n = json.loads(notes)
        r = {"url": url, "date": d, "sitemap": n.get("sitemap"), "sitemap_date": n.get("sitemap_date"),
             "printed_date": n.get("printed_date"), "meta_date": n.get("meta_date")}
        redate(r)
        if (r["date"] or None) != ((d or "")[:10] or None):
            changes.append((aid, d, r["date"], r["precision"], r["date_source"]))
    logger.info("re-dating %d ingested stories%s", len(changes), " (dry run)" if dry_run else "")
    for c in changes[:5]:
        logger.info("  %d: %s -> %s (%s)", c[0], c[1], c[2], c[4])
    if dry_run or not changes:
        return len(changes)
    lock = open(LOCK_PATH, "w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        with conn:
            conn.executemany("UPDATE articles SET published_date = ?, published_date_precision = ? WHERE article_id = ?",
                             [(c[2], c[3], c[0]) for c in changes])
            conn.executemany(
                """INSERT OR REPLACE INTO provenance (article_id, source_url, source_type, crawl_id,
                   fetched_at, parser_version, notes) VALUES (?, ?, 'date_correction', ?, ?, ?, ?)""",
                [(c[0], f"live-redate:{run}", run, now, PARSER_VERSION,
                  json.dumps({"field": "published_date", "old": c[1], "new": c[2], "evidence": c[4] or "none",
                              "rule": "sitemap lastmod outside its period is an edit, not the publication"}))
                 for c in changes])
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
    return len(changes)


def ingest(wait=False):
    """Write staged stories under the writer lock. Returns rows stored, or None
    if the lock was busy and wait is False."""
    # only finished cells: a file is renamed to *.ready.jsonl when its cell ends
    files = sorted(glob.glob(os.path.join(STAGING, "*.ready.jsonl")))
    if not files:
        return 0
    lock = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
    except BlockingIOError:
        lock.close()
        return None
    stored = 0
    try:
        conn = sqlite3.connect(DB_PATH, timeout=600)
        conn.execute("PRAGMA busy_timeout=600000")
        slug_id = dict(conn.execute("SELECT slug, outlet_id FROM outlets"))
        for path in files:
            recs = [json.loads(line) for line in open(path) if line.strip()]
            for r in recs:
                redate(r)
                # idempotent; also cleans stories staged before a rule was added
                r["body"], r["author"] = drop_title_echo(r.get("title"), clean_body(r["body"])), clean_author(r["author"])
                r["title"] = ftfy.fix_encoding(r["title"]) if r.get("title") else r.get("title")
            with conn:
                for r in recs:
                    cur = conn.execute(
                        """INSERT OR IGNORE INTO articles
                           (canonical_url, content_hash, outlet_id, published_date,
                            published_date_precision, title, author, body_text, source_type,
                            collection_date, wayback_timestamp, language, word_count,
                            is_complete, article_type)
                           VALUES (?,?,?,?,?,?,?,?,'direct_scrape',?,NULL,?,?,1,'news')""",
                        (r["url"], compute_hash(r["body"]), slug_id[r["slug"]], r["date"], r["precision"],
                         r["title"], r["author"], r["body"], r["fetched_at"], r["language"],
                         len(r["body"].split())))
                    if not (cur.rowcount and cur.lastrowid):
                        continue
                    aid = cur.lastrowid
                    conn.execute(QUALITY_SQL, (aid,))
                    conn.execute(
                        """INSERT OR IGNORE INTO provenance
                           (article_id, source_url, source_type, crawl_id, raw_response_code,
                            content_type, fetched_at, parser_version, notes)
                           VALUES (?,?,'live',?,200,'text/html',?,?,?)""",
                        (aid, r["url"], r["run"], r["fetched_at"], PARSER_VERSION,
                         json.dumps({"cell": [r["slug"], r["year"]], "date_source": r["date_source"],
                                     "sitemap": r["sitemap"], "sitemap_date": r["sitemap_date"],
                                     "printed_date": r["printed_date"], "meta_date": r["meta_date"],
                                     "title_source": r["title_source"]})))
                    stored += 1
            os.rename(path, path + ".done")
        conn.close()
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
    return stored


# ---------------------------------------------------------------------- main
def held_counts(conn, slug_id):
    have = collections.Counter()
    for oid, year, n in conn.execute(
        """SELECT outlet_id, substr(published_date,1,4), COUNT(*) FROM articles
           WHERE is_complete = 1 AND duplicate_of IS NULL
             AND published_date GLOB '[12][0-9][0-9][0-9]*' GROUP BY 1, 2"""):
        have[(oid, int(year))] = n
    # stories staged but not yet ingested count too, or a restart overfills
    for path in glob.glob(os.path.join(STAGING, "*.jsonl")):
        for line in open(path):
            if line.strip():
                r = json.loads(line)
                if r.get("date"):
                    have[(slug_id[r["slug"]], int(r["date"][:4]))] += 1
    return have


def run_outlet(slug, args, existing, have, slug_id, run_id, lock):
    src = SOURCES[slug]
    rng = random.Random((args.seed or int(time.time())) + hash(slug) % 1000)
    rp, _ = robots_for(src["host"])
    child_index = child_sitemaps(src) if "index" in src else {}
    oid = slug_id[slug]
    lo, hi = (int(x) for x in args.years.split("-"))
    years = [y for y in range(max(lo, src["years"][0]), min(hi, src["years"][1]) + 1)
             if have[(oid, y)] < args.target]
    years.sort(key=lambda y: (have[(oid, y)], y))
    keep = re.compile(src["keep"], re.I)
    staging = os.path.join(STAGING, f"{run_id}-{slug}.jsonl")
    for year in years[: args.max_cells or None]:
        if stop_requested():
            logger.info("%s: STOP file present", slug)
            return
        t0, need = time.time(), args.target - have[(oid, year)]
        if args.max_new:
            need = min(need, args.max_new)
        cands, why, maps = [], collections.Counter(), sitemaps_for_year(src, year, child_index, rng)
        for sm in maps:
            try:
                rows = read_sitemap(sm)
            except Exception:
                why["sitemap_failed"] += 1
                continue
            for u, d in rows:
                if not keep.search(u.split("?")[0]) or SPONSORED_URL.search(u) or not rp.can_fetch(UA_TOKEN, u):
                    continue
                k = dedupe_key(u)
                with lock:
                    if k in existing:
                        continue
                ev = sitemap_evidence(d, sm)
                period = sitemap_period(sm)
                month = (ev or (period[1] if period else None) or date_from_url(u) or f"{year}-00")[5:7]
                cands.append({"url": u, "date": ev, "lastmod": d, "month": month, "key": k, "sitemap": sm})
        uniq = list({c["key"]: c for c in cands}.values())
        picked = spread_by_month(uniq, int(need * args.oversample), rng)
        stored, samples = 0, []
        # skip, rather than make, the fetches queued after the cell is full
        enough = threading.Event()

        def fetch_unless_full(item):
            return (None, "over_target") if enough.is_set() else fetch_story(item)

        with ThreadPoolExecutor(max_workers=args.workers) as pool, open(staging, "a") as out:
            for c, (rec, reason) in zip(picked, pool.map(
                    fetch_unless_full, [(c["url"], c["date"], slug, c["sitemap"]) for c in picked])):
                if stored >= need or reason == "over_target":
                    why["over_target"] += 1
                    continue
                if not rec:
                    why[reason] += 1
                    continue
                if not rec["date"] or int(rec["date"][:4]) != year:
                    # dated to another year (or undated): still a story, counted there
                    why["other_year" if rec["date"] else "undated"] += 1
                with lock:
                    if rec["key"] in existing:
                        why["duplicate_url"] += 1
                        continue
                    existing.add(rec["key"])
                rec.update(run=run_id, year=year, sitemap=c["sitemap"])
                out.write(json.dumps(rec) + "\n")
                out.flush()
                if rec["date"]:
                    with lock:
                        have[(oid, int(rec["date"][:4]))] += 1
                if rec["date"] and int(rec["date"][:4]) == year:
                    stored += 1
                    if stored >= need:
                        enough.set()
                why["staged_" + (rec["date_source"] or "undated")] += 1
                if len(samples) < 3:
                    samples.append({k: rec[k] for k in ("url", "title", "date", "date_source",
                                                        "sitemap_date", "printed_date", "meta_date")})
        cell = {"run": run_id, "outlet": src["name"], "year": year, "need": need,
                "sitemaps": len(maps), "candidates": len(uniq), "fetched": len(picked),
                "stored": stored, "outcomes": dict(why), "samples": samples,
                "seconds": round(time.time() - t0, 1),
                "at": datetime.datetime.now().isoformat(timespec="seconds")}
        with lock:
            with open(CELL_LOG, "a") as f:
                f.write(json.dumps(cell) + "\n")
        logger.info("%-18s %d  +%d of %d (%d candidates from %d sitemaps; %s) %.0fs",
                    src["name"], year, stored, need, len(uniq), len(maps),
                    ", ".join(f"{k}={v}" for k, v in why.most_common(6)), time.time() - t0)
        # hand the file to ingest: rename first so no writer appends to it
        if os.path.exists(staging) and os.path.getsize(staging):
            os.rename(staging, staging.replace(".jsonl", f"-{year}.ready.jsonl"))
        with lock:
            n = ingest(wait=False)
        if n:
            logger.info("ingested %d staged stories", n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", default="2001-2026")
    ap.add_argument("--target", type=int, default=400)
    ap.add_argument("--outlets", default=",".join(SOURCES), help="slugs: " + ", ".join(SOURCES))
    ap.add_argument("--workers", type=int, default=3, help="concurrent fetches per outlet")
    ap.add_argument("--oversample", type=float, default=1.4)
    ap.add_argument("--max-cells", type=int, default=0, help="per outlet")
    ap.add_argument("--max-new", type=int, default=0, help="per cell (validation runs)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--ingest", action="store_true", help="write staged stories and exit")
    ap.add_argument("--fix-dates", action="store_true", help="re-date ingested stories by the sitemap rule")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if args.fix_dates:
        fix_ingested_dates(args.dry_run)
        return

    if args.ingest:
        n = ingest(wait=True)
        logger.info("ingest: %d stories written", n or 0)
        return

    run_id = "live-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    # a previous run that died mid-cell left its file unrenamed; hand it over
    for path in glob.glob(os.path.join(STAGING, "*.jsonl")):
        if not path.endswith(".ready.jsonl"):
            os.rename(path, path[:-len(".jsonl")] + "-orphan.ready.jsonl")
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=600)
    slug_id = dict(conn.execute("SELECT slug, outlet_id FROM outlets"))
    existing = {dedupe_key(u) for (u,) in conn.execute(
        "SELECT canonical_url FROM articles WHERE canonical_url IS NOT NULL")}
    for path in glob.glob(os.path.join(STAGING, "*.jsonl")):
        existing.update(json.loads(line)["key"] for line in open(path) if line.strip())
    have = held_counts(conn, slug_id)
    conn.close()
    slugs = [s.strip() for s in args.outlets.split(",") if s.strip()]
    logger.info("run %s: outlets %s, years %s, target %d, %d URLs held",
                run_id, slugs, args.years, args.target, len(existing))
    lock = threading.Lock()
    threads = [threading.Thread(target=run_outlet, name=s,
                                args=(s, args, existing, have, slug_id, run_id, lock)) for s in slugs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    n = ingest(wait=False)
    logger.info("run %s done%s", run_id, f"; ingested {n}" if n else "")


if __name__ == "__main__":
    main()
