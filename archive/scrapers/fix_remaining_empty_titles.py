#!/usr/bin/env python3
"""Final fix: extract titles for remaining empty-title articles."""
import sqlite3
import re

DB = "data/news.db"

conn = sqlite3.connect(DB, timeout=60)
conn.execute("PRAGMA journal_mode=WAL")
cur = conn.cursor()

cur.execute("SELECT COUNT(*) FROM articles WHERE TRIM(title)='' OR title IS NULL")
print(f"Empty title articles: {cur.fetchone()[0]:,}")

cur.execute("SELECT article_id, body_text, canonical_url FROM articles WHERE TRIM(title)='' OR title IS NULL")
rows = cur.fetchall()
print(f"Processing {len(rows)}...")

NAV_RE = re.compile(r'^(home|sports|news|about|careers|contact|donate|login|register|subscribe|facebook|twitter|instagram|youtube|menu|search|skip|close|advertisement|terms|privacy|policy|copyright|all rights|follow us)', re.I)
fixed = 0
deleted = 0
for aid, body, url in rows:
    new_title = None
    if body and len(body) > 200:
        lines = [l.strip() for l in body.split('\n') if l.strip()]
        for line in lines:
            if NAV_RE.match(line):
                continue
            if 30 < len(line) < 250:
                new_title = line[:200]
                break
    if not new_title and url:
        # Try URL slug
        try:
            from urllib.parse import urlparse
            p = urlparse(url)
            slug = p.path.rstrip('/').split('/')[-1]
            if len(slug) > 15 and not slug.endswith('.css'):
                new_title = slug.replace('-', ' ').replace('_', ' ').title()[:200]
        except Exception:
            pass
    if new_title:
        cur.execute("UPDATE articles SET title=? WHERE article_id=?", (new_title, aid))
        fixed += 1
    else:
        cur.execute("DELETE FROM articles WHERE article_id=?", (aid,))
        deleted += 1

conn.commit()
print(f"Fixed: {fixed:,} | Deleted: {deleted:,}")

cur.execute("SELECT COUNT(*) FROM articles WHERE TRIM(title)='' OR title IS NULL")
print(f"Remaining empty titles: {cur.fetchone()[0]:,}")
conn.close()
