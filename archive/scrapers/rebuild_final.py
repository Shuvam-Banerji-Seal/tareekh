#!/usr/bin/env python3
import sqlite3, os, time

OLD_DB = "data/news.db"
NEW_DB = "data/news_clean.db"
t0 = time.time()

new = sqlite3.connect(NEW_DB)
new.execute("PRAGMA journal_mode=WAL")
new.execute("PRAGMA synchronous=NORMAL")
new.execute("PRAGMA cache_size=-500000")
new.execute("PRAGMA temp_store=MEMORY")

with open("db/schema.sql") as f:
    schema = "\n".join(l for l in f.read().splitlines() if not l.strip().upper().startswith("PRAGMA"))
new.executescript(schema)
with open("db/seed.sql") as f:
    new.executescript(f.read())
new.commit()
print("Schema loaded", flush=True)

old = sqlite3.connect(OLD_DB, timeout=300)
old.execute("PRAGMA cache_size=-500000")

print("Starting copy (no pre-count for speed)...", flush=True)

cols = "canonical_url,content_hash,outlet_id,published_date,published_date_precision,title,subtitle,author,section,article_type,body_text,source_type,collection_date,wayback_timestamp,language,word_count,is_complete,quality_score"
ph = ",".join(["?"]*18)
batch = 500
offset = 0
total = 0
t1 = time.time()

while True:
    rows = old.execute(f"SELECT {cols} FROM articles WHERE body_text IS NOT NULL AND LENGTH(body_text) >= 100 AND title IS NOT NULL AND title != '' ORDER BY article_id LIMIT ? OFFSET ?", (batch, offset)).fetchall()
    if not rows:
        break
    new.executemany(f"INSERT INTO articles ({cols}) VALUES ({ph})", rows)
    new.commit()
    total += len(rows)
    offset += batch
    if total % 5000 == 0:
        print(f"  {total:,} ({total/(time.time()-t1):.0f}/s)", flush=True)

print(f"Copied {total:,} articles ({time.time()-t1:.1f}s)", flush=True)

for table in ['entities','article_entities','topics','article_topics','alignment_signals','scrape_jobs','provenance','politicians','politician_properties','politician_cases','election_results','article_politicians']:
    try:
        rows = old.execute(f"SELECT * FROM {table}").fetchall()
        if rows:
            c = len(old.execute(f"SELECT * FROM {table} LIMIT 1").fetchone())
            new.executemany(f"INSERT INTO {table} VALUES ({','.join(['?']*c)})", rows)
            new.commit()
            print(f"  {table}: {len(rows):,}", flush=True)
    except Exception as e:
        print(f"  {table}: {e}", flush=True)

old.close()

print("Computing quality scores...", flush=True)
new.execute("""UPDATE articles SET quality_score = ROUND(
    (CASE WHEN word_count>=500 THEN 0.30 WHEN word_count>=200 THEN 0.20 WHEN word_count>=100 THEN 0.10 ELSE 0.0 END)+
    (CASE WHEN author IS NOT NULL AND author!='' THEN 0.20 ELSE 0.0 END)+
    (CASE WHEN published_date_precision='exact' THEN 0.20 WHEN published_date_precision='day' THEN 0.15 WHEN published_date_precision='month' THEN 0.05 ELSE 0.0 END)+
    (CASE WHEN is_complete=1 THEN 0.15 ELSE 0.0 END)+
    (CASE WHEN article_type IN ('opinion','editorial','analysis') THEN 0.15 WHEN article_type='news' THEN 0.10 ELSE 0.05 END),2)""")
new.execute("UPDATE articles SET word_count=(LENGTH(body_text)-LENGTH(REPLACE(body_text,' ',''))+1) WHERE word_count IS NULL OR word_count=0")
new.execute("UPDATE articles SET is_complete=1 WHERE LENGTH(body_text)>=500 AND title IS NOT NULL AND title!=''")
new.execute("UPDATE articles SET is_complete=0 WHERE LENGTH(body_text)<500 OR title IS NULL OR title=''")
new.commit()

print("Rebuilding FTS...", flush=True)
new.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")
new.execute("ANALYZE")
new.commit()
new.close()

print("Swapping databases...", flush=True)
os.rename(OLD_DB, "data/news_backup.db")
os.rename(NEW_DB, OLD_DB)

conn = sqlite3.connect(OLD_DB)
total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
print(f"\n{'='*60}\nCLEAN DB: {total:,} articles\n{'='*60}", flush=True)
for slug,cnt,q,c in conn.execute("SELECT o.slug,COUNT(*),ROUND(AVG(a.quality_score),2),SUM(CASE WHEN a.is_complete=1 THEN 1 ELSE 0 END) FROM articles a JOIN outlets o ON a.outlet_id=o.outlet_id GROUP BY o.slug ORDER BY COUNT(*) DESC"):
    print(f"  {slug:25s} {cnt:>8,}  q={q or 0:.2f}  complete={c:,}", flush=True)
print("\nBy year:", flush=True)
for y,c in conn.execute("SELECT SUBSTR(published_date,1,4),COUNT(*) FROM articles WHERE published_date IS NOT NULL GROUP BY 1 ORDER BY 1"):
    print(f"  {y}: {c:,}", flush=True)
aq=conn.execute("SELECT AVG(quality_score) FROM articles").fetchone()[0]
ha=conn.execute("SELECT COUNT(*) FROM articles WHERE author IS NOT NULL AND author!=''").fetchone()[0]
co=conn.execute("SELECT COUNT(*) FROM articles WHERE is_complete=1").fetchone()[0]
print(f"\nAvg q: {aq:.3f} | Has author: {ha:,} | Complete: {co:,}", flush=True)
print(f"Time: {time.time()-t0:.1f}s", flush=True)
conn.close()
