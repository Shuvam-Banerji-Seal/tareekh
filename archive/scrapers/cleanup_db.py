#!/usr/bin/env python3
"""Fast database cleanup: copy good rows to a new database file."""

import os
import shutil
import sqlite3
import time

DB_PATH = "data/news.db"
DB_NEW = "data/news_clean.db"
DB_BACKUP = "data/news_backup.db"


def main():
    print(f"Creating clean database from {DB_PATH}...")
    t0 = time.time()

    # Connect to source with WAL mode for faster reads
    src = sqlite3.connect(DB_PATH, timeout=300)
    src.execute("PRAGMA journal_mode=WAL")

    # Create new database
    if os.path.exists(DB_NEW):
        os.remove(DB_NEW)
    dst = sqlite3.connect(DB_NEW)
    dst.execute("PRAGMA journal_mode=WAL")
    dst.execute("PRAGMA synchronous=NORMAL")

    # Copy schema from source
    print("Copying schema...")
    schema = src.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' ORDER BY rowid"
    ).fetchall()
    for (sql,) in schema:
        if sql and "sqlite_sequence" not in sql:
            try:
                dst.execute(sql)
            except sqlite3.OperationalError:
                pass

    # Copy indexes
    indexes = src.execute(
        "SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL ORDER BY rowid"
    ).fetchall()
    for (sql,) in indexes:
        dst.execute(sql)

    # Copy triggers
    triggers = src.execute(
        "SELECT sql FROM sqlite_master WHERE type='trigger' AND sql IS NOT NULL"
    ).fetchall()
    for (sql,) in triggers:
        dst.execute(sql)

    # Copy views
    views = src.execute(
        "SELECT sql FROM sqlite_master WHERE type='view' AND sql IS NOT NULL"
    ).fetchall()
    for (sql,) in views:
        dst.execute(sql)

    dst.commit()

    # Get column list for articles table
    cols = [row[1] for row in src.execute("PRAGMA table_info(articles)").fetchall()]
    col_list = ", ".join(cols)
    placeholders = ", ".join(["?"] * len(cols))

    # Copy good articles (body >= 100 chars, has title)
    print("Copying good articles...")
    cursor = src.execute(
        f"SELECT {col_list} FROM articles WHERE body_text IS NOT NULL AND LENGTH(body_text) >= 100 AND title IS NOT NULL AND title != ''"
    )

    batch = []
    count = 0
    while True:
        rows = cursor.fetchmany(10000)
        if not rows:
            break
        batch.extend(rows)
        if len(batch) >= 50000:
            dst.executemany(
                f"INSERT INTO articles ({col_list}) VALUES ({placeholders})", batch
            )
            dst.commit()
            count += len(batch)
            print(f"  Copied {count:,} articles...")
            batch = []

    if batch:
        dst.executemany(
            f"INSERT INTO articles ({col_list}) VALUES ({placeholders})", batch
        )
        dst.commit()
        count += len(batch)

    print(f"Total articles copied: {count:,}")

    # Copy other tables (outlets, politicians, etc.)
    other_tables = [
        "outlets",
        "entities",
        "article_entities",
        "topics",
        "article_topics",
        "alignment_signals",
        "scrape_jobs",
        "provenance",
        "politicians",
        "politician_properties",
        "politician_cases",
        "election_results",
        "article_politicians",
    ]

    for table in other_tables:
        try:
            row_count = src.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            if row_count == 0:
                continue
            print(f"Copying {table} ({row_count:,} rows)...")
            tcols = [
                row[1]
                for row in src.execute(f"PRAGMA table_info({table})").fetchall()
            ]
            tcol_list = ", ".join(tcols)
            tplaceholders = ", ".join(["?"] * len(tcols))
            rows = src.execute(f"SELECT {tcol_list} FROM {table}").fetchall()
            dst.executemany(
                f"INSERT INTO {table} ({tcol_list}) VALUES ({tplaceholders})", rows
            )
            dst.commit()
        except sqlite3.OperationalError as e:
            print(f"  Skipping {table}: {e}")

    # Rebuild FTS index
    print("Rebuilding FTS index...")
    try:
        dst.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")
    except sqlite3.OperationalError:
        print("  FTS rebuild skipped (table may not exist)")

    # Compute quality scores
    print("Computing quality scores...")
    dst.execute(
        """
        UPDATE articles SET quality_score = ROUND(
            (CASE WHEN word_count >= 500 THEN 0.3 WHEN word_count >= 200 THEN 0.2 WHEN word_count >= 100 THEN 0.1 ELSE 0.0 END) +
            (CASE WHEN author IS NOT NULL AND author != '' THEN 0.2 ELSE 0.0 END) +
            (CASE WHEN published_date_precision = 'exact' THEN 0.2 WHEN published_date_precision = 'day' THEN 0.15 WHEN published_date_precision = 'month' THEN 0.05 ELSE 0.0 END) +
            (CASE WHEN is_complete = 1 THEN 0.15 ELSE 0.0 END) +
            (CASE WHEN article_type IN ('opinion', 'editorial', 'analysis') THEN 0.15 WHEN article_type = 'news' THEN 0.1 ELSE 0.05 END),
            2
        )
    """
    )

    # Update word_count where missing
    print("Updating word counts...")
    dst.execute(
        """
        UPDATE articles SET word_count = (LENGTH(body_text) - LENGTH(REPLACE(body_text, ' ', '')) + 1)
        WHERE word_count IS NULL OR word_count = 0
    """
    )

    # Update is_complete
    print("Updating is_complete flags...")
    dst.execute(
        "UPDATE articles SET is_complete = 0 WHERE LENGTH(body_text) < 500 OR title IS NULL OR title = ''"
    )
    dst.execute(
        "UPDATE articles SET is_complete = 1 WHERE LENGTH(body_text) >= 500 AND title IS NOT NULL AND title != '' AND is_complete != 1"
    )

    dst.commit()

    # Verify
    print("\n=== Verification ===")
    total = dst.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    print(f"Total articles: {total:,}")

    by_outlet = dst.execute(
        """
        SELECT o.slug, COUNT(*) as cnt
        FROM articles a JOIN outlets o ON a.outlet_id = o.outlet_id
        GROUP BY o.slug ORDER BY cnt DESC
    """
    ).fetchall()
    print("\nBy outlet:")
    for slug, cnt in by_outlet:
        print(f"  {slug}: {cnt:,}")

    avg_q = dst.execute("SELECT AVG(quality_score) FROM articles").fetchone()[0]
    null_q = dst.execute(
        "SELECT COUNT(*) FROM articles WHERE quality_score IS NULL"
    ).fetchone()[0]
    complete = dst.execute(
        "SELECT COUNT(*) FROM articles WHERE is_complete = 1"
    ).fetchone()[0]
    print(f"\nAvg quality_score: {avg_q:.3f}")
    print(f"NULL quality_score: {null_q}")
    print(f"is_complete=1: {complete:,}")

    src.close()
    dst.close()

    # Swap files
    print(f"\nSwapping databases...")
    if os.path.exists(DB_BACKUP):
        os.remove(DB_BACKUP)
    shutil.move(DB_PATH, DB_BACKUP)
    shutil.move(DB_NEW, DB_PATH)

    # VACUUM the new database
    print("Vacuuming...")
    conn = sqlite3.connect(DB_PATH)
    conn.execute("VACUUM")
    conn.close()

    elapsed = time.time() - t0
    new_size = os.path.getsize(DB_PATH) / (1024 * 1024)
    backup_size = os.path.getsize(DB_BACKUP) / (1024 * 1024)
    print(f"\nDone in {elapsed:.0f}s")
    print(f"New DB: {new_size:.0f} MB")
    print(f"Backup: {backup_size:.0f} MB")


if __name__ == "__main__":
    main()
