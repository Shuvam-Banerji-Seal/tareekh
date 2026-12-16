"""Repair three small text defects that survived repair_text.py.

Entity residue. On 30 October 2026, 89 titles and 1,091 bodies carried an HTML
entity whose ampersand was stripped, or one escaped many times over: "Case of quot;negligencequot;
filed against Delhi hospital", "&amp;amp;amp;quot". A query for "negligence"
does not match negligencequot. The residue is replaced by the character it
names. The ampersand-less form is read only for entities no English word ends
in (quot;, #39;, rsquo; and the like); "amp;" without its ampersand is left,
since camp; and stamp; are words.

Markup. 836 bodies, most of them Deccan Herald's, still held the page's
paragraph markup ("<p>For many people ...</p>"), so a query for a term at the
start of a paragraph meets "<p>For". Tags are removed, a closing paragraph or a
line break becomes a line break, and entities are decoded.

Lost drop capitals. The Times of India's archive pages set the first letter of
the dateline as a drop capital in its own element, and the earlier crawls kept
the rest: "EW DELHI: As the US campaign ...", "YSORE: ...". A body that opens
with such a dateline gets its letter back when exactly one dateline city in the
same outlets' bodies ends with what is left (NEW DELHI for EW DELHI) and that
city opens at least DROPCAP_RATIO times as many bodies; otherwise the body is
left as it is. 710 bodies got their letter back, from 83 such forms.

Lost characters. Three U+FFFD stand for one three-byte character (a curly
quote or a dash) lost at decoding: "Beijing\ufffd\ufffd\ufffds stance". Where the
context leaves one reading, the character is restored: an apostrophe inside a
word (before s, t, ll, re, ve, d, m), an en dash between spaces. Opening and
closing quotes are ambiguous (single or double) and are left.

Each changed row records the previous title or the previous body's hash in
provenance. Bodies change, so compute_content_hashes.py and mark_duplicates.py
run afterwards; part of `make clean-db`, before both. Run it under the writer
lock, and --dry-run first.
"""

import argparse
import collections
import datetime
import hashlib
import html
import json
import logging
import re
import sqlite3

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("repair_residue")
RULE = "repair_residue/1"
DROPCAP_RATIO = 5

ESCAPED = re.compile(r"&(?:amp;)+(?=(?:amp|quot|#0?39|lt|gt|nbsp|[lr]squo|[lr]dquo|[nm]dash|hellip);)")
ENTITY = re.compile(r"&(quot|amp|#0?39|lt|gt|nbsp|[lr]squo|[lr]dquo|[nm]dash|hellip);")
BARE = re.compile(r"(?<!&)(quot|#0?39|nbsp|[lr]squo|[lr]dquo|[nm]dash|hellip);")
DATELINE_HEAD = re.compile(r"^([A-Z][A-Z .]{1,25}?):\s")


# Three U+FFFD for one character: a three-byte UTF-8 sequence (a curly quote or
# a dash) lost at decoding (5,107 bodies on 31 October 2026, mostly The
# Economic Times and The Times of India: "Beijing\ufffd\ufffd\ufffds stance"). Restored
# only where the context leaves one reading: an apostrophe inside a word, a
# dash between spaces; the rest is left as it is.
LOST_APOSTROPHE = re.compile(r"(?<=[A-Za-z])\ufffd{3}(?=(?:s|t|ll|re|ve|d|m)\b)")
LOST_DASH = re.compile(r"(?<= )\ufffd{3}(?= )")
MARKUP = re.compile(r"</?(?:p|br|div|span|em|strong|b|i|a|h[1-6]|ul|ol|li|blockquote)\b[^>]*>", re.I)
BLOCK_END = re.compile(r"</(?:p|div|h[1-6]|li|blockquote)>|<br\s*/?>", re.I)


def unescape(entity):
    return " " if entity in ("&nbsp;",) else html.unescape(entity)


def fix_entities(text):
    if not text or ";" not in text:
        return text
    out = ESCAPED.sub("&", text)
    out = ENTITY.sub(lambda m: unescape(m.group(0)), out)
    return BARE.sub(lambda m: unescape("&" + m.group(0)), out)


def lost_chars(text):
    if not text or "\ufffd" not in text:
        return text
    return LOST_DASH.sub("\u2013", LOST_APOSTROPHE.sub("\u2019", text))


def strip_markup(text):
    if not text or not re.search(r"</?p\b[^>]*>|<br\s*/?>", text, re.I):
        return text
    out = BLOCK_END.sub("\n", text)
    out = MARKUP.sub("", out)
    out = fix_entities(out)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", out)).strip()


def dropcap_table(conn, outlets):
    marks = ",".join("?" * len(outlets))
    heads = collections.Counter()
    for (head,) in conn.execute(f"""SELECT substr(body_text, 1, 40) FROM articles WHERE is_complete = 1
                                    AND outlet_id IN ({marks})""", outlets):
        m = DATELINE_HEAD.match(head or "")
        if m:
            heads[m.group(1).strip()] += 1
    table = {}
    for cut, n in heads.items():
        full = [c for c, k in heads.items() if c[1:] == cut and k >= DROPCAP_RATIO * n]
        if len(cut) >= 3 and len(full) == 1:
            table[cut] = full[0]
    return table


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/news.db")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--show", type=int, default=0)
    args = ap.parse_args()
    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA busy_timeout=600000")
    toi = [o for (o,) in conn.execute(
        "SELECT outlet_id FROM outlets WHERE name IN ('The Times of India', 'Economic Times')")]
    table = dropcap_table(conn, toi)
    logger.info("drop-capital datelines: %d forms, e.g. %s", len(table), list(table.items())[:6])

    changes, outcome = [], collections.Counter()
    for aid, outlet, title, body in conn.execute(
            """SELECT article_id, outlet_id, title, body_text FROM articles WHERE is_complete = 1 AND
               (title LIKE '%;%' OR body_text LIKE '%quot;%' OR body_text LIKE '%39;%' OR body_text LIKE '%squo;%'
                OR body_text LIKE '%dquo;%' OR body_text LIKE '%dash;%' OR body_text LIKE '%nbsp;%'
                OR body_text LIKE '%amp;%' OR body_text LIKE '%hellip;%' OR body_text LIKE '%</p>%'
                OR body_text LIKE '%<p %' OR body_text LIKE '%<br%' OR instr(body_text, char(65533)) > 0
                OR substr(body_text, 1, 30) LIKE '%:%')"""):
        new_title, why = fix_entities(title), []
        if new_title != title:
            why.append("title_entity")
        new_body = strip_markup(body)
        if new_body != body:
            why.append("body_markup")
        elif fix_entities(body) != body:
            new_body = fix_entities(body)
            why.append("body_entity")
        if lost_chars(new_body) != new_body:
            new_body = lost_chars(new_body)
            why.append("lost_char")
        if outlet in toi and new_body:
            m = DATELINE_HEAD.match(new_body)
            if m and m.group(1).strip() in table:
                cut = m.group(1).strip()
                new_body = table[cut] + new_body[len(cut):]
                why.append("dropcap")
        for w in why:
            outcome[w] += 1
        if why:
            changes.append((aid, title, new_title, body, new_body, why))
    for k, v in sorted(outcome.items()):
        logger.info("  %-14s %7d", k, v)
    for aid, t, nt, b, nb, why in changes[:args.show]:
        logger.info("  [%d] %s | %r -> %r | %r -> %r", aid, why, (t or "")[:60], (nt or "")[:60],
                    (b or "")[:40], (nb or "")[:40])
    if args.dry_run:
        logger.info("dry run: %d rows not written", len(changes))
        return
    run = "repair_residue-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    now = datetime.datetime.now().isoformat(timespec="seconds")
    with conn:
        for aid, t, nt, b, nb, why in changes:
            conn.execute("UPDATE articles SET title = ?, body_text = ? WHERE article_id = ?", (nt, nb, aid))
            notes = {"rule": why}
            if nt != t:
                notes["old_title"] = t
            if nb != b:
                notes["old_body_sha1"] = hashlib.sha1((b or "").encode()).hexdigest()
            conn.execute(
                """INSERT OR REPLACE INTO provenance
                   (article_id, source_url, source_type, crawl_id, fetched_at, parser_version, notes)
                   VALUES (?, ?, 'text_repair', ?, ?, ?, ?)""",
                (aid, f"text-repair:{run}", run, now, RULE, json.dumps(notes, ensure_ascii=False)))
    logger.info("wrote %d rows (run %s)", len(changes), run)


if __name__ == "__main__":
    main()
