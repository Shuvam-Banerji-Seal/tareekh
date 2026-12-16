"""Normalise bylines into credited names plus a byline_type, and strip trailing
page stamps from bodies.

Bylines. The author field holds whatever each site's markup offered, joined
with ";". Measured on the usable corpus on 2 October 2026 (214,067 of 415,815
stories carry one):

  * CMS accounts appended to the real byline. 50,346 Indian Express stories end
    in "; Kumarshorav", including Reuters, AP, New York Times and Economist copy
    that no Express staffer wrote; 3,478 in "; Maneeshkarki", and so on for
    some 30 accounts. They are one-word concatenated names that never appear on
    their own and sit last in a multi-part byline, so they are found from the
    corpus's own statistics, not listed by hand.
  * Places and dates where a name should be: "PTI; New Delhi", "Press Trust;
    Dhubri", "DH Web Desk; Bengaluru; Jul", "PTI; Updated Jul". Places are taken
    from the corpus's datelines ("Bathinda, March 15", "NEW DELHI:", "Mumbai
    (PTI)"), not from a gazetteer.
  * Placeholders and labels: "Author name" (378), "Authors; Contributors",
    "Share", Countercurrents' category list ("In India", "In Human Rights; Kashmir").
  * Wire agencies in several spellings: "Press Trust", "Press Trust of India" and
    "PTI"; "Indo-Asian News Service" and "IANS"; "Associated Press" and "AP".
  * The outlet's own masthead or news service: "Hindustan Times" on HT, "The
    Quint" on The Quint, TNN, Express News Service.

Every part is classified as a person, a wire agency (or syndicated publication),
the outlet itself (house), an anonymous staff role or desk (desk), or dropped
with a reason. The credited author keeps persons, wires, houses and desks in
their original order, joined with "; ", with canonical wire names; the masthead
is dropped when anything else is credited. byline_type is the most specific
kind present: person > wire > house > desk > none. Names are never invented or
re-spelled: a part is kept verbatim or dropped, apart from wire canonicalisation,
a few house-service spellings (TIMES NEWS NETWORK -> TNN) and the removal of
"By" / "Find More Articles By" prefixes. Where one person appears twice ("Meher-Fatma;
Kumarshorav; Meher Fatma"), the spaced, mixed-case form is kept.

Stamps. Bodies end with the page's own timestamp line: "First Published: Aug 21,
2018 09:58 IST" (Hindustan Times, Firstpost), "Published - June 20, 2025 08:12
pm IST" (The Hindu), a bare "Published:" (The Quint). A final line is removed
only when it consists wholly of a publication cue and date/time tokens; lines
such as "Published by arrangement with ..." or "Updated: The article has been
updated with ..." are text and stay.

Run under the writer lock, then make clean-db (bodies change, so hashes and
duplicate election must be refreshed):

    flock data/.writer.lock .venv/bin/python pipeline/normalize_bylines.py --dry-run
"""

import argparse
import collections
import datetime
import hashlib
import json
import logging
import os
import random
import re
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from titles import BRANDS, OUTLET_BRANDS  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("normalize_bylines")
RULE = "normalize_bylines/1"
USABLE = "a.is_complete = 1 AND a.duplicate_of IS NULL"


def key(s):
    """Comparison key: lower case, letters and digits of any script only."""
    return re.sub(r"[\W_]+", "", (s or "").lower())


# ------------------------------------------------------------------ wire names
WIRE = {}
for canon, variants in {
    "PTI": ["PTI", "Press Trust", "Press Trust of India", "PTI Bhasha", "पीटीआई", "भाषा"],
    "IANS": ["IANS", "Indo-Asian News Service", "Indo Asian News Service", "आईएएनएस"],
    "ANI": ["ANI", "Asian News International", "एएनआई"],
    "UNI": ["UNI", "United News of India"],
    "Reuters": ["Reuters", "Thomson Reuters"],
    "AFP": ["AFP", "Agence France-Presse", "Agence France Presse"],
    "AP": ["AP", "Associated Press", "The Associated Press"],
    "Bloomberg": ["Bloomberg", "Bloomberg News"],
    "DPA": ["DPA", "Deutsche Presse-Agentur"],
    "Xinhua": ["Xinhua"],
    "Kyodo": ["Kyodo", "Kyodo News"],
    "Agencies": ["Agencies", "Agency"],
    "EFE": ["EFE"],
    # syndicated publications: copy bought in, not written by the outlet
    "The New York Times": ["New York Times", "The New York Times", "NYT"],
    "The Washington Post": ["Washington Post", "The Washington Post"],
    "Los Angeles Times": ["LA Times", "L A Times", "Los Angeles Times"],
    "LA Times-Washington Post": ["LA Times-Washington Post", "LA Times Washington Post"],
    "The Economist": ["The Economist", "Economist"],
    "The Wall Street Journal": ["WSJ", "Wall Street Journal", "The Wall Street Journal"],
    "Financial Times": ["Financial Times", "FT"],
    "The Guardian": ["The Guardian", "Guardian"],
    "Bollywood Hungama": ["BollywoodHungamaNewsNetwork", "Bollywood Hungama News Network",
                          "Bollywood Hungama"],
}.items():
    for v in variants:
        WIRE[key(v)] = canon

# the outlet's news services, in the spelling kept
HOUSE_CANON = {
    key("TIMES NEWS NETWORK"): "TNN", key("TNN"): "TNN",
    key("Expressnewsservice"): "Express News Service", key("ENS"): "Express News Service",
    key("DH News Service"): "DHNS", key("DHNS"): "DHNS",
}
HOUSE_RE = re.compile(r"(?i)\b(?:(?:news|features?)\s+service|news\s+network|bureau|staff|team|news|online)$"
                      r"|^(?:tnn|ens|dhns|team)\b")
# an outlet's own section account: "Quint Entertainment", "HT Business", "DH Web"
OUTLET_STEM = re.compile(r"(?i)^(?:the\s+)?(?:quint|ht|dh|express|et|toi|mint|news18|ndtv|scroll|wire|"
                         r"print|tribune|hindu|outlook|firstpost|india\s+today|deccan\s+herald)\b\s+\S")
HOUSE_DEVANAGARI = re.compile(r"(?:टीम|ऑनलाइन)$|^(?:द\s+)?क्विंट|^NDTV")
DESK_RE = re.compile(r"(?i)\b(?:desk|correspondents?|reporters?|staff\s+writers?|contributors?|"
                     r"web\s+team|special\s+correspondent|our\s+bureau)$")

PLACEHOLDER = {key(x) for x in [
    "Author name", "Authors", "Contributors", "Author", "Admin", "Administrator", "Guest",
    "Guest Author", "Share", "Sections", "Http", "Https", "Migrator", "Updated", "Unknown",
    "Anonymous", "Editor", "Tehelka Com", "Partner",
]}
MONTHS = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
          r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
DATE_FRAGMENT = re.compile(rf"(?i)^(?:updated\s+)?{MONTHS}\.?(?:\s+\d{{1,2}})?(?:,?\s+\d{{4}})?$")
PHOTO_CREDIT = re.compile(r"(?i)^(?:photos?|pics?|images?|videos?)\s+(?:by|courtesy)\b")
CATEGORY = re.compile(r"^In [A-Z]")             # Countercurrents: "In Human Rights; Kashmir"
# Economic Times stored its section strip and headline as the byline:
# "SECTIONS Davanagere fallout Shivakumar suspends MLC Jabbar" (2,281 stories)
SECTIONS_LABEL = re.compile(r"^SECTIONS\b")
# page widgets captured with the byline
WIDGET = re.compile(r"(?i)make us preferred source|^the (?:author|writer) has posted comments$|^©")
WIDGET_TAIL = re.compile(r"(?i)\s+(?:follow us|share font size)\b.*$")
# single-word section labels that follow a credit ("The Wire Staff; Politics")
SECTION_WORD = {key(x) for x in [
    "Politics", "Media", "World", "India", "Business", "Economy", "Opinion", "Sports", "Sport",
    "Science", "Health", "Culture", "Literature", "Philosophy", "Society", "Law", "Rights",
    "Environment", "Education", "Tech", "Technology", "Entertainment", "Lifestyle", "Video",
    "Videos", "Photos", "Analysis", "Books", "Film", "Films", "Cinema", "Art", "Arts", "History",
    "Religion", "Security", "Gender", "Caste", "Communalism", "Government", "External Affairs",
]}
# a person credited together with the house service in one part:
# "RASHMEE Z AHMED TIMES NEWS NETWORK", "Lalit K Jha Press Trust of India"
TRAIL_CREDIT = re.compile(r"(?i)^(.+?)\s+(times news network|tnn|express news service|press trust of india|"
                          r"press trust|indo-asian news service|ians|pti|ani|reuters)$")
PREFIX = re.compile(r"(?i)^(?:(?:find|read)\s+more\s+articles\s+by\s+|(?:written|reported|compiled|edited)\s+by\s+)?(?:by\s*:?\s+)*")
# trailing dateline debris after a byline: "India Today Web Desk Mumbai March 5"
TAIL_DATE = re.compile(rf"(?i)(?:[\s,]+(?:{MONTHS}\.?|\d{{1,4}}|(?:last\s+)?updated|ist))+$")
PARTICLES = {"de", "da", "das", "del", "der", "di", "du", "van", "von", "bin", "bint", "al", "el",
             "ul", "ud", "e", "la", "le", "dos"}
NAME_TOKEN = re.compile(r"^(?:[A-Z][\w.'’`-]*|[A-Z]\.(?:[A-Z]\.)*|[A-Z]{1,3})$")
HONORIFIC = re.compile(r"^(?:(?:maj|lt|col|brig|gen|air|vice|rear|adm|cdr|capt|prof|dr|justice|mr|mrs|ms|"
                       r"shri|smt|sri|retd|retired)\.?\s+)+", re.I)
STAFF_ID = re.compile(r"[\s_]+_?\d{4,}$")     # "Nivedita V 11037", "Sambasiva Rao M _11820"
STOPWORDS = {"and", "the", "of", "by", "for", "with", "in", "on", "to", "a", "an", "from", "at"}


def looks_like_name(p):
    """A person's name as bylines print it: one to five capitalised tokens, or
    initials, allowing particles and at most one lower-case slip in a short name;
    any non-Latin script counts (Devanagari bylines on The Quint, NDTV Hindi)."""
    if re.search(r"[\d:@/\\|()\[\]{}<>#=+*]", p):
        return False
    if re.search(r"[^\x00-ɏ\s.'’`-]", p):     # another script
        return bool(re.search(r"[^\x00-ɏ\s]{2,}", p))
    p = HONORIFIC.sub("", p)
    toks = p.split()
    if not 1 <= len(toks) <= 5 or len(re.sub(r"[^A-Za-z]", "", p)) < 3:
        return False
    # an all-lower-case name ("shatarupa ganguly"): two to four alphabetic words
    if p == p.lower() and 2 <= len(toks) <= 4 and all(t.isalpha() and t not in STOPWORDS for t in toks):
        return True
    slips = 0
    for t in toks:
        if NAME_TOKEN.match(t) or t.lower() in PARTICLES:
            continue
        slips += 1
    return slips == 0 or (slips == 1 and len(toks) <= 3 and NAME_TOKEN.match(toks[0]) is not None)


# ---------------------------------------------------------------- corpus stats
DATELINE_PLACE = [
    # "Bathinda, March 15" / "New Delhi, Jan 5"
    re.compile(rf"^\s*([A-Z][A-Za-z.'’-]+(?:\s+[A-Z][A-Za-z.'’-]+){{0,3}})\s*,\s*{MONTHS}\.?\s+\d{{1,2}}\b"),
    # "NEW DELHI: ..."
    re.compile(r"^\s*([A-Z][A-Z.'’-]+(?:\s+[A-Z][A-Z.'’-]+){0,3})\s*:\s"),
    # "Mumbai (PTI)" / "LONDON (Reuters) -"
    re.compile(r"^\s*([A-Z][A-Za-z.'’-]+(?:\s+[A-Z][A-Za-z.'’-]+){0,3})\s*\((?:PTI|IANS|Reuters|AP|AFP|ANI|UNI)\)"),
]
PLACE_STOP = {key(x) for x in [
    "Breaking", "Breaking News", "Watch", "Video", "Videos", "Photos", "Exclusive", "Update",
    "Updates", "Live", "Note", "Editor", "Editors Note", "Disclaimer", "Read", "Also Read",
    "Read More", "Q", "A", "The", "New", "Opinion", "Analysis", "Explained", "Review", "Interview",
    "Report", "Source", "Sources", "Ans", "Answer", "Question", "Fact Check", "Claim", "Verdict",
    "Fact", "Context", "Story", "Highlights", "Summary",
]}


def dateline_places(conn, min_count=3):
    counts = collections.Counter()
    for (head,) in conn.execute(f"SELECT substr(a.body_text, 1, 120) FROM articles a WHERE {USABLE}"):
        for pat in DATELINE_PLACE:
            m = pat.match(head or "")
            if m:
                counts[key(m.group(1))] += 1
                break
    for (t,) in conn.execute(f"SELECT a.title FROM articles a WHERE {USABLE} AND a.title GLOB '*, *'"):
        m = DATELINE_PLACE[0].match((t or "") + " ")
        if m and m.end() >= len(t.strip()) - 1:
            counts[key(m.group(1))] += 1
    places = {k for k, n in counts.items() if n >= min_count and k and k not in PLACE_STOP
              and k not in WIRE and len(k) >= 3}
    return places, counts


def cms_accounts(part_stats):
    """One-word concatenated names that are (almost) never a byline on their own
    and sit last in multi-part bylines: CMS accounts, not authors."""
    out = {}
    for p, st in part_stats.items():
        # "never alone" is proportional: one stray row credited to the account by
        # itself (a 2 October live capture) must not make it an author
        if (re.fullmatch(r"[A-Z][a-z]{5,}", p) and st["alone"] <= max(2, 0.01 * st["with"]) and st["with"] >= 5
                and st["last"] >= 0.9 * st["with"] and key(p) not in WIRE and key(p) not in PLACEHOLDER):
            out[p] = st["with"]
    return out


# ------------------------------------------------------------- classification
def brand_keys(conn):
    keys = set()
    for b in list(BRANDS) + [x for v in OUTLET_BRANDS.values() for x in v]:
        keys.add(key(b))
    for name, slug in conn.execute("SELECT name, slug FROM outlets"):
        for v in (name, re.sub(r"(?i)^the\s+", "", name or ""), slug):
            if v and len(key(v)) >= 3:
                keys.add(key(v))
    keys |= {key(x) for x in ["TOI-Online", "hindustantimes.com", "Livemint", "BOOM", "DNA",
                              "Sakshi", "Eenadu", "The Hindu Bureau", "Mint"]}
    return keys


def split_tail_place(p, places):
    """'HT Correspondent New Delhi' -> ('HT Correspondent', 'New Delhi')."""
    toks = p.split()
    for n in (3, 2, 1):
        if len(toks) > n and key(" ".join(toks[-n:])) in places:
            return " ".join(toks[:-n]), " ".join(toks[-n:])
    return p, None


def strip_tail(p, places):
    """Remove trailing dates and places: (head, removed_tail, strong) where
    strong means the tail held a date or a place of two or more words, which a
    surname never is."""
    head, removed, strong = p, [], False
    for _ in range(4):
        q = TAIL_DATE.sub("", head).rstrip(" ,")
        if q != head:
            removed.append(head[len(q):].strip(" ,"))
            strong, head = True, q
        if key(head) in places:
            # the whole remainder is a place ("New Delhi Updated Jun"): never
            # split it further into "New" and "Delhi"
            removed.append(head)
            return "", " ".join(reversed(removed)), True
        q, place = split_tail_place(head, places)
        if not place:
            break
        removed.append(place)
        strong = strong or len(place.split()) >= 2
        head = q.rstrip(" ,")
    return head, " ".join(reversed(removed)), strong


def classify(p, slug, ctx):
    """(kind, value) with kind person/wire/house/desk, or ('drop', reason)."""
    p = STAFF_ID.sub("", WIDGET_TAIL.sub("", PREFIX.sub("", re.sub(r"\s+", " ", p)))).strip(" ,;:-|–—")
    k = key(p)
    if not k:
        return "drop", "empty"
    if PHOTO_CREDIT.match(p):
        return "drop", "photo_credit"
    if SECTIONS_LABEL.match(p):
        return "drop", "sections_label"
    if WIDGET.search(p):
        return "drop", "widget_text"
    if re.search(r"(?i)https?\b|www\.|@", p):
        return "drop", "junk"
    if k in PLACEHOLDER:
        return "drop", "placeholder"
    if DATE_FRAGMENT.match(p):
        return "drop", "date_fragment"
    if p in ctx["cms"]:
        return "drop", "cms_account"
    if k in WIRE:
        return "wire", WIRE[k]
    if k in ctx["places"] and len(p.split()) <= 3:
        return "drop", "place"
    head, tail, strong = strip_tail(p, ctx["places"])
    if tail and not head:
        return "drop", "place"
    if tail and head:
        kh = key(head)
        institutional = (kh in WIRE or kh in HOUSE_CANON or kh in ctx["brands"] or DESK_RE.search(head)
                         or HOUSE_RE.search(head) or OUTLET_STEM.match(head))
        # a person's name is cut only on a strong tail ("Sudha Menon New Delhi"),
        # never on one word that might be a surname
        if institutional or (strong and looks_like_name(head)):
            p, k = head, kh
            ctx["tails"][tail] += 1
    if k in WIRE:
        return "wire", WIRE[k]
    if k in HOUSE_CANON:
        return "house", HOUSE_CANON[k]
    if k in ctx["brands"] or (slug == "economic_times" and k == "et"):
        return "masthead", p
    if HOUSE_DEVANAGARI.search(p):
        return "house", p
    if DESK_RE.search(p):
        return "desk", p
    if HOUSE_RE.search(p) and len(p.split()) <= 5:
        return "house", p
    if OUTLET_STEM.match(p) and len(p.split()) <= 4:
        return "desk", p
    if looks_like_name(p):
        return "person", p
    return "drop", "not_a_name"


SUB_SEP = re.compile(r"\s+&\s+|\s+and\s+|\s*/\s*|\s*,\s*")


def normalise(author, slug, ctx, body_head=""):
    """(new_author or None, byline_type, dropped[(part, reason)]).

    body_head (the first 400 characters of the story) is evidence for one
    case: a single word after a wire or desk credit ("Press Trust; Dhubri") is
    the dateline place when the story's own dateline names it ("Dhubri, Apr 29")."""
    if not author or not author.strip():
        return None, "none", []
    parts = [p for p in author.split(";") if p.strip()]
    if parts and CATEGORY.match(parts[0].strip()) and len(parts[0].split()) <= 5:
        return None, "none", [(p.strip(), "category_label") for p in parts]
    # the whole field is the section strip and a headline, which may itself
    # contain ";" ("SECTIONS Indian fruit; Vegetable Exporters A Worried Lot")
    if SECTIONS_LABEL.match(author.strip()):
        return None, "none", [(author.strip(), "sections_label")]
    pieces = []
    for p in parts:
        m = TRAIL_CREDIT.match(p.strip())
        if m and looks_like_name(m.group(1)) and len(m.group(1).split()) >= 2:
            pieces.extend([m.group(1), m.group(2)])
            continue
        subs = [s for s in SUB_SEP.split(p) if s.strip()]
        if len(subs) > 1 and all(classify(s, slug, ctx)[0] in ("person", "wire") for s in subs):
            pieces.extend(subs)
        else:
            pieces.append(p)
    kept, dropped = [], []
    for p in pieces:
        # "Shekhar Gupta | Cut The Clutter": a show or column name after the byline
        p = p.split(" | ")[0]
        kind, val = classify(p, slug, ctx)
        # "Press Trust; Dhubri": one word after a wire or desk credit is the
        # dateline place if any dateline names it, however rarely
        single = kind == "person" and len(val.split()) == 1 and bool(kept)
        after_credit = single and kept[-1][0] != "person"
        in_dateline = single and re.search(rf"(?i)\b{re.escape(val)}\b\s*[,(:–—-]", body_head or "")
        if after_credit and key(val) in SECTION_WORD:
            kind, val = "drop", "section_label"
        elif in_dateline or (after_credit and ctx["place_counts"].get(key(val), 0) >= 1):
            kind, val = "drop", "place_after_credit" if after_credit else "place_in_dateline"
        elif after_credit:
            ctx.setdefault("after_credit", collections.Counter())[(val, slug)] += 1
        if kind == "drop":
            dropped.append((p.strip(), val))
        else:
            kept.append((kind, val))
    # one person written twice ("Meher-Fatma" and "Meher Fatma"): keep the spaced,
    # properly capitalised form, at the position of its first appearance
    best = {}
    for kind, val in kept:
        k = key(val)
        score = (" " in val, val != val.upper(), "-" not in val,
                 sum(t[:1].isupper() for t in val.split()))
        if k not in best or score > best[k][0]:
            best[k] = (score, val)
    seen, out = set(), []
    for kind, val in kept:
        k = key(val)
        if k in seen:
            continue
        seen.add(k)
        out.append((kind, best[k][1]))
    if any(kind != "masthead" for kind, _ in out):
        dropped += [(v, "masthead_redundant") for kind, v in out if kind == "masthead"]
        out = [(kind, v) for kind, v in out if kind != "masthead"]
    kinds = {("house" if kind == "masthead" else kind) for kind, _ in out}
    btype = next((t for t in ("person", "wire", "house", "desk") if t in kinds), "none")
    return ("; ".join(v for _, v in out) or None), btype, dropped


# --------------------------------------------------------------------- stamps
CUE = r"(?:first\s+published|last\s+updated|last\s+modified|published|updated|posted)(?:\s+(?:on|at))?"
DT_TOKEN = (r"(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*|" + MONTHS + r"|\d{1,4}(?:[:.]\d{2})?|"
            r"at|am|pm|a\.m\.|p\.m\.|ist|gmt|utc|hrs?)")
STAMP_LINE = re.compile(rf"(?i)^\s*{CUE}\s*[:\-–—]?\s*(?:(?:{CUE}|{DT_TOKEN})\.?[\s,:\-–—|]*)*$")


def strip_stamps(body):
    """(new_body, removed_lines): removes up to three final lines that are
    wholly a publication timestamp or a bare publication label."""
    removed = []
    text = (body or "").rstrip()
    for _ in range(3):
        head, sep, last = text.rpartition("\n")
        line = last.strip()
        if not sep or not line or len(line) > 100 or not STAMP_LINE.match(line):
            break
        if not (re.search(r"\d", line) or re.fullmatch(rf"(?i){CUE}\s*[:\-–—]?", line)):
            break
        removed.append(line)
        text = head.rstrip()
    return (text if removed else body), removed


# ----------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/news.db")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--show", type=int, default=40)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    if args.dry_run:
        conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    else:
        conn = sqlite3.connect(args.db, timeout=600)
        conn.execute("PRAGMA busy_timeout=600000")
    run = "normalize_bylines-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    now = datetime.datetime.now().isoformat(timespec="seconds")

    logger.info("building the place list from datelines")
    places, place_counts = dateline_places(conn)
    logger.info("  %d places seen at least 3 times", len(places))

    # writes cover every row with an author; statistics cover the usable corpus
    rows = conn.execute(
        """SELECT a.article_id, o.slug, a.author, a.body_text, a.is_complete = 1 AND a.duplicate_of IS NULL
           FROM articles a JOIN outlets o USING(outlet_id)""").fetchall()
    part_stats = collections.defaultdict(lambda: {"alone": 0, "with": 0, "last": 0})
    for _, _, author, _, usable in rows:
        if not author or not usable:
            continue
        parts = [p.strip() for p in author.split(";") if p.strip()]
        if CATEGORY.match(parts[0]) if parts else True:
            continue
        for i, p in enumerate(parts):
            if DATE_FRAGMENT.match(p):
                continue
            st = part_stats[p]
            if len(parts) == 1:
                st["alone"] += 1
            else:
                st["with"] += 1
                if i == len(parts) - 1:
                    st["last"] += 1
    cms = cms_accounts(part_stats)
    logger.info("  %d CMS accounts, %d byline parts", len(cms), sum(cms.values()))
    ctx = {"places": places, "place_counts": place_counts, "cms": cms, "brands": brand_keys(conn),
           "tails": collections.Counter()}

    before_type = collections.defaultdict(collections.Counter)
    after_type = collections.defaultdict(collections.Counter)
    drop_reason, dropped_parts = collections.Counter(), collections.Counter()
    changed_examples, stamp_examples = [], collections.defaultdict(list)
    stamp_counts, stamp_lines = collections.Counter(), collections.Counter()
    author_updates, type_updates, body_updates = [], [], []
    words_lost = collections.Counter()
    n_author_changed = 0

    for aid, slug, author, body, usable in rows:
        new_author, btype, dropped = normalise(author, slug, ctx, (body or "")[:400])
        if usable:
            before_type[slug]["has_author" if author and author.strip() else "none"] += 1
            after_type[slug][btype] += 1
            for p, why in dropped:
                drop_reason[why] += 1
                dropped_parts[(why, p, slug)] += 1
        type_updates.append((btype, aid))
        if (new_author or None) != (author.strip() if author and author.strip() else None):
            if usable:
                n_author_changed += 1
                changed_examples.append((slug, author, new_author, btype, dropped))
            author_updates.append((aid, author, new_author, btype, dropped))
        new_body, removed = strip_stamps(body)
        if removed:
            if usable:
                stamp_counts[slug] += 1
                for line in removed:
                    stamp_lines[re.sub(r"\d+", "9", line)[:48]] += 1
                if len(stamp_examples[slug]) < 3:
                    stamp_examples[slug].append((removed, new_body[-70:]))
                words_lost[len(body.split()) - len(new_body.split())] += 1
            body_updates.append((aid, body, new_body, removed))

    # ------------------------------------------------------------------ report
    total = sum(sum(c.values()) for c in after_type.values())
    agg = collections.Counter()
    for c in after_type.values():
        agg.update(c)
    logger.info("usable stories: %d; byline_type after: %s", total, dict(agg.most_common()))
    logger.info("usable bylines changed: %d; parts dropped by reason: %s",
                n_author_changed, dict(drop_reason.most_common()))
    logger.info("per outlet (top 25 by stories with an author): before has_author -> after types")
    for slug, c in sorted(before_type.items(), key=lambda kv: -kv[1]["has_author"])[:25]:
        a = after_type[slug]
        logger.info("  %-22s authored %6d/%6d -> person %6d wire %6d house %6d desk %6d none %6d",
                    slug, c["has_author"], sum(c.values()), a["person"], a["wire"], a["house"],
                    a["desk"], a["none"])
    logger.info("CMS accounts dropped (part: bylines): %s",
                ", ".join(f"{p}:{n}" for p, n in sorted(cms.items(), key=lambda kv: -kv[1])))
    logger.info("one-word names kept after a wire/desk credit (review: places?): %s",
                "; ".join(f"{p!r}@{s}x{n}" for (p, s), n in ctx.get("after_credit", collections.Counter()).most_common(30)))
    logger.info("trailing dates/places cut from kept parts (tail: times): %s",
                "; ".join(f"{t!r}x{n}" for t, n in ctx["tails"].most_common(25)))
    for why in ("place", "place_after_credit", "place_in_dateline", "section_label", "sections_label", "widget_text", "not_a_name", "placeholder", "date_fragment", "photo_credit", "junk",
                "category_label", "masthead_redundant", "empty"):
        top = [(p, s, n) for (w, p, s), n in dropped_parts.most_common() if w == why][:15]
        if top:
            logger.info("dropped as %s: %s", why, "; ".join(f"{p!r}@{s}x{n}" for p, s, n in top))
    rng = random.Random(args.seed)
    logger.info("--- %d random changed bylines", args.show)
    for slug, old, new, btype, dropped in rng.sample(changed_examples, min(args.show, len(changed_examples))):
        logger.info("  [%s] %r -> %r (%s) dropped=%s", slug, old, new, btype,
                    [f"{p}:{w}" for p, w in dropped])
    # any dropped part that reads as a person's name deserves a look
    namey = collections.Counter()
    for (why, p, s), n in dropped_parts.items():
        if why in ("place", "cms_account") and looks_like_name(p) and len(p.split()) >= 2:
            namey[(why, p, s)] += n
    logger.info("--- dropped parts that look like two-word names (review): %s",
                "; ".join(f"{p!r}@{s}:{w}x{n}" for (w, p, s), n in namey.most_common(30)))
    logger.info("stamps: %d usable bodies, by outlet %s", sum(stamp_counts.values()),
                dict(stamp_counts.most_common()))
    logger.info("stamp line shapes: %s", stamp_lines.most_common(15))
    logger.info("words removed per stripped body: %s", sorted(words_lost.items()))
    for slug, ex in stamp_examples.items():
        for removed, tail in ex[:2]:
            logger.info("  [%s] removed %r; body now ends %r", slug, removed, tail)

    if args.dry_run:
        logger.info("dry run: %d author updates, %d stamp strips, %d byline_type values not written",
                    len(author_updates), len(body_updates), len(type_updates))
        return

    # ------------------------------------------------------------------- write
    from compute_content_hashes import compute_hash  # noqa: E402
    cols = {r[1] for r in conn.execute("PRAGMA table_info(articles)")}
    with conn:
        if "byline_type" not in cols:
            conn.execute("ALTER TABLE articles ADD COLUMN byline_type TEXT")
        conn.executemany("UPDATE articles SET byline_type = ? WHERE article_id = ?", type_updates)
        conn.executemany("UPDATE articles SET author = ? WHERE article_id = ?",
                         [(new, aid) for aid, _, new, _, _ in author_updates])
        conn.executemany(
            """INSERT OR REPLACE INTO provenance (article_id, source_url, source_type, crawl_id,
               fetched_at, parser_version, notes) VALUES (?, ?, 'byline_normalisation', ?, ?, ?, ?)""",
            [(aid, f"byline-norm:{run}", run, now, RULE,
              json.dumps({"field": "author", "old": old, "new": new, "byline_type": bt,
                          "dropped": [[p, w] for p, w in dropped]}, ensure_ascii=False))
             for aid, old, new, bt, dropped in author_updates])
        conn.executemany("UPDATE articles SET body_text = ?, content_hash = ? WHERE article_id = ?",
                         [(new, compute_hash(new), aid) for aid, _, new, _ in body_updates])
        conn.executemany(
            """INSERT OR REPLACE INTO provenance (article_id, source_url, source_type, crawl_id,
               fetched_at, parser_version, notes) VALUES (?, ?, 'stamp_strip', ?, ?, ?, ?)""",
            [(aid, f"stamp-strip:{run}", run, now, RULE,
              json.dumps({"field": "body_text", "removed": removed,
                          "old_body_sha256": hashlib.sha256(old.encode("utf-8", "replace")).hexdigest()},
                         ensure_ascii=False))
             for aid, old, _, removed in body_updates])
    logger.info("%s: wrote %d bylines, %d stamp strips, byline_type on %d rows; run make clean-db next",
                run, len(author_updates), len(body_updates), len(type_updates))


if __name__ == "__main__":
    main()
