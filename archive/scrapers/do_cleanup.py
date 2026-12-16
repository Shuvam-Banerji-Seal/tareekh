import sqlite3, os, time, shutil, sys

SRC = "data/news.db"
DST = "data/news_clean.db"
BACKUP = "data/news_backup.db"
LOG = "data/cleanup_progress.log"

def log(msg):
    print(msg, flush=True)
    with open(LOG, "a") as f:
        f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")

t0 = time.time()

# Kill competitors
os.system("fuser data/news.db 2>/dev/null | tr ' ' '\\n' | xargs kill -9 2>/dev/null")
time.sleep(2)

if os.path.exists(DST):
    os.remove(DST)

src = sqlite3.connect(f"file:{SRC}?mode=ro", uri=True, timeout=300)
dst = sqlite3.connect(DST, timeout=300)
dst.execute("PRAGMA journal_mode=WAL")
dst.execute("PRAGMA synchronous=NORMAL")
dst.execute("PRAGMA cache_size=-200000")

log("Schema...")
for row in src.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 WHEN 'trigger' THEN 2 ELSE 3 END"):
    sql = row[0]
    if "sqlite_sequence" in sql:
        continue
    try:
        dst.execute(sql)
    except:
        pass
dst.commit()

for table in ["outlets", "topics", "scrape_jobs", "provenance", "politicians",
               "politician_properties", "politician_cases", "election_results",
               "entities", "article_entities", "article_topics", "alignment_signals", "article_politicians"]:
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

log("Articles...")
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
    if len(batch) >= 20000:
        dst.executemany(f"INSERT INTO articles ({cl}) VALUES ({ph})", batch)
        dst.commit()
        total += len(batch)
        log(f"  {total:,}...")
        batch = []
if batch:
    dst.executemany(f"INSERT INTO articles ({cl}) VALUES ({ph})", batch)
    dst.commit()
    total += len(batch)
log(f"  Total: {total:,}")

log("Quality...")
dst.execute("""
UPDATE articles SET quality_score = ROUND(
    (CASE WHEN word_count >= 500 THEN 0.3 WHEN word_count >= 200 THEN 0.2 WHEN word_count >= 100 THEN 0.1 ELSE 0.0 END) +
    (CASE WHEN author IS NOT NULL AND author != '' THEN 0.2 ELSE 0.0 END) +
    (CASE WHEN published_date_precision = 'exact' THEN 0.2 WHEN published_date_precision = 'day' THEN 0.15 WHEN published_date_precision = 'month' THEN 0.05 ELSE 0.0 END) +
    (CASE WHEN is_complete = 1 THEN 0.15 ELSE 0.0 END) +
    (CASE WHEN article_type IN ('opinion', 'editorial', 'analysis') THEN 0.15 WHEN article_type = 'news' THEN 0.1 ELSE 0.05 END),
    2)
""")
dst.execute("UPDATE articles SET word_count = (LENGTH(body_text) - LENGTH(REPLACE(body_text, ' ', '')) + 1) WHERE word_count IS NULL OR word_count = 0")
dst.execute("UPDATE articles SET is_complete = 0 WHERE LENGTH(body_text) < 500 OR title IS NULL OR title = ''")
dst.execute("UPDATE articles SET is_complete = 1 WHERE LENGTH(body_text) >= 500 AND title IS NOT NULL AND title != '' AND is_complete != 1")
dst.commit()

log("FTS...")
try:
    dst.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")
    dst.commit()
except:
    pass

src.close()
dst.close()

# Verify
dst = sqlite3.connect(DST)
t = dst.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
avg = dst.execute("SELECT AVG(quality_score) FROM articles").fetchone()[0]
comp = dst.execute("SELECT COUNT(*) FROM articles WHERE is_complete=1").fetchone()[0]
log(f"\nTotal: {t:,} | Avg quality: {avg:.3f} | Complete: {comp:,}")
for slug, cnt in dst.execute("SELECT o.slug, COUNT(*) FROM articles a JOIN outlets o ON a.outlet_id=o.outlet_id GROUP BY o.slug ORDER BY cnt DESC"):
    log(f"  {slug}: {cnt:,}")
dst.close()

# Swap
os.system("fuser data/news.db 2>/dev/null | tr ' ' '\\n' | xargs kill -9 2>/dev/null")
time.sleep(1)
if os.path.exists(BACKUP):
    os.remove(BACKUP)
shutil.move(SRC, BACKUP)
shutil.move(DST, SRC)

log("Vacuum...")
c = sqlite3.connect(SRC)
c.execute("VACUUM")
c.close()

sz = os.path.getsize(SRC) / (1024*1024)
log(f"Done in {time.time()-t0:.0f}s. New DB: {sz:.0f} MB")
