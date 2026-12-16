"""Export entire database to properly structured JSONL files."""

import sqlite3
import json
import os
import time
from datetime import datetime

DB = "data/news.db"
OUT_DIR = "data/exports"
os.makedirs(OUT_DIR, exist_ok=True)

BATCH_SIZE = 50000

def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")

def get_columns(conn, table):
    return [desc[0] for desc in conn.execute(f"SELECT * FROM {table} LIMIT 1").description]

def stream_table(conn, table, columns, where=""):
    query = f"SELECT {', '.join(columns)} FROM {table} {where} ORDER BY 1"
    offset = 0
    while True:
        rows = conn.execute(f"{query} LIMIT {BATCH_SIZE} OFFSET {offset}").fetchall()
        if not rows:
            break
        for row in rows:
            yield dict(zip(columns, row))
        offset += BATCH_SIZE

def export_articles(conn):
    log("Exporting articles...")
    cols = get_columns(conn, "articles")
    filepath = os.path.join(OUT_DIR, "articles.jsonl")
    count = 0
    with open(filepath, "w", encoding="utf-8") as f:
        for article in stream_table(conn, "articles", cols):
            # Get outlet info
            outlet_id = article.get("outlet_id")
            if outlet_id:
                outlet = conn.execute(
                    "SELECT slug, name FROM outlets WHERE outlet_id = ?", (outlet_id,)
                ).fetchone()
                if outlet:
                    article["outlet_slug"] = outlet[0]
                    article["outlet_name"] = outlet[1]
            
            # Add word count and body length
            body = article.get("body_text", "")
            if body:
                article["word_count"] = len(body.split())
                article["body_length"] = len(body)
            
            # Remove body_html to save space (keep body_text)
            article.pop("body_html", None)
            
            f.write(json.dumps(article, ensure_ascii=False, default=str) + "\n")
            count += 1
    log(f"  {count} articles -> {filepath}")
    return count

def export_outlets(conn):
    log("Exporting outlets...")
    cols = get_columns(conn, "outlets")
    filepath = os.path.join(OUT_DIR, "outlets.jsonl")
    count = 0
    with open(filepath, "w", encoding="utf-8") as f:
        for row in stream_table(conn, "outlets", cols):
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            count += 1
    log(f"  {count} outlets -> {filepath}")
    return count

def export_politicians(conn):
    log("Exporting politicians...")
    cols = get_columns(conn, "politicians")
    filepath = os.path.join(OUT_DIR, "politicians.jsonl")
    count = 0
    with open(filepath, "w", encoding="utf-8") as f:
        for row in stream_table(conn, "politicians", cols):
            pol_id = row["politician_id"]
            
            # Attach cases
            cur = conn.execute(
                "SELECT * FROM politician_cases WHERE politician_id = ?", (pol_id,)
            )
            case_cols = [desc[0] for desc in cur.description]
            cases = cur.fetchall()
            row["criminal_cases"] = [dict(zip(case_cols, c)) for c in cases]
            
            # Attach properties
            cur2 = conn.execute(
                "SELECT * FROM politician_properties WHERE politician_id = ?", (pol_id,)
            )
            prop_cols = [desc[0] for desc in cur2.description]
            props = cur2.fetchall()
            row["asset_declarations"] = [dict(zip(prop_cols, p)) for p in props]
            
            # Attach electoral history
            elections = conn.execute("""
                SELECT election_type, election_year, constituency, state, party,
                       votes_received, vote_share, position, won, margin
                FROM election_results WHERE politician_id = ?
                ORDER BY election_year
            """, (pol_id,)).fetchall()
            if elections:
                row["elections_contested"] = [
                    {"election_type": e[0], "year": e[1], "constituency": e[2],
                     "state": e[3], "party": e[4], "votes": e[5], "vote_share": e[6],
                     "position": e[7], "won": bool(e[8]), "margin": e[9]}
                    for e in elections
                ]

            # Attach related articles
            arts = conn.execute("""
                SELECT a.article_id, a.title, a.canonical_url, a.published_date
                FROM article_politicians ap JOIN articles a ON ap.article_id = a.article_id
                WHERE ap.politician_id = ?
                LIMIT 50
            """, (pol_id,)).fetchall()
            if arts:
                row["related_articles"] = [
                    {"article_id": a[0], "title": a[1], "url": a[2], "date": a[3]}
                    for a in arts
                ]
            
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            count += 1
    log(f"  {count} politicians (with cases & articles) -> {filepath}")
    return count

def export_election_results(conn):
    log("Exporting election results...")
    cols = get_columns(conn, "election_results")
    filepath = os.path.join(OUT_DIR, "election_results.jsonl")
    count = 0
    with open(filepath, "w", encoding="utf-8") as f:
        for row in stream_table(conn, "election_results", cols):
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            count += 1
    log(f"  {count} election results -> {filepath}")
    return count

def export_topics(conn):
    log("Exporting topics...")
    cols = get_columns(conn, "topics")
    filepath = os.path.join(OUT_DIR, "topics.jsonl")
    count = 0
    with open(filepath, "w", encoding="utf-8") as f:
        for row in stream_table(conn, "topics", cols):
            topic_id = row["topic_id"]
            arts = conn.execute("""
                SELECT a.article_id, a.title, a.canonical_url, a.published_date
                FROM article_topics at JOIN articles a ON at.article_id = a.article_id
                WHERE at.topic_id = ?
                LIMIT 20
            """, (topic_id,)).fetchall()
            if arts:
                row["sample_articles"] = [
                    {"article_id": a[0], "title": a[1], "url": a[2], "date": a[3]}
                    for a in arts
                ]
            row["article_count"] = conn.execute(
                "SELECT COUNT(*) FROM article_topics WHERE topic_id = ?", (topic_id,)
            ).fetchone()[0]
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            count += 1
    log(f"  {count} topics -> {filepath}")
    return count

def export_alignment(conn):
    log("Exporting alignment signals...")
    cols = get_columns(conn, "alignment_signals")
    filepath = os.path.join(OUT_DIR, "alignment_signals.jsonl")
    count = 0
    with open(filepath, "w", encoding="utf-8") as f:
        for row in stream_table(conn, "alignment_signals", cols):
            article_id = row.get("article_id")
            if article_id:
                art = conn.execute(
                    "SELECT title, canonical_url, published_date, outlet_id FROM articles WHERE article_id = ?",
                    (article_id,)
                ).fetchone()
                if art:
                    row["article_title"] = art[0]
                    row["article_url"] = art[1]
                    row["article_date"] = art[2]
                    outlet = conn.execute(
                        "SELECT slug FROM outlets WHERE outlet_id = ?", (art[3],)
                    ).fetchone()
                    if outlet:
                        row["outlet_slug"] = outlet[0]
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            count += 1
    log(f"  {count} alignment signals -> {filepath}")
    return count

def export_entities(conn):
    log("Exporting entities...")
    cols = get_columns(conn, "entities")
    filepath = os.path.join(OUT_DIR, "entities.jsonl")
    count = 0
    with open(filepath, "w", encoding="utf-8") as f:
        for row in stream_table(conn, "entities", cols):
            entity_id = row["entity_id"]
            arts = conn.execute("""
                SELECT article_id, sentiment_score FROM article_entities WHERE entity_id = ?
                LIMIT 100
            """, (entity_id,)).fetchall()
            if arts:
                row["article_count"] = len(arts)
                row["avg_sentiment"] = round(sum(a[1] or 0 for a in arts) / len(arts), 3) if arts else None
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            count += 1
    log(f"  {count} entities -> {filepath}")
    return count

def write_manifest(stats):
    """Write a manifest file describing all exports."""
    filepath = os.path.join(OUT_DIR, "manifest.json")
    manifest = {
        "export_date": datetime.now().isoformat(),
        "database": "Indian News Media Database (1996-2026)",
        "total_articles": stats["articles"],
        "total_outlets": stats["outlets"],
        "total_politicians": stats["politicians"],
        "total_politician_cases": stats["politician_cases"],
        "total_topics": stats["topics"],
        "total_entities": stats.get("entities", 0),
        "total_election_results": stats.get("election_results", 0),
        "total_alignment_signals": stats.get("alignment", 0),
        "files": {
            "articles.jsonl": (
                f"{stats.get('distinct_stories', 0)} distinct stories among {stats['articles']} rows; "
                "filter is_complete = 1 AND duplicate_of IS NULL"),
            "outlets.jsonl": f"{stats['outlets']} outlet records with type, language, owner, country",
            "politicians.jsonl": f"{stats['politicians']} politicians with criminal cases, asset declarations, related articles",
            "topics.jsonl": f"{stats['topics']} political topics/events with article counts",
            "election_results.jsonl": f"{stats.get('election_results', 0)} candidate-level election results (Lok Sabha 1962-2024, state assemblies 1951-2023)",
            "entities.jsonl": f"{stats.get('entities', 0)} named entities with sentiment scores",
            "alignment_signals.jsonl": f"{stats.get('alignment', 0)} government alignment analysis scores",
        },
        # A row is a capture, not a story. Counting rows double-counts every
        # article that was fetched twice, and counts the pages that turned out
        # not to be articles at all.
        "counting": {
            "rows": stats.get("rows", 0),
            "usable_captures": stats.get("usable_captures", 0),
            "distinct_stories": stats.get("distinct_stories", 0),
            "excluded_rows": stats.get("excluded_rows", 0),
            "duplicate_captures": stats.get("duplicate_captures", 0),
            "how_to_count": (
                "one row per story: WHERE is_complete = 1 AND duplicate_of IS NULL"
            ),
        },
        "exclusion_reasons": stats.get("exclusion_reasons", {}),
        "quality_summary": {
            "avg_body_chars": stats.get("avg_body", 0),
            "pct_with_author": stats.get("pct_author", 0),
            "pct_with_date": stats.get("pct_date", 0),
            "year_range": "1996-2026",
        }
    }
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    log(f"  manifest -> {filepath}")

def main():
    log("=" * 60)
    log("DATABASE EXPORT")
    log("=" * 60)
    
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    
    start = time.time()
    
    stats = {}
    stats["articles"] = export_articles(conn)
    stats["outlets"] = export_outlets(conn)
    stats["politicians"] = export_politicians(conn)
    stats["election_results"] = export_election_results(conn)
    stats["politician_cases"] = conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
    (stats["rows"], stats["usable_captures"], stats["distinct_stories"]) = conn.execute(
        """SELECT COUNT(*), SUM(is_complete),
                  SUM(is_complete = 1 AND duplicate_of IS NULL) FROM articles"""
    ).fetchone()
    stats["excluded_rows"] = stats["rows"] - stats["usable_captures"]
    stats["duplicate_captures"] = stats["usable_captures"] - stats["distinct_stories"]
    stats["exclusion_reasons"] = dict(conn.execute(
        """SELECT COALESCE(exclusion_reason, 'unlabelled'), COUNT(*) FROM articles
           WHERE is_complete = 0 GROUP BY 1 ORDER BY 2 DESC"""))
    stats["topics"] = export_topics(conn)
    stats["entities"] = export_entities(conn)
    stats["alignment"] = export_alignment(conn)
    # Quality is reported over stories, not rows: averaging in the excluded
    # pages and the duplicate captures describes the crawl, not the corpus.
    story = "is_complete = 1 AND duplicate_of IS NULL"
    avg_body, n_story, n_author, n_date = conn.execute(
        f"""SELECT CAST(AVG(LENGTH(body_text)) AS INTEGER), COUNT(*),
                   SUM(author IS NOT NULL AND TRIM(author) != ''),
                   SUM(published_date IS NOT NULL AND published_date != '')
            FROM articles WHERE {story}""").fetchone()
    stats["avg_body"] = avg_body
    stats["pct_author"] = round(100.0 * n_author / n_story, 1)
    stats["pct_date"] = round(100.0 * n_date / n_story, 1)
    
    write_manifest(stats)
    
    elapsed = time.time() - start
    log("=" * 60)
    log(f"EXPORT COMPLETE in {elapsed:.1f}s")
    log(f"  Articles: {stats['articles']}")
    log(f"  Outlets: {stats['outlets']}")
    log(f"  Politicians: {stats['politicians']} ({stats['politician_cases']} cases)")
    log(f"  Topics: {stats['topics']}")
    log(f"  Entities: {stats['entities']}")
    log(f"  Alignment signals: {stats['alignment']}")
    log(f"  Output: {OUT_DIR}/")
    log("=" * 60)
    
    # Show file sizes
    for fn in sorted(os.listdir(OUT_DIR)):
        fp = os.path.join(OUT_DIR, fn)
        if os.path.isfile(fp):
            size = os.path.getsize(fp) / 1024 / 1024
            log(f"  {fn}: {size:.1f} MB")
    
    conn.close()

if __name__ == "__main__":
    main()
