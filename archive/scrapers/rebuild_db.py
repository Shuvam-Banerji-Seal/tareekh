"""Rebuild database with only quality articles."""

import sqlite3
import os
import time

OLD_DB = "data/news.db"
NEW_DB = "data/news_clean.db"
BACKUP_DB = "data/news_old.db"

def main():
    print("Creating clean database...")
    
    # Remove old clean db if exists
    if os.path.exists(NEW_DB):
        os.remove(NEW_DB)
    
    # Create new database with schema
    new_conn = sqlite3.connect(NEW_DB)
    new_conn.execute("PRAGMA journal_mode=WAL")
    new_conn.execute("PRAGMA synchronous=NORMAL")
    new_conn.execute("PRAGMA cache_size=-1000000")
    
    # Read and execute schema (strip PRAGMA lines to avoid conflicts)
    with open("db/schema.sql") as f:
        schema = f.read()
    schema_clean = "\n".join(
        line for line in schema.splitlines()
        if not line.strip().upper().startswith("PRAGMA")
    )
    new_conn.executescript(schema_clean)

    # Read and execute seed data
    with open("db/seed.sql") as f:
        seed = f.read()
    new_conn.executescript(seed)
    new_conn.commit()
    
    print("Schema and seed data loaded.")

    # Attach old database and copy good articles
    print("Copying quality articles...")
    t0 = time.time()

    new_conn.execute(f"ATTACH DATABASE '{OLD_DB}' AS old_db")

    columns = [
        "canonical_url", "content_hash", "outlet_id", "published_date",
        "published_date_precision", "title", "subtitle", "author", "section",
        "article_type", "body_text", "body_html", "source_type", "collection_date",
        "wayback_timestamp", "language", "word_count", "is_complete", "quality_score"
    ]
    col_str = ", ".join(columns)

    # Use NULL for body_html to save space
    select_cols = [
        "canonical_url", "content_hash", "outlet_id", "published_date",
        "published_date_precision", "title", "subtitle", "author", "section",
        "article_type", "body_text", "NULL", "source_type", "collection_date",
        "wayback_timestamp", "language", "word_count", "is_complete", "quality_score"
    ]
    sel_str = ", ".join(select_cols)

    new_conn.execute(f"""
        INSERT INTO articles ({col_str})
        SELECT {sel_str} FROM old_db.articles
        WHERE body_text IS NOT NULL AND LENGTH(body_text) >= 100
        AND title IS NOT NULL AND title != ''
    """)
    copied = new_conn.execute("SELECT changes()").fetchone()[0]
    new_conn.commit()
    print(f"Copied {copied} articles.")
    
    # Copy politicians if they exist
    try:
        new_conn.execute("""
            INSERT INTO politicians SELECT * FROM old_db.politicians
        """)
        pol_count = new_conn.execute("SELECT changes()").fetchone()[0]
        print(f"Copied {pol_count} politicians.")
    except:
        print("No politicians to copy.")
    
    # Copy politician properties
    try:
        new_conn.execute("INSERT INTO politician_properties SELECT * FROM old_db.politician_properties")
        print(f"Copied {new_conn.execute('SELECT changes()').fetchone()[0]} properties.")
    except:
        pass
    
    # Copy politician cases
    try:
        new_conn.execute("INSERT INTO politician_cases SELECT * FROM old_db.politician_cases")
        print(f"Copied {new_conn.execute('SELECT changes()').fetchone()[0]} cases.")
    except:
        pass
    
    # Copy election results
    try:
        new_conn.execute("INSERT INTO election_results SELECT * FROM old_db.election_results")
        print(f"Copied {new_conn.execute('SELECT changes()').fetchone()[0]} election results.")
    except:
        pass
    
    # Copy article_politicians links
    try:
        new_conn.execute("""
            INSERT INTO article_politicians SELECT * FROM old_db.article_politicians 
            WHERE article_id IN (SELECT article_id FROM articles)
        """)
        print(f"Copied {new_conn.execute('SELECT changes()').fetchone()[0]} article-politician links.")
    except:
        pass
    
    # Copy scrape_jobs
    try:
        new_conn.execute("INSERT INTO scrape_jobs SELECT * FROM old_db.scrape_jobs")
        print(f"Copied {new_conn.execute('SELECT changes()').fetchone()[0]} scrape jobs.")
    except:
        pass
    
    # Copy provenance
    try:
        new_conn.execute("""
            INSERT INTO provenance SELECT * FROM old_db.provenance 
            WHERE article_id IN (SELECT article_id FROM articles)
        """)
        print(f"Copied {new_conn.execute('SELECT changes()').fetchone()[0]} provenance records.")
    except:
        pass
    
    new_conn.commit()
    new_conn.execute("DETACH DATABASE old_db")
    
    # Compute quality scores
    print("Computing quality scores...")
    new_conn.execute("""
        UPDATE articles SET quality_score = ROUND(
            (CASE WHEN word_count >= 1000 THEN 0.30
                  WHEN word_count >= 500 THEN 0.25
                  WHEN word_count >= 200 THEN 0.15
                  WHEN word_count >= 100 THEN 0.10
                  ELSE 0.0 END) +
            (CASE WHEN author IS NOT NULL AND author != '' THEN 0.20 ELSE 0.0 END) +
            (CASE WHEN published_date_precision = 'exact' THEN 0.20
                  WHEN published_date_precision = 'day' THEN 0.15
                  WHEN published_date_precision = 'month' THEN 0.05
                  ELSE 0.0 END) +
            (CASE WHEN is_complete = 1 THEN 0.15 ELSE 0.0 END) +
            (CASE WHEN article_type IN ('opinion', 'editorial', 'analysis') THEN 0.15
                  WHEN article_type = 'news' THEN 0.10
                  ELSE 0.05 END),
            2
        )
    """)
    new_conn.commit()
    
    # Update word_count where missing
    new_conn.execute("""
        UPDATE articles SET word_count = 
        (LENGTH(body_text) - LENGTH(REPLACE(body_text, ' ', '')) + 1)
        WHERE word_count IS NULL OR word_count = 0
    """)
    new_conn.commit()
    
    # Update is_complete
    new_conn.execute("""
        UPDATE articles SET is_complete = 1 
        WHERE LENGTH(body_text) >= 500 AND title IS NOT NULL AND title != ''
    """)
    new_conn.execute("""
        UPDATE articles SET is_complete = 0 
        WHERE LENGTH(body_text) < 500 OR title IS NULL OR title = ''
    """)
    new_conn.commit()
    
    # Rebuild FTS
    print("Rebuilding FTS index...")
    new_conn.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")
    new_conn.commit()
    
    # Print stats
    total = new_conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    print(f"\n{'='*60}")
    print(f"CLEAN DATABASE STATISTICS")
    print(f"{'='*60}")
    print(f"Total articles: {total:,}")
    
    print(f"\nBy outlet:")
    rows = new_conn.execute("""
        SELECT o.slug, COUNT(*), ROUND(AVG(a.quality_score), 2),
               SUM(CASE WHEN a.is_complete = 1 THEN 1 ELSE 0 END)
        FROM articles a JOIN outlets o ON a.outlet_id = o.outlet_id
        GROUP BY o.slug ORDER BY COUNT(*) DESC
    """).fetchall()
    for slug, cnt, avg_q, complete in rows:
        print(f"  {slug:25s} {cnt:>8,}  avg_q={avg_q or 0:.2f}  complete={complete:,}")
    
    print(f"\nBy year:")
    rows = new_conn.execute("""
        SELECT SUBSTR(published_date, 1, 4), COUNT(*)
        FROM articles WHERE published_date IS NOT NULL
        GROUP BY 1 ORDER BY 1
    """).fetchall()
    for year, cnt in rows:
        print(f"  {year}: {cnt:,}")
    
    new_conn.close()
    
    # Swap databases
    print(f"\nSwapping databases...")
    os.rename(OLD_DB, BACKUP_DB)
    os.rename(NEW_DB, OLD_DB)
    print(f"Old database backed up to {BACKUP_DB}")
    print(f"Clean database is now at {OLD_DB}")
    
    elapsed = time.time() - t0
    print(f"\nCompleted in {elapsed:.0f}s")

if __name__ == "__main__":
    main()
