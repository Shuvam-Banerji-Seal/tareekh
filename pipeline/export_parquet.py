"""Parquet copies of the release's main tables, for the Hugging Face dataset viewer.

tareekh-v1.0.sqlite(.zst) stays the release; these files hold the same rows in the
format the viewer and `datasets.load_dataset` read directly, sharded so that each
file stays small:

  data/corpus/part-NNNNN.parquet      the corpus view: usable, distinct stories
  data/other_rows/part-NNNNN.parquet  every other row of `stories`: excluded rows
                                      (with exclusion_reason; text withheld where the
                                      release withholds it) and duplicate captures
                                      (with duplicate_of)
  data/outlets/outlets.parquet        the outlets
  data/provenance/part-NNNNN.parquet  how each field was obtained or changed

Each story row also carries its outlet's name. Columns keep the database's names.
The counts are checked against the database before anything is written.

  python pipeline/export_parquet.py [RELEASE_SQLITE] [OUT_DIR]
"""

import os
import shutil
import sqlite3
import sys

import pyarrow as pa
import pyarrow.parquet as pq

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "data/release/www/tareekh-v1.0.sqlite")
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, "data/release/www/data")
SHARD = {"corpus": 50_000, "other_rows": 50_000, "provenance": 250_000}

S, I64, I8, I32 = pa.string(), pa.int64(), pa.int8(), pa.int32()
STORY = pa.schema([
    ("article_id", I64), ("outlet_id", I64), ("outlet", S), ("canonical_url", S), ("published_date", S),
    ("published_date_precision", S), ("date_evidence", S), ("title", S), ("subtitle", S), ("author", S),
    ("byline_type", S), ("section", S), ("article_type", S), ("language", S), ("word_count", I32),
    ("source_type", S), ("wayback_timestamp", S), ("collection_date", S), ("content_hash", S),
    ("body_text", S), ("is_complete", I8), ("exclusion_reason", S), ("duplicate_of", I64),
    ("text_withheld", S), ("sensitive_topic", I8)])
STORY_SQL = """SELECT s.article_id, s.outlet_id, o.name, s.canonical_url, s.published_date,
    s.published_date_precision, s.date_evidence, s.title, s.subtitle, s.author, s.byline_type, s.section,
    s.article_type, s.language, s.word_count, s.source_type, s.wayback_timestamp, s.collection_date,
    s.content_hash, s.body_text, s.is_complete, s.exclusion_reason, s.duplicate_of, s.text_withheld,
    s.sensitive_topic
    FROM stories s LEFT JOIN outlets o USING(outlet_id) WHERE {where} ORDER BY s.article_id"""
CORPUS = "s.is_complete = 1 AND s.duplicate_of IS NULL"
PROV = pa.schema([("article_id", I64), ("source_url", S), ("source_type", S), ("crawl_id", S),
                  ("raw_response_code", S), ("content_type", S), ("fetched_at", S), ("parser_version", S),
                  ("notes", S)])
OUTLET = pa.schema([("outlet_id", I64), ("name", S), ("slug", S), ("type", S), ("language", S), ("city", S),
                    ("owner_group", S), ("base_url", S), ("country", S), ("founded_year", S)])


def cast(v, typ):
    if v is None:
        return None
    if pa.types.is_integer(typ):
        return int(v)
    return str(v)


def shards(c, sql, schema, name, size):
    d = os.path.join(OUT, name)
    os.makedirs(d, exist_ok=True)
    cur = c.execute(sql)
    n, part = 0, 0
    while True:
        rows = cur.fetchmany(size)
        if not rows:
            break
        cols = list(zip(*rows))
        table = pa.table([pa.array([cast(v, f.type) for v in col], type=f.type)
                          for col, f in zip(cols, schema)], schema=schema)
        pq.write_table(table, os.path.join(d, f"part-{part:05d}.parquet"), compression="zstd",
                       compression_level=9, row_group_size=10_000)
        n, part = n + len(rows), part + 1
    return n


def main():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    want = {
        "corpus": c.execute("SELECT COUNT(*) FROM corpus").fetchone()[0],
        "other_rows": c.execute(f"SELECT COUNT(*) FROM stories s WHERE NOT ({CORPUS})").fetchone()[0],
        "provenance": c.execute("SELECT COUNT(*) FROM provenance").fetchone()[0],
        "outlets": c.execute("SELECT COUNT(*) FROM outlets").fetchone()[0],
    }
    got = {
        "corpus": shards(c, STORY_SQL.format(where=CORPUS), STORY, "corpus", SHARD["corpus"]),
        "other_rows": shards(c, STORY_SQL.format(where=f"NOT ({CORPUS})"), STORY, "other_rows", SHARD["other_rows"]),
        "provenance": shards(c, "SELECT * FROM provenance ORDER BY rowid", PROV, "provenance", SHARD["provenance"]),
        "outlets": shards(c, "SELECT * FROM outlets ORDER BY outlet_id", OUTLET, "outlets", 10_000),
    }
    os.rename(os.path.join(OUT, "outlets", "part-00000.parquet"), os.path.join(OUT, "outlets", "outlets.parquet"))
    for k in want:
        status = "ok" if want[k] == got[k] else "MISMATCH"
        print(f"{k:11s} {got[k]:>9,} rows ({status})")
        if want[k] != got[k]:
            sys.exit(1)


if __name__ == "__main__":
    main()
