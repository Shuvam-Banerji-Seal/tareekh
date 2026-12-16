"""Clear publication dates that fall after the story was read.

A story cannot be published after its archived capture or after the day it
was collected. On 2 October 2026, 153 usable stories were dated more than two
days after collection (29 of them still in the future), and 42 after their
capture. Reading them showed the cause: a date the story mentions, not the
date it ran ("starting July 10", "re-exam on June 21"), taken by metadata or
dateline extraction. collect_era.choose_date now refuses such dates at
collection; this pass applies the same bound to the stored corpus.

The bound is the earliest of the capture day (wayback_timestamp), the
collection day and today, plus one day for the gap between UTC collection
stamps and IST publication dates (most stories one day "late" are that).
Offending dates are set NULL with the old value in provenance, which makes
the story a target for recover_missing_dates.py, whose page reading is now
bounded the same way. Run --dry-run first.
"""

import argparse
import collections
import datetime
import json
import logging
import sqlite3

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("fix_impossible_dates")
RULE = "fix_impossible_dates/1"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/news.db")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    run = "fix_impossible_dates-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    now = datetime.datetime.now().isoformat(timespec="seconds")
    today = datetime.date.today()

    changes, why, by_outlet = [], collections.Counter(), collections.Counter()
    for aid, outlet, d, prec, ts, collected in conn.execute(
            """SELECT a.article_id, o.name, a.published_date, a.published_date_precision,
                      a.wayback_timestamp, substr(a.collection_date, 1, 10)
               FROM articles a JOIN outlets o USING(outlet_id)
               WHERE a.is_complete = 1 AND a.published_date GLOB '[12][0-9][0-9][0-9]-*'"""):
        try:
            pub = datetime.date.fromisoformat(d[:10])
        except ValueError:
            continue
        bounds = {"today": today}
        if ts and len(ts) >= 8:
            try:
                bounds["capture"] = datetime.date(int(ts[:4]), int(ts[4:6]), int(ts[6:8]))
            except ValueError:
                pass
        if collected:
            try:
                bounds["collection"] = datetime.date.fromisoformat(collected)
            except ValueError:
                pass
        name, bound = min(bounds.items(), key=lambda kv: kv[1])
        if pub > bound + datetime.timedelta(days=1):
            changes.append((aid, d, prec, name, bound.isoformat()))
            why["after_" + name] += 1
            by_outlet[outlet] += 1

    for k, v in why.most_common():
        logger.info("  %-20s %6d", k, v)
    logger.info("most affected: %s", by_outlet.most_common(6))
    if args.dry_run:
        logger.info("dry run: %d dates not cleared", len(changes))
        return
    with conn:
        conn.executemany(
            "UPDATE articles SET published_date = NULL, published_date_precision = NULL WHERE article_id = ?",
            [(c[0],) for c in changes])
        conn.executemany(
            """INSERT OR REPLACE INTO provenance (article_id, source_url, source_type, crawl_id,
               fetched_at, parser_version, notes) VALUES (?, ?, 'date_correction', ?, ?, ?, ?)""",
            [(aid, f"impossible-date:{run}", run, now, RULE,
              json.dumps({"field": "published_date", "old": old, "old_precision": op, "new": None,
                          "evidence": f"after_{name}", "bound": bound}))
             for aid, old, op, name, bound in changes])
    logger.info("cleared %d dates (run %s)", len(changes), run)


if __name__ == "__main__":
    main()
