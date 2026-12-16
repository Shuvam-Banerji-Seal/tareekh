"""Replace 1 January placeholder dates with the page's own dateline, or with NULL.

When this pass was written (2 October 2026), the corpus held 17,600 stories
dated 1 January against about 1,100 expected from a uniform calendar:
trafilatura, finding no machine-readable date, falls back to the first of
January of some year. Which year was measured, not assumed: of the 3,732 such
rows whose stored body still printed the publisher's dateline, the stored year
disagreed in 2,957 (79%), most often late by a year or two, which is the
signature of the archive capture year standing in for the publication year.
Those first counts included stories that later passes re-dated or excluded;
the paper's profile (e01_ecir_profile.py) gives the current figures. The
placeholder's year is therefore not evidence either.

So, for every 1 January date of day or unknown precision:

  * the body carries a dateline (datelines.py) that is not 1 January
      -> the dateline's date, precision 'day'
  * the dateline gives that same 1 January (version 4, below)
      -> kept: the story really was published on New Year's Day
  * no dateline, or a dateline of 1 January of another year
      -> published_date set NULL. The story leaves the dated panel, which it
         was distorting, and becomes a target for recover_missing_dates.py.

Dates of 'exact' precision (a full timestamp from structured metadata) are left
alone, and so is any 1 January that independent evidence confirms: the date in
the story's URL, the publisher's sitemap filing, or a printed date recorded at
collection. Version 1 lacked that check and cleared 1,068 such dates, 544 of
them URL dates that fix_dates_from_url restored each cycle only for this pass to
clear them again; --restore puts them back. Every change writes the old value
to provenance. Run --dry-run first.

Version 4 (1 November 2026) keeps a 1 January only when the dateline gives that
same date. Earlier versions kept any dateline reading 1 January, of whatever
year; 8 stories whose dateline gave 1 January of another year were left with a
wrong year. Such a story is now undated, since the dateline reader can also
pick up a date the story only mentions.
"""

import argparse
import collections
import datetime
import json
import logging
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collect_era import date_from_url  # noqa: E402
from datelines import dateline  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("fix_placeholder_dates")
RULE = "fix_placeholder_dates/4"


def confirmations(conn, ids):
    """article_id -> the dates that evidence independent of trafilatura's
    fallback gives for it: the live collector's sitemap filing and printed
    date, and verify_dates_sitemap's verified or corrected dates."""
    out = collections.defaultdict(set)
    ids = list(ids)
    for i in range(0, len(ids), 900):
        chunk = ids[i:i + 900]
        marks = ",".join("?" * len(chunk))
        for aid, kind, notes in conn.execute(
                f"""SELECT article_id, source_type, notes FROM provenance WHERE article_id IN ({marks})
                    AND (source_type = 'live' OR parser_version LIKE 'verify_dates_sitemap/%')""", chunk):
            try:
                n = json.loads(notes or "{}")
            except ValueError:
                continue
            keys = ("sitemap_date", "printed_date") if kind == "live" else ("new",)
            out[aid].update(n[k][:10] for k in keys if n.get(k))
    return out


def confirmed(url, date, confirms):
    """'url' or 'sitemap' when evidence other than metadata gives this date."""
    if date_from_url(url or "") == date[:10]:
        return "url"
    if date[:10] in confirms:
        return "sitemap"
    return None


def restore(conn, run, now, dry_run):
    """Put back the 1 January dates that version 1 cleared despite evidence."""
    cleared = {}
    for aid, notes in conn.execute(
            """SELECT article_id, notes FROM provenance WHERE parser_version LIKE 'fix_placeholder_dates/%'
               AND json_extract(notes, '$.evidence') = 'no_dateline' ORDER BY fetched_at"""):
        cleared[aid] = json.loads(notes)["old"]
    rows = conn.execute(f"""SELECT article_id, canonical_url FROM articles WHERE published_date IS NULL
                            AND article_id IN ({",".join(map(str, cleared)) or "0"})""").fetchall()
    confirms = confirmations(conn, [aid for aid, _ in rows])
    back = [(aid, cleared[aid], how) for aid, url in rows
            if (how := confirmed(url, cleared[aid], confirms.get(aid, ())))]
    logger.info("restore: %d cleared dates are confirmed (%s)", len(back),
                dict(collections.Counter(h for _, _, h in back)))
    if dry_run or not back:
        return
    with conn:
        conn.executemany("UPDATE articles SET published_date = ?, published_date_precision = 'day' WHERE article_id = ?",
                         [(d, aid) for aid, d, _ in back])
        conn.executemany(
            """INSERT OR REPLACE INTO provenance (article_id, source_url, source_type, crawl_id,
               fetched_at, parser_version, notes) VALUES (?, ?, 'date_correction', ?, ?, ?, ?)""",
            [(aid, f"placeholder-date:{run}", run, now, RULE,
              json.dumps({"field": "published_date", "old": None, "new": d, "evidence": how,
                          "outcome": "restored", "rule": "a confirmed 1 January is not a placeholder"}))
             for aid, d, how in back])
    logger.info("restored %d dates (run %s)", len(back), run)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/news.db")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--restore", action="store_true", help="restore confirmed dates cleared by version 1")
    args = ap.parse_args()
    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    run = "fix_placeholder_dates-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    now = datetime.datetime.now().isoformat(timespec="seconds")
    if args.restore:
        restore(conn, run, now, args.dry_run)
        return

    rows = conn.execute("""SELECT article_id, canonical_url, published_date, published_date_precision, body_text
                            FROM articles WHERE is_complete = 1 AND substr(published_date, 6, 5) = '01-01'
                              AND COALESCE(published_date_precision, '') <> 'exact'""").fetchall()
    confirms = confirmations(conn, [r[0] for r in rows])
    changes, outcome = [], collections.Counter()
    for aid, url, d, prec, body in rows:
        how = confirmed(url, d, confirms.get(aid, ()))
        if how:
            outcome["kept_confirmed_by_" + how] += 1
            continue
        found, how = dateline(body)
        if found and found == d[:10]:
            outcome["kept_dateline_confirms_jan1"] += 1
            continue
        if found and found[5:] == "01-01":
            # a 1 January of another year: the stored year is contradicted, but a
            # dateline reader can also pick up a date the story only mentions
            # ("effective from January 1, 2022"), so the story is undated
            new, new_prec, evidence = None, None, "dateline_jan1_other_year"
            outcome["set_null_dateline_jan1_other_year"] += 1
        elif found:
            new, new_prec, evidence = found, "day", how
            outcome["replaced_by_dateline_" + ("same_year" if found[:4] == d[:4] else "other_year")] += 1
        else:
            new, new_prec, evidence = None, None, "no_dateline"
            outcome["set_null_unverifiable"] += 1
        changes.append((aid, d, prec, new, new_prec, evidence))

    for k, v in sorted(outcome.items()):
        logger.info("  %-36s %7d", k, v)
    if args.dry_run:
        logger.info("dry run: %d changes not written", len(changes))
        return
    with conn:
        conn.executemany(
            "UPDATE articles SET published_date = ?, published_date_precision = ? WHERE article_id = ?",
            [(new, np, aid) for aid, _, _, new, np, _ in changes])
        conn.executemany(
            """INSERT OR REPLACE INTO provenance (article_id, source_url, source_type, crawl_id,
               fetched_at, parser_version, notes) VALUES (?, ?, 'date_correction', ?, ?, ?, ?)""",
            [(aid, f"placeholder-date:{run}", run, now, RULE,
              json.dumps({"field": "published_date", "old": old, "old_precision": op,
                          "new": new, "evidence": ev}))
             for aid, old, op, new, _, ev in changes])
    logger.info("wrote %d changes (run %s)", len(changes), run)


if __name__ == "__main__":
    main()
