#!/usr/bin/env python3
"""Delete all junk articles from the database. Run this exclusively."""
import sqlite3, os, time, fcntl

LOCKFILE = "/tmp/news_cleanup.lock"

# Acquire exclusive lock
lock_fd = open(LOCKFILE, 'w')
try:
    fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    print("Another cleanup is already running!")
    exit(1)

DB = "/home/shuvam/codes/indian_news/data/news.db"
t0 = time.time()

# Kill competing processes
os.system("pkill -9 -f 'scrape|cleanup|rebuild' 2>/dev/null")
time.sleep(2)

conn = sqlite3.connect(DB, timeout=300)
conn.execute("PRAGMA journal_mode=WAL")
conn.execute("PRAGMA synchronous=OFF")
conn.execute("PRAGMA cache_size=-256000")

initial = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
junk = conn.execute("SELECT COUNT(*) FROM articles WHERE body_text IS NULL OR LENGTH(body_text) < 100").fetchone()[0]
print(f"Total: {initial:,}, Junk: {junk:,}", flush=True)

total_deleted = 0
batch = 500000

while True:
    try:
        cur = conn.execute(f"""
            DELETE FROM articles WHERE article_id IN (
                SELECT article_id FROM articles
                WHERE body_text IS NULL OR LENGTH(body_text) < 100
                LIMIT {batch}
            )
        """)
        conn.commit()
        deleted = cur.rowcount
        total_deleted += deleted
        elapsed = time.time() - t0
        print(f"  Deleted {total_deleted:,}/{junk:,} ({deleted} this batch, {elapsed:.0f}s)", flush=True)
        if deleted == 0:
            break
    except sqlite3.OperationalError as e:
        if "locked" in str(e).lower():
            print(f"  DB locked, waiting...", flush=True)
            time.sleep(5)
        else:
            raise

remaining = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
elapsed = time.time() - t0
print(f"\nDONE in {elapsed:.0f}s. Deleted {total_deleted:,}. Remaining: {remaining:,}")

# Now compute quality scores
print("\nComputing quality scores...", flush=True)
conn.execute("""
    UPDATE articles SET word_count = (
        LENGTH(body_text) - LENGTH(REPLACE(body_text, ' ', '')) + 1
    ) WHERE (word_count IS NULL OR word_count = 0) AND body_text IS NOT NULL
""")
conn.commit()
print("  word_count done", flush=True)

conn.execute("""
    UPDATE articles SET is_complete = 0
    WHERE LENGTH(body_text) < 500 OR title IS NULL OR title = ''
""")
conn.execute("""
    UPDATE articles SET is_complete = 1
    WHERE LENGTH(body_text) >= 500 AND title IS NOT NULL AND title != ''
    AND (is_complete IS NULL OR is_complete = 0)
""")
conn.commit()
print("  is_complete done", flush=True)

conn.execute("""
    UPDATE articles SET quality_score = ROUND(
        (CASE WHEN word_count >= 500 THEN 0.3
              WHEN word_count >= 200 THEN 0.2
              WHEN word_count >= 100 THEN 0.1
              ELSE 0.0 END) +
        (CASE WHEN author IS NOT NULL AND author != '' THEN 0.2 ELSE 0.0 END) +
        (CASE WHEN published_date_precision = 'exact' THEN 0.2
              WHEN published_date_precision = 'day' THEN 0.15
              WHEN published_date_precision = 'month' THEN 0.05
              ELSE 0.0 END) +
        (CASE WHEN is_complete = 1 THEN 0.15 ELSE 0.0 END) +
        (CASE WHEN article_type IN ('opinion', 'editorial', 'analysis') THEN 0.15
              WHEN article_type = 'news' THEN 0.1
              ELSE 0.0 END),
        2
    )
""")
conn.commit()
print("  quality_score done", flush=True)

# Rebuild FTS
conn.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")
conn.commit()
print("  FTS rebuilt", flush=True)

# Stats
total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
avg_q = conn.execute("SELECT ROUND(AVG(quality_score), 3) FROM articles WHERE quality_score IS NOT NULL").fetchone()[0]
complete = conn.execute("SELECT COUNT(*) FROM articles WHERE is_complete = 1").fetchone()[0]
print(f"\nFinal: {total:,} articles, avg quality={avg_q}, {complete:,} complete")

for slug, cnt, aq in conn.execute("""
    SELECT o.slug, COUNT(*), ROUND(AVG(a.quality_score), 3)
    FROM articles a JOIN outlets o ON a.outlet_id = o.outlet_id
    GROUP BY o.slug ORDER BY cnt DESC
""").fetchall():
    print(f"  {slug}: {cnt:,} (quality={aq})")

conn.close()
fcntl.flock(lock_fd, fcntl.LOCK_UN)
lock_fd.close()
