"""One JSON line describing the corpus now, for tracking the ECIR collection.

Appended to data/ecir/progress.jsonl by the loop after every enrichment cycle,
and read by whoever checks on the run. Everything is a count over stories
(is_complete = 1 AND duplicate_of IS NULL); `english` restricts to language
'en', which is what an English-press analysis should use.

The panel figures are the ones the collection is trying to move: how many
(outlet, year) cells reach 30 and 100 stories, and the thinnest years.
"""

import datetime
import json
import os
import sqlite3
import sys

DB = sys.argv[1] if len(sys.argv) > 1 else "data/news.db"
CELL_LOG = "data/ecir/collect_cells.jsonl"


def main():
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=120)
    S = "is_complete = 1 AND duplicate_of IS NULL"
    rows, captures, stories, english, dated, authored, sectioned = conn.execute(f"""
        SELECT COUNT(*), SUM(is_complete),
               SUM({S}), SUM({S} AND language = 'en'),
               SUM({S} AND published_date IS NOT NULL AND published_date <> ''),
               SUM({S} AND author IS NOT NULL AND TRIM(author) <> ''),
               SUM({S} AND section IS NOT NULL)
        FROM articles""").fetchone()

    by_year = dict(conn.execute(f"""
        SELECT substr(published_date,1,4), COUNT(*) FROM articles
        WHERE {S} AND language = 'en' AND published_date GLOB '[12][0-9][0-9][0-9]*'
        GROUP BY 1 ORDER BY 1"""))
    cells = conn.execute(f"""
        SELECT outlet_id, substr(published_date,1,4), COUNT(*) FROM articles
        WHERE {S} AND language = 'en' AND published_date GLOB '[12][0-9][0-9][0-9]*'
        GROUP BY 1, 2""").fetchall()
    dense30 = sum(1 for _, _, n in cells if n >= 30)
    dense100 = sum(1 for _, _, n in cells if n >= 100)
    years_with_10_dense = sum(
        1 for y in {c[1] for c in cells}
        if sum(1 for _, yy, n in cells if yy == y and n >= 30) >= 10)

    era = {"cells": 0, "stored": 0}
    if os.path.exists(CELL_LOG):
        with open(CELL_LOG) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                era["cells"] += 1
                era["stored"] += r.get("stored", 0)

    thin = sorted(((int(y), n) for y, n in by_year.items() if 1996 <= int(y) <= 2026),
                  key=lambda t: t[1])[:6]
    print(json.dumps({
        "at": datetime.datetime.now().isoformat(timespec="seconds"),
        "rows": rows, "captures": captures, "stories": stories, "english_stories": english,
        "pct_dated": round(100 * dated / stories, 1),
        "pct_authored": round(100 * authored / stories, 1),
        "pct_sectioned": round(100 * sectioned / stories, 1),
        "panel_cells_ge30": dense30, "panel_cells_ge100": dense100,
        "years_with_10_outlets_ge30": years_with_10_dense,
        "thinnest_years": thin,
        "era_collector": era,
        "stories_by_year": by_year,
    }))


if __name__ == "__main__":
    main()
