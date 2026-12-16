#!/usr/bin/env python3
"""Fast database cleanup using table copy approach."""
import os, sys, shutil, sqlite3, time

DB = "data/news.db"
NEW = "data/news_clean.db"
BACKUP = "data/news_backup.db"

def run():
    t0 = time.time()

    # Kill any other sqlite3 processes
    os.system("pkill -9 -f 'sqlite3.*news.db' 2>/dev/null")
    time.sleep(2)

    src = sqlite3.connect(DB, timeout=300)
    src.execute("PRAGMA journal_mode=WAL")

    if os.path.exists(NEW):
        os.remove(NEW)
    dst = sqlite3.connect(NEW)
    dst.execute("PRAGMA journal_mode=WAL")
    dst.execute("PRAGMA synchronous=NORMAL")
    dst.execute("PRAGMA cache_size=-200000")  # 200MB cache

    # Copy schema
    print("Schema...", flush=True)
    for row in src.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 WHEN 'trigger' THEN 2 ELSE 3 END"):
        sql = row[0]
        try:
            dst.execute(sql)
        except:
            pass
    dst.commit()

    # Copy non-article tables first
    for table in ["outlets", "entities", "article_entities", "topics", "article_topics",
                   "alignment_signals", "scrape_jobs", "provenance", "politicians",
                   "politician_properties", "politician_cases", "election_results", "article_politicians"]:
        try:
            n = src.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            if n == 0:
                continue
            cols = [r[1] for r in src.execute(f"PRAGMA table_info({table})")]
            cl = ", ".join(cols)
            ph = ", ".join(["?"] * len(cols))
            rows = src.execute(f"SELECT {cl} FROM {table}").fetchall()
            dst.executemany(f"INSERT INTO {table} ({cl}) VALUES ({ph})", rows)
            dst.commit()
            print(f"  {table}: {n}", flush=True)
        except Exception as e:
            print(f"  {table}: skip ({e})", flush=True)

    # Copy good articles in batches
    print("Articles...", flush=True)
    cols = [r[1] for r in src.execute("PRAGMA table_info(articles)")]
    cl = ", ".join(cols)
    ph = ", ".join(["?"] * len(cols))

    cur = src.execute(f"SELECT {cl} FROM articles WHERE body_text IS NOT NULL AND LENGTH(body_text) >= 100 AND title IS NOT NULL AND title != ''")
    total = 0
    while True:
        rows = cur.fetchmany(5000)
        if not rows:
            break
        dst.executemany(f"INSERT INTO articles ({cl}) VALUES ({ph})", rows)
        total += len(rows)
        if total % 50000 == 0:
            dst.commit()
            print(f"  {total:,}...", flush=True)
    dst.commit()
    print(f"  Total: {total:,}", flush=True)

    # Compute quality scores
    print("Quality scores...", flush=True)
    dst.execute("""UPDATE articles SET quality_score = ROUND(
        (CASE WHEN word_count >= 500 THEN 0.3 WHEN word_count >= 200 THEN 0.2 WHEN word_count >= 100 THEN 0.1 ELSE 0.0 END) +
        (CASE WHEN author IS NOT NULL AND author != '' THEN 0.2 ELSE 0.0 END) +
        (CASE WHEN published_date_precision = 'exact' THEN 0.2 WHEN published_date_precision = 'day' THEN 0.15 WHEN published_date_precision = 'month' THEN 0.05 ELSE 0.0 END) +
        (CASE WHEN is_complete = 1 THEN 0.15 ELSE 0.0 END) +
        (CASE WHEN article_type IN ('opinion', 'editorial', 'analysis') THEN 0.15 WHEN article_type = 'news' THEN 0.1 ELSE 0.05 END),
        2)""")

    # Update word_count
    print("Word counts...", flush=True)
    dst.execute("UPDATE articles SET word_count = (LENGTH(body_text) - LENGTH(REPLACE(body_text, ' ', '')) + 1) WHERE word_count IS NULL OR word_count = 0")

    # Update is_complete
    print("is_complete...", flush=True)
    dst.execute("UPDATE articles SET is_complete = 0 WHERE LENGTH(body_text) < 500 OR title IS NULL OR title = ''")
    dst.execute("UPDATE articles SET is_complete = 1 WHERE LENGTH(body_text) >= 500 AND title IS NOT NULL AND title != '' AND is_complete != 1")

    # Rebuild FTS
    print("FTS...", flush=True)
    try:
        dst.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")
    except:
        pass

    dst.commit()

    # Verify
    print("\n=== RESULTS ===", flush=True)
    t = dst.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    print(f"Total: {t:,}", flush=True)
    for slug, cnt in dst.execute("SELECT o.slug, COUNT(*) FROM articles a JOIN outlets o ON a.outlet_id=o.outlet_id GROUP BY o.slug ORDER BY cnt DESC"):
        print(f"  {slug}: {cnt:,}", flush=True)
    avg = dst.execute("SELECT AVG(quality_score) FROM articles").fetchone()[0]
    comp = dst.execute("SELECT COUNT(*) FROM articles WHERE is_complete=1").fetchone()[0]
    print(f"Avg quality: {avg:.3f}", flush=True)
    print(f"Complete: {comp:,}", flush=True)

    src.close()
    dst.close()

    # Swap
    print("\nSwapping...", flush=True)
    if os.path.exists(BACKUP):
        os.remove(BACKUP)
    shutil.move(DB, BACKUP)
    shutil.move(NEW, DB)

    # VACUUM
    print("Vacuum...", flush=True)
    c = sqlite3.connect(DB)
    c.execute("VACUUM")
    c.close()

    sz = os.path.getsize(DB) / (1024*1024)
    print(f"\nDone in {time.time()-t0:.0f}s. New DB: {sz:.0f} MB", flush=True)

if __name__ == "__main__":
    run()
