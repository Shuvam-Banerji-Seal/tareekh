"""Correct or clear the dates the earlier crawls took from the crawl or the capture.

The project's earlier crawls (date_evidence 'earlier_crawl') recorded no
evidence for their dates. Where a story's own URL carries its date,
fix_dates_from_url.py settles it; on 30 October 2026 that pass found every ANI
story stored as 18-20 May 2026, the days the crawl read them. This pass handles
three further signatures, each checked against evidence other than the stored
date:

  1. The Times of India's archive pages print the filing time in brackets,
     "[ Sunday, February 13, 2005 02:23:47 am TIMES NEWS NETWORK ]". Of the 452
     earlier-crawl stories that carry it, 414 were stored in another year. The
     printed date replaces a stored date more than two days away from it.
  2. Frontline's old URLs carry the volume: /fl1416/ is volume 14, and for all
     564 stories whose URL also carries the issue date, that date's year is 1983
     plus the volume. A stored year that contradicts the volume is cleared, since
     the URL gives no day. This applies to any date that no URL or sitemap
     backs, not only the earlier crawls' (a printed date can be a later edit).
  3. Placeholder days: a day on which the earlier crawls stored at least
     SPIKE_RATIO times the median of the 30 days around it (and at least
     SPIKE_MIN stories), counted on the dates as the crawls stored them, so
     that a day cleared by this pass does not lower its neighbours' baseline
     and the pass finds the same days when run again, and on which at least PRINTED_OFF of the stories that
     print a date (datelines.py; at least PRINTED_MIN of them) print one more
     than two days away. On 2014-06-15, 795 stories stand against a median of 21,
     and 82 of the 83 that print a date print another: a 2018 Section 377
     explainer, a 2023 G20 report. A story on such a day takes its printed date
     when that is a publication cue or a time-stamped date, and is cleared
     otherwise; a bare date in the text is too often a date the story mentions.

A cleared story leaves the dated panel and becomes a target for
recover_missing_dates.py. Every change writes the old value to provenance with
the rule that made it. Run it under the writer lock (`flock
data/.writer.lock`, as `make clean-db` is run), and --dry-run first.
Part of `make clean-db`, after fix_dates_from_url.py and before
record_date_evidence.py.
"""

import argparse
import collections
import datetime
import json
import logging
import os
import re
import sqlite3
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from datelines import dateline  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("fix_crawl_dates")
RULE = "fix_crawl_dates/1"
TOLERANCE_DAYS = 2
SPIKE_RATIO, SPIKE_MIN, PRINTED_MIN, PRINTED_OFF = 8, 50, 5, 0.8

MONTH = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
TOI_BRACKET = re.compile(r"\[\s*(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\s*,\s*([a-z]+)\s+(\d{1,2})\s*,\s*"
                         r"((?:19|20)\d{2})\s+\d{1,2}:\d{2}:\d{2}\s*[ap]m", re.I)
FRONTLINE_VOLUME = re.compile(r"frontline\.in(?::\d+)?/fl(\d{2})\d{2}/")


def toi_bracket(head):
    m = TOI_BRACKET.search(head or "")
    if not m:
        return None
    try:
        return datetime.date(int(m[3]), MONTH[m[1][:3].lower()], int(m[2])).isoformat()
    except (KeyError, ValueError):
        return None


def days_apart(a, b):
    return abs((datetime.date.fromisoformat(a[:10]) - datetime.date.fromisoformat(b[:10])).days)


def changed_by_this_pass(conn):
    """article_id -> the date it had before this pass, for the changes that
    stand (a run undone by --revert no longer counts)."""
    reverted = {json.loads(n)["revert"] for (n,) in conn.execute(
        f"SELECT notes FROM provenance WHERE parser_version = '{RULE}' AND json_extract(notes, '$.revert') IS NOT NULL")}
    out = {}
    for aid, run, notes in conn.execute(
            f"""SELECT article_id, crawl_id, notes FROM provenance WHERE parser_version = '{RULE}'
                AND json_extract(notes, '$.revert') IS NULL ORDER BY fetched_at"""):
        if run not in reverted:
            out.setdefault(aid, json.loads(notes)["old"])
    return out


def placeholder_days(conn):
    """Days whose earlier-crawl stories are a crawl's placeholder, with the
    counts that decided it, on the dates as the crawls stored them."""
    byday = collections.Counter(d for (d,) in conn.execute(
        """SELECT substr(published_date, 1, 10) FROM articles WHERE is_complete = 1
           AND duplicate_of IS NULL AND date_evidence = 'earlier_crawl'"""))
    before = changed_by_this_pass(conn)
    if before:
        ids = ",".join(map(str, before))
        for aid, d, ev in conn.execute(f"""SELECT article_id, published_date, date_evidence FROM articles
                                            WHERE article_id IN ({ids}) AND is_complete = 1 AND duplicate_of IS NULL"""):
            if d and ev == "earlier_crawl":
                byday[d[:10]] -= 1
            byday[before[aid][:10]] += 1
    out = {}
    for day, n in byday.items():
        try:
            x = datetime.date.fromisoformat(day)
        except (TypeError, ValueError):
            continue
        med = statistics.median(byday.get((x + datetime.timedelta(days=k)).isoformat(), 0)
                                for k in range(-15, 16) if k)
        if n < SPIKE_MIN or n < SPIKE_RATIO * max(med, 1):
            continue
        printed = collections.Counter()
        for (body,) in conn.execute(
                """SELECT substr(body_text, 1, 1500) || ' ' || substr(body_text, -800) FROM articles
                   WHERE is_complete = 1 AND duplicate_of IS NULL AND date_evidence = 'earlier_crawl'
                   AND published_date LIKE ?""", (day + "%",)):
            p, _ = dateline(body or "")
            if p:
                printed["off" if days_apart(p, day) > TOLERANCE_DAYS else "on"] += 1
        total = sum(printed.values())
        if total >= PRINTED_MIN and printed["off"] >= PRINTED_OFF * total:
            out[day] = {"stories": n, "median_30d": med, "printed_on": printed["on"], "printed_off": printed["off"]}
    return out


def plan(conn):
    changes, outcome = [], collections.Counter()
    # 1. The Times of India's bracketed filing time
    for aid, stored, prec, head in conn.execute(
            """SELECT article_id, published_date, published_date_precision, substr(body_text, 1, 600)
               FROM articles WHERE is_complete = 1 AND date_evidence = 'earlier_crawl' AND outlet_id IN
               (SELECT outlet_id FROM outlets WHERE name IN ('The Times of India', 'Economic Times'))"""):
        p = toi_bracket(head)
        if p and days_apart(p, stored) > TOLERANCE_DAYS:
            outcome["toi_bracket_redated"] += 1
            changes.append((aid, stored, prec, p, "toi_bracket"))
    seen = {c[0] for c in changes}
    # 2. Frontline's volume
    for aid, stored, prec, url in conn.execute(
            """SELECT article_id, published_date, published_date_precision, canonical_url FROM articles
               WHERE is_complete = 1 AND published_date IS NOT NULL AND canonical_url LIKE '%frontline.in%/fl%'
                 AND (date_evidence IS NULL OR date_evidence NOT IN ('url', 'sitemap'))"""):
        m = FRONTLINE_VOLUME.search(url or "")
        if m and stored[:4] != str(1983 + int(m[1])) and aid not in seen:
            outcome["frontline_volume_cleared"] += 1
            changes.append((aid, stored, prec, None, "frontline_volume"))
            seen.add(aid)
    # 3. placeholder days
    days = placeholder_days(conn)
    for day, info in sorted(days.items()):
        logger.info("placeholder day %s: %s", day, info)
    for day in days:
        for aid, stored, prec, body in conn.execute(
                """SELECT article_id, published_date, published_date_precision,
                          substr(body_text, 1, 1500) || ' ' || substr(body_text, -800) FROM articles
                   WHERE is_complete = 1 AND date_evidence = 'earlier_crawl' AND published_date LIKE ?""",
                (day + "%",)):
            if aid in seen:
                continue
            p, how = dateline(body or "")
            if p and how in ("dateline_cue", "dateline_ist") and days_apart(p, day) > TOLERANCE_DAYS:
                outcome["placeholder_redated"] += 1
                changes.append((aid, stored, prec, p, f"placeholder_day:{how}"))
            elif p and days_apart(p, day) <= TOLERANCE_DAYS:
                outcome["placeholder_confirmed_by_print"] += 1
            else:
                outcome["placeholder_cleared"] += 1
                changes.append((aid, stored, prec, None, "placeholder_day"))
    return changes, outcome, days


def revert(conn, run, dry_run):
    rows = conn.execute(f"""SELECT article_id, notes FROM provenance WHERE parser_version = '{RULE}' AND crawl_id = ?
                            AND json_extract(notes, '$.revert') IS NULL""", (run,)).fetchall()
    logger.info("run %s: %d changes to undo", run, len(rows))
    if dry_run or not rows:
        return
    now = datetime.datetime.now().isoformat(timespec="seconds")
    with conn:
        for aid, notes in rows:
            n = json.loads(notes)
            conn.execute("UPDATE articles SET published_date = ?, published_date_precision = ? WHERE article_id = ?",
                         (n["old"], n.get("old_precision"), aid))
            conn.execute(
                """INSERT OR REPLACE INTO provenance
                   (article_id, source_url, source_type, crawl_id, fetched_at, parser_version, notes)
                   VALUES (?, ?, 'date_correction', ?, ?, ?, ?)""",
                (aid, f"date-correction:revert-{run}", "revert-" + run, now, RULE,
                 json.dumps({"field": "published_date", "old": n["new"], "new": n["old"], "revert": run})))
    logger.info("undid %d changes of run %s", len(rows), run)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/news.db")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--revert", metavar="RUN", help="undo one run's changes (its crawl_id), recorded in provenance")
    args = ap.parse_args()
    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    if args.revert:
        return revert(conn, args.revert, args.dry_run)
    changes, outcome, days = plan(conn)
    for k, v in sorted(outcome.items()):
        logger.info("  %-32s %7d", k, v)
    logger.info("placeholder days: %d", len(days))
    if args.dry_run:
        logger.info("dry run: %d changes not written", len(changes))
        return
    run = "fix_crawl_dates-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    now = datetime.datetime.now().isoformat(timespec="seconds")
    with conn:
        for aid, stored, prec, new, why in changes:
            conn.execute("UPDATE articles SET published_date = ?, published_date_precision = ? WHERE article_id = ?",
                         (new, "day" if new else None, aid))
            conn.execute(
                """INSERT OR REPLACE INTO provenance
                   (article_id, source_url, source_type, crawl_id, fetched_at, parser_version, notes)
                   VALUES (?, ?, 'date_correction', ?, ?, ?, ?)""",
                (aid, f"date-correction:{run}", run, now, RULE,
                 json.dumps({"field": "published_date", "old": stored, "old_precision": prec,
                             "new": new, "rule": why})))
    logger.info("wrote %d changes (run %s)", len(changes), run)


if __name__ == "__main__":
    main()
