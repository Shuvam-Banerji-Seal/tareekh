"""Repair mis-decoded text and strip site branding from titles.

Two defects, both of which break exact matching in retrieval.

Encoding. 21,798 titles and 46,139 bodies, mostly The Tribune and the Times of
India, were stored as UTF-8 bytes decoded as Latin-1: "46.9Â°C",
"Shankarâ\\x80\\x99s", "â\\x80\\x98Silent Killerâ\\x80\\x99". A query for Shankar's
cannot match Shankarâ\\x80\\x99s. ftfy.fix_encoding reverses the mis-decoding and
nothing else: unlike ftfy.fix_text it does not straighten curly quotes or
normalise width, which would be a style change, not a repair. (Measured with
fix_text, the same corpus showed 228k "damaged" bodies; almost all were
typographic quotes.)

Dropped bytes. A second, lossier form of the same mistake left 46,222 usable
stories (41,332 of them the Times of India's, 65% of that outlet) with a bare
"â" where a curly quote, dash or rupee sign stood: "Whatâs", "donât",
"âIncredible Indiaâ", "â¹4 lakh". The UTF-8 bytes were decoded as Latin-1 and
the C1 control characters among them were then stripped, so ftfy has nothing
to reverse, and no raw pages were kept to re-decode. restore_dropped_bytes()
puts back what the surviving bytes determine (₹, €, …, •) and, for the
characters whose distinguishing byte was lost, the one the context requires:
an apostrophe inside a contraction or possessive, an en dash between numbers
or between spaces, an opening or closing double quote at a word boundary.
Whether a quotation used single or double marks cannot be recovered; double
is used, and provenance records that the restoration was by context. It runs
only on rows whose text carries the damage's signature (a contraction or a
currency sign broken this way), so that a genuine "â" (Château, grâce) in an
undamaged story is never touched, and it leaves a letter-â-letter sequence that
is not a contraction alone, which keeps "Château" intact in damaged rows too.

Branding. 76,156 titles carry the site or a desk path around the headline:
"... - The Times of India", "The Hindu : Cities / Bangalore : <headline>",
"rediff.com: <headline>". Left in, every Times of India title matches a query
for "Times of India". titles.headline_of strips the brand only when it is the
row's own outlet's brand, so an Economic Times headline beginning "Outlook:"
keeps its first word. A title that is nothing but branding ("The Hindu",
"The Hindu : National") is left as it is here; recovering its headline needs
the page, which is a network pass.

Each changed row records the previous title and the previous body's hash in
provenance. Bodies change, so compute_content_hashes.py and mark_duplicates.py
must run afterwards; the ECIR loop's clean-db step does both.
"""

import argparse
import collections
import datetime
import hashlib
import json
import logging
import os
import re
import sqlite3
import sys

import ftfy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from titles import headline_of, headline_from_body  # noqa: E402
from compute_content_hashes import compute_hash  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("repair_text")
RULE = "repair_text/4"
FIRST_LINE_OK = re.compile(r"telegraphindia\.com(?::\d+)?/1\d{6}/")

# "(?![A-Za-z])" rather than \b: in "‘Nakhlau’s’" both marks were lost, and the
# second "â" is a Unicode letter, so \b after the "s" would not match
DROPPED_SIGNATURE = re.compile(r"[A-Za-z]â(?:s|t|re|ve|m|ll|d)(?![A-Za-z])|â[¹¬](?=\s?\d)")
# in order: byte-determined first, then by context
DROPPED_RULES = [
    ("rupee", re.compile(r"â¹(?=\s?\d)"), "₹"),
    ("euro", re.compile(r"â¬(?=\s?\d)"), "€"),
    ("ellipsis", re.compile(r"â¦"), "…"),
    ("bullet", re.compile(r"â¢"), "•"),
    ("apostrophe", re.compile(r"(?<=[A-Za-z])â(?=(?:s|t|re|ve|m|ll|d)(?![A-Za-z]))"), "’"),
    ("range", re.compile(r"(?<=\d)â(?=\d|Rs|₹)"), "–"),
    ("dash", re.compile(r"(?<=\s)â(?=\s)"), "–"),
    ("open_quote", re.compile(r"(?:^|(?<=[\s(\[]))â(?=[\w‘“'\"])"), "“"),
    ("close_quote", re.compile(r"(?<=[\w.,?!;:%)\]’”])â(?=[\s.,;:?!)\]]|$)"), "”"),
]


def _close_or_possessive(m):
    # After an "s" the lost character may be a plural possessive ("PBKS’ fifth
    # loss") as well as a closing quote: it closes a quotation only if one was
    # opened earlier in the same paragraph and not yet closed.
    # Inside an open quotation, a later bare "â" before the next opening quote
    # is the closing one, so this one is the possessive ("“the farmers’
    # protest is over”").
    text, i = m.string, m.start()
    if text[i - 1] in "sS":
        para = text[text.rfind("\n", 0, i) + 1:i]
        if para.count("“") <= para.count("”"):
            return "’"
        end = text.find("\n", i)
        rest = text[i + 1:end if end >= 0 else len(text)]
        nxt_open = rest.find("“")
        later = rest[:nxt_open if nxt_open >= 0 else len(rest)]
        if text[i + 1:i + 2] == " " and "â" in later:
            return "’"
    return "”"


def restore_dropped_bytes(text, counts):
    for name, pat, rep in DROPPED_RULES:
        if name == "close_quote":
            new = pat.sub(_close_or_possessive, text)
            k = sum(1 for _ in pat.finditer(text))
            text = new
        else:
            text, k = pat.subn(rep, text)
        if k:
            counts[name] = counts.get(name, 0) + k
    return text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/news.db")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--show", type=int, default=0)
    ap.add_argument("--batch", type=int, default=5000)
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    run = "repair_text-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    now = datetime.datetime.now().isoformat(timespec="seconds")

    counts, examples, pending = collections.Counter(), collections.defaultdict(list), []

    def flush():
        if args.dry_run or not pending:
            pending.clear()
            return
        with conn:
            conn.executemany(
                "UPDATE articles SET title = ?, body_text = ?, content_hash = ? WHERE article_id = ?",
                [(t, b, compute_hash(b) if b else None, a) for a, t, b, _ in pending])
            conn.executemany(
                """INSERT OR REPLACE INTO provenance (article_id, source_url, source_type, crawl_id,
                   fetched_at, parser_version, notes) VALUES (?, ?, 'text_repair', ?, ?, ?, ?)""",
                [(a, f"text-repair:{run}", run, now, RULE, json.dumps(n)) for a, _, _, n in pending])
        pending.clear()

    rows = conn.execute(
        """SELECT a.article_id, o.slug, a.title, a.body_text, a.canonical_url FROM articles a
           JOIN outlets o USING(outlet_id) WHERE a.is_complete = 1""").fetchall()
    logger.info("scanning %d usable rows", len(rows))
    for aid, slug, title, body, url in rows:
        notes = {}
        new_title = title
        if title:
            fixed = ftfy.fix_encoding(title)
            if fixed != title:
                notes["title_encoding"] = True
                counts["title_encoding"] += 1
            head = headline_of(fixed, slug)
            if head and head != fixed.strip():
                # count a change of whitespace alone separately from branding
                key = ("title_whitespace" if " ".join(head.split()) == " ".join(fixed.split())
                       else "title_branding")
                notes[key] = True
                counts[key] += 1
                fixed = head
            new_title = fixed
        # A title that is only branding or a desk label: take the body's first
        # line, but only on The Telegraph's date-path archive, where the first
        # line was checked to be the headline. Tried corpus-wide it misfired on
        # about 3 in 8 samples: Outlook glues the desk to the headline
        # ("BusinessUS-India Deal ...") and one page gave "skip to content".
        if not headline_of(new_title, slug) and FIRST_LINE_OK.search(url or ""):
            from_body = headline_from_body(ftfy.fix_encoding(body or ""))
            if from_body:
                notes["title_first_line"] = True
                counts["title_first_line"] += 1
                new_title = from_body
        new_body = body
        if body:
            fixed_body = ftfy.fix_encoding(body)
            if fixed_body != body:
                notes["body_encoding"] = True
                counts["body_encoding"] += 1
                new_body = fixed_body
        if DROPPED_SIGNATURE.search((new_title or "") + "\n" + (new_body or "")):
            restored = {}
            if new_title:
                new_title = restore_dropped_bytes(new_title, restored)
            if new_body:
                new_body = restore_dropped_bytes(new_body, restored)
            if restored:
                notes["dropped_bytes_by_context"] = restored
                counts["dropped_bytes"] += 1
        if new_body != body:
            notes["old_body_sha256"] = hashlib.sha256(body.encode("utf-8", "replace")).hexdigest()
        if not notes:
            continue
        if new_title != title:
            notes["old_title"] = title
        counts["rows_changed"] += 1
        for k in ("title_encoding", "title_branding", "title_whitespace", "title_first_line", "body_encoding",
                  "dropped_bytes_by_context"):
            if notes.get(k) and len(examples[k]) < args.show:
                if k == "dropped_bytes_by_context":
                    m = re.search(r"\w*[’“”–₹]\w*", new_body or "")
                    examples[k].append((slug, None, (new_body or "")[max(0, m.start() - 30):m.end() + 30] if m else ""))
                else:
                    examples[k].append((slug, title if k != "body_encoding" else None, new_title))
        pending.append((aid, new_title, new_body, notes))
        if len(pending) >= args.batch:
            flush()
    flush()

    for k, v in counts.most_common():
        logger.info("  %-16s %7d", k, v)
    for k, ex in examples.items():
        logger.info("--- %s", k)
        for slug, old, new in ex:
            logger.info("   [%s] %r -> %r", slug, (old or "")[:70], (new or "")[:70])
    logger.info("%s: %d rows %s", run, counts["rows_changed"],
                "would change (dry run)" if args.dry_run else "changed")


if __name__ == "__main__":
    main()
