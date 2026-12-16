#!/usr/bin/env python3
"""Resumable batch cleanup of junk articles."""

import sqlite3
import time
import sys

DB = "data/news.db"
BATCH = 50000

def main():
    conn = sqlite3.connect(DB, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-1000000")

    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    junk = conn.execute("SELECT COUNT(*) FROM articles WHERE body_text IS NULL OR LENGTH(body_text) < 100").fetchone()[0]
    good = total - junk
    print(f"Total: {total:,}, Junk: {junk:,}, Good: {good:,}", flush=True)

    if junk == 0:
        print("No junk to delete!", flush=True)
        # Still compute quality scores
        compute_quality(conn)
        conn.close()
        return

    # Batch delete
    deleted = 0
    start = time.time()
    while True:
        try:
            cur = conn.execute(
                "DELETE FROM articles WHERE article_id IN "
                "(SELECT article_id FROM articles WHERE body_text IS NULL OR LENGTH(body_text) < 100 LIMIT ?)",
                (BATCH,)
            )
            conn.commit()
            d = cur.rowcount
            deleted += d
            elapsed = time.time() - start
            rate = deleted / elapsed if elapsed > 0 else 0
            remaining = (junk - deleted) / rate if rate > 0 else 0
            print(f"Deleted {deleted:,}/{junk:,} ({rate:.0f}/s, ~{remaining/60:.0f}min left)", flush=True)
            if d < BATCH:
                break
        except sqlite3.OperationalError as e:
            if "locked" in str(e):
                print("DB locked, waiting 5s...", flush=True)
                time.sleep(5)
                continue
            raise

    print(f"\nDelete complete in {time.time()-start:.0f}s", flush=True)

    compute_quality(conn)
    conn.close()


def compute_quality(conn):
    print("\nComputing quality scores...", flush=True)

    conn.execute(
        "UPDATE articles SET word_count = (LENGTH(body_text) - LENGTH(REPLACE(body_text, ' ', '')) + 1) "
        "WHERE word_count IS NULL OR word_count = 0"
    )
    conn.commit()
    print("  word_count done", flush=True)

    conn.execute(
        "UPDATE articles SET is_complete = CASE "
        "WHEN LENGTH(body_text) >= 500 AND title IS NOT NULL AND title != '' THEN 1 ELSE 0 END"
    )
    conn.commit()
    print("  is_complete done", flush=True)

    conn.execute("""
        UPDATE articles SET quality_score = ROUND(
            (CASE WHEN word_count >= 500 THEN 0.3 WHEN word_count >= 200 THEN 0.2 WHEN word_count >= 100 THEN 0.1 ELSE 0.0 END) +
            (CASE WHEN author IS NOT NULL AND author != '' THEN 0.2 ELSE 0.0 END) +
            (CASE WHEN published_date_precision = 'exact' THEN 0.2 WHEN published_date_precision = 'day' THEN 0.15 WHEN published_date_precision = 'month' THEN 0.05 ELSE 0.0 END) +
            (CASE WHEN is_complete = 1 THEN 0.15 ELSE 0.0 END) +
            (CASE WHEN article_type IN ('opinion', 'editorial', 'analysis') THEN 0.15 WHEN article_type = 'news' THEN 0.1 ELSE 0.05 END),
        2)
    """)
    conn.commit()
    print("  quality_score done", flush=True)

    try:
        conn.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")
        conn.commit()
        print("  FTS rebuilt", flush=True)
    except:
        print("  FTS rebuild skipped", flush=True)

    # Final stats
    total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    complete = conn.execute("SELECT COUNT(*) FROM articles WHERE is_complete=1").fetchone()[0]
    has_author = conn.execute("SELECT COUNT(*) FROM articles WHERE author IS NOT NULL AND author != ''").fetchone()[0]
    avg_q = conn.execute("SELECT AVG(quality_score) FROM articles").fetchone()[0]

    print(f"\n=== FINAL STATE ===", flush=True)
    print(f"Total articles: {total:,}", flush=True)
    print(f"Complete (body>=500): {complete:,}", flush=True)
    print(f"Has author: {has_author:,}", flush=True)
    print(f"Avg quality: {avg_q:.3f}", flush=True)

    print(f"\nBy outlet:", flush=True)
    for row in conn.execute(
        "SELECT o.slug, COUNT(*), ROUND(AVG(a.quality_score),2), "
        "SUM(CASE WHEN a.is_complete=1 THEN 1 ELSE 0 END) "
        "FROM articles a JOIN outlets o ON a.outlet_id=o.outlet_id "
        "GROUP BY o.slug ORDER BY COUNT(*) DESC"
    ):
        print(f"  {row[0]}: {row[1]:,}, quality={row[2]}, complete={row[3]:,}", flush=True)

    print(f"\nBy year:", flush=True)
    for row in conn.execute(
        "SELECT SUBSTR(published_date,1,4), COUNT(*) "
        "FROM articles WHERE published_date IS NOT NULL "
        "GROUP BY 1 ORDER BY 1"
    ):
        print(f"  {row[0]}: {row[1]:,}", flush=True)


if __name__ == "__main__":
    main()
