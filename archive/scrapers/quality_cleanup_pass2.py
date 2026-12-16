#!/usr/bin/env python3
"""Pass 2: Fix short titles, delete byline-as-title, mark language."""
import sqlite3
import re
import sys

DB = "data/news.db"
log = []

def out(msg):
    print(msg, flush=True)
    log.append(msg)

def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    cur = conn.cursor()

    # ---- 1. DELETE BYLINE-AS-TITLE ----
    out("=" * 60)
    out("PASS 2: Title/quality fixes")
    out("=" * 60)

    byline_patterns = [
        "Our Correspondent", "Our Sports Reporter", "Legal Correspondent",
        "Our Special Correspondent", "Our Bureau", "Our Reporter",
        "Staff Reporter", "Editorial", "FP Staff", "PTI", "ANI",
        "IANS", "Indo-Asian News Service", "Press Trust of India",
    ]
    placeholders = ",".join("?" for _ in byline_patterns)
    cur.execute(f"SELECT COUNT(*) FROM articles WHERE title IN ({placeholders})", byline_patterns)
    byline_count = cur.fetchone()[0]
    out(f"\n[1] Byline-as-title rows: {byline_count:,}")
    if byline_count > 0:
        cur.execute(f"DELETE FROM articles WHERE title IN ({placeholders})", byline_patterns)
        out(f"  Deleted: {cur.rowcount:,}")

    # ---- 2. FIX SECTION-LIKE TITLES FROM BODY ----
    out("\n[2] Fixing short section-page titles from body...")
    # Find titles that are clearly nav/section pages
    nav_titles = [
        "The Times of India", "The Hindu", "The Hindu : Sport", "The Statesman",
        "The Economic Times", "The Telegraph", "The Pioneer", "The Tribune",
        "Day in pictures", "News in pictures", "Images of the week",
        "Sports in pictures", "Daybreak", "Sports", "Home", "10Questions",
        "BECOME A MEMBER", "TIBET", "Wayback Machine", "A L   B R I E F S",
        "Facebook", "Welcome to Sify.com", "Donate - Alt News", "About - Alt News",
        "Contact - Alt News", "Careers", "Campus Voice", "Off The Cuff",
        "Code Of Ethics", "Synergy",
    ]
    placeholders = ",".join("?" for _ in nav_titles)
    cur.execute(f"SELECT COUNT(*) FROM articles WHERE title IN ({placeholders})", nav_titles)
    nav_count = cur.fetchone()[0]
    out(f"  Nav/section titles: {nav_count:,}")

    # For these, extract a proper title from the body
    fixed = 0
    deleted = 0
    cur.execute(f"SELECT article_id, body_text FROM articles WHERE title IN ({placeholders})", nav_titles)
    for aid, body in cur.fetchall():
        if not body or len(body) < 200:
            cur.execute("DELETE FROM articles WHERE article_id=?", (aid,))
            deleted += 1
            continue
        # Find first H1/H2 from text (skip nav lines)
        lines = [l.strip() for l in body.split('\n') if l.strip() and len(l.strip()) > 25]
        # Skip nav-like lines
        nav_skip = re.compile(r'^(home|sports|news|about|careers|contact|donate|login|register|subscribe|facebook|twitter|instagram|youtube|menu|search|skip|close)', re.I)
        new_title = None
        for line in lines:
            if nav_skip.match(line):
                continue
            if 30 < len(line) < 250:
                new_title = line[:200]
                break
        if new_title:
            cur.execute("UPDATE articles SET title=? WHERE article_id=?", (new_title, aid))
            fixed += 1
        else:
            cur.execute("DELETE FROM articles WHERE article_id=?", (aid,))
            deleted += 1
    out(f"  Fixed: {fixed:,} | Deleted: {deleted:,}")

    # ---- 3. MARK LANGUAGE FOR NULL ROWS ----
    out("\n[3] Marking null-language as 'en' (mostly RSS/direct_scrape)...")
    cur.execute("SELECT COUNT(*) FROM articles WHERE language IS NULL OR language=''")
    null_lang = cur.fetchone()[0]
    out(f"  Null language: {null_lang:,}")
    # Heuristic: if all chars are ASCII or common Devanagari, it's English or Hindi
    # Most of our scrapers are English outlets, so default to 'en'
    # But check for Devanagari (Hindi)
    cur.execute("""SELECT article_id, body_text, title FROM articles
                   WHERE language IS NULL OR language='' LIMIT 1000""")
    sample = cur.fetchall()
    hindi_count = 0
    for aid, body, title in sample:
        text = (body or '') + (title or '')
        if text and re.search(r'[\u0900-\u097F]', text):  # Devanagari
            hindi_count += 1
    out(f"  Hindi in sample (of 1000): {hindi_count}")

    # Set to 'en' for now (most are English), will check on export
    cur.execute("UPDATE articles SET language='en' WHERE language IS NULL OR language=''")
    out(f"  Set to 'en': {cur.rowcount:,}")

    # ---- 4. SHORT BODIES < 300 CHARS ----
    out("\n[4] Deleting articles with body<300 chars...")
    cur.execute("SELECT COUNT(*) FROM articles WHERE LENGTH(body_text) < 300")
    short_b = cur.fetchone()[0]
    out(f"  Found: {short_b:,}")
    cur.execute("DELETE FROM articles WHERE LENGTH(body_text) < 300")
    out(f"  Deleted: {cur.rowcount:,}")

    # ---- 5. BAD DATES THAT REMAIN ----
    out("\n[5] Final date cleanup...")
    cur.execute("SELECT COUNT(*) FROM articles WHERE published_date IS NOT NULL AND published_date!='' AND published_date NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*'")
    bad_d = cur.fetchone()[0]
    out(f"  Bad date formats remaining: {bad_d:,}")
    cur.execute("UPDATE articles SET published_date=NULL WHERE published_date IS NOT NULL AND published_date!='' AND published_date NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*'")
    out(f"  Cleared: {cur.rowcount:,}")

    # ---- 6. ARTICLE QUALITY SCORE ----
    out("\n[6] Setting quality_score based on completeness...")
    # quality_score = 0.0 to 1.0 based on:
    # - has body >= 500 (0.4)
    # - has title (0.1)
    # - has author (0.2)
    # - has date (0.2)
    # - has section (0.1)
    cur.execute("""UPDATE articles SET quality_score=
        (CASE WHEN LENGTH(body_text)>=500 THEN 0.4 ELSE 0.1 END) +
        (CASE WHEN TRIM(title)!='' AND title IS NOT NULL THEN 0.1 ELSE 0.0 END) +
        (CASE WHEN TRIM(author)!='' AND author IS NOT NULL THEN 0.2 ELSE 0.0 END) +
        (CASE WHEN published_date IS NOT NULL AND published_date!='' THEN 0.2 ELSE 0.0 END) +
        (CASE WHEN section IS NOT NULL AND section!='' THEN 0.1 ELSE 0.0 END)
        WHERE quality_score IS NULL""")
    out(f"  Quality scores set: {cur.rowcount:,}")

    conn.commit()
    cur.execute("VACUUM")
    out("\nVACUUM done")

    out("\n" + "=" * 60)
    out("FINAL STATE")
    out("=" * 60)
    for tbl in ["articles", "politicians", "politician_cases"]:
        cur.execute(f"SELECT COUNT(*) FROM {tbl}")
        c = cur.fetchone()[0]
        out(f"  {tbl}: {c:,}")

    out("\nBy source_type:")
    cur.execute("SELECT source_type, COUNT(*) FROM articles GROUP BY source_type ORDER BY 2 DESC")
    for s, c in cur.fetchall():
        out(f"  {s}: {c:,}")

    out("\nBy language:")
    cur.execute("SELECT language, COUNT(*) FROM articles GROUP BY language ORDER BY 2 DESC")
    for l, c in cur.fetchall():
        out(f"  {l}: {c:,}")

    out("\nQuality score distribution:")
    cur.execute("""SELECT
        CASE
            WHEN quality_score>=0.8 THEN 'high (0.8+)'
            WHEN quality_score>=0.6 THEN 'medium (0.6-0.8)'
            WHEN quality_score>=0.4 THEN 'low (0.4-0.6)'
            ELSE 'very_low (<0.4)'
        END as q, COUNT(*)
        FROM articles GROUP BY q ORDER BY 2 DESC""")
    for q, c in cur.fetchall():
        out(f"  {q}: {c:,}")

    with open("data/logs/quality_cleanup_pass2.log", "w") as f:
        f.write("\n".join(log))
    conn.close()

if __name__ == "__main__":
    main()
