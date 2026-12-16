"""Separate headlines from bodies where extraction ran them together.

Three defects, measured on 3 October 2026 over complete stories:

  * the body repeats the headline, as its first line or below short page
    furniture such as a breadcrumb or on one line after a label ("Opinion
    <headline>"; version 2, 14,700 more stories), or
  * the body's first line repeats the headline (75,621 stories; 92% of the
    Hindustan Times' pages, most of the Indian Express's and Deccan
    Chronicle's, which put the <h1> inside the article container). An index
    over title and body counted the headline twice for these outlets and once
    for the rest. The line is removed and provenance keeps it.
  * the title is the body's opening cut mid-line (1,668, mostly archived
    Times of India pages whose headline markup trafilatura could not read):
    not a headline. The title is cleared, so that recover_titles.py reads the
    capture's heading markup instead.
  * the title is a site banner or navigation bar (titles.SITE_BANNER_TITLE):
    cleared likewise.

Version 3 (29 October 2026), from the most repeated titles of complete stories:

  * the title names the site, an edition or a desk and nothing else
    (titles.headline_of returns None: "Welcome To Outlook Online", 515;
    "The Hindu : National", 182; "The Tribune, Chandigarh, India"): cleared.
    The Tribune's section pages stored whole under that masthead are left to
    flag_nonarticle_rows.py, which excludes them.
  * The Hindu's 2002 pages, whose title and opening are the site's navigation
    ending in "Advts: Classifieds | Employment | Obituary | <desk>" (about 750):
    the navigation is cut from the body, kept in provenance, and the title
    cleared.

Idempotent: a repaired story no longer matches. Run --dry-run first.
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
from titles import SITE_BANNER_TITLE, drop_title_echo, headline_of, is_body_prefix  # noqa: E402
from flag_nonarticle_rows import TRIBUNE_PAGE, TRIBUNE_PAGE_WORDS  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("repair_title_echo")
RULE = "repair_title_echo/3"
HINDU_NAV_END = "Advts: Classifieds | Employment | Obituary"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/news.db")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    run = "repair_title_echo-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    now = datetime.datetime.now().isoformat(timespec="seconds")

    bodies, titles, outcome, by_outlet = [], [], collections.Counter(), collections.Counter()
    for aid, slug, title, body in conn.execute(
            """SELECT a.article_id, o.slug, a.title, a.body_text FROM articles a JOIN outlets o USING(outlet_id)
               WHERE a.is_complete = 1 AND a.title IS NOT NULL AND length(a.title) >= 8
                 AND (instr(substr(a.body_text, 1, 600), a.title) > 0
                      OR a.title LIKE 'Online edition of India%' OR a.title LIKE 'NEWSLINKS%'
                      OR a.title LIKE '%US EDITION SOUTH ASIA%' OR a.title LIKE 'HindustanTimes.com brings you%')"""):
        new_body = drop_title_echo(title, body)
        if new_body != body and new_body.strip():
            bodies.append((aid, new_body, body[:len(body) - len(new_body)], "title_echo"))
            outcome["body_echo_removed"] += 1
            by_outlet[slug] += 1
        why = ("banner" if SITE_BANNER_TITLE.match(title)
               else "body_prefix" if is_body_prefix(title, body) else None)
        if why:
            titles.append((aid, title, why))
            outcome["title_cleared_" + why] += 1
    seen = {aid for aid, _, _ in titles}
    edited = {b[0] for b in bodies}
    for aid, slug, title, body in conn.execute(
            """SELECT a.article_id, o.slug, a.title, a.body_text FROM articles a JOIN outlets o USING(outlet_id)
               WHERE a.is_complete = 1 AND a.title IS NOT NULL AND a.title != ''"""):
        if aid in seen:
            continue
        if title.startswith(HINDU_NAV_END) and aid not in edited:
            cut = (body or "").find(title.strip())
            if 0 <= cut < 1500:
                rest = body[cut + len(title.strip()):].lstrip("\n ")
                if len(rest.split()) >= 20:
                    bodies.append((aid, rest, body[:len(body) - len(rest)], "navigation_removed"))
                    outcome["hindu_nav_removed"] += 1
            titles.append((aid, title, "navigation"))
            outcome["title_cleared_navigation"] += 1
        elif headline_of(title, slug) is None:
            if TRIBUNE_PAGE.match(title) and len((body or "").split()) >= TRIBUNE_PAGE_WORDS:
                continue
            titles.append((aid, title, "generic"))
            outcome["title_cleared_generic"] += 1
    for k, v in sorted(outcome.items()):
        logger.info("  %-28s %7d", k, v)
    logger.info("echo by outlet: %s", by_outlet.most_common(8))
    if args.dry_run:
        for aid, nb, t, _ in bodies[:3]:
            logger.info("    %d: drop %r", aid, t[:80])
        for aid, t, why in titles[:3]:
            logger.info("    %d: clear %s title %r", aid, why, t[:80])
        return
    with conn:
        conn.executemany("UPDATE articles SET body_text = ?, word_count = ? WHERE article_id = ?",
                         [(nb, len(nb.split()), aid) for aid, nb, _, _ in bodies])
        conn.executemany("UPDATE articles SET title = NULL WHERE article_id = ?", [(aid,) for aid, _, _ in titles])
        conn.executemany(
            """INSERT OR REPLACE INTO provenance (article_id, source_url, source_type, crawl_id,
               fetched_at, parser_version, notes) VALUES (?, ?, 'text_repair', ?, ?, ?, ?)""",
            [(aid, f"title-echo:{run}", run, now, RULE, json.dumps({kind: True, "removed_prefix": t}))
             for aid, _, t, kind in bodies]
            + [(aid, f"title-clear:{run}", run, now, RULE,
                json.dumps({"title_not_headline": why, "old_title": t})) for aid, t, why in titles])
    logger.info("wrote %d body and %d title repairs (run %s)", len(bodies), len(titles), run)


if __name__ == "__main__":
    main()
