"""Profile of the collection for the ECIR resource paper.

Everything the ECIR manuscript quotes about the collection is computed here,
straight from the database, and written to data/ecir_profile.json; the macros
are made from that file by e02_ecir_macros.py. The collection is still growing
while the paper is written, so a hand-copied number would be wrong within the
hour.

The unit is the story: is_complete = 1 AND duplicate_of IS NULL. Quality
assurance figures come from the provenance table, where every correction pass
records what it changed and why, so they are counts of recorded changes rather
than estimates.
"""

import collections
import datetime
import json
import os
import re
import sqlite3
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.environ.get("NEWS_DB", "../../data/news.db")
OUT = os.environ.get("ECIR_PROFILE_OUT", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "ecir_profile.json"))
STORY = "a.is_complete = 1 AND a.duplicate_of IS NULL"
FIRST_YEAR, LAST_YEAR = 1997, 2026
MIN_CELL, DENSE_CELL = 30, 100



def placeholder_changes(conn):
    """The standing 1 January repairs, one per story. Version 1 of the pass
    cleared some URL-dated stories again every cycle after fix_dates_from_url
    restored them, and cleared some dates that a sitemap confirmed; version 2
    restored all of those, so they are left out, and each story counts once."""
    first, restored = {}, set()
    # current stories only: rows since excluded or found to be copies are left out
    for aid, notes in conn.execute("""SELECT pv.article_id, pv.notes FROM provenance pv JOIN articles a USING(article_id)
                                      WHERE pv.parser_version LIKE 'fix_placeholder_dates/%'
                                        AND a.is_complete = 1 AND a.duplicate_of IS NULL ORDER BY pv.fetched_at"""):
        n = json.loads(notes)
        if n.get("outcome") == "restored":
            restored.add(aid)
        else:
            first.setdefault(aid, n)
    return {a: n for a, n in first.items() if a not in restored}

def one(conn, sql, *args):
    return conn.execute(sql, args).fetchone()[0]


def main():
    conn = sqlite3.connect(f"file:{os.path.abspath(DB)}?mode=ro", uri=True)
    p = {}

    span = range(FIRST_YEAR, LAST_YEAR + 1)

    # ---- size
    p["rows_total"] = one(conn, "SELECT COUNT(*) FROM articles")
    p["captures_usable"] = one(conn, "SELECT COUNT(*) FROM articles a WHERE a.is_complete = 1")
    p["stories"] = one(conn, f"SELECT COUNT(*) FROM articles a WHERE {STORY}")
    p["rows_excluded"] = one(conn, "SELECT COUNT(*) FROM articles WHERE is_complete = 0")
    p["duplicate_captures"] = one(conn, "SELECT COUNT(*) FROM articles a WHERE a.is_complete = 1 AND a.duplicate_of IS NOT NULL")
    lang = dict(conn.execute(f"""SELECT CASE WHEN a.language IS NULL OR a.language LIKE 'en%' THEN 'en' ELSE 'other' END,
                                 COUNT(*) FROM articles a WHERE {STORY} GROUP BY 1"""))
    p["stories_english"], p["stories_other_language"] = lang.get("en", 0), lang.get("other", 0)
    # words counted from the stored text: the word_count column was not updated by
    # every text repair (round-25 review), so it is not read here
    wc = {aid: len((b or "").split()) for aid, b in conn.execute(f"SELECT a.article_id, a.body_text FROM articles a WHERE {STORY}")}
    words = [n for n in wc.values() if n > 0]
    p["words_total"], p["words_median"] = sum(words), int(statistics.median(words))

    # ---- outlets and years
    # 'unknown' is a holding slug for rows whose outlet could not be resolved,
    # not an outlet; an outlet is Indian-language when most of its stories are
    per_outlet, lang_outlets, lang_ids = {}, 0, set()
    other_by_kind = collections.Counter()
    for oid, slug, n, en in conn.execute(f"""SELECT a.outlet_id, o.slug, COUNT(*),
                                             SUM(a.language IS NULL OR a.language LIKE 'en%')
                                             FROM articles a JOIN outlets o USING(outlet_id)
                                             WHERE {STORY} GROUP BY 1, 2"""):
        if slug == "unknown":
            continue
        per_outlet[oid] = n
        lang_outlets += en < n / 2
        if en < n / 2:
            lang_ids.add(oid)
        # non-English stories by the kind of outlet that holds them (round-27
        # review: about half sit in English-majority outlets, The Quint's Hindi)
        other_by_kind["in_language_outlets" if en < n / 2 else "in_english_outlets"] += n - en
    p["outlets_with_stories"] = len(per_outlet)
    p["stories_unknown_outlet"] = one(conn, f"""SELECT COUNT(*) FROM articles a JOIN outlets o USING(outlet_id)
                                              WHERE {STORY} AND o.slug = 'unknown'""")
    p["outlets_indian_language"] = lang_outlets
    p["other_language_by_outlet_kind"] = dict(other_by_kind)
    p["outlets_english"] = len(per_outlet) - lang_outlets
    p["outlets_ge100"] = sum(1 for n in per_outlet.values() if n >= 100)
    p["outlets_ge1000"] = sum(1 for n in per_outlet.values() if n >= 1000)
    # the English outlets among them, which Table 1 counts (round-38 review)
    p["outlets_english_ge1000"] = sum(1 for o, n in per_outlet.items() if n >= 1000 and o not in lang_ids)
    # rows an earlier crawl's clean-up script deleted outright, by its own
    # docstring: not countable from the database (round-42 review)
    qc = os.path.join(HERE, "..", "..", "archive", "scrapers", "quality_cleanup.py")
    if os.path.exists(qc):
        doc = open(qc).read(4000)
        got = {k: re.search(pat, doc) for k, pat in (("kaggle", r"kaggle articles \(([\d,]+)\)"),
                                                    ("non_english", r"non-English articles \(([\d,]+)\)"))}
        if all(got.values()):
            p["earlier_deletions_claimed"] = {k: int(v[1].replace(",", "")) for k, v in got.items()}
    by_year = collections.Counter()
    cells = collections.Counter()
    for oid, y, n in conn.execute(f"""SELECT a.outlet_id, CAST(substr(a.published_date,1,4) AS INT), COUNT(*)
                                      FROM articles a WHERE {STORY} AND a.published_date GLOB '[12][0-9][0-9][0-9]-*'
                                      GROUP BY 1, 2"""):
        by_year[y] += n
        cells[(oid, y)] = n
    p["stories_by_year"] = {y: by_year.get(y, 0) for y in span}
    p["stories_before_first_year"] = sum(n for y, n in by_year.items() if y < FIRST_YEAR)
    p["cells_ge30"] = sum(1 for (o, y), n in cells.items() if n >= MIN_CELL and y in span)
    p["cells_ge100"] = sum(1 for (o, y), n in cells.items() if n >= DENSE_CELL and y in span)
    outlets_per_year = {y: sum(1 for (o, yy), n in cells.items() if yy == y and n >= MIN_CELL) for y in span}
    p["outlets_ge30_by_year"] = outlets_per_year
    p["years_with_10_outlets"] = sum(1 for v in outlets_per_year.values() if v >= 10)
    p["min_year_count"] = min(p["stories_by_year"].values())
    p["thinnest_year"] = min(p["stories_by_year"], key=p["stories_by_year"].get)

    # ---- fields
    q = f"""SELECT SUM(a.published_date IS NOT NULL AND a.published_date <> ''),
                   SUM(a.author IS NOT NULL AND a.author <> ''),
                   SUM(a.section IS NOT NULL AND a.section <> ''),
                   SUM(a.title IS NOT NULL AND a.title <> ''),
                   SUM(a.published_date_precision = 'exact' AND COALESCE(a.published_date, '') <> ''),
                   SUM(a.published_date_precision = 'day' AND COALESCE(a.published_date, '') <> '')
            FROM articles a WHERE {STORY}"""
    dated, authored, sectioned, titled, exact, day = conn.execute(q).fetchone()
    p["dated_precision_null"] = dated - (exact or 0) - (day or 0)
    # bylines that credit a person or an agency, not a house credit or a desk
    p["pct_byline_person_or_wire"] = round(100 * one(conn, f"""SELECT COUNT(*) FROM articles a WHERE {STORY}
        AND a.author IS NOT NULL AND a.author <> '' AND a.byline_type IN ('person', 'wire')""") / p["stories"], 1)
    s = p["stories"]
    p["pct_dated"], p["pct_authored"] = round(100 * dated / s, 1), round(100 * authored / s, 1)
    p["pct_sectioned"], p["pct_titled"] = round(100 * sectioned / s, 1), round(100 * titled / s, 1)
    p["dated_exact"], p["dated_day"] = exact, day

    # ---- provenance of stories: archived capture, publisher sitemap, live page
    src = collections.Counter()
    src_year = collections.defaultdict(collections.Counter)
    for has_ts, live, y in conn.execute(f"""SELECT a.wayback_timestamp IS NOT NULL OR a.source_type = 'wayback',
                                              EXISTS (SELECT 1 FROM provenance pv WHERE pv.article_id = a.article_id
                                                      AND pv.parser_version LIKE 'collect_live/%'),
                                              CAST(substr(a.published_date, 1, 4) AS INT)
                                       FROM articles a WHERE {STORY}"""):
        route = "archive" if has_ts else ("sitemap" if live else "live")
        src[route] += 1
        if y and FIRST_YEAR <= y <= LAST_YEAR:
            src_year[y][route] += 1
    p["stories_by_source"] = dict(src)
    p["stories_by_year_source"] = {y: dict(src_year[y]) for y in span}

    # ---- collectors built for this release: how each story was dated
    for name, like in (("era", "collect_era/%"), ("live", "collect_live/%")):
        ds = collections.Counter()
        for (d,) in conn.execute(f"""SELECT json_extract(pv.notes, '$.date_source') FROM provenance pv
                                     JOIN articles a USING(article_id)
                                     WHERE pv.parser_version LIKE ? AND {STORY}""", (like,)):
            ds[d or "undated"] += 1
        p[f"{name}_stories"] = sum(ds.values())
        p[f"{name}_date_sources"] = dict(ds)

    # ---- what each story's date rests on (pipeline/record_date_evidence.py):
    # URL and sitemap dates are independent of the text, the dating task's
    # labels; the collectors of this release record their source; earlier
    # crawls recorded none
    p["date_evidence"] = dict(conn.execute(
        f"""SELECT COALESCE(a.date_evidence, 'undated'), COUNT(*) FROM articles a WHERE {STORY} GROUP BY 1"""))
    p["stories_common_crawl"] = one(conn, f"SELECT COUNT(*) FROM articles a WHERE {STORY} AND a.source_type = 'common_crawl'")

    # ---- archived stories with the capture's timestamp on record
    p["archive_stories"], p["archive_with_timestamp"] = conn.execute(
        f"""SELECT COUNT(*), SUM(a.wayback_timestamp IS NOT NULL AND a.wayback_timestamp <> ''
                                OR EXISTS (SELECT 1 FROM provenance pv WHERE pv.article_id = a.article_id
                                           AND pv.source_url LIKE '%web.archive.org/web/%'))
            FROM articles a WHERE {STORY} AND (a.wayback_timestamp IS NOT NULL OR a.source_type = 'wayback')""").fetchone()
    # of those, the ones whose timestamp is in the wayback_timestamp column itself
    # (the rest only in the capture URL recorded in provenance.source_url)
    p["archive_timestamp_column"] = one(conn, f"""SELECT COUNT(*) FROM articles a WHERE {STORY}
        AND (a.wayback_timestamp IS NOT NULL OR a.source_type = 'wayback') AND COALESCE(a.wayback_timestamp, '') <> ''""")

    # ---- length and concentration
    p["stories_under_90_words"] = sum(1 for n in wc.values() if n < 90)
    top = sorted(per_outlet.values(), reverse=True)
    p["pct_top3_outlets"] = round(100 * sum(top[:3]) / s, 1)
    p["pct_2025_2026"] = round(100 * (by_year.get(2025, 0) + by_year.get(2026, 0)) / s, 1)

    # ---- quality assurance, from what the passes recorded
    p["exclusion_reasons"] = dict(conn.execute(
        "SELECT COALESCE(exclusion_reason, 'unlabelled'), COUNT(*) FROM articles WHERE is_complete = 0 GROUP BY 1"))
    p["duplicate_groups"] = one(conn, "SELECT COUNT(DISTINCT duplicate_of) FROM articles WHERE duplicate_of IS NOT NULL")

    jan1 = collections.Counter()
    for n in placeholder_changes(conn).values():
        old, new = n.get("old"), n.get("new")
        if new is None:
            jan1["set_null"] += 1
            # undated because the dateline gave 1 January of another year: the
            # stored year is contradicted, so it counts among the wrong years
            if n.get("evidence") == "dateline_jan1_other_year":
                jan1["dateline_jan1_other_year"] += 1
        elif old and new and old[:4] != new[:4]:
            jan1["dateline_other_year"] += 1
        else:
            jan1["dateline_same_year"] += 1
    # placeholders whose own dateline says 1 January were left unchanged, so
    # they are not in provenance; count them from the stored text
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "pipeline"))
    from datelines import dateline
    from fix_placeholder_dates import confirmations, confirmed
    kept = 0
    rows = conn.execute("""SELECT a.article_id, a.canonical_url, a.published_date, a.body_text FROM articles a
                           WHERE a.is_complete = 1 AND substr(a.published_date, 6, 5) = '01-01'
                             AND COALESCE(a.published_date_precision, '') <> 'exact'""").fetchall()
    confirms = confirmations(conn, [r[0] for r in rows])
    for aid, url, d, body in rows:
        if confirmed(url, d, confirms.get(aid, ())):
            continue    # a URL or sitemap date, never a placeholder
        found, _ = dateline(body)
        if found and found == d[:10]:
            kept += 1
    jan1["dateline_confirms"] = kept
    p["jan1"] = dict(jan1)
    wrong = jan1["dateline_other_year"] + jan1["dateline_jan1_other_year"]
    checkable = wrong + jan1["dateline_same_year"] + kept
    p["jan1_checkable"] = checkable
    p["jan1_wrong_year_pct"] = round(100 * wrong / checkable, 1) if checkable else None
    # Table 1's repairs count the current stories each changed (exclusions and
    # copies count rows, of every row collected)
    story = {aid for (aid,) in conn.execute(f"SELECT a.article_id FROM articles a WHERE {STORY}")}

    def stories_in(sql, *args):
        return len({aid for (aid,) in conn.execute(sql, args)} & story)

    # a correction is a stored date the URL contradicted; rows with no stored
    # date were restorations of dates the placeholder pass had cleared
    p["url_date_corrections"] = stories_in("""SELECT DISTINCT article_id FROM provenance
                                              WHERE parser_version LIKE 'fix_dates_from_url/%'
                                                AND json_extract(notes, '$.old') IS NOT NULL""")
    p["impossible_dates_cleared"] = stories_in("SELECT DISTINCT article_id FROM provenance WHERE parser_version LIKE 'fix_impossible_dates/%'")
    # crawl and capture dates (fix_crawl_dates.py), by the signature that found them
    crawl = collections.Counter()
    days = collections.Counter()
    rows = [(run, aid, json.loads(n)) for run, aid, n in conn.execute(
        "SELECT crawl_id, article_id, notes FROM provenance WHERE parser_version LIKE 'fix_crawl_dates/%'")]
    undone = {n["revert"] for _, _, n in rows if n.get("revert")}       # runs undone by --revert
    for run, aid, n in rows:
        if n.get("revert") or run in undone or aid not in story:
            continue
        rule = n.get("rule", "")
        crawl[rule.split(":")[0]] += 1
        crawl["redated" if n.get("new") else "cleared"] += 1
        if rule.startswith("placeholder_day") and n.get("old"):
            days[n["old"][:10]] += 1
    top = days.most_common(1)
    p["crawl_dates"] = dict(crawl, total=sum(v for k, v in crawl.items() if k not in ("redated", "cleared")),
                            placeholder_days=len(days), largest_day=top[0][0] if top else None,
                            largest_day_rows=top[0][1] if top else 0)
    # how often the earlier crawls' dates held where the story's URL carries a
    # date: rows with no collector's record (the earlier crawls), against the
    # corrections the URL pass made to them
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "pipeline"))
    from collect_era import date_from_url
    recorded = {a for (a,) in conn.execute("""SELECT DISTINCT article_id FROM provenance
        WHERE parser_version LIKE 'collect_era/%' OR parser_version LIKE 'collect_live/%'
           OR (parser_version LIKE 'reparse_tribune/%' AND json_extract(notes, '$.inserted'))""")}
    fixed = {}
    for aid, notes in conn.execute("""SELECT article_id, notes FROM provenance WHERE parser_version LIKE 'fix_dates_from_url/%'
                                      AND json_extract(notes, '$.old') IS NOT NULL"""):
        n = json.loads(notes)
        fixed.setdefault(aid, n)        # the first correction holds the date the crawl stored
    checked = wrong_day = wrong_year = 0
    for aid, url in conn.execute(f"SELECT a.article_id, a.canonical_url FROM articles a WHERE {STORY}"):
        if aid in recorded or not date_from_url(url or ""):
            continue
        checked += 1
        if aid in fixed:
            wrong_day += 1
            wrong_year += fixed[aid]["old"][:4] != fixed[aid]["new"][:4]
    p["earlier_crawl_url_check"] = {"stories": checked, "contradicted": wrong_day, "wrong_year": wrong_year}
    # who collected each story: this release's collectors (collect_era,
    # collect_live, and the stories reparse_tribune.py added) or the project's
    # earlier crawls, by page source
    coll = collections.Counter()
    for aid, archived in conn.execute(f"""SELECT a.article_id, a.wayback_timestamp IS NOT NULL OR a.source_type = 'wayback'
                                          FROM articles a WHERE {STORY}"""):
        coll[("release" if aid in recorded else "earlier") + ("_archive" if archived else "_publisher")] += 1
    p["by_collector"] = dict(coll)
    # stories whose stored date is a monthly sitemap's lastmod with no page date
    # in the month to confirm it: an upper bound standing as the date; and the
    # sitemap-evidence stories whose day the page confirms (collect_live.page_confirms:
    # the collector took the day from the page, or a page date in the month is the
    # lastmod itself), whose month is the sitemap's
    from collect_live import sitemap_period, page_confirms
    monthly, page_dated = 0, set()
    for aid, notes, pd, ev in conn.execute(f"""SELECT pv.article_id, pv.notes, a.published_date, a.date_evidence
                                              FROM provenance pv JOIN articles a USING(article_id)
                                              WHERE pv.parser_version LIKE 'collect_live/%' AND {STORY}"""):
        d = json.loads(notes)
        if page_confirms(d, pd):
            if ev == "sitemap":
                page_dated.add(aid)
            continue
        per = sitemap_period(d.get("sitemap"))
        if per and per[0] == "month" and d.get("date_source") == "sitemap" \
                and (pd or "")[:10] == (d.get("sitemap_date") or "")[:10]:
            monthly += 1
    p["monthly_lastmod_dated"] = monthly
    p["sitemap_page_dated"] = len(page_dated)
    # stories this release's Tribune re-parse added from the publisher's live
    # pages (reparse_tribune.py), which read no robots.txt
    p["reparse_live_stories"] = one(conn, f"""SELECT COUNT(*) FROM articles a WHERE {STORY}
        AND a.wayback_timestamp IS NULL AND a.source_type <> 'wayback'
        AND EXISTS (SELECT 1 FROM provenance pv WHERE pv.article_id = a.article_id
                    AND pv.parser_version LIKE 'reparse_tribune/%' AND json_extract(pv.notes, '$.inserted'))""")
    # stories whose read day is known (a capture timestamp or a collection date),
    # the only ones the bound "not after the day the page was read" can apply to
    p["read_day_recorded"] = one(conn, f"""SELECT COUNT(*) FROM articles a WHERE {STORY}
        AND (COALESCE(a.wayback_timestamp, '') <> '' OR COALESCE(a.collection_date, '') <> '')""")
    # this release's stories under its 90-word gate: shortened by later repairs
    p["release_under_90"] = sum(1 for aid, n in wc.items() if n < 90 and aid in recorded)
    # dates read from the publication stamp the byline pass cut (redate_from_stamp.py)
    stamp = collections.Counter()
    for aid, n in conn.execute("SELECT article_id, notes FROM provenance WHERE parser_version LIKE 'redate_from_stamp/%'"):
        if aid in story:
            stamp["redated" if json.loads(n).get("old") else "dated"] += 1
    p["stamp_dates"] = dict(stamp, total=sum(stamp.values()))
    # earlier-crawl stories read from an archive capture, whose dates no other
    # evidence checks (the re-fetch stratum of e17_refetch.py)
    p["earlier_crawl_archived"] = one(conn, f"""SELECT COUNT(*) FROM articles a WHERE {STORY}
        AND a.date_evidence = 'earlier_crawl' AND (a.wayback_timestamp IS NOT NULL OR a.source_type = 'wayback')""")
    # stories left undated because their date runs years past their article number
    p["undated_by_article_number"] = one(conn, f"""SELECT COUNT(*) FROM provenance pv JOIN articles a USING(article_id)
                                               WHERE pv.parser_version LIKE 'undate_by_article_number/%' AND {STORY}""")
    # the first recovery pass wrote "date_recovery=<date|none>", later ones JSON
    p["dates_recovered_network"] = one(conn, """SELECT COUNT(*) FROM provenance WHERE parser_version LIKE 'recover_dates/%'
        AND CASE WHEN json_valid(notes) THEN json_extract(notes, '$.new') IS NOT NULL
                 ELSE notes LIKE 'date_recovery=%' AND notes NOT LIKE '%=none' END""")

    # rows each text repair changed (a row repaired twice by one rule counts once)
    rep = collections.defaultdict(set)
    # superseded versions of the author-profile repair, undone before the current one ran
    superseded = "('repair_author_profile/1', 'repair_author_profile/2')"
    for aid, notes in conn.execute(f"SELECT article_id, notes FROM provenance WHERE source_type = 'text_repair' "
                                   f"AND parser_version NOT IN {superseded}"):
        if aid not in story:
            continue
        try:
            n = json.loads(notes)
        except (TypeError, ValueError):
            continue
        for k in ("title_encoding", "title_branding", "title_first_line", "body_encoding", "title_echo",
                  "navigation_removed"):
            if n.get(k):
                rep[k].add(aid)
        if n.get("title_not_headline"):
            rep["title_not_headline"].add(aid)
        if n.get("dropped_bytes_by_context"):
            rep["dropped_bytes"].add(aid)
        for k in n.get("rule") or []:      # repair_residue.py
            rep[k].add(aid)
    p["text_repairs"] = {k: len(v) for k, v in rep.items()}
    p["residue_rows"] = stories_in("SELECT DISTINCT article_id FROM provenance WHERE parser_version LIKE 'repair_residue/%'")
    # what the text repairs leave (round-21 review): the dropped-bytes repair runs
    # only where the damage's signature shows, and the residue repair restores a
    # lost character only where the context leaves one reading, so a bare "â"
    # (a few genuine: Château) and U+FFFD remain in some current stories
    left = collections.Counter()
    for slug, t, b in conn.execute(f"""SELECT o.slug, a.title, a.body_text FROM articles a JOIN outlets o USING(outlet_id)
                                       WHERE {STORY} AND (a.body_text LIKE '%â%' OR a.title LIKE '%â%'
                                         OR instr(a.body_text, char(65533)) OR instr(a.title, char(65533)))"""):
        if "â" in (t or "") + (b or ""):
            left["bare_a"] += 1
            left["bare_a_toi"] += slug == "toi"
        if "\ufffd" in (b or ""):
            left["fffd_bodies"] += 1
        if "\ufffd" in (t or ""):
            left["fffd_titles"] += 1
        left["fffd_chars"] += (t or "").count("\ufffd") + (b or "").count("\ufffd")
        left["fffd_body_chars"] += (b or "").count("\ufffd")
    p["residue_left"] = dict(left)
    # stories that the collectors' title test (collect_era.INDEX_TITLE, applied by
    # this release's collectors only) would have refused: the earlier crawls' index,
    # tag and lookup pages left in the collection (round-24 review)
    from collect_era import INDEX_TITLE
    p["index_title_left"] = sum(1 for (t,) in conn.execute(f"SELECT a.title FROM articles a WHERE {STORY}")
                                if len(t or "") < 60 and INDEX_TITLE.search(t or ""))
    # bank-code lookup pages of The Times of India that the earlier crawls kept as
    # stories, and that no title or flag test catches (round-25 review)
    p["toi_ifsc_pages"] = one(conn, f"""SELECT COUNT(*) FROM articles a WHERE {STORY}
        AND a.canonical_url LIKE '%/ifsc-bank-codes/%'""")
    # archived stories dated by an earlier crawl alone whose stored date is their
    # capture's day: the capture date taken for the publication date, a signature
    # no pass yet repairs. A capture time is the row's wayback_timestamp or, where
    # that is empty, the one in a recorded capture URL (as for archive_with_timestamp)
    # the capture's day in UTC or in India (UTC+5:30): a capture after 18:30 UTC
    # falls on the next Indian day (round-28 review)
    def capture_days(ts):
        t = datetime.datetime.strptime(ts[:14].ljust(14, "0"), "%Y%m%d%H%M%S")
        return {t.date().isoformat(), (t + datetime.timedelta(hours=5, minutes=30)).date().isoformat()}

    def capture_day_counts(evidence):
        capture = {}
        for aid, url in conn.execute(f"""SELECT pv.article_id, pv.source_url FROM provenance pv JOIN articles a USING(article_id)
                                        WHERE {STORY} AND a.date_evidence = ?
                                          AND pv.source_url LIKE '%web.archive.org/web/%'""", (evidence,)):
            m = re.search(r"web\.archive\.org/web/(\d{14})", url or "")
            if m:
                capture.setdefault(aid, m.group(1))
        checkable = same = 0
        for aid, pd, ts in conn.execute(f"""SELECT a.article_id, a.published_date, a.wayback_timestamp FROM articles a
                                           WHERE {STORY} AND a.date_evidence = ?
                                             AND (a.wayback_timestamp IS NOT NULL OR a.source_type = 'wayback')
                                             AND a.published_date IS NOT NULL AND a.published_date <> ''""", (evidence,)):
            ts = ts if ts and len(ts) >= 8 and ts[:8].isdigit() else capture.get(aid)
            if not ts:
                continue
            try:
                days = capture_days(ts)
            except ValueError:
                continue
            checkable += 1
            same += pd[:10] in days
        return same, checkable
    left_day, checkable = capture_day_counts("earlier_crawl")
    url_same, url_checkable = capture_day_counts("url")
    p["capture_day_url_base"] = {"same": url_same, "checkable": url_checkable}
    # how many of the re-fetch's dated archived earlier-crawl pages (Section 4's
    # 78%) keep a capture time at all: the capture-day subset is barely in that
    # sample (round-33 review)
    detail = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data", "ecir", "refetch_sample.jsonl")
    if os.path.exists(detail):
        rs = [json.loads(line) for line in open(detail)]
        ea = [r for r in rs if (r.get("stratum") == "earlier_crawl_archived" or (r.get("evidence") == "earlier_crawl" and r.get("archived")))
              and r.get("outcome") == "fetched" and r.get("page_date") and r.get("stored_date")]
        ids = [r["article_id"] for r in ea]
        if ids:
            q = ",".join(map(str, ids))
            current = {a for (a,) in conn.execute(f"SELECT a.article_id FROM articles a WHERE {STORY} AND a.article_id IN ({q})")}
            with_ts = {a for (a,) in conn.execute(f"""SELECT a.article_id FROM articles a WHERE a.article_id IN ({q})
                          AND (COALESCE(a.wayback_timestamp, '') <> '' OR EXISTS (SELECT 1 FROM provenance pv
                               WHERE pv.article_id = a.article_id AND pv.source_url LIKE '%web.archive.org/web/%'))""")}
            p["refetch_earlier_archived_capture"] = {"dated": len(current), "with_capture": len(current & with_ts)}
    p["capture_day_left"], p["capture_day_checkable"] = left_day, checkable
    # task texts (taken before the profile repair) that still hold the author
    # profile repair_author_profile.py later cut: counted by text, the logged start
    # of the cut found in the split's text (round-29 review), over every split
    cut = {}
    for aid, n in conn.execute("SELECT article_id, notes FROM provenance WHERE parser_version = 'repair_author_profile/3'"):
        try:
            cut[aid] = (json.loads(n).get("cut_start") or "").strip()[:25]
        except (TypeError, ValueError):
            pass
    tasks = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data", "ecir", "tasks")
    files = {"wire": {"train": "wire/train.jsonl", "dev": "wire/dev.jsonl", "test": "wire/test.jsonl"},
             "dating": {"train": "dating/train_masked.jsonl", "dev": "dating/dev_masked.jsonl", "test": "dating/test_masked.jsonl"}}
    p["task_profiles_left"] = {}
    for task, splits in files.items():
        out = {}
        for split, rel in splits.items():
            path = os.path.join(tasks, rel)
            if not os.path.exists(path):
                continue
            total = kept = 0
            for line in open(path):
                d = json.loads(line)
                total += 1
                frag = cut.get(d.get("id", d.get("article_id")))
                kept += bool(frag and frag in (d.get("text") or ""))
            out[split] = {"texts": total, "with_profile": kept}
        p["task_profiles_left"][task] = out
    # wire splits: the masked text the models read. Masking deletes the byline
    # name that opens most profiles, so the profile is sought by its text after the
    # first three words as well (round-31 review)
    full = {}
    for aid, n in conn.execute("SELECT article_id, notes FROM provenance WHERE parser_version = 'repair_author_profile/3'"):
        try:
            full[aid] = (json.loads(n).get("cut_start") or "").strip()
        except (TypeError, ValueError):
            pass
    wmask = {}
    for split in ("train", "dev", "test"):
        path = os.path.join(tasks, "wire", f"{split}.jsonl")
        if os.path.exists(path):
            wmask[split] = 0
            for line in open(path):
                d = json.loads(line)
                text = full.get(d.get("id"))
                if not text:
                    continue
                masked = d.get("masked") or ""
                # the profile's text (after its header and the author's name, which
                # masking deletes), or its "ABOUT THE AUTHOR" header alone, which only
                # staff stories carry (round-32 review)
                body = re.sub(r"^-?\s*ABOUT THE AUTHOR\s*", "", text)
                frags = [text[:25], " ".join(body.split()[2:])[:25], " ".join(text.split()[3:])[:25]]
                wmask[split] += (any(f and len(f) >= 15 and f in masked for f in frags)
                                 or "ABOUT THE AUTHOR" in masked)
    p["task_profiles_left"]["wire_masked"] = wmask
    # the Tribune re-parse read the live page first: repaired stories whose new
    # text came from the live site (its provenance records no capture), and how
    # many of them keep the archive route they were first collected by (round-30 review)
    rl = dict(((st, live), n) for st, live, n in conn.execute(f"""SELECT a.source_type,
            json_extract(pv.notes, '$.capture') IS NULL, COUNT(DISTINCT a.article_id)
        FROM provenance pv JOIN articles a USING(article_id)
        WHERE pv.parser_version = 'reparse_tribune/1' AND pv.source_type = 'tribune_reparse' AND {STORY}
        GROUP BY 1, 2"""))
    # stories still more than two days from the date their own URL gives (by the
    # collectors' URL parser), after the URL pass, by outlet (round-35 review):
    # mostly Frontline, whose URLs carry an issue date a week or more after the story's
    from collect_era import date_from_url
    url_off = collections.Counter()
    for slug, u, pd in conn.execute(f"""SELECT o.slug, a.canonical_url, a.published_date FROM articles a JOIN outlets o USING(outlet_id)
                                       WHERE {STORY} AND a.published_date IS NOT NULL AND a.published_date <> ''"""):
        ud = str(date_from_url(u or "") or "")[:10]
        if len(ud) < 10:
            continue
        try:
            gap = abs((datetime.date.fromisoformat(ud) - datetime.date.fromisoformat(pd[:10])).days)
        except ValueError:
            continue
        if gap > 2:
            url_off[slug] += 1
    p["url_off_left"] = {"stories": sum(url_off.values()), "top": url_off.most_common(3)}
    # the archive collector's live fallback (collect_era.py reads the live page
    # where no capture serves), which reads no robots.txt (round-33 review)
    p["collect_era_live"] = one(conn, f"""SELECT COUNT(DISTINCT a.article_id) FROM provenance pv JOIN articles a USING(article_id)
        WHERE pv.parser_version LIKE 'collect_era/%' AND pv.source_type = 'live' AND {STORY}""")
    p["reparse_live"] = {"repaired_live": sum(n for (st, live), n in rl.items() if live),
                         "repaired_live_archive_route": rl.get(("wayback", 1), 0)}
    # Rediff's archived pages whose opening still carries the site's navigation bar
    # ("| HOME |"), which no pass removes (round-23 review)
    p["rediff_navigation"] = one(conn, f"""SELECT COUNT(*) FROM articles a JOIN outlets o USING(outlet_id)
        WHERE {STORY} AND o.slug = 'rediff' AND instr(substr(a.body_text, 1, 400), '| HOME |') > 0""")
    p["rediff_stories"] = one(conn, f"""SELECT COUNT(*) FROM articles a JOIN outlets o USING(outlet_id)
        WHERE {STORY} AND o.slug = 'rediff'""")
    # stories that an earlier run of the boilerplate rule excluded with all their
    # copies, which the rule as it now stands keeps (one article under several URLs)
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "pipeline"))
    import flag_nonarticle_rows
    lost = flag_nonarticle_rows.restorable(conn)
    p["boilerplate_lost"] = {"stories": len(lost), "rows": sum(len(g) for g in lost)}
    # authors' profiles that pages append under a story (repair_author_profile.py)
    p["author_profile_rows"] = stories_in("SELECT DISTINCT article_id FROM provenance WHERE parser_version = 'repair_author_profile/3'")
    p["text_repaired_rows"] = stories_in(f"SELECT DISTINCT article_id FROM provenance WHERE source_type = 'text_repair' "
                                         f"AND parser_version NOT IN {superseded}")
    p["sections_inferred"] = one(conn, "SELECT COUNT(*) FROM provenance WHERE source_type = 'section_inference'")
    p["languages_detected"] = one(conn, "SELECT COUNT(*) FROM provenance WHERE source_type = 'language_detection'")
    p["titles_recovered"] = one(conn, """SELECT COUNT(*) FROM provenance WHERE source_type = 'title_recovery'
                                         AND json_valid(notes) AND json_extract(notes, '$.new') IS NOT NULL""")

    # per-outlet summary for the collection table: the largest outlets, the
    # years in which each holds at least MIN_CELL stories, route and dating
    outlets = []
    for oid, name, n, dated, archived in conn.execute(f"""
            SELECT a.outlet_id, o.name, COUNT(*), SUM(a.published_date IS NOT NULL AND a.published_date <> ''),
                   SUM(a.wayback_timestamp IS NOT NULL OR a.source_type = 'wayback')
            FROM articles a JOIN outlets o USING(outlet_id)
            WHERE {STORY} AND o.slug <> 'unknown' GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 10"""):
        dense = sorted(y for (o, y), c in cells.items() if o == oid and c >= MIN_CELL and y in span)
        outlets.append({"name": name, "stories": n, "pct_dated": round(100 * dated / n, 1),
                        "pct_archive": round(100 * archived / n, 1), "dense_years": len(dense),
                        "first": dense[0] if dense else None, "last": dense[-1] if dense else None})
    p["top_outlets"] = outlets
    # the panel itself, for the collection figure: every outlet with at least
    # three years of MIN_CELL stories, and its count in each year
    names = dict(conn.execute("SELECT outlet_id, name FROM outlets"))
    p["outlet_names"] = dict(conn.execute("SELECT slug, name FROM outlets WHERE slug IS NOT NULL"))
    by_outlet = collections.defaultdict(dict)
    for (o, y), n in cells.items():
        if y in span:
            by_outlet[o][y] = n
    p["panel_cells"] = {names[o]: {str(y): n for y, n in sorted(v.items())}
                        for o, v in by_outlet.items()
                        if sum(1 for n in v.values() if n >= MIN_CELL) >= 3}

    # The Tribune 2000-2005 re-parse (reparse_tribune.py)
    p["tribune_reparsed"] = stories_in("""SELECT DISTINCT article_id FROM provenance
                                          WHERE parser_version LIKE 'reparse_tribune/%' AND source_type = 'tribune_reparse'""")
    p["tribune_inserted"] = one(conn, f"""SELECT COUNT(*) FROM provenance pv JOIN articles a USING(article_id)
                                          WHERE pv.parser_version LIKE 'reparse_tribune/%'
                                            AND pv.source_type IN ('wayback', 'live') AND {STORY}""")
    p["dates_verified_sitemap"] = one(conn, """SELECT COUNT(DISTINCT article_id) FROM provenance
                                               WHERE parser_version LIKE 'verify_dates_sitemap/%'""")
    # earlier-crawl dates checked against publishers' sitemaps: corrections
    # that moved a date later on a monthly sitemap were reverted (lastmod is
    # an edit stamp there), so valid corrections = corrected - reverted
    checked = stories_in("SELECT DISTINCT article_id FROM provenance WHERE parser_version LIKE 'verify_dates_sitemap/%'")
    corrected = sum(1 for (aid,) in conn.execute("""SELECT article_id FROM provenance WHERE parser_version LIKE 'verify_dates_sitemap/%'
                             AND json_valid(notes) AND json_extract(notes, '$.outcome') = 'corrected'""") if aid in story)
    reverted = sum(1 for (aid,) in conn.execute(
        "SELECT article_id FROM provenance WHERE source_url LIKE 'date-verify-revert:%'") if aid in story)
    p["sitemap_checked"], p["sitemap_corrected"] = checked, max(corrected - reverted, 0)
    p["sitemap_lastmod_edits"] = reverted
    p["sitemap_consistent_pct"] = round(100 * (checked - p["sitemap_corrected"]) / checked, 2) if checked else None
    p["dates_redated_from_page"] = one(conn, """SELECT COUNT(*) FROM provenance WHERE parser_version LIKE 'redate_from_page/%'
                                                AND json_extract(notes, '$.new') IS NOT NULL""")

    with open(OUT, "w") as f:
        json.dump(p, f, indent=1, sort_keys=True)
    print(f"wrote {OUT}: {p['stories']} stories, {p['outlets_with_stories']} outlets, "
          f"{p['cells_ge30']} cells >= {MIN_CELL}")


if __name__ == "__main__":
    main()
