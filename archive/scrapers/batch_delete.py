import sqlite3, time, os

DB = "data/news.db"
LOG = "data/delete_progress.log"

def log(msg):
    with open(LOG, "a") as f:
        f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
    print(msg, flush=True)

# Kill competitors
os.system("pkill -9 -f 'sqlite3.*news.db' 2>/dev/null")
time.sleep(1)

db = sqlite3.connect(DB, timeout=600)
db.execute("PRAGMA journal_mode=WAL")
db.execute("PRAGMA synchronous=OFF")
db.execute("PRAGMA cache_size=-400000")

total = db.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
junk = db.execute("SELECT COUNT(*) FROM articles WHERE body_text IS NULL OR LENGTH(body_text) < 100").fetchone()[0]
log(f"Start: {total:,} total, {junk:,} junk")

total_deleted = 0
t0 = time.time()

for batch_num in range(200):
    # Kill competitors every 5 batches
    if batch_num % 5 == 0:
        os.system("pkill -9 -f 'sqlite3.*news.db' 2>/dev/null")
    
    try:
        cur = db.execute("""
            DELETE FROM articles WHERE article_id IN (
                SELECT article_id FROM articles 
                WHERE body_text IS NULL OR LENGTH(body_text) < 100 
                LIMIT 500000
            )
        """)
        deleted = cur.rowcount
        db.commit()
        total_deleted += deleted
        elapsed = time.time() - t0
        rate = total_deleted / elapsed if elapsed > 0 else 0
        remaining = junk - total_deleted
        eta = remaining / rate if rate > 0 else 0
        log(f"Batch {batch_num+1}: -{deleted:,} | Total: {total_deleted:,} | Rate: {rate:.0f}/s | ETA: {eta:.0f}s")
        if deleted == 0:
            break
    except Exception as e:
        log(f"Error: {e}")
        time.sleep(5)

after = db.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
junk_left = db.execute("SELECT COUNT(*) FROM articles WHERE body_text IS NULL OR LENGTH(body_text) < 100").fetchone()[0]
log(f"Done: {after:,} articles, {junk_left:,} junk remaining ({time.time()-t0:.0f}s)")
db.close()
