"""Record, for every story, what its publication date rests on.

articles.date_evidence takes one of:

  url               the date in the story's URL agrees with the stored date's
                    year (collect_era.date_from_url); independent of the text
  sitemap           the publisher's sitemap filed the story on that date, as the
                    collector's source or as the check of verify_dates_sitemap.py;
                    independent of the text
  printed_dateline  a date printed on the page (a dateline, a publication cue, an
                    edition date), as chosen by collect_era.py or
                    collect_live.py, or by fix_placeholder_dates.py,
                    redate_from_page.py, fix_crawl_dates.py or
                    redate_from_stamp.py when they replaced a stored date
  metadata          page metadata, as chosen by the collectors of this release
  earlier_crawl     a date from earlier crawls, which did not record their
                    evidence (page metadata or a dateline, read by trafilatura)
  NULL              undated

The dating task takes its labels only from url and sitemap. Recomputed from
the stored date and the provenance table each run, so it follows every repair.
Run after the date passes; part of `make clean-db`.
"""

import argparse
import collections
import logging
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collect_era import date_from_url  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("record_date_evidence")


def evidence(conn):
    sitemap = {aid for (aid,) in conn.execute(
        """SELECT article_id FROM provenance WHERE (parser_version LIKE 'collect_live/%'
           AND json_valid(notes) AND json_extract(notes, '$.date_source') IN ('sitemap', 'sitemap+page'))
           OR parser_version LIKE 'verify_dates_sitemap/%'""")}
    recorded = dict(conn.execute(
        """SELECT article_id, json_extract(notes, '$.date_source') FROM provenance
           WHERE (parser_version LIKE 'collect_era/%' OR parser_version LIKE 'collect_live/%') AND json_valid(notes)"""))
    redated = {aid for (aid,) in conn.execute(
        """SELECT article_id FROM provenance WHERE parser_version LIKE 'fix_placeholder_dates/%'
           OR parser_version LIKE 'redate_from_page/%'
           OR parser_version LIKE 'redate_from_stamp/%'
           -- a crawl-date re-dating that stands: not a clearing, not undone by --revert
           OR (parser_version LIKE 'fix_crawl_dates/%' AND json_extract(notes, '$.new') IS NOT NULL
               AND json_extract(notes, '$.revert') IS NULL
               AND crawl_id NOT IN (SELECT json_extract(notes, '$.revert') FROM provenance
                                    WHERE parser_version LIKE 'fix_crawl_dates/%'
                                    AND json_extract(notes, '$.revert') IS NOT NULL))""")}
    out = {}
    for aid, url, d in conn.execute("SELECT article_id, canonical_url, published_date FROM articles"):
        if not d:
            out[aid] = None
        elif (date_from_url(url or "") or "")[:4] == d[:4]:
            out[aid] = "url"
        elif aid in sitemap:
            out[aid] = "sitemap"
        elif aid in redated or recorded.get(aid) == "dateline":
            out[aid] = "printed_dateline"
        elif recorded.get(aid) == "metadata":
            out[aid] = "metadata"
        else:
            out[aid] = "earlier_crawl"
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/news.db")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    ev = evidence(conn)
    logger.info("date evidence: %s", dict(collections.Counter(ev.values()).most_common()))
    if args.dry_run:
        return
    cols = {r[1] for r in conn.execute("PRAGMA table_info(articles)")}
    with conn:
        if "date_evidence" not in cols:
            conn.execute("ALTER TABLE articles ADD COLUMN date_evidence TEXT")
        conn.executemany("UPDATE articles SET date_evidence = ? WHERE article_id = ?",
                         [(v, k) for k, v in ev.items()])
    logger.info("recorded date evidence for %d rows", len(ev))


if __name__ == "__main__":
    main()
