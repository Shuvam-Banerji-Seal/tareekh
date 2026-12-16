"""Remove the author profile that two outlets' pages append to a story's text.

The Indian Express and the Hindustan Times print, under a story, its author's
profile: the Express's ends in a "Read More" link (and since 2025 runs to
several paragraphs), the Hindustan Times's follows a "- ABOUT THE AUTHOR"
marker. Trafilatura kept them as the story's last paragraphs, so a profile's
words (one names "the devastating 2018 floods") read as the story's. Found by
the sixteenth review (1 November 2026).

Version 1 (1 November) cut the "Read More" teaser and every trailing paragraph
that also closed three or more other such stories. The seventeenth review
showed that this also cut story text that recurs (railway route sections,
quoted lines, bank-holiday notes), agency credit lines ("(With PTI inputs)"),
and other outlets' navigation and disclaimers, and missed the Hindustan Times
profiles that do not end in "Read More". `--restore-from` puts back, from a
copy of the database taken before version 1, the body each version-1 change
logged by its SHA-256 (it refuses a row whose copy does not match the hash).

Version 2, on The Indian Express and the Hindustan Times only:
  1. from a paragraph that begins "- ABOUT THE AUTHOR" (or holds it), to the
     end, is the profile;
  2. a last paragraph that ends in "Read More" is the profile's teaser; the
     profile begins, among the paragraphs before it (at most PROFILE_SPAN), at
     the first that opens with an author's first name (the first word of a name
     in the byline: "Pavneet Singh Chadha is the Goa Correspondent ..."), and
     runs to the end; if none does, only the teaser is cut (a byline word
     anywhere in a paragraph is not enough: "Singh" or "Krishna" is in stories);
  3. an agency credit line ("With PTI inputs") is never cut, and nothing is
     cut past one, nor more than three quarters of the text;
  4. the rules repeat until the text no longer changes, so a second run finds
     nothing to do.
Version 3 (2 November), after the eighteenth review found version 2 had cut story
text in 15 stories: a desk byline ("Express Global Desk") names no one, so it
anchors nothing; a profile must open with the author's first name followed, in
its first sentence, by a verb a profile uses ("is", "has", "covers", ...), which
a reporter's signed tweet ("Name (@handle) May 9") does not; and a page with
three or more "Read More" lines is a digest of teasers, not a story with a
profile, so rule 2 leaves it alone. Version 2's changes were undone first, from
the same copy, as version 1's had been.
Each change gets its own provenance record (text_repair, rule author_profile,
version VERSION) with the old body's SHA-256 and the first and last 200
characters of what was cut; word counts follow.
Run before compute_content_hashes.py and mark_duplicates.py (make clean-db).
Rows are never deleted. Writers take flock data/.writer.lock.

Usage: python3 pipeline/repair_author_profile.py [--db data/news.db] [--dry-run]
       python3 pipeline/repair_author_profile.py --restore-from <copy of the db before version 1> [--restore-version N]
"""

import argparse
import datetime
import hashlib
import json
import logging
import re
import sqlite3

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("repair_author_profile")

OUTLETS = ("indian_express", "hindustan_times")
READ_MORE = re.compile(r"Read More\s*$")
ABOUT = re.compile(r"-?\s*ABOUT THE AUTHOR")
CREDIT = re.compile(r"^\W*(with\b.{0,40}\binputs?\b|inputs? from\b|\(?\s*(PTI|ANI|IANS|Reuters|AP|AFP|agencies)\s*\)?\W*$)", re.I)
NAME_WORD = re.compile(r"[A-Za-z][A-Za-z'.-]{2,}")
STOP_NAMES = {"the", "and", "with", "express", "news", "desk", "bureau", "staff", "correspondent", "team",
              "indian", "hindustan", "times", "agencies", "edited", "written", "by", "our", "online", "web"}
DESK = re.compile(r"\b(desk|bureau|team|staff|network|service|agencies|online|web|digital|newsroom)\b", re.I)
BIO_VERB = r"(is|was|has|have|covers|covered|writes|reports|joined|works|leads|heads|serves|specialises|specializes)"
DIGEST_TEASERS = 3
PROFILE_SPAN, MAX_CUT = 20, 0.75
VERSION = 3


def first_names(author):
    """The first word of each name in a byline ("Lalmani Verma; Krishna Vamsi")."""
    out = set()
    for a in re.split(r";|,|\band\b|&", author or ""):
        if DESK.search(a):
            continue                                # a desk names no one
        ws = [w for w in NAME_WORD.findall(a) if w.lower() not in STOP_NAMES]
        if ws:
            out.add(ws[0])
    return out


def cut_once(lines, names):
    """One pass of the rules over a body's lines; returns the kept lines (or the same list)."""
    k = len(lines)
    while k and not lines[k - 1].strip():
        k -= 1
    if not k:
        return lines
    # rule 1: the Hindustan Times's "ABOUT THE AUTHOR" block
    for i in range(k - 1, max(-1, k - 1 - 3 * PROFILE_SPAN), -1):
        m = ABOUT.search(lines[i])
        if m and not any(CREDIT.search(x) for x in lines[i:k]):
            head = lines[i][:m.start()].rstrip()
            return lines[:i] + ([head] if head else [])
    # rule 2: the "Read More" teaser and the profile that names the author
    if not READ_MORE.search(lines[k - 1]):
        return lines
    if sum(1 for x in lines[:k] if READ_MORE.search(x)) >= DIGEST_TEASERS:
        return lines                                # a digest of teasers
    start = k - 1
    for i in range(k - 2, max(-1, k - 2 - PROFILE_SPAN), -1):
        if CREDIT.search(lines[i]):
            break
        if any(re.match(rf"\s*{re.escape(n)}\b.{{0,80}}?\b{BIO_VERB}\b", lines[i]) for n in names):
            start = i
    return lines[:start]


def cut(body, author):
    """The body without its appended profile, and the paragraphs cut."""
    names = first_names(author)
    lines = (body or "").rstrip().split("\n")
    total = len(body or "")
    while True:
        new = cut_once(lines, names)
        if new == lines:
            break
        kept = "\n".join(new).rstrip()
        if total and (total - len(kept)) / total > MAX_CUT:
            break                                   # rule 3: never more than MAX_CUT
        lines = new
    kept = "\n".join(lines).rstrip()
    if kept == (body or "").rstrip():
        return body, []
    gone = (body or "").rstrip()[len(kept):]
    return kept, [p.strip() for p in gone.split("\n") if p.strip()]


def restore(conn, backup, version, dry_run):
    conn.execute("ATTACH DATABASE ? AS bak", (f"file:{backup}?mode=ro",))
    rows = conn.execute("""SELECT pv.article_id, json_extract(pv.notes, '$.old_body_sha256'), b.body_text
                           FROM provenance pv JOIN bak.articles b USING(article_id)
                           WHERE pv.parser_version = ?""", (f"repair_author_profile/{version}",)).fetchall()
    good = [(a, h, b) for a, h, b in rows if hashlib.sha256((b or "").encode()).hexdigest() == h]
    logger.info("version-%d changes %d; copies matching the logged hash %d", version, len(rows), len(good))
    if len(good) != len(rows):
        raise SystemExit("some copies do not match their logged hash: nothing restored")
    if dry_run:
        logger.info("dry run: nothing written")
        return
    at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    with conn:
        for aid, h, b in good:
            cur = conn.execute("SELECT body_text FROM articles WHERE article_id = ?", (aid,)).fetchone()[0]
            conn.execute("UPDATE articles SET body_text = ?, word_count = ? WHERE article_id = ?", (b, len(b.split()), aid))
            conn.execute(
                """INSERT OR IGNORE INTO provenance (article_id, source_url, source_type, crawl_id, fetched_at, parser_version, notes)
                   VALUES (?, ?, 'text_repair_revert', 'repair_author_profile', ?, 'repair_author_profile/revert', ?)""",
                (aid, f"text-repair:author_profile:revert{'' if version == 1 else version}:{aid}", at,
                 json.dumps({"restored_sha256": h, "replaced_sha256": hashlib.sha256((cur or "").encode()).hexdigest(),
                             "undoes_version": version,
                             "reason": {1: "version 1 also cut story text, credit lines and other outlets' tails",
                                        2: "version 2 also cut story text under desk bylines, signed tweets and digests"}
                             .get(version, "superseded")})))
    logger.info("restored %d bodies", len(good))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/news.db")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--restore-from", help="a copy of the database taken before version 1")
    ap.add_argument("--restore-version", type=int, default=1, help="the version whose changes to undo")
    args = ap.parse_args()
    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    if args.restore_from:
        restore(conn, args.restore_from, args.restore_version, args.dry_run)
        return
    q = ",".join("?" * len(OUTLETS))
    rows = conn.execute(f"""SELECT a.article_id, a.body_text, a.author FROM articles a JOIN outlets o USING(outlet_id)
                            WHERE a.is_complete = 1 AND o.slug IN ({q})
                              AND (rtrim(a.body_text) LIKE '%Read More' OR a.body_text LIKE '%ABOUT THE AUTHOR%')""",
                        OUTLETS).fetchall()
    changes = []
    for aid, b, au in rows:
        new, gone = cut(b or "", au)
        if gone and new.strip():
            changes.append((aid, b, new, gone))
    logger.info("%d candidate rows; %d to repair, %d paragraphs cut", len(rows), len(changes),
                sum(len(g) for *_, g in changes))
    for aid, b, new, gone in changes[:5]:
        logger.info("  %d: cut %d paragraphs from %r", aid, len(gone), gone[0][:70])
    if args.dry_run:
        logger.info("dry run: nothing written")
        return
    at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    with conn:
        for aid, b, new, gone in changes:
            old = hashlib.sha256((b or "").encode()).hexdigest()
            conn.execute("UPDATE articles SET body_text = ?, word_count = ? WHERE article_id = ?",
                         (new, len(new.split()), aid))
            conn.execute(
                """INSERT INTO provenance (article_id, source_url, source_type, crawl_id, fetched_at, parser_version, notes)
                   VALUES (?, ?, 'text_repair', 'repair_author_profile', ?, ?, ?)""",
                (aid, f"text-repair:author_profile:v{VERSION}:{aid}:{old[:16]}", at, f"repair_author_profile/{VERSION}",
                 json.dumps({"rule": ["author_profile"], "old_body_sha256": old,
                             "cut_paragraphs": len(gone), "cut_chars": len(b or "") - len(new),
                             "cut_start": gone[0][:200], "cut_end": gone[-1][-200:]}, ensure_ascii=False)))
    logger.info("repaired %d rows", len(changes))


if __name__ == "__main__":
    main()
