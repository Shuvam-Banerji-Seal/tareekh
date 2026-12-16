"""Renamed places, averaged per outlet, from the public release file.

e07's drift counts pool all outlets in a year, so a year's share moves with the
outlet mix (the 2009 spike, 2025-26's weight). Here each (outlet, year) gets its
own share of stories naming the new form among stories naming either form, and a
year's value is the mean over outlets with at least MIN_MENTIONS such stories
that year (the per-outlet averaging the event-memory study uses). A story counts
for a name if its title or text contains the name as a whole word, any case.

Writes paper/data/www_drift.json: per pair, the per-outlet-year counts, the
outlet-averaged yearly share, and the recent (2024-26) share (per outlet over the
three years, then averaged over outlets with at least MIN_RECENT mentions); and
the same recent share again over only the stories whose date rests on a URL or a
sitemap filing (date_evidence 'url' or 'sitemap'), to see whether the result
depends on the weaker dates.
"""

import collections
import json
import os
import re
import sqlite3
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
DB = os.environ.get("INDB_RELEASE", os.path.join(ROOT, "data/release/www/tareekh-v1.0.sqlite"))
OUT = os.path.join(HERE, "..", "data", "www_drift.json")
RENAMES = [("calcutta", "kolkata", 2001), ("orissa", "odisha", 2011), ("bangalore", "bengaluru", 2014),
           ("gurgaon", "gurugram", 2016), ("allahabad", "prayagraj", 2018)]   # as in e07_figures.py
MIN_MENTIONS, MIN_RECENT = 5, 10
WORD = re.compile(r"\b(" + "|".join(w for o, n, _ in RENAMES for w in (o, n)) + r")\b", re.I)


def main():
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    counts = {f"{o}>{n}": collections.defaultdict(lambda: [0, 0]) for o, n, _ in RENAMES}
    strong = {f"{o}>{n}": collections.defaultdict(lambda: [0, 0]) for o, n, _ in RENAMES}
    for oid, y, ev, title, body in c.execute("""
            SELECT outlet_id, CAST(substr(published_date, 1, 4) AS INT), date_evidence, title, body_text
            FROM corpus WHERE published_date >= '1997' AND body_text IS NOT NULL"""):
        found = {m.lower() for m in WORD.findall(f"{title or ''} {body}")}
        if not found:
            continue
        for o, n, _ in RENAMES:
            for tab in ((counts, strong) if ev in ("url", "sitemap") else (counts,)):
                if n in found:
                    tab[f"{o}>{n}"][(oid, y)][0] += 1
                if o in found:
                    tab[f"{o}>{n}"][(oid, y)][1] += 1
    out = {"min_mentions": MIN_MENTIONS, "min_recent": MIN_RECENT, "pairs": {}}
    for o, n, change in RENAMES:
        cell = counts[f"{o}>{n}"]
        yearly = {}
        for y in range(1997, 2027):
            shares = [a / (a + b) for (oid, yy), (a, b) in cell.items() if yy == y and a + b >= MIN_MENTIONS]
            if shares:
                yearly[y] = {"share": round(100 * statistics.mean(shares), 1), "outlets": len(shares)}
        recent = collections.defaultdict(lambda: [0, 0])
        for (oid, y), (a, b) in cell.items():
            if y in (2024, 2025, 2026):
                recent[oid][0] += a
                recent[oid][1] += b
        rs = [a / (a + b) for a, b in recent.values() if a + b >= MIN_RECENT]
        srec = collections.defaultdict(lambda: [0, 0])
        for (oid, y), (a, b) in strong[f"{o}>{n}"].items():
            if y in (2024, 2025, 2026):
                srec[oid][0] += a
                srec[oid][1] += b
        ss = [a / (a + b) for a, b in srec.values() if a + b >= MIN_RECENT]
        out["pairs"][f"{o}>{n}"] = {
            "old": o, "new": n, "renamed": change, "yearly": yearly,
            "recent_share": round(100 * statistics.mean(rs), 1) if rs else None,
            "recent_outlets": len(rs),
            "recent_share_url_sitemap": round(100 * statistics.mean(ss), 1) if ss else None,
            "recent_outlets_url_sitemap": len(ss),
            "cells": {f"{oid}:{y}": v for (oid, y), v in sorted(cell.items())},
        }
        print(f"{o}>{n}: recent {out['pairs'][f'{o}>{n}']['recent_share']}% over {len(rs)} outlets; "
              f"URL/sitemap-dated only {out['pairs'][f'{o}>{n}']['recent_share_url_sitemap']}% over {len(ss)}")
    json.dump(out, open(OUT, "w"), indent=1)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
