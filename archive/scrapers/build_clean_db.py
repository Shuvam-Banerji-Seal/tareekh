#!/usr/bin/env python3
"""Build a clean database by copying only quality articles from the original."""
import sqlite3, os, time

SRC = "/home/shuvam/codes/indian_news/data/news.db"
DST = "/home/shuvam/codes/indian_news/data/news_clean.db"
BATCH = 10000

t0 = time.time()

if os.path.exists(DST):
    os.remove(DST)

dst = sqlite3.connect(DST, timeout=300)
dst.execute("PRAGMA journal_mode=WAL")
dst.execute("PRAGMA synchronous=NORMAL")
dst.execute("PRAGMA cache_size=-500000")
dst.execute("PRAGMA foreign_keys=OFF")

dst.execute(f"ATTACH DATABASE '{SRC}' AS src")

# Create schema (skip FTS and triggers)
print("Creating schema...", flush=True)
for row in dst.execute("SELECT sql FROM src.sqlite_master WHERE type IN ('table','trigger') AND sql IS NOT NULL AND name NOT LIKE 'articles_fts%' AND name NOT LIKE 'trg_%'"):
    if row[0]:
        try:
            dst.execute(row[0])
        except:
            pass
dst.commit()

# Copy metadata
print("Copying metadata...", flush=True)
for table in ['outlets', 'topics', 'scrape_jobs', 'provenance', 'politicians',
              'politician_properties', 'politician_cases', 'election_results']:
    try:
        dst.execute(f"DELETE FROM {table}")
        dst.execute(f"INSERT INTO {table} SELECT * FROM src.{table}")
        n = dst.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table}: {n}", flush=True)
    except Exception as e:
        print(f"  {table}: {e}", flush=True)
dst.commit()

# Get ID range
min_id = dst.execute("SELECT MIN(article_id) FROM src.articles").fetchone()[0] or 0
max_id = dst.execute("SELECT MAX(article_id) FROM src.articles").fetchone()[0] or 0
print(f"Article ID range: {min_id} - {max_id}", flush=True)

# Copy articles in batches
count = 0
last_report = 0
current_id = min_id

while current_id <= max_id:
    dst.execute("""
        INSERT OR REPLACE INTO articles (article_id, canonical_url, content_hash, outlet_id, published_date,
             published_date_precision, title, subtitle, author, section, article_type, body_text,
             source_type, collection_date, wayback_timestamp, language, word_count, is_complete, quality_score)
        SELECT article_id, canonical_url, content_hash, outlet_id, published_date,
             published_date_precision, title, subtitle, author, section, article_type, body_text,
             source_type, collection_date, wayback_timestamp, language, word_count, is_complete, quality_score
        FROM src.articles
        WHERE article_id >= ? AND article_id < ?
        AND body_text IS NOT NULL AND LENGTH(body_text) >= 100
        AND title IS NOT NULL AND title != ''
    """, (current_id, current_id + BATCH))
    n = dst.execute("SELECT changes()").fetchone()[0]
    count += n
    dst.commit()
    current_id += BATCH

    if count - last_report >= 10000:
        elapsed = time.time() - t0
        pct = (current_id - min_id) / (max_id - min_id) * 100 if max_id > min_id else 0
        print(f"  {count:,} copied ({pct:.1f}%, {elapsed:.0f}s)", flush=True)
        last_report = count

print(f"Total copied: {count:,}", flush=True)

# Copy relationship tables
print("Copying relationships...", flush=True)
for table in ['article_entities', 'article_topics', 'alignment_signals', 'article_politicians']:
    try:
        dst.execute(f"DELETE FROM {table}")
        dst.execute(f"INSERT OR IGNORE INTO {table} SELECT * FROM src.{table} WHERE article_id IN (SELECT article_id FROM articles)")
        n = dst.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table}: {n}", flush=True)
    except Exception as e:
        print(f"  {table}: {e}", flush=True)
dst.commit()

# Create indexes
print("Creating indexes...", flush=True)
for row in dst.execute("SELECT sql FROM src.sqlite_master WHERE type='index' AND sql IS NOT NULL"):
    if row[0]:
        try:
            dst.execute(row[0])
        except:
            pass
dst.commit()

dst.execute("PRAGMA foreign_keys=ON")

# Build FTS
print("Building FTS...", flush=True)
dst.execute("CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(title, subtitle, body_text, content=articles, content_rowid=article_id)")
dst.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")
dst.commit()

dst.execute("DETACH DATABASE src")

total = dst.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
outlets = dst.execute("SELECT o.slug, COUNT(*) FROM articles a JOIN outlets o ON a.outlet_id = o.outlet_id GROUP BY o.slug ORDER BY COUNT(*) DESC").fetchall()
dst.close()

sz = os.path.getsize(DST) / (1024*1024*1024)
elapsed = time.time() - t0
print(f"\nDone in {elapsed:.0f}s")
print(f"Clean DB: {sz:.2f} GB, {total:,} articles")
for slug, cnt in outlets:
    print(f"  {slug}: {cnt:,}")
