"""Database cleanup script - delete junk articles and recompute quality scores."""

import sqlite3
import time

DB = "data/news.db"

def get_conn():
    conn = sqlite3.connect(DB, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-2000000")
    conn.execute("PRAGMA temp_store=MEMORY")
    return conn

def delete_short_articles():
    conn = get_conn()
    total_deleted = 0
    batch = 0
    while True:
        batch += 1
        cur = conn.execute(
            "DELETE FROM articles WHERE article_id IN "
            "(SELECT article_id FROM articles WHERE LENGTH(body_text) < 100 LIMIT 500000)"
        )
        deleted = cur.rowcount
        conn.commit()
        total_deleted += deleted
        remaining = conn.execute("SELECT COUNT(*) FROM articles WHERE LENGTH(body_text) < 100").fetchone()[0]
        print(f"Batch {batch}: deleted {deleted}, total deleted: {total_deleted}, remaining: {remaining}")
        if deleted == 0 or remaining == 0:
            break
        time.sleep(0.5)
    conn.close()
    return total_deleted

def delete_null_title():
    conn = get_conn()
    cur = conn.execute("DELETE FROM articles WHERE title IS NULL OR title = ''")
    deleted = cur.rowcount
    conn.commit()
    print(f"Deleted {deleted} articles with no title")
    conn.close()
    return deleted

def update_word_count():
    conn = get_conn()
    cur = conn.execute(
        "UPDATE articles SET word_count = "
        "(LENGTH(body_text) - LENGTH(REPLACE(body_text, ' ', '')) + 1) "
        "WHERE word_count IS NULL OR word_count = 0"
    )
    updated = cur.rowcount
    conn.commit()
    print(f"Updated word_count for {updated} articles")
    conn.close()
    return updated

def compute_quality_scores():
    conn = get_conn()
    cur = conn.execute("""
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
    updated = cur.rowcount
    conn.commit()
    print(f"Computed quality_score for {updated} articles")
    conn.close()
    return updated

def update_is_complete():
    conn = get_conn()
    cur = conn.execute(
        "UPDATE articles SET is_complete = 0 WHERE LENGTH(body_text) < 500 "
        "OR title IS NULL OR title = ''"
    )
    marked_incomplete = cur.rowcount
    cur = conn.execute(
        "UPDATE articles SET is_complete = 1 WHERE LENGTH(body_text) >= 500 "
        "AND title IS NOT NULL AND title != '' AND (is_complete IS NULL OR is_complete = 0)"
    )
    marked_complete = cur.rowcount
    conn.commit()
    print(f"Marked {marked_incomplete} incomplete, {marked_complete} complete")
    conn.close()
    return marked_incomplete, marked_complete

def rebuild_fts():
    conn = get_conn()
    conn.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")
    conn.commit()
    print("FTS index rebuilt")
    conn.close()

def print_stats():
    conn = get_conn()
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    print(f"\n{'='*60}")
    print(f"FINAL STATISTICS")
    print(f"{'='*60}")
    print(f"Total articles: {total:,}")
    print(f"\nArticles by outlet:")
    rows = conn.execute("""
        SELECT o.slug, COUNT(*) as cnt,
               ROUND(AVG(a.quality_score), 2) as avg_q,
               SUM(CASE WHEN a.is_complete = 1 THEN 1 ELSE 0 END) as complete
        FROM articles a JOIN outlets o ON a.outlet_id = o.outlet_id
        GROUP BY o.slug ORDER BY cnt DESC
    """).fetchall()
    for slug, cnt, avg_q, complete in rows:
        print(f"  {slug:25s} {cnt:>8,}  avg_q={avg_q or 0:.2f}  complete={complete:,}")
    print(f"\nArticles by year:")
    rows = conn.execute("""
        SELECT SUBSTR(published_date, 1, 4) as year, COUNT(*) as cnt
        FROM articles WHERE year IS NOT NULL
        GROUP BY year ORDER BY year
    """).fetchall()
    for year, cnt in rows:
        print(f"  {year}: {cnt:,}")
    print(f"\nQuality metrics:")
    row = conn.execute("""
        SELECT COUNT(*), COUNT(quality_score), ROUND(AVG(quality_score), 2),
               SUM(CASE WHEN quality_score >= 0.5 THEN 1 ELSE 0 END),
               SUM(CASE WHEN is_complete = 1 THEN 1 ELSE 0 END),
               SUM(CASE WHEN author IS NOT NULL AND author != '' THEN 1 ELSE 0 END)
        FROM articles
    """).fetchone()
    print(f"  Total: {row[0]:,}")
    print(f"  Has quality_score: {row[1]:,}")
    print(f"  Avg quality_score: {row[2]}")
    print(f"  High quality (>=0.5): {row[3]:,}")
    print(f"  Complete: {row[4]:,}")
    print(f"  Has author: {row[5]:,}")
    conn.close()

if __name__ == "__main__":
    print("=" * 60)
    print("DATABASE CLEANUP")
    print("=" * 60)
    print("\n[1/6] Deleting articles with body < 100 chars...")
    delete_short_articles()
    print("\n[2/6] Deleting articles with no title...")
    delete_null_title()
    print("\n[3/6] Updating word counts...")
    update_word_count()
    print("\n[4/6] Computing quality scores...")
    compute_quality_scores()
    print("\n[5/6] Updating is_complete flags...")
    update_is_complete()
    print("\n[6/6] Rebuilding FTS index...")
    rebuild_fts()
    print_stats()
    print("\nDone!")
