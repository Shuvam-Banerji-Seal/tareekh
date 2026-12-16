"""Verify stored publication dates against the publishers' own sitemaps.

About 300,000 stories came from earlier crawls of publishers' sites, and their
dates came from page metadata of unknown precision. Several of those publishers
list their back catalogue in date sitemaps (see collect_live.SOURCES), and a
sitemap entry is the publisher's own statement of when a story ran, made
independently of the story's text. On 2 October 2026 every stored Indian
Express story on four sampled days of 2009 appeared in IE's sitemap for exactly
that day (387 of 387, 375 of 375, 359 of 359, 320 of 320), which is how the
collection's 53,000-story 2009 cluster was shown to be genuine.

For each (outlet, sitemap) the pass reads the sitemap once and, for every
stored story of that outlet whose URL it lists, takes the date the listing
supports (collect_live.sitemap_evidence: a daily sitemap's day, or a monthly
sitemap's lastmod when it falls inside its month, since a lastmod outside it
is a later edit):

  * listed on the stored day (within one day, for the UTC/IST boundary)
      -> verified: provenance records the sitemap, precision becomes 'day'
         where it was unknown;
  * listed on another day
      -> corrected to the sitemap's date, the old date kept in provenance,
         since the publisher's sitemap outranks metadata in the collection's
         order of evidence (collect_era.choose_date).

Stories the sitemap does not list are left unchanged. Only stories without an
independent date are considered: not dated from their URL, not collected from a
sitemap by collect_live.py, and not already verified. Daily sitemaps are read
for the days that hold such stories; monthly ones for the months. Requests are
paced by pacing.py, at one a second per publisher. Bounded by --limit
sitemaps per run, so the ECIR loop can run it every cycle.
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
from writelock import writer_lock  # noqa: E402
from collect_era import date_from_url, dedupe_key  # noqa: E402
from collect_live import (SOURCES, child_sitemaps, read_sitemap, sitemap_evidence,  # noqa: E402
                          sitemap_period, within_period)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("verify_dates_sitemap")
RULE = "verify_dates_sitemap/3"


def candidates(conn, slug):
    """{(year, month, day): {dedupe_key: (article_id, date, precision)}} for one outlet."""
    done = {a for (a,) in conn.execute(
        """SELECT p.article_id FROM provenance p JOIN articles a USING(article_id) JOIN outlets o USING(outlet_id)
           WHERE o.slug = ? AND (p.parser_version LIKE 'collect_live/%' OR p.parser_version LIKE ?)""",
        (slug, RULE.split("/")[0] + "/%"))}
    out = collections.defaultdict(dict)
    for aid, url, d, prec in conn.execute(
            """SELECT a.article_id, a.canonical_url, a.published_date, a.published_date_precision
               FROM articles a JOIN outlets o USING(outlet_id)
               WHERE o.slug = ? AND a.is_complete = 1 AND a.duplicate_of IS NULL
                 AND a.published_date GLOB '[12][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]*'""", (slug,)):
        if aid in done or date_from_url(url or ""):
            continue
        y, m, dd = int(d[:4]), int(d[5:7]), int(d[8:10])
        out[(y, m, dd)][dedupe_key(url)] = (aid, d[:10], prec)
    return out


def revert_forward(conn, dry_run):
    """Undo corrections that moved a date later on a monthly sitemap.

    Versions 1 and 2 took a monthly sitemap's lastmod as the publication date
    whenever it fell inside the month, and so "corrected" 2,697 stored dates to
    later edit dates; checked against TOI's monotonic article numbers on
    3 October, the stored dates were the right ones. A row is restored only if
    its date is still the one the correction wrote."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from collect_live import sitemap_period
    from writelock import writer_lock
    run = "verify_dates_sitemap-revert-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    now = datetime.datetime.now().isoformat(timespec="seconds")
    todo = []
    for aid, notes, cur in conn.execute(
            """SELECT p.article_id, p.notes, a.published_date FROM provenance p JOIN articles a USING(article_id)
               WHERE p.parser_version IN ('verify_dates_sitemap/1', 'verify_dates_sitemap/2')
                 AND json_extract(p.notes, '$.outcome') = 'corrected'"""):
        n = json.loads(notes)
        period = sitemap_period(n.get("sitemap"))
        if period and period[0] == "month" and n["new"] > (n["old"] or "")[:10] and (cur or "")[:10] == n["new"]:
            todo.append((aid, n["old"], n.get("old_precision"), n["new"]))
    logger.info("reverting %d forward corrections%s", len(todo), " (dry run)" if dry_run else "")
    if dry_run or not todo:
        return
    with writer_lock(), conn:
        conn.executemany("UPDATE articles SET published_date = ?, published_date_precision = ? WHERE article_id = ?",
                         [(old, prec, aid) for aid, old, prec, _ in todo])
        conn.executemany(
            """INSERT OR REPLACE INTO provenance (article_id, source_url, source_type, crawl_id,
               fetched_at, parser_version, notes) VALUES (?, ?, 'date_correction', ?, ?, ?, ?)""",
            [(aid, f"date-verify-revert:{run}", run, now, RULE,
              json.dumps({"field": "published_date", "old": new, "new": old, "evidence": "revert",
                          "rule": "a monthly sitemap's lastmod is an upper bound, not the publication date"}))
             for aid, old, _, new in todo])
    logger.info("%s: reverted %d", run, len(todo))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/news.db")
    ap.add_argument("--outlets", default=",".join(SOURCES))
    ap.add_argument("--limit", type=int, default=300, help="sitemaps to read per outlet this run")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--revert-forward", action="store_true",
                    help="undo v1/v2 corrections that moved a date later on a monthly sitemap")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    if args.revert_forward:
        revert_forward(conn, args.dry_run)
        return
    run = "verify_dates_sitemap-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    now = datetime.datetime.now().isoformat(timespec="seconds")
    totals = collections.Counter()

    for slug in [s.strip() for s in args.outlets.split(",") if s.strip()]:
        src = SOURCES[slug]
        lo, hi = src["years"]
        cand = candidates(conn, slug)
        days = sorted(k for k in cand if lo <= k[0] <= hi)
        if not days:
            continue
        # which sitemaps to read: one per day, or every part of each month
        if "daily" in src:
            maps = [(src["daily"].format(Y=y, M=m, D=d), [(y, m, d)]) for y, m, d in days]
        else:
            index = child_sitemaps(src)
            months = sorted({(y, m) for y, m, _ in days})
            maps = [(u, [k for k in days if k[:2] == ym]) for ym in months for u in index.get(ym, [])]
        logger.info("%s: %d stories on %d days to check, %d sitemaps (reading up to %d)",
                    slug, sum(len(cand[k]) for k in days), len(days), len(maps), args.limit)
        # the sitemaps holding the most unverified stories first, so a bounded
        # run does the most good; a year whose first three daily sitemaps are
        # all missing (IE has none before 2009) is skipped from then on
        maps.sort(key=lambda mk: -sum(len(cand[k]) for k in mk[1]))
        verified, corrected = [], []
        seen, missing, found_year = set(), collections.Counter(), set()
        read = 0
        for url, keys in maps:
            if read >= args.limit:
                break
            year = keys[0][0]
            if missing[year] >= 3 and year not in found_year:
                continue
            read += 1
            try:
                rows = read_sitemap(url)
                found_year.add(year)
            except Exception as e:
                totals["sitemap_failed"] += 1
                if getattr(e, "code", None) == 404:
                    missing[year] += 1
                if totals["sitemap_failed"] <= 3:
                    logger.info("  sitemap failed: %s (%s: %s)", url, type(e).__name__, e)
                continue
            pool = {}
            for k in keys:
                pool.update(cand[k])
            for loc, lastmod in rows:
                hit = pool.get(dedupe_key(loc))
                if not hit or hit[0] in seen:
                    continue
                aid, stored, prec = hit
                seen.add(aid)
                # lastmod can be a later edit; the filing is the evidence
                # (collect_live.sitemap_evidence)
                sm_date = sitemap_evidence(lastmod, url)
                if not sm_date:
                    totals["listed_in_period" if within_period(stored, url) else "edit_date_only"] += 1
                    continue
                gap = (datetime.date.fromisoformat(sm_date) - datetime.date.fromisoformat(stored)).days
                monthly = sitemap_period(url)[0] == "month"
                if abs(gap) <= 1:
                    verified.append((aid, stored, prec, sm_date, url))
                elif monthly and gap > 1:
                    # lastmod is an upper bound on a monthly sitemap: a story
                    # published before it was last edited is consistent with it
                    verified.append((aid, stored, prec, stored, url))
                    totals["before_lastmod"] += 1
                else:
                    corrected.append((aid, stored, prec, sm_date, url))
        logger.info("  %s: verified %d, corrected %d", slug, len(verified), len(corrected))
        totals["verified"] += len(verified)
        totals["corrected"] += len(corrected)
        if args.dry_run:
            for aid, stored, _, sm, _ in corrected[:5]:
                logger.info("    would correct %d: %s -> %s", aid, stored, sm)
            continue
        with writer_lock(), conn:   # the lock for the write only (writelock.py)
            conn.executemany(
                """UPDATE articles SET published_date_precision = COALESCE(published_date_precision, 'day')
                   WHERE article_id = ?""", [(v[0],) for v in verified])
            conn.executemany(
                "UPDATE articles SET published_date = ?, published_date_precision = 'day' WHERE article_id = ?",
                [(c[3], c[0]) for c in corrected])
            conn.executemany(
                """INSERT OR REPLACE INTO provenance (article_id, source_url, source_type, crawl_id,
                   fetched_at, parser_version, notes) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                [(aid, f"date-verify:{sm_url}", "date_verification" if kind == "v" else "date_correction",
                  run, now, RULE,
                  json.dumps({"field": "published_date", "old": stored, "old_precision": prec,
                              "new": sm, "evidence": "publisher_sitemap", "sitemap": sm_url,
                              "outcome": "verified" if kind == "v" else "corrected"}))
                 for kind, group in (("v", verified), ("c", corrected))
                 for aid, stored, prec, sm, sm_url in group])
    logger.info("%s: %s", run, dict(totals))


if __name__ == "__main__":
    main()
