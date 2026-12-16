import sqlite3, time, os

DB = "data/news.db"
LOG = "data/delete_progress.log"

def log(msg):
    with open(LOG, "a") as f:
        f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")

db = sqlite3.connect(DB, timeout=600)
db.execute("PRAGMA journal_mode=WAL")
db.execute("PRAGMA synchronous=OFF")

total_deleted = 0
t0 = time.time()

for batch_num in range(2000):
    try:
        cur = db.execute("""
            DELETE FROM articles WHERE article_id IN (
                SELECT article_id FROM articles 
                WHERE body_text IS NULL OR LENGTH(body_text) < 100 
                LIMIT 50000
            )
        """)
        deleted = cur.rowcount
        db.commit()
        total_deleted += deleted
        if batch_num % 10 == 0:
            remaining = db.execute("SELECT COUNT(*) FROM articles WHERE body_text IS NULL OR LENGTH(body_text) < 100").fetchone()[0]
            elapsed = time.time() - t0
            log(f"Batch {batch_num+1}: -{deleted:,} | Total del: {total_deleted:,} | Remaining: {remaining:,} | {elapsed:.0f}s")
        if deleted == 0:
            break
    except Exception as e:
        log(f"Error: {e}")
        time.sleep(2)

remaining = db.execute("SELECT COUNT(*) FROM articles WHERE body_text IS NULL OR LENGTH(body_text) < 100").fetchone()[0]
total = db.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
log(f"Done: {total:,} articles, {junk:,} junk ({time.time()-t0:.0f}s)")
db.close()
