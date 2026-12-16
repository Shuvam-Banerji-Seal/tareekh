"""Export all articles from SQLite to JSONL format."""

import sqlite3
import json
import os
import sys
import time

DB = "/home/shuvam/codes/indian_news/data/news.db"
OUTPUT = "/home/shuvam/codes/indian_news/data/indian_news_articles.jsonl"
BATCH_SIZE = 10000

def export():
    conn = sqlite3.connect(DB, timeout=60)
    conn.row_factory = sqlite3.Row
    
    # Get total count
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    print(f"Exporting {total} articles to {OUTPUT}")
    
    # Get column names
    columns = [desc[0] for desc in conn.execute("SELECT * FROM articles LIMIT 1").description]
    print(f"Columns: {columns}")
    
    # Get outlet slug mapping
    outlet_map = {}
    for row in conn.execute("SELECT outlet_id, slug, name FROM outlets"):
        outlet_map[row[0]] = {"slug": row[1], "name": row[2]}
    
    os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)
    
    exported = 0
    start_time = time.time()
    
    with open(OUTPUT, "w", encoding="utf-8") as f:
        offset = 0
        while offset < total:
            rows = conn.execute("""
                SELECT a.*, o.slug as outlet_slug, o.name as outlet_name
                FROM articles a
                LEFT JOIN outlets o ON a.outlet_id = o.outlet_id
                ORDER BY a.article_id
                LIMIT ? OFFSET ?
            """, (BATCH_SIZE, offset)).fetchall()
            
            for row in rows:
                article = {}
                for col in columns:
                    val = row[col]
                    if val is not None:
                        article[col] = val
                
                # Add outlet info
                if row["outlet_slug"]:
                    article["outlet_slug"] = row["outlet_slug"]
                if row["outlet_name"]:
                    article["outlet_name"] = row["outlet_name"]
                
                # Compute word count if not set
                if not article.get("word_count") and article.get("body_text"):
                    article["word_count"] = len(article["body_text"].split())
                
                # Compute body_length
                if article.get("body_text"):
                    article["body_length"] = len(article["body_text"])
                
                f.write(json.dumps(article, ensure_ascii=False, default=str) + "\n")
                exported += 1
            
            offset += BATCH_SIZE
            
            elapsed = time.time() - start_time
            rate = exported / elapsed if elapsed > 0 else 0
            eta = (total - exported) / rate if rate > 0 else 0
            print(f"  Exported: {exported}/{total} ({100*exported/total:.1f}%) | Rate: {rate:.0f}/s | ETA: {eta:.0f}s")
    
    elapsed = time.time() - start_time
    file_size = os.path.getsize(OUTPUT)
    
    print(f"\n=== DONE ===")
    print(f"Articles exported: {exported}")
    print(f"Output file: {OUTPUT}")
    print(f"File size: {file_size / 1024 / 1024:.1f} MB")
    print(f"Time elapsed: {elapsed:.1f}s")
    print(f"Rate: {exported/elapsed:.0f} articles/s")
    
    conn.close()

if __name__ == "__main__":
    export()
