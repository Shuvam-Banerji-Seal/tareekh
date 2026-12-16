"""Re-date the stories whose date was read from a page dateline.

datelines.dateline() took the first cue word it met. The Hindu's migrated
archive prints "Updated - November 28, 2021 09:05 pm IST Published - <date>",
so its 2010 story on the coming 3G service was dated 2021; checked against
The Hindu's monotonic article numbers, 16 of 129 metadata-dated rows looked
wrong until it was clear the dateline-dated ones were the wrong ones. The
reader now prefers a publication cue over an update cue.

This pass re-reads, once, the page each affected story was dated from (the
recorded archive capture, or the page recovery read) and re-applies the
collector's order of evidence (collect_era.choose_date: URL, printed dateline,
metadata other than 1 January, bounded by the day the page was read). Changed
dates are written with the old value in provenance. Affected stories: those
collect_era dated by 'dateline', and those recover_missing_dates dated by a
dateline. Requests are paced by pacing.py; writes take the writer lock only
while writing.
"""

import argparse
import collections
import datetime
import json
import logging
import os
import re
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collect_era import choose_date, parse_html  # noqa: E402
from datelines import dateline, html_text  # noqa: E402
from pacing import http_get  # noqa: E402
from writelock import writer_lock  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("redate_from_page")
RULE = "redate_from_page/1"


def targets(conn):
    out = []
    for aid, url, d, ts in conn.execute(
            """SELECT a.article_id, a.canonical_url, a.published_date, a.wayback_timestamp
               FROM provenance p JOIN articles a USING(article_id)
               WHERE p.parser_version LIKE 'collect_era/%' AND json_valid(p.notes)
                 AND json_extract(p.notes, '$.date_source') = 'dateline' AND a.is_complete = 1"""):
        if ts:
            out.append((aid, url, d, f"https://web.archive.org/web/{ts}id_/{url}",
                        f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"))
    for aid, url, d, src in conn.execute(
            """SELECT a.article_id, a.canonical_url, a.published_date, p.source_url
               FROM provenance p JOIN articles a USING(article_id)
               WHERE p.parser_version LIKE 'recover_dates/%' AND json_valid(p.notes)
                 AND json_extract(p.notes, '$.outcome') LIKE '%dateline%' AND a.is_complete = 1"""):
        page = src.split("date-recovery:", 1)[-1]
        m = re.search(r"/web/(\d{8})", page)
        read_on = f"{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:8]}" if m else None
        if m:
            page = re.sub(r"/web/(\d{14})/", r"/web/\1id_/", page, count=1)
        out.append((aid, url, d, page, read_on))
    done = {a for (a,) in conn.execute("SELECT article_id FROM provenance WHERE parser_version = ?", (RULE,))}
    return [t for t in out if t[0] not in done]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/news.db")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    run = "redate_from_page-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    todo = targets(conn)
    logger.info("%s: %d stories dated from a page dateline", run, len(todo))
    outcome, changes, checked = collections.Counter(), [], []
    for aid, url, old, page, read_on in todo:
        try:
            raw = http_get(page, timeout=60, check_redirect=True)
        except Exception as e:
            outcome["fetch_failed:" + type(e).__name__] += 1
            continue
        data = parse_html(raw) or {}
        new, prec, src = choose_date(url, data.get("date"), dateline(html_text(raw))[0],
                                     not_after=read_on or datetime.date.today().isoformat())
        checked.append(aid)
        if (new or None) == ((old or "")[:10] or None):
            outcome["unchanged"] += 1
            continue
        outcome["changed_year" if (new or "")[:4] != (old or "")[:4] else "changed_day"] += 1
        changes.append((aid, old, new, prec, src))
        if len(changes) <= 8:
            logger.info("  %d: %s -> %s (%s)", aid, old, new, src)
    logger.info("%s", dict(outcome))
    if args.dry_run:
        return
    now = datetime.datetime.now().isoformat(timespec="seconds")
    changed = {c[0]: c for c in changes}
    with writer_lock(), conn:
        conn.executemany("UPDATE articles SET published_date = ?, published_date_precision = ? WHERE article_id = ?",
                         [(c[2], c[3], c[0]) for c in changes])
        # every re-read is recorded, so a re-run does not fetch it again
        conn.executemany(
            """INSERT OR REPLACE INTO provenance (article_id, source_url, source_type, crawl_id,
               fetched_at, parser_version, notes) VALUES (?, ?, 'date_correction', ?, ?, ?, ?)""",
            [(aid, f"redate-from-page:{run}", run, now, RULE,
              json.dumps({"field": "published_date", "old": changed[aid][1] if aid in changed else None,
                          "new": changed[aid][2] if aid in changed else None,
                          "evidence": (changed[aid][4] if aid in changed else "unchanged"),
                          "rule": "publication cue preferred to update cue"}))
             for aid in checked])
    logger.info("%s: wrote %d changed dates, %d re-reads recorded", run, len(changes), len(checked))


if __name__ == "__main__":
    main()
