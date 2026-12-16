"""A random sample of the released stories for checking by hand.

396 stories, 33 in each of twelve strata: collection route (archived capture;
this release's sitemap collector; every other publisher-site story, which is
the earlier crawls' pages, The Tribune re-parse's live reads and a few Common
Crawl copies) by era (1997-2004, 2005-2012, 2013-2019,
2020-2026), an equal number per stratum, so that the error rates of the thin
early years and of each route can be estimated, not only the collection's
average. For each story the sheet gives what a checker needs to compare the
stored record with its source page: outlet, URL, the capture where there is one,
the stored date, title and the opening of the body. The checker fills in:

  is_story      y / n: a single news story, column or editorial, not a listing,
                gallery, navigation page or several stories run together
  title_ok      y / n / missing: the stored title is the story's headline
  body_ok       y / partial / n: the body is the story's text, complete
  date_ok       y / n / unknown: the stored date is the publication date

The frame is the dated stories of 1997-2026. strata() is shared with
e22_audit_score.py, which re-reads every sampled story's route and era at
scoring time, so that answers are weighted by the collection as it then is.
The sheet is not redrawn over answers: if it, or the annotation site's store,
holds any, the script stops unless given --force.

Usage: python3 e14_audit_sample.py [--force]
Writes data/ecir/audit/audit_sample.csv and audit_sample_key.json.
"""

import argparse
import csv
import datetime
import hashlib
import json
import os
import random
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
DB = os.environ.get("NEWS_DB", os.path.join(ROOT, "data", "news.db"))
OUT = os.path.join(ROOT, "data", "ecir", "audit")
N, SEED = 396, 31
ERAS = ((1997, 2004), (2005, 2012), (2013, 2019), (2020, 2026))
ROUTES = ("archive", "sitemap", "live")


def strata(conn):
    """(route, era) -> the article ids of the dated stories in that stratum."""
    out = {(r, e): [] for r in ROUTES for e in ERAS}
    for aid, has_ts, live, y in conn.execute(
            """SELECT a.article_id, a.wayback_timestamp IS NOT NULL OR a.source_type = 'wayback',
                      EXISTS (SELECT 1 FROM provenance pv WHERE pv.article_id = a.article_id
                              AND pv.parser_version LIKE 'collect_live/%'),
                      CAST(substr(a.published_date, 1, 4) AS INT)
               FROM articles a WHERE a.is_complete = 1 AND a.duplicate_of IS NULL
                 AND a.published_date GLOB '[12][0-9][0-9][0-9]-*'"""):
        route = "archive" if has_ts else ("sitemap" if live else "live")
        for e in ERAS:
            if e[0] <= y <= e[1]:
                out[(route, e)].append(aid)
    return out


def record_sha1(title, date, body):
    """Fingerprint of a stored record, as the annotation site and e22 compute it."""
    return hashlib.sha1("\x1f".join((title or "", date or "", body or "")).encode("utf-8")).hexdigest()


def add_fingerprints(conn):
    """Store each sampled record's fingerprint at drawing time in the key, where
    it is missing (the 5 November 2026 draw predates this step; nothing had
    written to the database between the draw and the fingerprints)."""
    path = os.path.join(OUT, "audit_sample_key.json")
    key = json.load(open(path))
    added = 0
    for k in key["items"].values():
        if k.get("drawn_sha1"):
            continue
        got = conn.execute("SELECT title, published_date, body_text FROM articles WHERE article_id = ?",
                           (k["article_id"],)).fetchone()
        if got:
            k["drawn_sha1"] = record_sha1(*got)
            added += 1
    json.dump(key, open(path, "w"), indent=1)
    print(f"added {added} drawing-time fingerprints")


def has_answers():
    """True if the sheet or the annotation site already holds audit answers."""
    sheet = os.path.join(OUT, "audit_sample.csv")
    if os.path.exists(sheet):
        with open(sheet, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if any((r.get(c) or "").strip() for c in ("is_story_y_n", "title_ok_y_n_missing",
                                                           "body_ok_y_partial_n", "date_ok_y_n_unknown")):
                    return True
    store = os.path.join(ROOT, "data", "ecir", "annotate", "annotations.sqlite")
    if os.path.exists(store):
        c = sqlite3.connect(f"file:{store}?mode=ro", uri=True)
        n = c.execute("SELECT COUNT(*) FROM ann WHERE task = 'audit'").fetchone()[0]
        c.close()
        return n > 0
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="redraw even though answers exist (they would no longer match)")
    ap.add_argument("--fingerprint", action="store_true", help="only add missing drawing-time fingerprints to the key")
    args = ap.parse_args()
    if args.fingerprint:
        add_fingerprints(sqlite3.connect(f"file:{DB}?mode=ro", uri=True))
        return
    if has_answers() and not args.force:
        raise SystemExit("the audit sheet or the annotation site holds answers: not redrawing (--force to override)")
    rng = random.Random(SEED)
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    strata_ = strata(conn)
    per = N // len(strata_)
    picked, sizes = [], {}
    for k, ids in sorted(strata_.items()):
        sizes[f"{k[0]} {k[1][0]}-{k[1][1]}"] = len(ids)
        picked += [(k, a) for a in rng.sample(ids, min(per, len(ids)))]
    rng.shuffle(picked)
    os.makedirs(OUT, exist_ok=True)
    key = {}
    with open(os.path.join(OUT, "audit_sample.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item", "outlet", "url", "capture", "stored_date", "stored_title", "opening",
                    "is_story_y_n", "title_ok_y_n_missing", "body_ok_y_partial_n", "date_ok_y_n_unknown", "notes"])
        for i, ((route, era), aid) in enumerate(picked, 1):
            outlet, url, ts, d, title, body = conn.execute(
                """SELECT o.name, a.canonical_url, a.wayback_timestamp, a.published_date, a.title, a.body_text
                   FROM articles a JOIN outlets o USING(outlet_id) WHERE a.article_id = ?""", (aid,)).fetchone()
            capture = f"https://web.archive.org/web/{ts}/{url}" if ts else ""
            w.writerow([i, outlet, url, capture, d, title or "", " ".join((body or "").split()[:120]),
                        "", "", "", "", ""])
            key[i] = {"article_id": aid, "route": route, "era": f"{era[0]}-{era[1]}",
                      "drawn_sha1": record_sha1(title, d, body)}
    json.dump({"drawn": datetime.date.today().isoformat(), "strata_sizes": sizes, "items": key},
              open(os.path.join(OUT, "audit_sample_key.json"), "w"), indent=1)
    print(f"wrote {len(picked)} items to {os.path.relpath(os.path.join(OUT, 'audit_sample.csv'), ROOT)}")


if __name__ == "__main__":
    main()
