"""Database write queue - single writer, multiple readers.

Agents write article dicts to a JSONL file. This consumer reads them
and writes to SQLite in a single thread, avoiding all lock contention.

Usage:
  python3 db_queue.py                    # Run as consumer (reads queue, writes to DB)
  python3 db_queue.py --enqueue '{"canonical_url": "...", ...}'  # Enqueue one article
"""

import json
import sqlite3
import os
import sys
import time
import logging
import fcntl
from pathlib import Path

DB_PATH = "data/news.db"
QUEUE_PATH = "data/article_queue.jsonl"
QUEUE_DIR = "data/queue_shards"
BATCH_SIZE = 500

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def get_outlet_id(conn, slug):
    """Get outlet_id by slug, create if missing."""
    row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
    if row:
        return row[0]
    try:
        cur = conn.execute(
            "INSERT INTO outlets (name, slug, type, language) VALUES (?, ?, 'digital', 'en')",
            (slug.replace('_', ' ').title(), slug)
        )
        conn.commit()
        return cur.lastrowid
    except:
        row = conn.execute("SELECT outlet_id FROM outlets WHERE slug = ?", (slug,)).fetchone()
        return row[0] if row else None


def article_exists(conn, canonical_url):
    """Check if article already exists by URL."""
    if not canonical_url:
        return False
    row = conn.execute(
        "SELECT 1 FROM articles WHERE canonical_url = ? LIMIT 1",
        (canonical_url,)
    ).fetchone()
    return row is not None


def insert_article(conn, article):
    """Insert a single article into the database."""
    canonical_url = article.get("canonical_url", "")
    if not canonical_url or len(canonical_url) < 10:
        return False

    if article_exists(conn, canonical_url):
        return False

    outlet_slug = article.get("outlet_slug", "")
    if not outlet_slug:
        # Derive from URL
        from urllib.parse import urlparse
        domain = urlparse(canonical_url).netloc.lower()
        outlet_slug = domain.replace("www.", "").replace(".", "_").replace("indiatimes_com", "toi")
        article["outlet_slug"] = outlet_slug

    outlet_id = get_outlet_id(conn, outlet_slug)
    if not outlet_id:
        logger.warning(f"Could not get outlet_id for slug: {outlet_slug}")
        return False

    try:
        conn.execute(
            """INSERT INTO articles
            (canonical_url, title, subtitle, author, published_date,
             section, article_type, body_text, body_html, language,
             source_type, outlet_id, quality_score)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                canonical_url,
                article.get("title", ""),
                article.get("subtitle", ""),
                article.get("author", ""),
                article.get("published_date", ""),
                article.get("section", ""),
                article.get("article_type", "news"),
                article.get("body_text", ""),
                article.get("body_html", ""),
                article.get("language", "en"),
                article.get("source_type", "direct_scrape") if article.get("source_type", "direct_scrape") in ("direct_scrape", "wayback", "common_crawl", "gdelt", "rss", "newsapi", "kaggle", "manual") else "direct_scrape",
                outlet_id,
                article.get("quality_score"),
            )
        )
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def compute_quality(article):
    """Compute quality score for an article."""
    score = 0.0
    body = article.get("body_text", "")
    body_len = len(body) if body else 0

    if body_len >= 500:
        score += 0.4
    elif body_len >= 200:
        score += 0.2
    elif body_len >= 100:
        score += 0.1

    if article.get("author"):
        score += 0.2
    if article.get("published_date"):
        score += 0.1
    if article.get("title") and len(article["title"]) > 20:
        score += 0.1
    if article.get("section"):
        score += 0.1
    if body_len >= 2000:
        score += 0.1

    return round(min(score, 1.0), 2)


def enqueue(article):
    """Add an article to the write queue."""
    os.makedirs(os.path.dirname(QUEUE_PATH), exist_ok=True)
    line = json.dumps(article, ensure_ascii=False, default=str) + "\n"
    with open(QUEUE_PATH, "a", encoding="utf-8") as f:
        f.write(line)


def enqueue_batch(articles):
    """Add multiple articles to the write queue atomically."""
    os.makedirs(os.path.dirname(QUEUE_PATH), exist_ok=True)
    lines = []
    for a in articles:
        if a.get("quality_score") is None:
            a["quality_score"] = compute_quality(a)
        lines.append(json.dumps(a, ensure_ascii=False, default=str))
    block = "\n".join(lines) + "\n"
    with open(QUEUE_PATH, "a", encoding="utf-8") as f:
        f.write(block)


def enqueue_to_shard(article, shard_id):
    """Write to a shard file for parallel agents."""
    os.makedirs(QUEUE_DIR, exist_ok=True)
    if article.get("quality_score") is None:
        article["quality_score"] = compute_quality(article)
    line = json.dumps(article, ensure_ascii=False, default=str) + "\n"
    shard_path = os.path.join(QUEUE_DIR, f"shard_{shard_id:03d}.jsonl")
    with open(shard_path, "a", encoding="utf-8") as f:
        f.write(line)


def enqueue_batch_to_shard(articles, shard_id):
    """Write multiple articles to a shard file."""
    os.makedirs(QUEUE_DIR, exist_ok=True)
    shard_path = os.path.join(QUEUE_DIR, f"shard_{shard_id:03d}.jsonl")
    lines = []
    for a in articles:
        if a.get("quality_score") is None:
            a["quality_score"] = compute_quality(a)
        lines.append(json.dumps(a, ensure_ascii=False, default=str))
    block = "\n".join(lines) + "\n"
    with open(shard_path, "a", encoding="utf-8") as f:
        f.write(block)


def consume_queue():
    """Read from queue files and write to DB. Run as a long-lived process."""
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA cache_size=-64000")

    inserted = 0
    skipped = 0
    errors = 0

    logger.info("Queue consumer started")

    while True:
        files_to_process = []

        # Check main queue
        if os.path.exists(QUEUE_PATH):
            files_to_process.append(QUEUE_PATH)

        # Check shard files
        if os.path.isdir(QUEUE_DIR):
            for f in sorted(os.listdir(QUEUE_DIR)):
                if f.endswith(".jsonl"):
                    files_to_process.append(os.path.join(QUEUE_DIR, f))

        if not files_to_process:
            time.sleep(1)
            continue

        for filepath in files_to_process:
            try:
                # Read all lines
                with open(filepath, "r", encoding="utf-8") as f:
                    lines = f.readlines()

                if not lines:
                    if filepath != QUEUE_PATH:
                        os.remove(filepath)
                    continue

                # Parse articles
                articles = []
                for line in lines:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        articles.append(json.loads(line))
                    except json.JSONDecodeError:
                        errors += 1

                # Insert in batch
                batch_inserted = 0
                batch_skipped = 0
                conn.execute("BEGIN")
                for article in articles:
                    try:
                        if insert_article(conn, article):
                            batch_inserted += 1
                        else:
                            batch_skipped += 1
                    except Exception as e:
                        errors += 1
                        logger.debug(f"Error: {e}")
                conn.execute("COMMIT")

                inserted += batch_inserted
                skipped += batch_skipped

                # Clear processed file
                if filepath == QUEUE_PATH:
                    # Truncate main queue
                    open(QUEUE_PATH, "w").close()
                else:
                    os.remove(filepath)

                if batch_inserted > 0:
                    logger.info(f"Inserted {batch_inserted}, skipped {batch_skipped} | Total: {inserted}")

            except Exception as e:
                logger.error(f"Error processing {filepath}: {e}")
                try:
                    conn.execute("ROLLBACK")
                except:
                    pass

        time.sleep(0.5)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--enqueue":
        article = json.loads(sys.argv[2])
        enqueue(article)
        print("Enqueued")
    elif len(sys.argv) > 1 and sys.argv[1] == "--batch":
        # Read articles from stdin (one JSON per line)
        articles = []
        for line in sys.stdin:
            line = line.strip()
            if line:
                articles.append(json.loads(line))
        enqueue_batch(articles)
        print(f"Enqueued {len(articles)} articles")
    elif len(sys.argv) > 1 and sys.argv[1] == "--status":
        # Show queue status
        main_count = 0
        shard_count = 0
        if os.path.exists(QUEUE_PATH):
            with open(QUEUE_PATH) as f:
                main_count = sum(1 for _ in f)
        if os.path.isdir(QUEUE_DIR):
            for fn in os.listdir(QUEUE_DIR):
                if fn.endswith(".jsonl"):
                    with open(os.path.join(QUEUE_DIR, fn)) as f:
                        shard_count += sum(1 for _ in f)
        print(f"Main queue: {main_count}")
        print(f"Shard queue: {shard_count}")
        print(f"Total pending: {main_count + shard_count}")
    else:
        consume_queue()


if __name__ == "__main__":
    main()
