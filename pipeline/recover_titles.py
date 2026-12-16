"""Recover headlines for stories whose stored title is only the site's name.

repair_text.py strips branding locally, which fixes a title like
"The Hindu : Cities / Bangalore : <headline>". It cannot fix a title that is
nothing but branding ("The Hindu", "The Hindu : National", "Hindustan Times"),
because the headline is not in the row; it is in the page's heading markup.
About 7,400 stories were in that state on 2 October 2026, a third of them from
The Hindu's 2000s archive, where every page's <title> was the brand.

For each such story this fetches one archived capture (the recorded
wayback_timestamp when there is one, else the closest snapshot from the
capture, through playback), reads the headline with the collector's heading rules, and
writes it with the old title in provenance. Requests are paced per host by the
collector's Pacer. Bounded by --limit; safe to re-run, since only rows whose
title is still generic are selected.
"""

import argparse
import collections
import datetime
import json
import logging
import os
import sqlite3
import sys
import urllib.error
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from writelock import writer_lock  # noqa: E402
from collect_era import headline_from_html  # noqa: E402
from pacing import Redirected, fetch_capture  # noqa: E402
from titles import headline_of  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("recover_titles")
RULE = "recover_titles/1"


def recover(item):
    aid, url, ts = item
    # the recorded capture, else the earliest, through playback's own redirect
    # (pacing.fetch_capture): the availability API throttles far harder
    try:
        raw, _, _ = fetch_capture(url, ts or "1996")
    except Redirected:
        return aid, None, "redirected"
    except urllib.error.HTTPError as e:
        return aid, None, ("no_capture" if e.code == 404 else "fetch_failed")
    except Exception:
        return aid, None, "fetch_failed"
    head = headline_from_html(raw)
    return aid, head, ("recovered" if head else "no_heading")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/news.db")
    ap.add_argument("--limit", type=int, default=800)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    run = "recover_titles-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")

    tried = {a for (a,) in conn.execute(
        "SELECT article_id FROM provenance WHERE source_type = 'title_recovery'")}
    todo, old_titles = [], {}
    for aid, slug, title, url, ts in conn.execute(
            """SELECT a.article_id, o.slug, a.title, a.canonical_url, a.wayback_timestamp
               FROM articles a JOIN outlets o USING(outlet_id)
               WHERE a.is_complete = 1 AND a.duplicate_of IS NULL"""):
        if aid in tried or headline_of(title, slug):
            continue
        # a "#anchor" URL is one story on a page of many (The Tribune's pre-2010
        # section pages); the page's first heading belongs to another story
        if "#" in (url or ""):
            continue
        todo.append((aid, url, ts))
        old_titles[aid] = title
        if len(todo) >= args.limit:
            break
    logger.info("%d generic-titled stories this run (limit %d)", len(todo), args.limit)
    if args.dry_run or not todo:
        return

    outcome, rows = collections.Counter(), []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for aid, head, how in pool.map(recover, todo):
            outcome[how] += 1
            rows.append((aid, head, how))
    now = datetime.datetime.now().isoformat(timespec="seconds")
    with writer_lock(), conn:   # the lock for the write only (writelock.py)
        conn.executemany("UPDATE articles SET title = ? WHERE article_id = ?",
                         [(h, a) for a, h, _ in rows if h])
        # record every attempt, so a row that has no recoverable heading is not
        # fetched again on the next run
        conn.executemany(
            """INSERT OR REPLACE INTO provenance (article_id, source_url, source_type, crawl_id,
               fetched_at, parser_version, notes) VALUES (?, ?, 'title_recovery', ?, ?, ?, ?)""",
            [(a, f"title-recovery:{run}", run, now, RULE,
              json.dumps({"field": "title", "old": old_titles[a], "new": h, "outcome": how}))
             for a, h, how in rows])
    logger.info("%s: %s", run, dict(outcome))


if __name__ == "__main__":
    main()
