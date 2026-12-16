#!/usr/bin/env python3
"""Final database cleanup: create clean DB from source."""
import sqlite3, os, time, shutil, subprocess

SRC = "data/news.db"
DST = "data/news_clean.db"
BACKUP = "data/news_backup.db"
LOG = "data/final_cleanup.log"

def log(msg):
    ts = time.strftime('%H:%M:%S')
    line = f"{ts} {msg}"
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")

def kill_competitors():
    subprocess.run(["pkill", "-9", "-f", "sqlite3.*news.db"], capture_output=True)
    subprocess.run(["pkill", "-9", "-f", "scrape_"], capture_output=True)
    subprocess.run(["pkill", "-9", "-f", "rebuild"], capture_output=True)
    time.sleep(2)

def main():
    t0 = time.time()
    kill_competitors()

    if os.path.exists(DST):
        os.remove(DST)
    if os.path.exists(LOG):
        os.remove(LOG)

    # Open source read-only (no write lock needed)
    src = sqlite3.connect(f"file:{SRC}?mode=ro", uri=True, timeout=300)

    # Create destination
    dst = sqlite3.connect(DST, timeout=300)
    dst.execute("PRAGMA journal_mode=WAL")
    dst.execute("PRAGMA synchronous=NORMAL")
    dst.execute("PRAGMA cache_size=-200000")

    # Schema
    log("Copying schema...")
    for row in src.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 WHEN 'trigger' THEN 2 ELSE 3 END"):
        sql = row[0]
        if "sqlite_sequence" in sql:
            continue
        try:
            dst.execute(sql)
        except:
            pass
    dst.commit()

    # Metadata tables
    meta_tables = ["outlets", "topics", "scrape_jobs", "provenance", "politicians",
                    "politician_properties", "politician_cases", "election_results",
                    "entities"]
    for table in meta_tables:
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
            log(f"  {table}: {n}")
        except Exception as e:
            log(f"  {table}: skip ({e})")

    # Good articles
    log("Copying good articles...")
    cols = [r[1] for r in src.execute("PRAGMA table_info(articles)")]
    cl = ", ".join(cols)
    ph = ", ".join(["?"] * len(cols))

    cur = src.execute(f"SELECT {cl} FROM articles WHERE body_text IS NOT NULL AND LENGTH(body_text) >= 100 AND title IS NOT NULL AND title != ''")
    total = 0
    batch = []
    while True:
        rows = cur.fetchmany(5000)
        if not rows:
            break
        batch.extend(rows)
        if len(batch) >= 15000:
            dst.executemany(f"INSERT INTO articles ({cl}) VALUES ({ph})", batch)
            dst.commit()
            total += len(batch)
            log(f"  {total:,}...")
            batch = []
    if batch:
        dst.executemany(f"INSERT INTO articles ({cl}) VALUES ({ph})", batch)
        dst.commit()
        total += len(batch)
    log(f"  Total articles: {total:,}")

    # Many-to-many tables
    m2m_tables = ["article_entities", "article_topics", "alignment_signals", "article_politicians"]
    for table in m2m_tables:
        try:
            n = src.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            if n == 0:
                continue
            cols = [r[1] for r in src.execute(f"PRAGMA table_info({table})")]
            cl = ", ".join(cols)
            ph = ", ".join(["?"] * len(cols))
            cur = src.execute(f"SELECT {cl} FROM {table}")
            t = 0
            while True:
                rows = cur.fetchmany(10000)
                if not rows:
                    break
                dst.executemany(f"INSERT INTO {table} ({cl}) VALUES ({ph})", rows)
                t += len(rows)
            dst.commit()
            log(f"  {table}: {t:,}")
        except Exception as e:
            log(f"  {table}: skip ({e})")

    src.close()

    # Quality scores
    log("Computing quality scores...")
    dst.execute("""
        UPDATE articles SET quality_score = ROUND(
            (CASE WHEN word_count >= 500 THEN 0.3 WHEN word_count >= 200 THEN 0.2 WHEN word_count >= 100 THEN 0.1 ELSE 0.0 END) +
            (CASE WHEN author IS NOT NULL AND author != '' THEN 0.2 ELSE 0.0 END) +
            (CASE WHEN published_date_precision = 'exact' THEN 0.2 WHEN published_date_precision = 'day' THEN 0.15 WHEN published_date_precision = 'month' THEN 0.05 ELSE 0.0 END) +
            (CASE WHEN is_complete = 1 THEN 0.15 ELSE 0.0 END) +
            (CASE WHEN article_type IN ('opinion', 'editorial', 'analysis') THEN 0.15 WHEN article_type = 'news' THEN 0.1 ELSE 0.05 END),
            2)
    """)

    log("Updating word counts...")
    dst.execute("UPDATE articles SET word_count = (LENGTH(body_text) - LENGTH(REPLACE(body_text, ' ', '')) + 1) WHERE word_count IS NULL OR word_count = 0")

    log("Updating is_complete...")
    dst.execute("UPDATE articles SET is_complete = 0 WHERE LENGTH(body_text) < 500 OR title IS NULL OR title = ''")
    dst.execute("UPDATE articles SET is_complete = 1 WHERE LENGTH(body_text) >= 500 AND title IS NOT NULL AND title != '' AND is_complete != 1")

    log("Rebuilding FTS...")
    try:
        dst.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")
    except:
        pass

    dst.commit()

    # Verify
    log("\n=== RESULTS ===")
    t = dst.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    avg = dst.execute("SELECT AVG(quality_score) FROM articles").fetchone()[0]
    comp = dst.execute("SELECT COUNT(*) FROM articles WHERE is_complete=1").fetchone()[0]
    null_q = dst.execute("SELECT COUNT(*) FROM articles WHERE quality_score IS NULL").fetchone()[0]
    log(f"Total: {t:,}")
    log(f"Avg quality: {avg:.3f}")
    log(f"Complete: {comp:,}")
    log(f"Null quality: {null_q}")

    for slug, cnt in dst.execute("SELECT o.slug, COUNT(*) FROM articles a JOIN outlets o ON a.outlet_id=o.outlet_id GROUP BY o.slug ORDER BY cnt DESC"):
        log(f"  {slug}: {cnt:,}")

    for year, cnt in dst.execute("SELECT SUBSTR(published_date,1,4), COUNT(*) FROM articles WHERE published_date IS NOT NULL GROUP BY 1 ORDER BY 1"):
        log(f"  {year}: {cnt:,}")

    dst.close()

    # Swap
    log("\nSwapping databases...")
    kill_competitors()
    if os.path.exists(BACKUP):
        os.remove(BACKUP)
    shutil.move(SRC, BACKUP)
    shutil.move(DST, SRC)

    # VACUUM
    log("Vacuuming...")
    c = sqlite3.connect(SRC)
    c.execute("VACUUM")
    c.close()

    sz = os.path.getsize(SRC) / (1024*1024)
    log(f"\nDone in {time.time()-t0:.0f}s. New DB: {sz:.0f} MB")

if __name__ == "__main__":
    main()
