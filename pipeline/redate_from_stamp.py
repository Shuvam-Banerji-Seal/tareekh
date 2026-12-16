"""Date stories from the publication stamp that normalize_bylines.py cut from
their bodies.

normalize_bylines.py removes the page's closing timestamp line from a body
("Published - October 19, 2014 08:24 pm IST" on The Hindu, "First Published:
Dec 14, 2016 16:54 IST" on the Hindustan Times and Firstpost, "Published 26
January 2024, 05:23 IST" on Deccan Herald) and records the removed line in
provenance. The date passes that ran later read the body and so never saw it.
On 30 October 2026, 158 stories left undated on the placeholder day 2014-06-15
(fix_crawl_dates.py) still had such a stamp, and 45 dated stories carried
another date: mostly The Hindu's migrated archive and the Hindustan Times,
dated from an "Updated" line, such as a 2014 election story stored as 2021.

A publication stamp is the page's own statement of when the story was first
published, so it replaces a stored date more than TOLERANCE_DAYS away, or
dates an undated story. Stories whose date rests on their URL or on the
publisher's sitemap are left as they are (9 Hindustan Times sitemap dates fall
2 to 25 days after the stamp, as a sitemap's last-modified date can). Each change
writes the old value and the stamp to provenance. Run it under the writer lock
(`flock data/.writer.lock`, as `make clean-db` is run), and --dry-run first.
Part of `make clean-db`, after fix_crawl_dates.py and before
record_date_evidence.py.
"""

import argparse
import collections
import datetime
import json
import logging
import re
import sqlite3

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("redate_from_stamp")
RULE = "redate_from_stamp/1"
TOLERANCE_DAYS = 1

MDY = re.compile(r"^(?:First\s+)?Published(?:\s+on)?\s*[-:–]?\s*([A-Z][a-z]+)\.? (\d{1,2}),? ((?:19|20)\d{2})", re.I)
DMY = re.compile(r"^(?:First\s+)?Published(?:\s+on)?\s*[-:–]?\s*(\d{1,2}) ([A-Z][a-z]+),? ((?:19|20)\d{2})", re.I)
MONTH = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def stamp_date(line):
    m = MDY.match(line)
    if m:
        mon, d, y = m.groups()
    else:
        m = DMY.match(line)
        if not m:
            return None
        d, mon, y = m.groups()
    try:
        return datetime.date(int(y), MONTH[mon[:3].lower()], int(d)).isoformat()
    except (KeyError, ValueError):
        return None


def plan(conn):
    changes, outcome = [], collections.Counter()
    for aid, notes, stored, prec, ev in conn.execute(
            """SELECT p.article_id, p.notes, a.published_date, a.published_date_precision, a.date_evidence
               FROM provenance p JOIN articles a USING(article_id)
               WHERE p.parser_version LIKE 'normalize_bylines/%' AND json_valid(p.notes)
                 AND p.notes LIKE '%ublished%' AND a.is_complete = 1"""):
        stamp = next(((line, d) for line in json.loads(notes).get("removed", [])
                      if (d := stamp_date(line.strip()))), None)
        if not stamp:
            continue
        line, new = stamp
        if stored and abs((datetime.date.fromisoformat(stored[:10]) - datetime.date.fromisoformat(new)).days) <= TOLERANCE_DAYS:
            outcome["agrees"] += 1
        elif ev in ("url", "sitemap"):
            outcome[f"left_{ev}"] += 1
        else:
            outcome["dated" if not stored else "redated"] += 1
            changes.append((aid, stored, prec, new, line.strip()))
    return changes, outcome


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/news.db")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    changes, outcome = plan(conn)
    for k, v in sorted(outcome.items()):
        logger.info("  %-10s %6d", k, v)
    if args.dry_run:
        logger.info("dry run: %d changes not written", len(changes))
        return
    run = "redate_from_stamp-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    now = datetime.datetime.now().isoformat(timespec="seconds")
    with conn:
        for aid, stored, prec, new, line in changes:
            conn.execute("UPDATE articles SET published_date = ?, published_date_precision = 'day' WHERE article_id = ?",
                         (new, aid))
            conn.execute(
                """INSERT OR REPLACE INTO provenance
                   (article_id, source_url, source_type, crawl_id, fetched_at, parser_version, notes)
                   VALUES (?, ?, 'date_correction', ?, ?, ?, ?)""",
                (aid, f"date-correction:{run}", run, now, RULE,
                 json.dumps({"field": "published_date", "old": stored, "old_precision": prec,
                             "new": new, "stamp": line}, ensure_ascii=False)))
    logger.info("wrote %d changes (run %s)", len(changes), run)


if __name__ == "__main__":
    main()
