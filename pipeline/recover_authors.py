"""Recover missing author bylines from publishers' page metadata.

Same fetch strategy as recover_missing_dates (recover_dates/2): the archived
capture the story was extracted from when there is one, else the live page if
it is still the same page, else the earliest archived capture; paced by
pacing.py; each story attempted once per version, with every attempt recorded
in provenance under source_url "author-recovery:<page>".

Bylines are validated before saving: newsroom boilerplate ("Staff Reporter",
"Web Desk"), wire agencies, the outlet's own name and obvious non-names are
rejected, since a wrong byline is worse than an empty one for attribution
research.
"""

import argparse
import datetime
import html
import json
import logging
import os
import queue
import re
import sqlite3
import sys
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from writelock import writer_lock  # noqa: E402
from recover_missing_dates import fetch  # noqa: E402
from pacing import fetch_capture  # noqa: E402
from titles import BRANDS, OUTLET_BRANDS  # noqa: E402

logger = logging.getLogger("recover_authors")

DB_PATH = "data/news.db"
PARSER_VERSION = "recover_authors/2"
BRAND_KEYS = {re.sub(r"[^a-z0-9]", "", b.lower())
              for b in list(BRANDS) + [x for v in OUTLET_BRANDS.values() for x in v]}

AUTHOR_PATTERNS = [
    re.compile(r'"author"\s*:\s*\{[^}]*?"name"\s*:\s*"([^"]{3,80})"'),
    re.compile(r'"author"\s*:\s*\[\s*\{[^}]*?"name"\s*:\s*"([^"]{3,80})"'),
    re.compile(r'"author"\s*:\s*"([^"]{3,80})"'),
    re.compile(r'<meta[^>]+name=["\']author["\'][^>]+content=["\']([^"\']{3,80})'),
    re.compile(r'<meta[^>]+property=["\']article:author["\'][^>]+content=["\']([^"\']{3,80})'),
    re.compile(r'<meta[^>]+name=["\']byl["\'][^>]+content=["\']([^"\']{3,80})', re.I),
]

# Newsroom boilerplate: real strings, but not attributable people.
GENERIC = re.compile(
    r"^(staff|web|news|online|digital|sports|business|special)?\s*"
    r"(reporter|desk|bureau|correspondent|team|service|writer|editor|agencies|agency|"
    r"admin|administrator|guest|author|contributor|staff)s?$",
    re.IGNORECASE,
)
WIRE = re.compile(
    r"^(pti|ians|ani|reuters|afp|ap|bloomberg|indo-asian news service|"
    r"press trust of india|agencies?)$",
    re.IGNORECASE,
)


def clean_author(raw):
    """Return a usable byline, or None if it is boilerplate or not a name."""
    if not raw:
        return None
    name = html.unescape(raw).strip()
    name = re.sub(r"^[Bb]y[\s:]+", "", name)
    name = re.sub(r"\s+", " ", name).strip(" ,-|")
    if not (3 <= len(name) <= 80):
        return None
    if name.startswith("http") or "@" in name or "/" in name:
        return None
    if GENERIC.match(name) or WIRE.match(name):
        return None
    # a house byline ("The Quint", "Hindustan Times") names the outlet, not a
    # person; it is also what a page that redirected to the homepage carries
    if re.sub(r"[^a-z0-9]", "", name.lower()) in BRAND_KEYS:
        return None
    letters = re.sub(r"[^A-Za-z]", "", name)
    if len(letters) < 3:
        return None
    # a byline should read like a name, not a sentence
    if len(name.split()) > 6:
        return None
    if not re.match(r"^[A-Za-z][A-Za-z\s.'\-]*$", name):
        return None
    return name


def parse_author(text):
    if not text:
        return None
    for pattern in AUTHOR_PATTERNS:
        for m in pattern.finditer(text):
            name = clean_author(m.group(1))
            if name:
                return name
    return None


def resolve(url, ts):
    result = {"author": None, "method": None, "code": None, "source_url": url}
    # Tribune archive URLs carry the headline in the fragment, spaces and all.
    # Fragments never reach the server, so drop it rather than reject the URL.
    url = url.split("#", 1)[0]
    if re.search(r"[\s\x00-\x1f]", url):
        result["method"] = "malformed_url"
        return result
    attempts = [("recorded_capture", ts)] if ts else [("live", None), ("earliest_capture", None)]
    why = None
    for name, when in attempts:
        try:
            if name == "live":
                page, code = fetch(url, timeout=25)
                target = url
            else:
                page, code, cap = fetch_capture(url, when or "1996")
                target = f"https://web.archive.org/web/{cap}/{url}"
        except urllib.error.HTTPError as e:
            result["code"], why = e.code, f"{name}:http_{e.code}"
            continue
        except Exception as e:
            result["code"], why = -1, f"{name}:{type(e).__name__}"
            continue
        result["code"] = code
        author = parse_author(page)
        if author:
            result.update(author=author, method=f"{name}_meta", source_url=target)
            return result
        why = f"{name}:no_byline"
    result["method"] = why or "no_attempt"
    return result


def writer(results, stop, run):
    conn = sqlite3.connect(DB_PATH, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    pending, written = [], 0
    while not (stop.is_set() and results.empty()):
        try:
            pending.append(results.get(timeout=1.0))
        except queue.Empty:
            pass
        if len(pending) >= 200 or (pending and stop.is_set() and results.empty()):
            now = datetime.datetime.now().isoformat(timespec="seconds")
            with writer_lock(), conn:   # the lock for the write only (writelock.py)
                conn.executemany(
                    "UPDATE articles SET author = ? WHERE article_id = ? AND (author IS NULL OR author = '')",
                    [(r["author"], r["article_id"]) for r in pending if r["author"]],
                )
                conn.executemany(
                    """INSERT OR REPLACE INTO provenance
                       (article_id, source_url, source_type, crawl_id, raw_response_code,
                        fetched_at, parser_version, notes)
                       VALUES (?,?,'author_recovery',?,?,?,?,?)""",
                    [
                        (r["article_id"], "author-recovery:" + r["source_url"], run, r["code"],
                         now, PARSER_VERSION,
                         json.dumps({"field": "author", "new": r["author"], "outcome": r["method"]}))
                        for r in pending
                    ],
                )
            written += sum(1 for r in pending if r["author"])
            pending = []
    conn.close()
    logger.info("writer thread done, %d authors written", written)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--outlet")
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    run = "recover_authors-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    sql = """SELECT a.article_id, a.canonical_url, a.wayback_timestamp
             FROM articles a JOIN outlets o ON a.outlet_id = o.outlet_id
             WHERE (a.author IS NULL OR a.author = '')
               AND a.is_complete = 1 AND a.duplicate_of IS NULL
               AND a.canonical_url LIKE 'http%'
               AND NOT EXISTS (SELECT 1 FROM provenance p WHERE p.article_id = a.article_id
                               AND p.parser_version = ?)"""
    params = [PARSER_VERSION]
    if args.outlet:
        sql += " AND o.name = ?"
        params.append(args.outlet)
    sql += " ORDER BY (a.wayback_timestamp IS NULL), a.article_id"
    if args.limit:
        sql += f" LIMIT {int(args.limit)}"
    todo = conn.execute(sql, params).fetchall()
    logger.info("%s: %d stories without a byline this run (workers=%d)", run, len(todo), args.workers)

    results, stop = queue.Queue(), threading.Event()
    wt = threading.Thread(target=writer, args=(results, stop, run), daemon=True)
    wt.start()

    counts, done, start = {}, 0, time.time()

    def work(row):
        article_id, url, ts = row
        try:
            r = resolve(url, ts)
        except Exception as e:
            r = {"author": None, "method": "error:" + type(e).__name__, "code": -1, "source_url": url}
        r["article_id"] = article_id
        return r

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for r in pool.map(work, todo):
            results.put(r)
            key = r["method"] if r["author"] else "none:" + (r["method"] or "")
            counts[key] = counts.get(key, 0) + 1
            done += 1
            if done % 200 == 0:
                logger.info("%d/%d  %.2f/s", done, len(todo), done / max(time.time() - start, 1))

    stop.set()
    wt.join(timeout=300)
    for k, v in sorted(counts.items(), key=lambda kv: -kv[1]):
        logger.info("  %-44s %6d", k, v)
    have, total = conn.execute(
        """SELECT SUM(author IS NOT NULL AND author <> ''), COUNT(*) FROM articles
           WHERE is_complete = 1 AND duplicate_of IS NULL""").fetchone()
    logger.info("%s done; usable stories with a byline: %d/%d (%.1f%%)",
                run, have, total, 100 * have / max(total, 1))
    conn.close()


if __name__ == "__main__":
    main()
