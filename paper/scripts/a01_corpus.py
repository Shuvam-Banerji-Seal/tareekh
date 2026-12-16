"""Descriptive profile of the cleaned corpus, and the shape of its panel.

Everything downstream depends on two decisions made here:

  UNIT.  One row per *story*: is_complete = 1 AND duplicate_of IS NULL. Counting
         captures instead inflates every total by about 8%, because the same
         article was often fetched twice (live page plus Wayback snapshot).

  PANEL. The corpus is an unbalanced panel. 2026 holds 95,848 stories and 2018
         holds 755, not because Indian journalism stopped in 2018 but because
         the corpus grew out of archive dumps of very different sizes. Any
         year-on-year count is therefore a statement about collection, not about
         the press. This module writes the (outlet, year) cell counts that later
         modules use to restrict themselves to cells dense enough to compare, so
         that trends are measured *within* an outlet across years it is actually
         present in.

Writes data/corpus_profile.json.
"""

import collections
import json
import os
import sqlite3
import statistics
import sys

DB = os.environ.get("NEWS_DB", "../data/news.db")
OUT = os.path.join(os.path.dirname(__file__), "..", "data")

STORY = "a.is_complete = 1 AND a.duplicate_of IS NULL"
MIN_CELL = 30          # stories an (outlet, year) cell needs to enter the panel


def q(conn, sql, *args):
    return conn.execute(sql, args).fetchall()


def main():
    conn = sqlite3.connect(DB)
    p = {}

    total, captures, stories = q(conn, f"""
        SELECT (SELECT COUNT(*) FROM articles),
               (SELECT COUNT(*) FROM articles WHERE is_complete = 1),
               (SELECT COUNT(*) FROM articles a WHERE {STORY})""")[0]
    p["rows_total"] = total
    p["captures_usable"] = captures
    p["stories"] = stories
    p["rows_excluded"] = total - captures
    p["duplicate_captures"] = captures - stories

    p["exclusion_reasons"] = dict(q(conn, """
        SELECT COALESCE(exclusion_reason,'unlabelled'), COUNT(*) FROM articles
        WHERE is_complete = 0 GROUP BY 1 ORDER BY 2 DESC"""))

    p["outlets_total_rows"] = q(conn, "SELECT COUNT(*) FROM outlets")[0][0]
    p["outlets_with_stories"] = q(conn, f"""
        SELECT COUNT(*) FROM (SELECT 1 FROM articles a WHERE {STORY} GROUP BY a.outlet_id)""")[0][0]

    p["by_source_type"] = dict(q(conn, f"""
        SELECT COALESCE(a.source_type,'unknown'), COUNT(*) FROM articles a
        WHERE {STORY} GROUP BY 1 ORDER BY 2 DESC"""))
    p["by_outlet_type"] = dict(q(conn, f"""
        SELECT COALESCE(o.type,'unknown'), COUNT(*) FROM articles a JOIN outlets o USING(outlet_id)
        WHERE {STORY} GROUP BY 1 ORDER BY 2 DESC"""))
    p["by_article_type"] = dict(q(conn, f"""
        SELECT COALESCE(a.article_type,'unlabelled'), COUNT(*) FROM articles a
        WHERE {STORY} GROUP BY 1 ORDER BY 2 DESC"""))

    with_date, with_author, with_section = q(conn, f"""
        SELECT SUM(a.published_date IS NOT NULL AND a.published_date <> ''),
               SUM(a.author IS NOT NULL AND TRIM(a.author) <> ''),
               SUM(a.section IS NOT NULL AND a.section <> '')
        FROM articles a WHERE {STORY}""")[0]
    p["coverage"] = {
        "with_date": with_date, "with_date_pct": round(100 * with_date / stories, 1),
        "with_author": with_author, "with_author_pct": round(100 * with_author / stories, 1),
        "with_section": with_section, "with_section_pct": round(100 * with_section / stories, 1),
    }

    wc = [r[0] for r in q(conn, f"SELECT a.word_count FROM articles a WHERE {STORY} AND a.word_count > 0")]
    wc.sort()
    p["word_count"] = {
        "n": len(wc), "mean": round(statistics.fmean(wc), 1), "median": wc[len(wc)//2],
        "p10": wc[int(.10*len(wc))], "p90": wc[int(.90*len(wc))],
        "total_words": sum(wc),
    }

    # ---- the panel -------------------------------------------------------
    cells = q(conn, f"""
        SELECT o.slug, CAST(substr(a.published_date,1,4) AS INTEGER) yr, COUNT(*)
        FROM articles a JOIN outlets o USING(outlet_id)
        WHERE {STORY} AND a.published_date GLOB '[12][0-9][0-9][0-9]*'
        GROUP BY 1,2""")
    by_year = collections.Counter()
    by_outlet = collections.Counter()
    panel = {}
    for slug, yr, n in cells:
        if yr is None or yr < 1995 or yr > 2026:
            continue
        by_year[yr] += n
        by_outlet[slug] += n
        panel[f"{slug}|{yr}"] = n

    dense = {k: v for k, v in panel.items() if v >= MIN_CELL}
    p["panel"] = {
        "min_cell": MIN_CELL,
        "cells": len(panel),
        "dense_cells": len(dense),
        "stories_in_dense_cells": sum(dense.values()),
        "outlets_in_dense_cells": len({k.split("|")[0] for k in dense}),
        "years_in_dense_cells": sorted({int(k.split("|")[1]) for k in dense}),
        "cell_counts": panel,
    }
    p["stories_by_year"] = dict(sorted(by_year.items()))
    p["stories_by_outlet"] = dict(by_outlet.most_common())

    # How lopsided is the corpus? Gini over per-year story counts.
    ys = sorted(by_year.values())
    n = len(ys)
    p["year_gini"] = round(
        (2 * sum((i + 1) * v for i, v in enumerate(ys)) / (n * sum(ys))) - (n + 1) / n, 3)
    outs = sorted(by_outlet.values())
    m = len(outs)
    p["outlet_gini"] = round(
        (2 * sum((i + 1) * v for i, v in enumerate(outs)) / (m * sum(outs))) - (m + 1) / m, 3)
    top4 = sum(sorted(by_outlet.values(), reverse=True)[:4])
    p["top4_outlet_share"] = round(100 * top4 / sum(by_outlet.values()), 1)

    p["politicians"] = q(conn, "SELECT COUNT(*) FROM politicians")[0][0]
    p["politician_cases"] = q(conn, "SELECT COUNT(*) FROM politician_cases")[0][0]
    p["election_results"] = q(conn, "SELECT COUNT(*) FROM election_results")[0][0]
    p["topics"] = q(conn, "SELECT COUNT(*) FROM topics")[0][0]
    p["article_topic_links"] = q(conn, f"""
        SELECT COUNT(*) FROM article_topics at JOIN articles a USING(article_id) WHERE {STORY}""")[0][0]
    p["article_politician_links"] = q(conn, f"""
        SELECT COUNT(*) FROM article_politicians ap JOIN articles a USING(article_id) WHERE {STORY}""")[0][0]
    p["article_entity_links"] = q(conn, f"""
        SELECT COUNT(*) FROM article_entities ae JOIN articles a USING(article_id) WHERE {STORY}""")[0][0]

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "corpus_profile.json"), "w") as f:
        json.dump(p, f, indent=2)

    print(f"rows                {p['rows_total']:>9,}")
    print(f"  excluded          {p['rows_excluded']:>9,}  {p['exclusion_reasons']}")
    print(f"  usable captures   {p['captures_usable']:>9,}")
    print(f"  duplicate copies  {p['duplicate_captures']:>9,}")
    print(f"STORIES             {p['stories']:>9,}")
    print(f"outlets with text   {p['outlets_with_stories']:>9,} of {p['outlets_total_rows']} rows")
    print(f"words               {p['word_count']['total_words']:>9,}  "
          f"mean {p['word_count']['mean']}, median {p['word_count']['median']}")
    print(f"date {p['coverage']['with_date_pct']}%  author {p['coverage']['with_author_pct']}%  "
          f"section {p['coverage']['with_section_pct']}%")
    print(f"\npanel: {p['panel']['dense_cells']} of {p['panel']['cells']} (outlet,year) cells have "
          f">={MIN_CELL} stories, holding {p['panel']['stories_in_dense_cells']:,} stories "
          f"across {p['panel']['outlets_in_dense_cells']} outlets")
    print(f"concentration: top-4 outlets {p['top4_outlet_share']}% of stories; "
          f"Gini over years {p['year_gini']}, over outlets {p['outlet_gini']}")


if __name__ == "__main__":
    main()
