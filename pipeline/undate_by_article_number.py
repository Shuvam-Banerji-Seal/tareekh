"""Leave undated the Hindu stories whose date runs years past their article
number.

The Hindu numbers every story as it enters its publishing system
(.../article4405102.ece), and the numbers rise with time: the median number of
each year's stories increases from year to year. A story's number cannot be
years older than the story, so a stored date two or more years later than the
year its number belongs to is wrong. These are update stamps and migration
dates taken for the publication date, as an independent re-fetch of a random
sample found (paper/scripts/e17_refetch.py: a 2012 story stored as 2025). The
year a number belongs to is the year whose median number is nearest to it on a
log scale, the medians being taken over the outlet's own dated stories.

As with placeholders, such a date is not replaced by a guess. It is set to
NULL, and the old value goes to the provenance table (date_correction,
undate_by_article_number/1). Only The Hindu is treated: its numbers rise
monotonically, while The Times of India's and The Economic Times' interleave
older and newer ranges, so a gap there is no evidence (checked on 30 October
2026 against stories whose URL or sitemap gives the date).

Run inside `make clean-db`, before record_date_evidence.py.
Usage: python3 pipeline/undate_by_article_number.py [--db data/news.db] [--dry-run]
"""

import argparse
import collections
import datetime
import json
import logging
import math
import re
import sqlite3
import statistics

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("undate_by_article_number")
RULE = "undate_by_article_number/1"
NUMBER = re.compile(r"/article(\d{5,})\.ece")
MIN_PER_YEAR, MIN_GAP = 50, 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/news.db")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    rows = conn.execute("""SELECT a.article_id, a.canonical_url, a.published_date FROM articles a
                           JOIN outlets o USING(outlet_id)
                           WHERE o.slug = 'the_hindu' AND a.published_date IS NOT NULL""").fetchall()
    pts = []
    for aid, url, date in rows:
        m = NUMBER.search(url or "")
        if m and date[:4].isdigit():
            pts.append((aid, int(m.group(1)), int(date[:4]), date))
    by_year = collections.defaultdict(list)
    for _, n, y, _ in pts:
        by_year[y].append(n)
    median = {y: statistics.median(v) for y, v in by_year.items() if len(v) >= MIN_PER_YEAR}
    years = sorted(median)
    logger.info("median article number by year: %s", {y: int(median[y]) for y in years})

    def number_year(n):
        return min(years, key=lambda y: abs(math.log(median[y]) - math.log(n)))

    late = [(aid, d, number_year(n)) for aid, n, y, d in pts if y - number_year(n) >= MIN_GAP]
    logger.info("%d of %d numbered stories dated %d or more years after their number's year",
                len(late), len(pts), MIN_GAP)
    if args.dry_run or not late:
        return
    run = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S")
    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    with conn:
        conn.executemany("UPDATE articles SET published_date = NULL, published_date_precision = NULL "
                         "WHERE article_id = ?", [(aid,) for aid, _, _ in late])
        conn.executemany(
            """INSERT OR REPLACE INTO provenance (article_id, source_url, source_type, crawl_id,
               fetched_at, parser_version, notes) VALUES (?, ?, 'date_correction', ?, ?, ?, ?)""",
            [(aid, f"article-number-date:{run}", run, now, RULE,
              json.dumps({"field": "published_date", "old": d, "new": None, "number_year": ny,
                          "outcome": "undated", "rule": "a story is not published years after its number"}))
             for aid, d, ny in late])
    logger.info("undated %d stories (run %s)", len(late), run)


if __name__ == "__main__":
    main()
