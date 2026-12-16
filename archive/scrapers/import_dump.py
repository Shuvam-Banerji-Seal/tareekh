import sqlite3, re, gc, time

DUMP = "data/clean_dump.sql"
DB = "data/news.db"

t0 = time.time()
conn = sqlite3.connect(DB, timeout=60)
conn.execute("PRAGMA journal_mode=WAL")
conn.execute("PRAGMA synchronous=OFF")
conn.execute("PRAGMA cache_size=-8000")

def replace_unistr(m):
    inner = m.group(1)
    def replace_escape(e):
        return chr(int(e.group(1), 16))
    inner = re.sub(r'\\u([0-9a-fA-F]{4})', replace_escape, inner)
    inner = inner.replace("''", "'")
    return "'" + inner + "'"

count = 0
errors = 0

with open(DUMP, 'r') as f:
    batch = []
    for line in f:
        line = line.strip()
        if not line.startswith('INSERT INTO articles VALUES('):
            continue
        
        line = re.sub(r"unistr\('((?:[^'\\]|\\'|'')*)'\)", replace_unistr, line)
        
        match = re.match(r"INSERT INTO articles VALUES\((.+)\);?$", line)
        if not match:
            errors += 1
            continue
        
        values_str = match.group(1)
        
        vals = []
        current = ''
        in_quote = False
        i = 0
        while i < len(values_str):
            c = values_str[i]
            if c == "'" and not in_quote:
                in_quote = True
                current += c
            elif c == "'" and in_quote:
                if i + 1 < len(values_str) and values_str[i+1] == "'":
                    current += "''"
                    i += 2
                    continue
                else:
                    in_quote = False
                    current += c
            elif c == '(' and not in_quote:
                current += c
            elif c == ')' and not in_quote:
                current += c
            elif c == ',' and not in_quote:
                vals.append(current.strip())
                current = ''
                i += 1
                continue
            else:
                current += c
            i += 1
        if current.strip():
            vals.append(current.strip())
        
        if len(vals) == 20:
            new_vals = vals[:12] + ['NULL'] + vals[12:]
            new_line = f"INSERT INTO articles VALUES({','.join(new_vals)});"
            batch.append(new_line)
        else:
            errors += 1
            continue
        
        count += 1
        
        if len(batch) >= 200:
            for stmt in batch:
                try:
                    conn.execute(stmt)
                except:
                    errors += 1
            conn.commit()
            batch = []
            gc.collect()
            if count % 5000 == 0:
                total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
                print(f'  {count:,} parsed, {total:,} inserted, {errors} errors...', flush=True)

for stmt in batch:
    try:
        conn.execute(stmt)
    except:
        errors += 1
conn.commit()

total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
print(f'\nParsed {count:,} lines, {total:,} articles inserted, {errors} errors')

print('Building FTS...', flush=True)
conn.executescript("""
CREATE VIRTUAL TABLE articles_fts USING fts5(title, subtitle, body_text, content=articles, content_rowid=article_id);
INSERT INTO articles_fts(articles_fts) VALUES('rebuild');
""")
conn.commit()

print('Computing quality...', flush=True)
conn.execute("""
UPDATE articles SET quality_score = ROUND(
    (CASE WHEN word_count >= 500 THEN 0.3 WHEN word_count >= 200 THEN 0.2 WHEN word_count >= 100 THEN 0.1 ELSE 0.0 END) +
    (CASE WHEN author IS NOT NULL AND author != '' THEN 0.2 ELSE 0.0 END) +
    (CASE WHEN published_date_precision = 'exact' THEN 0.2 WHEN published_date_precision = 'day' THEN 0.15 WHEN published_date_precision = 'month' THEN 0.05 ELSE 0.0 END) +
    (CASE WHEN is_complete = 1 THEN 0.15 ELSE 0.0 END) +
    (CASE WHEN article_type IN ('opinion', 'editorial', 'analysis') THEN 0.15 WHEN article_type = 'news' THEN 0.1 ELSE 0.05 END),
    2) WHERE quality_score IS NULL
""")
conn.commit()

conn.close()
sz = os.path.getsize(DB) / (1024*1024)
print(f'Done in {time.time()-t0:.0f}s, {sz:.0f} MB')
