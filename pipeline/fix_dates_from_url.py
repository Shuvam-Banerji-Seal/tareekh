"""Correct stored publication dates that contradict the date in the story's own URL.

Several outlets' older URL schemes are the publication date:
The Hindu /2002/04/21/stories/, The Tribune /2006/20060501/, The Telegraph
/1060501/ (1 + yy + MM + DD), Rediff /news/2005/apr/14..., Outlook
fodname=20020916. On 16 September 2026 the corpus held 84,438 dated stories
with such a URL, and 4,008 of them carried a stored date more than two days away
from it; 1,615 were wrong by more than a year, which counts a story in the wrong
panel year. Reading samples showed the stored dates were placeholders
(2000-01-01, 2005-01-01) or archive capture dates (a 1998 Rediff column stored
as 2014-03-12), while the URL agreed with the page's own dateline.

The URL is not trusted blindly. The first 400 characters of the body are
searched for a dateline ("April 14, 2005", "Sunday, Apr 21, 2002"):

  * dateline agrees with the URL        -> corrected, evidence "url+dateline"
  * no dateline found                   -> corrected, evidence "url"
  * dateline agrees with the stored date -> left alone and counted as
                                            ambiguous, since two sources then
                                            disagree with the URL

A disagreement of two days or less is left alone: print editions, time zones
and late-night filing produce those legitimately; for a Frontline issue's cover
date, a month (collect_era.URL_TOLERANCE_DAYS).

On Rediff the URL wins over a dateline that agrees with the stored date. Its
archive pages print a header date that is often a month early: the story at
/news/1999/apr/01aiadmk.htm prints "March 1, 1999" and says the AIADMK
"Thursday declared" it would withdraw support, and 1 April 1999 was a Thursday,
1 March a Monday. Such a change is counted as corrected_url_over_dateline.

Patterns added on 30 October 2026 (Rediff's other sections, Rediff slide shows,
ANI's filing stamp, Frontline's issue date, Tehelka) found 17,000 more
contradicted dates, nearly all of them crawl dates: every ANI story had been
stored as 18-20 May 2026, the days the earlier crawl read it.

Nothing is lost. Every change writes the previous date and the evidence to
provenance, so the pass can be audited or reverted. Run --dry-run first.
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
from collect_era import URL_TOLERANCE_DAYS, date_from_url  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                    force=True)
logger = logging.getLogger("fix_dates_from_url")

DB_PATH = "data/news.db"
TOLERANCE_DAYS = 2
URL_OVER_DATELINE = re.compile(r"rediff\.com")

MONTH_NUM = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}

DATELINE = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?\s+(\d{1,2}),?\s+((?:19|20)\d{2})\b",
    re.I)


def dateline(body):
    """Dates printed at the head of the page, as ISO strings."""
    out = set()
    for mon, day, year in DATELINE.findall((body or "")[:400]):
        try:
            out.add(datetime.date(int(year), MONTH_NUM[mon.lower()[:3]], int(day)).isoformat())
        except (KeyError, ValueError):
            continue
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--show", type=int, default=0, help="print N examples per outcome")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    run = "fix_dates_from_url-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")

    changes, outcome, examples = [], collections.Counter(), collections.defaultdict(list)
    for aid, url, stored, prec, body in conn.execute(
            """SELECT article_id, canonical_url, published_date, published_date_precision,
                      substr(body_text, 1, 400)
               FROM articles WHERE is_complete = 1 AND canonical_url IS NOT NULL"""):
        from_url = date_from_url(url)
        if not from_url:
            continue
        if not stored:
            kind = "filled"
        else:
            try:
                gap = abs((datetime.date.fromisoformat(stored[:10])
                           - datetime.date.fromisoformat(from_url)).days)
            except ValueError:
                gap = None
            tolerance = next((t for pat, t in URL_TOLERANCE_DAYS if pat.search(url)), TOLERANCE_DAYS)
            if gap is not None and gap <= tolerance:
                outcome["agrees"] += 1
                continue
            kind = "corrected"
        printed = dateline(body)
        evidence = "url+dateline" if from_url in printed else "url"
        if stored and stored[:10] in printed and from_url not in printed:
            if not URL_OVER_DATELINE.search(url):
                outcome["ambiguous_dateline_matches_stored"] += 1
                examples["ambiguous"].append((aid, url, stored, from_url))
                continue
            kind = "corrected_url_over_dateline"
            outcome[kind] += 1
        else:
            outcome[f"{kind}_{evidence}"] += 1
        changes.append((aid, stored, prec, from_url, evidence))
        examples[f"{kind}_{evidence}"].append((aid, url, stored, from_url))

    for k, v in sorted(outcome.items()):
        logger.info("  %-36s %7d", k, v)
    if args.show:
        for k, rows in examples.items():
            logger.info("--- %s", k)
            for aid, url, stored, new in rows[:args.show]:
                logger.info("    [%d] %s -> %s  %s", aid, stored, new, url[:90])

    if args.dry_run:
        logger.info("dry run: %d changes not written", len(changes))
        return

    now = datetime.datetime.now().isoformat(timespec="seconds")
    with conn:
        for aid, stored, prec, new, evidence in changes:
            conn.execute(
                "UPDATE articles SET published_date = ?, published_date_precision = 'day' "
                "WHERE article_id = ?", (new, aid))
            conn.execute(
                """INSERT OR REPLACE INTO provenance
                   (article_id, source_url, source_type, crawl_id, fetched_at, parser_version, notes)
                   VALUES (?, ?, 'date_correction', ?, ?, 'fix_dates_from_url/1', ?)""",
                (aid, f"date-correction:{run}", run, now,
                 json.dumps({"field": "published_date", "old": stored, "old_precision": prec,
                             "new": new, "evidence": evidence})))
    logger.info("wrote %d date corrections (run %s)", len(changes), run)


if __name__ == "__main__":
    main()
