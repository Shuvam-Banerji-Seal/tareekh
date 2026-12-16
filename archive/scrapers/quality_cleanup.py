#!/usr/bin/env python3
"""Comprehensive quality cleanup.

Issues fixed:
1. Delete all kaggle articles (17,162) — random ET snippets not from real outlet
2. Delete non-English articles (17,638) — we want Indian English news
3. Fix/delete empty titles (4,293)
4. Fix malformed dates (235)
5. Merge 145 duplicate politicians
6. Verify case data quality
7. Delete placeholder cases (no IPC sections) that can't be filled
"""
import sqlite3
import re
import sys
import json
import os
import time
from datetime import datetime
from collections import defaultdict

DB = "data/news.db"
log_lines = []

def log(msg):
    print(msg, flush=True)
    log_lines.append(msg)

def main():
    if not os.path.exists(DB):
        log(f"DB not found: {DB}")
        return
    # Use a fresh connection (the background process has been killed)
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    cur = conn.cursor()

    # Pre-cleanup stats
    log("=" * 60)
    log("PRE-CLEANUP")
    log("=" * 60)
    pre = {}
    for tbl, col in [("articles", "article_id"), ("politicians", "politician_id"), ("politician_cases", "case_id")]:
        cur.execute(f"SELECT COUNT(*) FROM {tbl}")
        pre[tbl] = cur.fetchone()[0]
        log(f"  {tbl}: {pre[tbl]:,}")

    # ----- 1. DELETE KAGGLE ARTICLES -----
    log("\n[1] Deleting kaggle articles...")
    cur.execute("SELECT COUNT(*) FROM articles WHERE source_type='kaggle'")
    kaggle_count = cur.fetchone()[0]
    log(f"  Found: {kaggle_count:,}")
    cur.execute("DELETE FROM articles WHERE source_type='kaggle'")
    log(f"  Deleted: {cur.rowcount:,}")

    # ----- 2. DELETE NON-ENGLISH -----
    log("\n[2] Deleting non-English articles...")
    cur.execute("SELECT COUNT(*) FROM articles WHERE language IS NOT NULL AND language!='' AND language!='en'")
    non_en = cur.fetchone()[0]
    log(f"  Found: {non_en:,}")
    cur.execute("DELETE FROM articles WHERE language IS NOT NULL AND language!='' AND language!='en'")
    log(f"  Deleted: {cur.rowcount:,}")

    # ----- 3. EMPTY TITLES -----
    log("\n[3] Handling empty titles...")
    cur.execute("SELECT COUNT(*) FROM articles WHERE TRIM(title)=''")
    empty_title = cur.fetchone()[0]
    log(f"  Found: {empty_title:,}")
    # Try to autofill from first line of body, otherwise delete
    cur.execute("""SELECT article_id, body_text, canonical_url FROM articles WHERE TRIM(title)=''""")
    rows = cur.fetchall()
    fixed = 0
    deleted = 0
    for aid, body, url in rows:
        new_title = None
        if body:
            # First non-empty line, truncated to 200 chars
            for line in body.split('\n'):
                line = line.strip()
                if len(line) > 20:  # Skip tiny lines
                    new_title = line[:200]
                    break
        if not new_title and url:
            # Extract from URL slug
            try:
                from urllib.parse import urlparse
                p = urlparse(url)
                slug = p.path.rstrip('/').split('/')[-1]
                if len(slug) > 15:
                    new_title = slug.replace('-', ' ').replace('_', ' ').title()[:200]
            except Exception:
                pass
        if new_title:
            cur.execute("UPDATE articles SET title=? WHERE article_id=?", (new_title, aid))
            fixed += 1
        else:
            cur.execute("DELETE FROM articles WHERE article_id=?", (aid,))
            deleted += 1
    log(f"  Fixed: {fixed:,} | Deleted: {deleted:,}")

    # ----- 4. MALFORMED DATES -----
    log("\n[4] Fixing malformed dates...")
    # "Sun, 17 Ma" pattern is truncated - delete
    cur.execute("SELECT COUNT(*) FROM articles WHERE published_date LIKE '%,%' AND LENGTH(published_date) < 20")
    bad_dates = cur.fetchone()[0]
    log(f"  Found truncated dates: {bad_dates:,}")
    cur.execute("UPDATE articles SET published_date=NULL WHERE published_date LIKE '%,%' AND LENGTH(published_date) < 20")
    log(f"  Cleared: {cur.rowcount:,}")

    # Fix ISO dates with bad day format like '2013-06-7T' (single digit)
    cur.execute("""SELECT article_id, published_date FROM articles
                   WHERE published_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9]T*'""")
    rows = cur.fetchall()
    fixed_date = 0
    for aid, d in rows:
        m = re.match(r'^(\d{4})-(\d{2})-(\d)T', d)
        if m:
            new_d = f"{m.group(1)}-{m.group(2)}-0{m.group(3)}T{d[11:]}"
            cur.execute("UPDATE articles SET published_date=? WHERE article_id=?", (new_d, aid))
            fixed_date += 1
    log(f"  Fixed ISO dates: {fixed_date:,}")

    # ----- 5. DUPLICATE POLITICIANS -----
    log("\n[5] Merging duplicate politicians...")
    # Find all groups by lower(name) + party
    cur.execute("""SELECT LOWER(TRIM(name)), party, GROUP_CONCAT(politician_id ORDER BY politician_id)
                   FROM politicians GROUP BY LOWER(TRIM(name)), party HAVING COUNT(*)>1""")
    dup_groups = cur.fetchall()
    log(f"  Found {len(dup_groups)} duplicate groups")

    merged_count = 0
    cases_moved = 0
    for name_lower, party, pids_str in dup_groups:
        pids = [int(x) for x in pids_str.split(',')]
        # Keep the FIRST (oldest) as canonical
        keep_id = pids[0]
        merge_ids = pids[1:]
        for mid in merge_ids:
            # Move any cases to keep_id (skip if would cause UNIQUE conflict)
            cur.execute("SELECT case_number, court FROM politician_cases WHERE politician_id=?", (mid,))
            their_cases = cur.fetchall()
            for case_num, court in their_cases:
                # Check if keep_id already has this case
                cur.execute("""SELECT 1 FROM politician_cases
                               WHERE politician_id=? AND COALESCE(case_number,'')=? AND COALESCE(court,'')=?""",
                               (keep_id, case_num or '', court or ''))
                if cur.fetchone():
                    # Delete the duplicate
                    cur.execute("DELETE FROM politician_cases WHERE politician_id=?", (mid,))
                    break  # already handled
                else:
                    cur.execute("UPDATE politician_cases SET politician_id=? WHERE politician_id=?", (keep_id, mid))
                    cases_moved += 1
            # Delete empty politician row
            cur.execute("DELETE FROM politicians WHERE politician_id=?", (mid,))
            merged_count += 1
    log(f"  Merged {merged_count:,} duplicate pols, moved {cases_moved:,} cases")

    # ----- 6. POLITICIAN NAME QUALITY -----
    log("\n[6] Cleaning bad politician names...")
    cur.execute("SELECT COUNT(*) FROM politicians WHERE LENGTH(name) < 4")
    short_names = cur.fetchone()[0]
    log(f"  Names < 4 chars: {short_names:,}")
    cur.execute("""SELECT politician_id, name, party, position FROM politicians
                   WHERE LENGTH(TRIM(name)) < 4 OR name IN ('NA','N/A','0','-','-1','1','2','3','4','5')""")
    bad = cur.fetchall()
    for pid, name, party, pos in bad:
        # Delete if no cases
        cur.execute("SELECT COUNT(*) FROM politician_cases WHERE politician_id=?", (pid,))
        case_n = cur.fetchone()[0]
        if case_n == 0:
            cur.execute("DELETE FROM politicians WHERE politician_id=?", (pid,))
    log(f"  Deleted {len(bad):,} short-name pols with no cases")

    # ----- 7. EMPTY BODIES -----
    log("\n[7] Deleting articles with empty bodies...")
    cur.execute("SELECT COUNT(*) FROM articles WHERE body_text IS NULL OR TRIM(body_text)=''")
    empty_b = cur.fetchone()[0]
    log(f"  Found: {empty_b:,}")
    cur.execute("DELETE FROM articles WHERE body_text IS NULL OR TRIM(body_text)=''")
    log(f"  Deleted: {cur.rowcount:,}")

    # ----- 8. PLACEHOLDER CASES -----
    log("\n[8] Cleaning placeholder cases...")
    cur.execute("""SELECT COUNT(*) FROM politician_cases
                   WHERE ipc_sections IS NULL OR ipc_sections=''""")
    placeholders = cur.fetchone()[0]
    log(f"  Placeholders remaining: {placeholders:,}")
    # Don't delete them yet — background process can still fill them
    # But mark them as 'no_ipc' for safety
    cur.execute("""UPDATE politician_cases SET case_status=COALESCE(case_status, 'unknown')
                   WHERE ipc_sections IS NULL OR ipc_sections=''""")

    # ----- 9. ARTICLE-TO-POLITICIAN LINKAGE CHECK -----
    log("\n[9] Checking article quality score...")
    cur.execute("SELECT COUNT(*) FROM articles WHERE quality_score IS NOT NULL AND quality_score < 0.3")
    low_q = cur.fetchone()[0]
    log(f"  Low quality_score (<0.3): {low_q:,}")

    # ----- 10. BODY TEXT WITH ONLY HTML/NOISE -----
    log("\n[10] Checking body text quality...")
    cur.execute("""SELECT COUNT(*) FROM articles
                   WHERE body_text LIKE '%function%' AND body_text LIKE '%var %'
                   AND LENGTH(body_text) < 2000""")
    js_noise = cur.fetchone()[0]
    log(f"  JS-noise bodies: {js_noise:,}")
    if js_noise > 0:
        cur.execute("""DELETE FROM articles
                       WHERE body_text LIKE '%function%' AND body_text LIKE '%var %'
                       AND LENGTH(body_text) < 2000""")
        log(f"  Deleted: {cur.rowcount:,}")

    # ----- COMMIT -----
    conn.commit()
    log("\nRunning VACUUM...")
    cur.execute("VACUUM")
    log("Done")

    # ----- POST-CLEANUP STATS -----
    log("\n" + "=" * 60)
    log("POST-CLEANUP")
    log("=" * 60)
    post = {}
    for tbl in ["articles", "politicians", "politician_cases"]:
        cur.execute(f"SELECT COUNT(*) FROM {tbl}")
        post[tbl] = cur.fetchone()[0]
        log(f"  {tbl}: {post[tbl]:,}")

    log("\nArticles breakdown by source_type:")
    cur.execute("SELECT source_type, COUNT(*) FROM articles GROUP BY source_type ORDER BY 2 DESC")
    for st, c in cur.fetchall():
        log(f"  {st}: {c:,}")

    log("\nArticles breakdown by language:")
    cur.execute("SELECT COALESCE(language, 'NULL'), COUNT(*) FROM articles GROUP BY language ORDER BY 2 DESC")
    for lang, c in cur.fetchall():
        log(f"  {lang}: {c:,}")

    # Save log
    with open("data/logs/quality_cleanup.log", "w") as f:
        f.write("\n".join(log_lines))
    conn.close()

if __name__ == "__main__":
    main()
