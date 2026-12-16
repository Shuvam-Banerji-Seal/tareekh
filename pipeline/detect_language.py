"""Set articles.language from the script the body is written in.

Every row carried language='en', because the collectors defaulted to it when
trafilatura returned no language. 3,507 stories are in fact written in an Indian
script: Hindi from The Quint's /hindi/ vertical, NDTV Hindi and Aaj Tak, Marathi
from Loksatta, Telugu from Eenadu and Sakshi, Kannada from Prajavani. They are
genuine articles, so they stay in the corpus with is_complete untouched; what
changes is that the language field now says what they are, and English-only
analyses filter on it.

A body is assigned a script when more than half of its letters (in the first
1,500 characters) fall in that Unicode block. Devanagari is shared by Hindi and
Marathi, so it is split by outlet. Each change is written to provenance.
"""

import argparse
import collections
import datetime
import json
import os
import logging
import sqlite3

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("detect_language")

SCRIPTS = {"devanagari": (0x0900, 0x097F), "bengali": (0x0980, 0x09FF), "gurmukhi": (0x0A00, 0x0A7F),
           "gujarati": (0x0A80, 0x0AFF), "oriya": (0x0B00, 0x0B7F), "tamil": (0x0B80, 0x0BFF),
           "telugu": (0x0C00, 0x0C7F), "kannada": (0x0C80, 0x0CFF), "malayalam": (0x0D00, 0x0D7F),
           "arabic": (0x0600, 0x06FF)}
SCRIPT_LANG = {"bengali": "bn", "gurmukhi": "pa", "gujarati": "gu", "oriya": "or", "tamil": "ta",
               "telugu": "te", "kannada": "kn", "malayalam": "ml", "arabic": "ur"}
MARATHI_OUTLETS = {"loksatta", "maharashtra_times", "lokmat", "saamana"}


def dominant_script(text):
    counts, letters = collections.Counter(), 0
    for ch in text:
        if not ch.isalpha():
            continue
        letters += 1
        o = ord(ch)
        if o < 0x250:
            counts["latin"] += 1
            continue
        for name, (lo, hi) in SCRIPTS.items():
            if lo <= o <= hi:
                counts[name] += 1
                break
    if not letters:
        return None
    name, n = counts.most_common(1)[0]
    return name if n / letters > 0.5 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/news.db")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--full", action="store_true", help="re-check every row, not only rows added since the last run")
    args = ap.parse_args()
    conn = sqlite3.connect(args.db, timeout=600)
    run = "detect_language-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    # Rows are checked once: a story's script does not change after collection
    # (the repair passes fix encoding, not language), and re-checking all
    # 600,000 took 36 minutes of every ECIR loop cycle on 3 October 2026. The
    # highest article_id checked is kept beside the database.
    state = os.path.join(os.path.dirname(os.path.abspath(args.db)), "ecir", ".state", "detect_language_max_id")
    since = 0
    if not args.full and os.path.exists(state):
        since = int(open(state).read().strip() or 0)
    top = conn.execute("SELECT MAX(article_id) FROM articles").fetchone()[0] or 0
    changes = []
    for aid, slug, lang, body in conn.execute(
            """SELECT a.article_id, o.slug, a.language, substr(a.body_text, 1, 1500)
               FROM articles a JOIN outlets o USING(outlet_id) WHERE a.article_id > ?""", (since,)):
        script = dominant_script(body or "")
        if not script or script == "latin":
            new = "en" if script == "latin" else lang
        elif script == "devanagari":
            new = "mr" if slug in MARATHI_OUTLETS else "hi"
        else:
            new = SCRIPT_LANG[script]
        if new and new != lang:
            changes.append((aid, lang, new, script))
    by = collections.Counter(n for _, _, n, _ in changes)
    logger.info("language changes: %d %s", len(changes), dict(by))
    if args.dry_run:
        return
    now = datetime.datetime.now().isoformat(timespec="seconds")
    with conn:
        conn.executemany("UPDATE articles SET language = ? WHERE article_id = ?",
                         [(n, a) for a, _, n, _ in changes])
        conn.executemany(
            """INSERT OR REPLACE INTO provenance (article_id, source_url, source_type, crawl_id,
               fetched_at, parser_version, notes) VALUES (?, ?, 'language_detection', ?, ?, 'detect_language/1', ?)""",
            [(a, f"language-detection:{run}", run, now,
              json.dumps({"field": "language", "old": o, "new": n, "script": sc})) for a, o, n, sc in changes])
    logger.info("wrote %d language corrections (run %s); rows after id %d checked", len(changes), run, since)
    os.makedirs(os.path.dirname(state), exist_ok=True)
    with open(state, "w") as f:
        f.write(str(top))


if __name__ == "__main__":
    main()
