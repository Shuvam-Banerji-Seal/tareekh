"""Recover published_date for stories stored without one.

Most of the targets are old: fix_placeholder_dates.py set 15,539 trafilatura
1 January placeholders to NULL because neither the URL nor the stored body
carried a date. For each, this reads one page and takes the publisher's own
statement of the date, in this order of sources:

  1. the archived capture the story was extracted from (wayback_timestamp),
     when there is one: it is the version that existed at the time and puts no
     load on the publisher;
  2. otherwise the live page, but only if it is still the same page
     (pacing.same_page); a dead URL that redirects to the homepage would give
     the homepage's date, which is today;
  3. otherwise the earliest archived capture, reached through playback's own
     redirect (pacing.fetch_capture) rather than the availability API.

On the page, a printed dateline with a cue word ("Posted:", "Updated:")
outranks metadata, as in the collector. Metadata saying 1 January at day
precision is refused, being the same placeholder this pass exists to replace.
A date later than the capture it was read from is refused as impossible.

The capture's own timestamp is never used as the publication date. The
previous version fell back to it, and on this corpus the capture year was the
wrong publication year in 79% of the cases where the page could be checked.

Requests are paced by pacing.py. Every attempt is recorded in provenance
(source_url "date-recovery:<page>", so that no crawl record is overwritten),
and rows already attempted by this version are not selected again, so the ECIR
loop's bounded runs work through the backlog instead of repeating it.
"""

import argparse
import datetime
import json
import logging
import os
import queue
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from writelock import writer_lock  # noqa: E402
from pacing import UA, fetch_capture, http_get  # noqa: E402,F401  (UA re-exported for recover_authors)
from datelines import dateline, html_text  # noqa: E402

logger = logging.getLogger("recover_dates")

DB_PATH = "data/news.db"
PARSER_VERSION = "recover_dates/3"

DATE_PATTERNS = [
    re.compile(r'"datePublished"\s*:\s*"([^"]+)"'),
    re.compile(r'<meta[^>]+property=["\']article:published_time["\'][^>]+content=["\']([^"\']+)'),
    re.compile(r'<meta[^>]+itemprop=["\']datePublished["\'][^>]+content=["\']([^"\']+)'),
    re.compile(r'<meta[^>]+name=["\']publish-date["\'][^>]+content=["\']([^"\']+)'),
    re.compile(r'<meta[^>]+name=["\']pubdate["\'][^>]+content=["\']([^"\']+)', re.I),
    re.compile(r'"publishedAt"\s*:\s*"([^"]+)"'),
    re.compile(r'<time[^>]+datetime=["\']([^"\']+)'),
]

MIN_DATE = datetime.date(1990, 1, 1)
MAX_DATE = datetime.date.today() + datetime.timedelta(days=2)


def parse_date(text):
    """Return (iso_date, precision) from publisher metadata, or (None, None)."""
    if not text:
        return None, None
    for pattern in DATE_PATTERNS:
        m = pattern.search(text)
        if not m:
            continue
        raw = m.group(1).strip()
        iso = re.match(r"(\d{4})-(\d{2})-(\d{2})", raw)
        if not iso:
            alt = re.match(r"(\d{4})/(\d{2})/(\d{2})", raw)
            if not alt:
                continue
            iso = alt
        try:
            d = datetime.date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        except ValueError:
            continue
        if not (MIN_DATE <= d <= MAX_DATE):
            continue
        has_time = "T" in raw or re.search(r"\d{2}:\d{2}", raw)
        return d.isoformat(), ("exact" if has_time else "day")
    return None, None


def fetch(url, timeout=25):
    """(text, status) for one page, paced; raises pacing.Redirected if the
    response is a different page from the one asked for."""
    return http_get(url, timeout=timeout, check_redirect=True, with_status=True)


def ts_date(ts):
    try:
        return datetime.date(int(ts[:4]), int(ts[4:6]), int(ts[6:8]))
    except (TypeError, ValueError):
        return None


def page_date(html, not_after):
    """(iso, precision, how) the page states for itself, or (None, None, why)."""
    printed, how = dateline(html_text(html))
    meta, precision = parse_date(html)
    # a printed date on the very day the page was read, with earlier metadata,
    # is the site's header date (Hindustan Times prints today's date on top)
    if printed and meta and not_after and printed == not_after.isoformat() and meta < printed:
        printed = None
    if printed and how in ("dateline_cue", "dateline_ist"):
        date, precision, how = printed, "day", "dateline"
    elif meta and not (meta[5:] == "01-01" and precision != "exact"):
        date, how = meta, "meta"
    else:
        return None, None, ("placeholder_meta" if meta else "no_date_on_page")
    # a page cannot have been published after it was archived
    if not_after and datetime.date.fromisoformat(date) > not_after + datetime.timedelta(days=1):
        return None, None, "after_capture"
    return date, precision, how


def resolve(url, ts, collected=None):
    """Dict describing how (and whether) a date was recovered for one story."""
    result = {"date": None, "precision": None, "method": None, "code": None, "source_url": url}
    url = url.split("#", 1)[0]
    if re.search(r"[\s\x00-\x1f]", url):
        result["method"] = "malformed_url"
        return result
    # (name, how to fetch) in order; the earliest capture is skipped when the
    # recorded capture was already read, since it is usually the same one
    attempts = [("recorded_capture", ts)] if ts else [("live", None), ("earliest_capture", None)]
    why = None
    for name, when in attempts:
        try:
            if name == "live":
                html, code = fetch(url, timeout=25)
                target, not_after = url, datetime.date.today()
            else:
                html, code, cap = fetch_capture(url, when or "1996")
                target = f"https://web.archive.org/web/{cap}/{url}"
                not_after = ts_date(cap)
            if collected and (not not_after or collected < not_after):
                not_after = collected
        except urllib.error.HTTPError as e:
            result["code"], why = e.code, f"{name}:http_{e.code}"
            continue
        except Exception as e:
            result["code"], why = -1, f"{name}:{type(e).__name__}"
            continue
        result["code"] = code
        date, precision, how = page_date(html, not_after)
        if date:
            result.update(date=date, precision=precision, method=f"{name}_{how}", source_url=target)
            return result
        why = f"{name}:{how}"
    result["method"] = why or "no_attempt"
    return result


def writer(results, stop, run):
    """Single writer thread with its own connection, batching updates."""
    conn = sqlite3.connect(DB_PATH, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    pending, written = [], 0
    while not (stop.is_set() and results.empty()):
        try:
            pending.append(results.get(timeout=1.0))
        except queue.Empty:
            pass
        if len(pending) >= 200 or (pending and stop.is_set() and results.empty()):
            now = datetime.datetime.now().isoformat(timespec="seconds")
            with writer_lock(), conn:   # the lock for the write only (writelock.py)
                # only rows that are still undated; another pass may have dated one since
                conn.executemany(
                    """UPDATE articles SET published_date=?, published_date_precision=?
                       WHERE article_id=? AND (published_date IS NULL OR published_date='')""",
                    [(r["date"], r["precision"], r["article_id"]) for r in pending if r["date"]],
                )
                conn.executemany(
                    """INSERT OR REPLACE INTO provenance
                       (article_id, source_url, source_type, crawl_id, raw_response_code,
                        fetched_at, parser_version, notes)
                       VALUES (?,?,'date_recovery',?,?,?,?,?)""",
                    [
                        (r["article_id"], "date-recovery:" + r["source_url"], run, r["code"],
                         now, PARSER_VERSION,
                         json.dumps({"field": "published_date", "new": r["date"],
                                     "precision": r["precision"], "outcome": r["method"]}))
                        for r in pending
                    ],
                )
            written += sum(1 for r in pending if r["date"])
            pending = []
    conn.close()
    logger.info("writer thread done, %d dates written", written)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="max stories this run (0 = all)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--outlet", help="restrict to one outlet name")
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    run = "recover_dates-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")

    # usable, canonical stories only, archived ones first (no publisher load)
    sql = """SELECT a.article_id, a.canonical_url, a.wayback_timestamp, substr(a.collection_date, 1, 10)
             FROM articles a JOIN outlets o ON a.outlet_id = o.outlet_id
             WHERE (a.published_date IS NULL OR a.published_date = '')
               AND a.is_complete = 1 AND a.duplicate_of IS NULL
               AND a.canonical_url LIKE 'http%'
               AND NOT EXISTS (SELECT 1 FROM provenance p WHERE p.article_id = a.article_id
                               AND p.parser_version = ?)"""
    params = [PARSER_VERSION]
    if args.outlet:
        sql += " AND o.name = ?"
        params.append(args.outlet)
    sql += " ORDER BY (a.wayback_timestamp IS NULL), a.article_id"
    if args.limit:
        sql += f" LIMIT {int(args.limit)}"
    todo = conn.execute(sql, params).fetchall()
    logger.info("%s: %d undated stories this run (workers=%d)", run, len(todo), args.workers)

    results, stop = queue.Queue(), threading.Event()
    wt = threading.Thread(target=writer, args=(results, stop, run), daemon=True)
    wt.start()

    counts, done, start = {}, 0, time.time()

    def work(row):
        article_id, url, ts, collected = row
        try:
            collected = datetime.date.fromisoformat(collected) if collected else None
        except ValueError:
            collected = None
        try:
            r = resolve(url, ts, collected)
        except Exception as e:  # a single bad URL must never stop the run
            r = {"date": None, "precision": None, "method": "error:" + type(e).__name__,
                 "code": -1, "source_url": url}
        r["article_id"] = article_id
        return r

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for r in pool.map(work, todo):
            results.put(r)
            key = r["method"] if r["date"] else "none:" + (r["method"] or "")
            counts[key] = counts.get(key, 0) + 1
            done += 1
            if done % 200 == 0:
                rate = done / max(time.time() - start, 1)
                logger.info("%d/%d  %.2f/s", done, len(todo), rate)

    stop.set()
    wt.join(timeout=300)
    for k, v in sorted(counts.items(), key=lambda kv: -kv[1]):
        logger.info("  %-44s %6d", k, v)
    still = conn.execute(
        """SELECT COUNT(*) FROM articles WHERE (published_date IS NULL OR published_date = '')
           AND is_complete = 1 AND duplicate_of IS NULL""").fetchone()[0]
    logger.info("%s done; usable stories still undated: %d", run, still)
    conn.close()


if __name__ == "__main__":
    main()
