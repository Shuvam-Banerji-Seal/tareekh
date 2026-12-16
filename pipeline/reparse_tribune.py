"""Re-parse The Tribune's 2000-2005 archive pages into the stories they print.

67,089 Tribune rows (7,556 source pages, 2000-2005) came from an old scraper
that took a whole section page (nation.htm, punjab.htm, edit.htm ...) and cut
it into stories by text heuristics, inventing a URL fragment for each
("punjab.htm#Bathinda, March 15", "sports.htm#Ganguly twisted Chappells s").
It removed tags without spacing and dropped line breaks, so on 2 October 2026:

  * titles were glued where the page's anchor wrapped the first word:
    "Lawhas prevailed: Congress", "SPmembers stage walkout in LS"
    (the HTML is "<a name="15">Law</a> has prevailed");
  * datelines ran into the text: "Puri (Orissa), March 15Swami ...";
  * some titles were a dateline, a byline or a body fragment
    ("Bathinda, March 15", "M.S.Unnikrishnan", "Tribune News Service");
  * on teaser pages (punjab.htm in 2002) the stored body was the teaser and
    ended with the next story's headline; the full text was on punjab1.htm.

The pages themselves are regular. Each story sits under a numbered anchor,
<a name="N">, with headline, optional byline, a dateline ("Bathinda, March 15",
"BATHINDA, May 9 &#151; ..."), then paragraphs until the next anchor; the
top of the page lists every headline as <a href="#N">headline</a>, which is
the authoritative headline for anchor N (on editorial pages the anchor opens
with a column name, "Delhi Durbar", before the headline). Teaser pages carry
no numbered anchors and link each headline to <a href="punjab1.htm#13">, so
their stories are read from the linked full pages.

For every page this reads the live page first and, where that fails, one
archived capture (pacing.fetch_capture, at the edition date; see Pages.get;
linked full pages for teaser pages), parses the stories, and
matches each old row to the story that contains the start of its stored body,
compared with case, spacing and punctuation removed so that "March 15Swami"
and "March 15\\nSwami" agree. A matched row is updated in place, keeping its
article_id: headline, body (dateline and paragraphs, as printed), byline when
the row had none, content hash, word count, and the edition date if the row
had no date. The old title and body hash go to provenance. Nothing is deleted;
rows that match no story are left as they are and counted.

The pages also print stories no row claims at all: 146 on the 22 validation
pages, 28,634 words, about one in two stories on a page. With --insert-unclaimed
each becomes a new row (canonical URL the page plus its anchor, "#13", or
"#lead-1" / "#briefs-2" for items without one; the edition date; the capture it
was read from), if it passes the collectors' gates (collect_era.reject_reason:
90 words or more, not an index, decoy or legacy-font page; and a real
headline) and the corpus holds neither its URL nor its body. On the validation
pages 94 were inserted and 52 refused, 39 as too short and 13 for an all-capitals
brief headline that the collectors read as navigation.

An update is refused when it would make text vanish from the corpus: the old
scraper glued neighbouring items into one row, and that glued text may drop
out only if another row still carries it, old, updated or inserted. On the
validation pages this held back 7 of 192 rows without inserts and 2 with them;
the 2 hold brief items too short to insert.

Write mode also flags the 16 rows another scraper stored as whole pages under a
numeric fragment (exclusion_reason 'whole_page_dump'). A second run changes
nothing: updated rows read as already correct, inserted URLs already exist,
and this script's own rows are recognised by their fragment and not re-parsed
(--dry-run --check-idempotent simulates it).

Fetched pages are cached (--cache-dir), so a run can stop and resume without
refetching. Rows sharing a story get identical text and are collapsed by the
next mark_duplicates.py; run `make clean-db` after a write run.

  .venv/bin/python pipeline/reparse_tribune.py --dry-run --insert-unclaimed --check-idempotent --limit-pages 20
  .venv/bin/python pipeline/reparse_tribune.py --insert-unclaimed   # write; takes the writer lock per batch
  make clean-db
"""

import argparse
import collections
import datetime
import fcntl
import hashlib
import html as _html
import json
import logging
import os
import random
import re
import sqlite3
import sys
import time
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pacing import Redirected, fetch_capture, http_get  # noqa: E402
from compute_content_hashes import compute_hash  # noqa: E402
# imported before main() configures logging: collect_era configures it at
# import, and main's basicConfig(force=True) must come last
from collect_era import QUALITY_SQL, reject_reason  # noqa: E402
from titles import headline_of, is_nav_heading  # noqa: E402

logger = logging.getLogger("reparse_tribune")
RULE = "reparse_tribune/1"
DB_PATH = "data/news.db"
LOCK_PATH = "data/.writer.lock"

PAGE_URL = re.compile(r"^https://www\.tribuneindia\.com/(\d{4})/(\d{8})/([^/#]+\.htm)#")
ANCHOR = re.compile(r"""(?i)<a\s+name\s*=\s*['"]?([^'">\s]+)['"]?\s*>""")
# a teaser page links its lead story to the full page with no fragment:
# <a href="punjab1.htm">Malout: acid test for Congress</a>; that story is the
# first on the full page and carries no anchor of its own
LEAD_LINK = re.compile(r"""(?is)<a\s+href\s*=\s*['"]?([a-z_&]+\d+\.htm)['"]?\s*>(.*?)</a>""")
INDEX_LINK = re.compile(r"""(?is)<a\s+href\s*=\s*['"]?([a-z_&]+\d*\.htm)?#(\d+)['"]?\s*>(.*?)</a>""")
DROP = re.compile(r"(?is)<(script|style)\b.*?</\1>|<!--.*?-->")
BLOCK = re.compile(r"(?i)<\s*/?\s*(?:br|p|div|td|th|tr|table|li|ul|ol|h[1-6]|center|hr|blockquote)\b[^>]*>")
TAG = re.compile(r"<[^>]+>")

MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
         r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
# "Bathinda, March 15" / "Puri (Orissa), March 15" / "BATHINDA, May 9 — text..."
DATELINE = re.compile(r"^(?P<dl>[A-Z][A-Za-z.()'&/ -]{1,45}?,\s+(?i:" + MONTH + r")\.?\s+\d{1,2}\b"
                      r"(?:\s*\((?:UNI|PTI|IANS|TNS|AP|AFP|Reuters|ANI|DPA)\))?)"
                      r"\s*(?:[—–-]+\s*)?(?P<rest>.*)$")
AGENCY = re.compile(r"^(?:by\s+)?(?:tribune news service|our (?:special |own |staff )?(?:correspondent|"
                    r"reporter|bureau)|tns|pti|uni|ians|reuters|afp|ap|agencies|news service)$", re.I)
NAME = re.compile(r"^(?:by\s+)?[A-Z][\w.'-]*(?:\s+[A-Z][\w.'-]*){0,4}$")
# the page footer is a run of section names
NAV = {"home page", "punjab", "haryana", "jammu & kashmir", "himachal pradesh", "regional briefs",
       "nation", "opinions", "editorial", "editoria", "business", "sport", "sports", "world", "mailbag",
       "chandigarh", "chandigarh tribune", "ludhiana", "ludhiana tribune", "national capital", "delhi",
       "calendar", "weather", "archive", "subscribe", "suggestion", "e-mail", "in spotlight",
       "50 years of independence", "tercentenary celebrations", "119 years of trust"}
TAIL_JUNK = re.compile(r"^(?:top|back|back to top|<< back|\W*)$", re.I)


def norm(text):
    """Letters and digits only, lower case: glued and spaced text compare equal."""
    return re.sub(r"[^0-9a-z]", "", (text or "").lower())


def html_lines(fragment):
    """Visible lines of an HTML fragment, as a browser would break them.

    Block tags break lines; inline tags (a, font, b) vanish without a space,
    which joins drop caps ("C</font>ONGRESS") and keeps "Law</a> has" spaced;
    whitespace in the source, newlines included, is one space."""
    # source whitespace first: the 2000 pages hard-wrap their HTML source
    # ("for improving medical care\n        and health services"), and a raw
    # newline is a space to a browser, not a break
    text = re.sub(r"\s+", " ", DROP.sub(" ", fragment))
    text = BLOCK.sub("\n", text)
    text = _html.unescape(TAG.sub("", text)).replace("\xa0", " ")
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.split("\n")]
    return [ln for ln in lines if ln]


def _nav_parts(line):
    return sum(p.strip().lower() in NAV for p in line.split("|"))


def cut_footer(lines):
    """Drop the page footer and the labels between stories.

    The footer is a run of section names, one per line or "|"-separated on
    one line. A story's last lines can also be the next section's label
    ("CRIME", "POLITICS"), printed before the next anchor."""
    for i, ln in enumerate(lines):
        if (ln.lower() in NAV and sum(x.lower() in NAV for x in lines[i + 1:i + 5]) >= 2) \
                or _nav_parts(ln) >= 3:
            lines = lines[:i]
            break
    while lines and (TAIL_JUNK.match(lines[-1])
                     or (lines[-1].isupper() and len(lines[-1].split()) <= 4 and len(lines) > 1)):
        lines.pop()
    return lines


def page_index(raw, page_file):
    """{(file, N): [link texts]} from the page's own links to its anchors.

    Several links can point at one anchor: the headline list, and on regional
    pages a list of cities linking to each city's first story ("Ludhiana" ->
    #23). split_head keeps the text that the anchor's own lines begin with."""
    out = collections.defaultdict(list)
    for f, n, inner in INDEX_LINK.findall(raw):
        head = " ".join(html_lines(inner))
        if head and head not in out[(f or page_file, n)]:
            out[(f or page_file, n)].append(head)
    for f, inner in LEAD_LINK.findall(raw):
        head = " ".join(html_lines(inner))
        if f != page_file and len(head.split()) >= 3 and head not in out[(f, "lead")]:
            out[(f, "lead")].append(head)
    return out


def split_head(lines, candidates):
    """(headline, index of the first line after it).

    A linked headline is used only where the anchor's own lines spell it out
    within the first five lines (editorial anchors open with a column name,
    "Delhi Durbar", before it); otherwise the first line is the headline."""
    for known in candidates or []:
        want = norm(known)
        if len(want) < 6:
            continue
        for i in range(min(5, len(lines))):
            acc = ""
            for j in range(i, min(i + 4, len(lines))):
                acc += norm(lines[j])
                if acc == want:
                    return known, j + 1
                if not want.startswith(acc):
                    break
    return (lines[0], 1) if lines else ("", 0)


# "... from houses in narrow lanes of the old town. — Photo by S.S. Chopra",
# "... in Lahore on Thursday. — Reuters photo": a caption, not story text
CAPTION = re.compile(r"(?i)(?:[—–-]\s*(?:[\w.]+\s+){0,2}photo\b|\bphoto(?:graph)?s?\s+by\b|\b(?:tribune|reuters|afp|ap|pti)\s+photo\b)")


def is_caption(ln):
    return len(ln.split()) <= 60 and bool(CAPTION.search(ln[-80:]))


def is_byline(ln):
    return (len(ln) <= 60 and len(ln.split()) <= 7
            and bool(AGENCY.match(ln) or NAME.match(ln) or re.match(r"^(?:from|by)\s", ln, re.I)))


def parse_story(lines, known_heads):
    """Headline, byline, dateline and paragraphs of one anchor's lines.

    Between headline and dateline the page may print a byline (one or two
    lines: "T. R. Ramachandran" / "Tribune News Service") and a photo caption;
    the caption is not story text (the old rows lacked it too) and is dropped.
    With no dateline (editorials, columns), a leading deck line is kept and only
    a byline within the first lines ("by Darshan Singh Maini") is taken out."""
    head, k = split_head(lines, known_heads)
    rest = lines[k:]
    d = next((i for i in range(min(6, len(rest))) if DATELINE.match(rest[i])), None)
    byline, body = [], []
    if d is not None:
        for ln in rest[:d]:
            if is_byline(ln):
                byline.append(ln)
        m = DATELINE.match(rest[d])
        dateline = m.group("dl").strip()
        tail = re.sub(r"^[—–-]+\s*", "", m.group("rest").strip())
        nxt = rest[d + 1:]
        if not tail and nxt:
            nxt = [re.sub(r"^[—–-]+\s*", "", nxt[0])] + nxt[1:]
        body = [x for x in ([tail] if tail else []) + nxt if x]
    else:
        dateline, kept = None, []
        for i, ln in enumerate(rest):
            if i < 3 and is_byline(ln) and (i == 0 or re.match(r"^(?:by|from)\s", ln, re.I)):
                byline.append(ln)
            elif i < 5 and is_caption(ln):
                continue
            else:
                kept.append(ln)
        body = kept
    byline = " ".join(re.sub(r"^(?:by|from)\s+", "", x, flags=re.I) for x in byline)
    if AGENCY.match(byline):
        byline = byline.title().replace("Tns", "TNS").replace("Pti", "PTI").replace("Uni", "UNI")
    # "T. R. Ramachandran Tribune News Service" -> a person and the service
    byline = re.sub(r"(?<=\w)\s+(?=(?:Tribune News Service|Our Correspondent)$)", "; ", byline)
    return {"headline": re.sub(r"\s+", " ", head).strip(" :|"), "byline": byline or None,
            "dateline": dateline, "paras": body}


# an update is refused if it would leave this many consecutive characters of
# the row's old text (normalised, about 12 words, after allowing for seams and
# glued headlines) in no row at all. On the 22 validation pages (2 October
# 2026) every real loss measured 230 or more on this scale; seams fell below 60.
LOST_CHARS = 60
SIGN_OFF = re.compile(r"[.”’)]\s*[—–-]{1,2}\s*(?:PTI|UNI|IANS|ANI|Reuters|AFP|AP|DPA|TNS|OC|OSR|"
                      r"[A-Z]{2,4})\s*$")
BRIEF_PLACE = re.compile(r"^[A-Z][A-Za-z .'()-]{1,30}:\s+\S")


def parse_briefs(lines, page_file, tag):
    """Items of a BRIEFLY section: a short bold headline, then "Place: text".

    These have no anchors of their own; the old scraper stored them as rows
    whose body begins "Karachi: Pakistani batsman ..."."""
    items, cur = {}, None
    for i, ln in enumerate(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if len(ln.split()) <= 10 and not ln.endswith((".", "”", "’")) and BRIEF_PLACE.match(nxt):
            cur = {"headline": ln.strip(" :|"), "byline": None, "dateline": None, "paras": []}
            items[(page_file, f"{tag}-{len(items) + 1}")] = cur
            continue
        if cur is not None:
            cur["paras"].append(ln)
    for (f, n), st in items.items():
        st["all"] = norm(" ".join([st["headline"]] + st["paras"]))
        st["anchor"] = f"{f}#{n}"
    return items


def parse_page(raw, page_file, extra_index=None):
    """Stories under numbered anchors (and BRIEFLY items), keyed by (file, N).

    extra_index adds headline links from another page: a teaser page lists the
    headlines of the full page it links to, which has no list of its own.

    A story starts at the block boundary before its anchor when the text in
    between is short: the anchor can sit inside the headline ("‘Sheroo’ <a
    name="5"> is</a> the mascot ..."), and the headline's first word would
    otherwise end the previous story."""
    index = page_index(raw, page_file)
    for key, heads in (extra_index or {}).items():
        index[key] = index.get(key, []) + [h for h in heads if h not in index.get(key, [])]
    anchors = list(ANCHOR.finditer(raw))
    stories = {}
    leads = [h for h in (extra_index or {}).get((page_file, "lead"), [])]
    if leads:
        first = next((a.start() for a in anchors if a.group(1).isdigit()), len(raw))
        pre = html_lines(raw[:first])
        for head in leads:
            want = norm(head)
            at = next((i for i, ln in enumerate(pre) if norm(ln) == want), None)
            if at is not None:
                lines = cut_footer(pre[at:])
                st = parse_story(lines, [head])
                st["all"] = norm(" ".join(lines))
                st["anchor"] = f"{page_file}#lead"
                stories[(page_file, "lead")] = st
                break
    starts = []
    for a in anchors:
        start = a.start()
        last = None
        for m in BLOCK.finditer(raw, max(0, start - 400), start):
            last = m
        if last is not None:
            between = " ".join(html_lines(raw[last.end():start]))
            if 0 < len(between) <= 60:
                start = last.end()
        starts.append(start)
    for i, a in enumerate(anchors):
        n = a.group(1)
        seg = raw[starts[i]:starts[i + 1] if i + 1 < len(anchors) else len(raw)]
        lines = cut_footer(html_lines(seg))
        if not lines:
            continue
        if not n.isdigit():
            if "brief" in n.lower():
                for key, st in parse_briefs(lines, page_file, n.lower()).items():
                    stories.setdefault(key, st)
            continue
        st = parse_story(lines, index.get((page_file, n)))
        st["all"] = norm(" ".join(lines))
        st["anchor"] = f"{page_file}#{n}"
        stories.setdefault((page_file, n), st)
    return stories, index


def story_body(st):
    paras = ([st["dateline"]] if st["dateline"] else []) + st["paras"]
    return "\n".join(paras).strip()


# ---------------------------------------------------------------- fetching
class Pages:
    """Archived pages by (edition, file), cached on disk as text."""

    def __init__(self, cache_dir, offline=False):
        self.dir, self.offline = cache_dir, offline
        os.makedirs(cache_dir, exist_ok=True)
        self.fetched = 0

    def path(self, edition, f):
        return os.path.join(self.dir, f"{edition}_{f.replace('&', 'and')}")

    def get(self, year, edition, f):
        p = self.path(edition, f)
        if os.path.exists(p + ".html"):
            meta = {}
            if os.path.exists(p + ".json"):
                meta = json.load(open(p + ".json"))
            return open(p + ".html", encoding="utf-8").read(), meta.get("capture"), "cached"
        if self.offline:
            return None, None, "not_cached"
        url = f"http://www.tribuneindia.com/{year}/{edition}/{f}"
        # The Tribune still serves these static pages itself, byte for byte as
        # archived (punjab1.htm of 16 March 2002: 77,654 characters either way),
        # at a second a page on its own host's budget, where the archive, shared
        # with the collectors, managed one page a minute and a half. The live
        # page is read first; the archive is the fallback.
        try:
            raw = http_get(f"https://www.tribuneindia.com/{year}/{edition}/{f}", timeout=30,
                           check_redirect=True)
            with open(p + ".html", "w", encoding="utf-8") as fh:
                fh.write(raw)
            json.dump({"url": url, "capture": None, "source": "live"}, open(p + ".json", "w"))
            self.fetched += 1
            return raw, None, "fetched"
        except Exception:
            pass
        # one delayed retry on a refused or dropped connection: on 2 October
        # 2026 the archive refused 4 of 5 connections in one burst and served
        # the same page 30 s later. A 404 or a redirect is an answer, not a fault.
        for attempt in range(2):
            self.fetched += 1
            try:
                raw, _, cap = fetch_capture(url, edition)
                break
            except Redirected:
                return None, None, "redirected"
            except urllib.error.HTTPError as e:
                if e.code not in (429, 503) or attempt:
                    return None, None, f"http_{e.code}"
            except Exception as e:
                if attempt:
                    return None, None, type(e).__name__
            time.sleep(30)
        with open(p + ".html", "w", encoding="utf-8") as fh:
            fh.write(raw)
        json.dump({"url": url, "capture": cap}, open(p + ".json", "w"))
        return raw, cap, "fetched"


def stories_for(pages, year, edition, f):
    """All stories a page's rows can match, following teaser links; and why not."""
    raw, cap, how = pages.get(year, edition, f)
    if raw is None:
        return None, how, {}
    stories, index = parse_page(raw, f)
    linked = {}
    if len(stories) < 2:
        # a teaser page: the full stories are on the pages its headlines link to
        for lf in sorted({lf for (lf, _n) in index if lf != f and re.search(r"\d\.htm$", lf)}):
            lraw, lcap, lhow = pages.get(year, edition, lf)
            if lraw is None:
                continue
            ls, _ = parse_page(lraw, lf, extra_index=index)
            for key, st in ls.items():
                st["linked"] = True
                st["capture"] = lcap
            linked.update(ls)
    for st in stories.values():
        st["linked"] = False
        st["capture"] = cap
    stories.update(linked)
    # the whole page's lines, uncut: cut_footer would stop at the navigation
    # bar some pages print above the stories; unanchored() stops at navigation
    stories["_lines"] = html_lines(raw)
    stories["_capture"] = cap
    stories["_heads"] = {norm(h) for heads in index.values() for h in heads} | \
        {norm(st["headline"]) for st in stories.values() if isinstance(st, dict) and st.get("headline")}
    return stories, how, index


def unanchored(row, lines, heads):
    """The item a row came from when it sits under no numbered anchor.

    Some items carry no anchor of their own: a feature under a section label
    ("There's money in music"), short items at the head of a 2005 page
    ("Yousuf Youhana embraces Islam"), the lead story inside a headline index.
    Found by locating the row's opening words in the page's lines; accepted
    only if the line before them is a short headline that the row's own old
    title begins with, so a wrong guess cannot pass. The item runs to the next
    known headline or capitalised section label."""
    key = norm(row["body"])[:60]
    title_n = norm(row["title"])
    joined, starts = "", []
    for ln in lines:
        starts.append(len(joined))
        joined += norm(ln)
    pos = joined.find(key)
    if pos < 0:
        return None
    i = max(j for j, st in enumerate(starts) if st <= pos)
    h = i - 1
    # a dateline or a byline may sit between headline and text
    while h >= 0 and i - h <= 3 and (DATELINE.match(lines[h]) or is_byline(lines[h])) \
            and not (title_n and title_n.startswith(norm(lines[h]))):
        h -= 1
    if h < 0:
        return None
    head = lines[h]
    if not (len(head.split()) <= 14 and norm(head) and title_n.startswith(norm(head))):
        return None
    j = i + 1
    while j < len(lines):
        ln, nxt = lines[j], (lines[j + 1] if j + 1 < len(lines) else "")
        if (norm(ln) in heads or (ln.isupper() and len(ln.split()) <= 4)
                or ln.lower() in NAV or _nav_parts(ln) >= 2 or TAIL_JUNK.match(ln)
                # the next brief: a short unpunctuated line, then "PLACE:" or a dateline
                or (len(ln.split()) <= 12 and not ln.endswith((".", "”", "’", ",", ";"))
                    and (BRIEF_PLACE.match(nxt) or DATELINE.match(nxt)))
                # an item ends with its sign-off ("... internationals. — Reuters")
                or SIGN_OFF.search(lines[j - 1])):
            break
        j += 1
    while j > i + 1 and len(lines[j - 1]) <= 3:
        j -= 1          # stray fragments such as "bb" before the next item
    st = parse_story([head] + lines[h + 1:j], [head])
    st["anchor"], st["linked"], st["capture"] = "unanchored", False, None
    return st


WINDOW = 40          # characters of normalised text per comparison window


def windows(text):
    """All WINDOW-character windows of the normalised text.

    Characters, not words: the old rows glued words across tags
    ("T. R. RamachandranTribune News Service", "42Slater"), and normalised
    text is the same either way."""
    t = norm(text)
    return {t[i:i + WINDOW] for i in range(len(t) - WINDOW + 1)}


def longest_missing(text, have):
    """(length, text) of the longest stretch of `text`, in normalised
    characters, that appears in no window of `have`.

    A story the parse dropped shows as one long stretch; the seam where a
    teaser row glued two items shows as a stretch shorter than a window."""
    t = norm(text)
    best, best_at, run = 0, 0, 0
    for i in range(len(t) - WINDOW + 1):
        run = run + 1 if t[i:i + WINDOW] not in have else 0
        if run > best:
            best, best_at = run, i
    if not best:
        return 0, ""
    stretch = t[best_at - best + 1:best_at + WINDOW]
    return len(stretch), stretch


def match(row, stories):
    """(story, outcome) for one old row."""
    lines, heads, capture = stories.get("_lines", []), stories.get("_heads", set()), stories.get("_capture")
    stories = {k: v for k, v in stories.items() if not (isinstance(k, str) and k.startswith("_"))}
    body_n, title_n = norm(row["body"]), norm(row["title"])
    if len(body_n) < 40:
        return None, "too_short_to_match"
    for key in (body_n[:60], body_n[60:140] if len(body_n) >= 100 else None):
        if not key:
            continue
        hits = [st for st in stories.values() if key in st["all"]]
        if len(hits) > 1:
            same = [st for st in hits if norm(st["headline"]) == title_n]
            hits = same or sorted(hits, key=lambda st: st["all"].find(key))[:1]
        if hits:
            st = hits[0]
            return st, ("matched_teaser_to_full" if st["linked"] else "matched_full")
    if len(title_n) >= 12:
        hits = [st for st in stories.values() if norm(st["headline"]) == title_n]
        if len(hits) == 1:
            return hits[0], ("matched_teaser_to_full" if hits[0]["linked"] else "matched_full") + "_by_title"
    st = unanchored(row, lines, heads) if lines else None
    if st:
        st["capture"] = capture
        return st, "matched_unanchored"
    return None, "no_match"


# -------------------------------------------------------------------- main
# fragments this script gives the rows it inserts; the old rows' fragments are
# datelines or headline text, so the two never collide (checked 2 October 2026:
# no https Tribune URL had a fragment of this form)
INSERTED_FRAGMENT = re.compile(r"^(?:\d+|lead-\d+|[a-z]+-\d+)$")
# the 16 rows another scraper stored as whole pages under a numeric fragment
# (http://www.tribuneindia.com:80/2008/20080101/edit.htm#1, titled "The Tribune,
# Chandigarh, India"): the page's navigation and teasers, not a story
PAGE_DUMP_URL = re.compile(r"^http://www\.tribuneindia\.com:80/\d{4}/[^/#]+/[^/#]+\.htm#\d+$")


def load_rows(conn, sample_pages, seed, limit_pages):
    rows = collections.defaultdict(list)
    for aid, url, title, body, author, date, excl in conn.execute(
            """SELECT a.article_id, a.canonical_url, a.title, a.body_text, a.author, a.published_date,
                      a.exclusion_reason
               FROM articles a JOIN outlets o USING(outlet_id)
               WHERE o.name = 'The Tribune' AND a.canonical_url LIKE 'https://www.tribuneindia.com/%#%'"""):
        m = PAGE_URL.match(url or "")
        if not m or INSERTED_FRAGMENT.match(url.split("#", 1)[1]):
            continue
        rows[m.groups()].append({"id": aid, "url": url, "title": title or "", "body": body or "",
                                 "author": author, "date": date, "excluded": excl})
    keys = sorted(rows)
    if sample_pages:
        keys = [k for k in keys if f"{k[1]}/{k[2]}" in sample_pages]
    if limit_pages:
        random.Random(seed).shuffle(keys)
        keys = sorted(keys[:limit_pages])
    return rows, keys


def story_url(year, edition, anchor):
    """Canonical URL for a story this script inserts: the page and its anchor."""
    f, n = anchor.split("#", 1)
    if n == "lead":
        n = "lead-1"
    return f"https://www.tribuneindia.com/{year}/{edition}/{f}#{n}"


def latin_share(text):
    letters = [ch for ch in (text or "")[:3000] if ch.isalpha()]
    return sum(ord(ch) < 0x250 for ch in letters) / len(letters) if letters else 0.0


def gate(url, st, body):
    """The collectors' rejection reason for a story to be inserted, or None."""
    title = st["headline"]
    if not title or not headline_of(title, "the_tribune") or is_nav_heading(title):
        return "generic_title"
    lang = "en" if latin_share(body) > 0.9 else "other"
    return reject_reason(url, {"title": title, "body": body, "language": lang})


class State:
    """What the corpus holds, as seen by this run: URLs and body hashes of Tribune
    rows, extended as the run proposes inserts, so a story reachable from two
    teaser pages is inserted once and a second run inserts nothing."""

    def __init__(self, conn):
        self.urls, self.hashes = set(), set()
        for u, h in conn.execute(
                """SELECT a.canonical_url, a.content_hash FROM articles a JOIN outlets o USING(outlet_id)
                   WHERE o.name = 'The Tribune'"""):
            self.urls.add(u)
            if h:
                self.hashes.add(h)


def process_page(key, stories, page_rows, state, insert_unclaimed, out):
    """Match one page's rows, choose inserts, apply the text-loss guard.

    Appends to out["updates"], out["inserts"]; counts into out["outcome"]."""
    year, edition, f = key
    outcome = out["outcome"]
    used, proposals, kept_bodies = set(), [], []
    for row in page_rows:
        if row["excluded"]:
            outcome["skipped_excluded"] += 1
            continue
        st, why = match(row, stories)
        outcome[why] += 1
        out["by_year"][year][why.replace("_by_title", "")] += 1
        if not st:
            kept_bodies.append(row["body"])
            continue
        used.add(st["anchor"])
        new_body = story_body(st)
        new_title = st["headline"] or row["title"]
        if len(new_body.split()) < 20:
            outcome["skipped_short_parse"] += 1
            kept_bodies.append(row["body"])
            continue
        if norm(new_body) == norm(row["body"]) and new_title == row["title"]:
            outcome["already_correct"] += 1
            kept_bodies.append(row["body"])
            continue
        proposals.append((row, st, why, new_title, new_body))

    # Stories on the page (and the full pages a teaser page links to) that no
    # row claims. With --insert-unclaimed each becomes a row if it passes the
    # collectors' gates and the corpus does not hold it already.
    carried = []                      # text that exists in the corpus after this page
    for k, st in stories.items():
        if (isinstance(k, str) and k.startswith("_")) or st["anchor"] in used:
            continue
        body = story_body(st)
        url = story_url(year, edition, st["anchor"])
        out["unclaimed"] += 1
        out["unclaimed_words"] += len(body.split())
        if url in state.urls:
            outcome["insert_exists"] += 1
            carried.append(st["headline"] + "\n" + body)
            continue
        if not insert_unclaimed:
            continue
        h = compute_hash(body)
        if h in state.hashes:
            outcome["insert_duplicate_body"] += 1
            carried.append(st["headline"] + "\n" + body)
            continue
        reason = gate(url, st, body)
        if reason:
            outcome["insert_rejected_" + reason] += 1
            out["rejected"].append((reason, url, st["headline"], len(body.split())))
            continue
        state.urls.add(url)
        state.hashes.add(h)
        carried.append(st["headline"] + "\n" + (st["byline"] or "") + "\n" + body)
        outcome["inserted"] += 1
        out["inserts"].append({
            "url": url, "title": st["headline"], "author": st["byline"], "body": body, "hash": h,
            "date": f"{edition[:4]}-{edition[4:6]}-{edition[6:]}", "capture": st["capture"],
            # an archived capture where the page came from the archive, else the
            # publisher's own page
            "capture_url": (f"https://web.archive.org/web/{st['capture']}/"
                            f"http://www.tribuneindia.com/{year}/{edition}/{st['anchor'].split('#')[0]}"
                            if st["capture"] else
                            f"https://www.tribuneindia.com/{year}/{edition}/{st['anchor'].split('#')[0]}"),
            "notes": {"page": f"{year}/{edition}/{f}", "anchor": st["anchor"], "inserted": True,
                      "dateline": st["dateline"]}})

    # An update must not make text vanish from the corpus. The old scraper
    # glued neighbouring items into one row, and that glued text is fine to
    # drop only if some row will still carry it: another old row on the page,
    # an updated row, or a row inserted above. On a 2004 Haryana round-up the
    # parse of anchor 9 lacked two items the old row held ("Man shot ..."); such
    # a row is left as it is. Titles count, since a teaser row's glued text
    # includes the next items' headlines, which survive as titles.
    page_heads = {norm(r["title"]) for r in page_rows} | stories.get("_heads", set())
    after = set()
    for t in kept_bodies + [r["title"] for r in page_rows] + carried + \
            [p[3] + "\n" + (p[1]["byline"] or "") + "\n" + p[4] for p in proposals]:
        after |= windows(t)
    for row, st, why, new_title, new_body in proposals:
        gap, stretch = longest_missing(row["body"], after)
        # A seam is up to one window wide, and a headline glued into the seam
        # ("...was cremated" + "CPI secretary foresees hung Assembly") is
        # uncovered too although it survives as a title; neither is lost. A
        # photo caption is page furniture the old scraper kept in the body.
        for h in page_heads:
            if len(h) >= 12 and h in stretch:
                gap -= len(h)
        gap -= WINDOW - 1
        if gap >= LOST_CHARS and "photo" not in stretch:
            outcome["skipped_would_lose_text"] += 1
            out["lost"].append((row, gap, stretch))
            after |= windows(row["body"])   # the row keeps its text, so nothing is lost
            continue
        out["updates"].append({
            "id": row["id"], "title": new_title, "body": new_body, "old_body": row["body"],
            "author": row["author"] or st["byline"], "page": f"{year}/{edition}/{f}",
            "edition_iso": f"{edition[:4]}-{edition[4:6]}-{edition[6:]}",
            "notes": {"old_title": row["title"],
                      "old_body_sha256": hashlib.sha256(row["body"].encode("utf-8", "replace")).hexdigest(),
                      "old_author": row["author"], "source": st["anchor"], "capture": st["capture"],
                      "outcome": why},
            "_row": row, "_why": why})


def new_out():
    return {"outcome": collections.Counter(), "by_year": collections.defaultdict(collections.Counter),
            "updates": [], "inserts": [], "rejected": [], "lost": [], "unclaimed": 0, "unclaimed_words": 0}


def write(conn, out, run, flag_dumps, counts):
    """Apply one batch under the writer lock. Every statement re-checks its
    precondition, so a batch interleaved with another writer (collect_era
    takes the lock per cell) never overwrites what it did not read."""
    lock = open(LOCK_PATH, "a")
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        now = datetime.datetime.now().isoformat(timespec="seconds")
        oid = conn.execute("SELECT outlet_id FROM outlets WHERE name = 'The Tribune'").fetchone()[0]
        with conn:
            if flag_dumps:
                ids = [a for a, u in conn.execute(
                    """SELECT article_id, canonical_url FROM articles
                       WHERE outlet_id = ? AND canonical_url LIKE 'http://www.tribuneindia.com:80/%#%'
                         AND exclusion_reason IS NULL""", (oid,)) if PAGE_DUMP_URL.match(u)]
                conn.executemany("UPDATE articles SET is_complete = 0, exclusion_reason = 'whole_page_dump' "
                                 "WHERE article_id = ? AND exclusion_reason IS NULL", [(a,) for a in ids])
                counts["flagged_page_dump"] += len(ids)
            for upd in out["updates"]:
                cur = conn.execute(
                    """UPDATE articles SET title = ?, body_text = ?, author = ?, content_hash = ?,
                           word_count = ?, published_date = COALESCE(published_date, ?),
                           published_date_precision = CASE WHEN published_date IS NULL THEN 'day'
                                                           ELSE published_date_precision END
                       WHERE article_id = ? AND body_text = ?""",
                    (upd["title"], upd["body"], upd["author"], compute_hash(upd["body"]),
                     len(upd["body"].split()), upd["edition_iso"], upd["id"], upd["old_body"]))
                if cur.rowcount != 1:
                    counts["changed_since_read"] += 1
                    continue
                counts["updated"] += 1
                conn.execute(
                    """INSERT OR REPLACE INTO provenance (article_id, source_url, source_type, crawl_id,
                       fetched_at, parser_version, notes) VALUES (?, ?, 'tribune_reparse', ?, ?, ?, ?)""",
                    # keyed by rule version as well as page: a later version re-parsing
                    # the same row must add a record, not overwrite the one that
                    # holds the original title and body hash
                    (upd["id"], f"tribune-reparse:{RULE}:{upd['page']}", run, now, RULE,
                     json.dumps(upd["notes"])))
            for ins in out["inserts"]:
                # the URL is the whole guard against a second insert: INSERT OR
                # IGNORE on the unique canonical_url, and a check first, because a
                # crash between batches must not leave a story in twice
                if conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (ins["url"],)).fetchone():
                    counts["insert_exists_at_write"] += 1
                    continue
                cur = conn.execute(
                    """INSERT OR IGNORE INTO articles
                       (canonical_url, content_hash, outlet_id, published_date,
                        published_date_precision, title, author, body_text, source_type,
                        collection_date, wayback_timestamp, language, word_count,
                        is_complete, article_type)
                       VALUES (?,?,?,?,'day',?,?,?,?,?,?,'en',?,1,'news')""",
                    (ins["url"], ins["hash"], oid, ins["date"], ins["title"], ins["author"], ins["body"],
                     "wayback" if ins["capture"] else "direct_scrape",
                     now, ins["capture"], len(ins["body"].split())))
                if not (cur.rowcount and cur.lastrowid):
                    counts["insert_exists_at_write"] += 1
                    continue
                aid = cur.lastrowid
                conn.execute(QUALITY_SQL, (aid,))
                conn.execute(
                    """INSERT OR IGNORE INTO provenance
                       (article_id, source_url, source_type, crawl_id, raw_response_code,
                        content_type, fetched_at, parser_version, notes)
                       VALUES (?, ?, ?, ?, 200, 'text/html', ?, ?, ?)""",
                    (aid, ins["capture_url"], "wayback" if ins["capture"] else "live",
                     run, now, RULE, json.dumps(ins["notes"])))
                counts["inserted_rows"] += 1
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def run_pass(keys, rows, pages, state, insert_unclaimed, out, on_batch=None, batch_pages=200):
    fetch_fail = collections.Counter()
    for n_page, key in enumerate(keys, 1):
        stories, how, _ = stories_for(pages, *key)
        page_rows = rows[key]
        if stories is None:
            out["outcome"]["page_fetch_failed"] += len(page_rows)
            out["by_year"][key[0]]["page_fetch_failed"] += len(page_rows)
            fetch_fail[how] += 1
            logger.info("  page %s/%s/%s not read: %s", *key, how)
            continue
        process_page(key, stories, page_rows, state, insert_unclaimed, out)
        if on_batch and n_page % batch_pages == 0:
            on_batch(n_page)
    return fetch_fail


def apply_overlay(rows, state, out):
    """Make `rows` and `state` look as they would after writing `out`: for the
    dry-run check that a second run would change nothing."""
    for upd in out["updates"]:
        row = upd["_row"]
        row["title"], row["body"] = upd["title"], upd["body"]
        row["author"] = upd["author"]
    for ins in out["inserts"]:
        state.urls.add(ins["url"])
        state.hashes.add(ins["hash"])


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--insert-unclaimed", action="store_true",
                    help="add the stories no row claims as new rows (and release rows that held their text)")
    ap.add_argument("--check-idempotent", action="store_true",
                    help="with --dry-run: simulate a second run on top of the first and report what it would do")
    ap.add_argument("--cache-dir", default="data/ecir/tribune_cache")
    ap.add_argument("--offline", action="store_true", help="use cached pages only")
    ap.add_argument("--pages", help="comma-separated EDITION/file.htm, e.g. 20020316/punjab.htm")
    ap.add_argument("--limit-pages", type=int, default=0)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--show", type=int, default=8)
    ap.add_argument("--batch-pages", type=int, default=200)
    args = ap.parse_args()

    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True) if args.dry_run else \
        sqlite3.connect(args.db, timeout=600)
    if not args.dry_run:
        conn.execute("PRAGMA busy_timeout=600000")
    rows, keys = load_rows(conn, set(args.pages.split(",")) if args.pages else None,
                           args.seed, args.limit_pages)
    logger.info("%d pages, %d rows in scope", len(keys), sum(len(rows[k]) for k in keys))
    pages = Pages(args.cache_dir, offline=args.offline)
    state = State(conn)
    run = "reparse_tribune-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    out, counts = new_out(), collections.Counter()
    first_batch = [True]

    if args.dry_run:
        dumps = [u for (u,) in conn.execute(
            """SELECT a.canonical_url FROM articles a JOIN outlets o USING(outlet_id)
               WHERE o.name = 'The Tribune' AND a.canonical_url LIKE 'http://www.tribuneindia.com:80/%#%'
                 AND a.exclusion_reason IS NULL""") if PAGE_DUMP_URL.match(u)]
        logger.info("whole-page dumps that write mode would flag: %d", len(dumps))
        on_batch = None
    else:
        total = new_out()

        def on_batch(n_page):
            write(conn, out, run, first_batch[0], counts)
            first_batch[0] = False
            for k in ("updates", "inserts"):
                total[k].extend(out[k])
                out[k].clear()
            logger.info("%d/%d pages, %d fetched, %s; written %s", n_page, len(keys), pages.fetched,
                        dict(out["outcome"]), dict(counts))

    fetch_fail = run_pass(keys, rows, pages, state, args.insert_unclaimed, out, on_batch, args.batch_pages)
    if not args.dry_run:
        on_batch(len(keys))
        out["updates"], out["inserts"] = total["updates"], total["inserts"]

    o = out["outcome"]
    logger.info("%s: %d pages (%d fetched from the archive)", run, len(keys), pages.fetched)
    for k, v in o.most_common():
        logger.info("  %-34s %6d", k, v)
    for y in sorted(out["by_year"]):
        logger.info("  %s %s", y, dict(out["by_year"][y]))
    logger.info("  updates %d, inserts %d (%d words); unclaimed stories seen %d (%d words)",
                len(out["updates"]), len(out["inserts"]), sum(len(i["body"].split()) for i in out["inserts"]),
                out["unclaimed"], out["unclaimed_words"])
    rej = collections.Counter(r[0] for r in out["rejected"])
    if rej:
        logger.info("  inserts rejected by the collectors' gates: %s", dict(rej))
        for reason, url, title, words in out["rejected"][:args.show]:
            logger.info("    %-14s %3d words %r  %s", reason, words, title[:50], url.split("tribuneindia.com/")[1])
    for row, gap, stretch in out["lost"][:args.show]:
        logger.info("  held back [%d] %r: %d characters of it in no other row: %r", row["id"],
                    row["title"][:40], gap, stretch[:70])
    if fetch_fail:
        logger.info("  pages not read, by reason: %s", dict(fetch_fail))
    ex = list(out["updates"])
    random.Random(args.seed).shuffle(ex)
    for upd in ex[:args.show]:
        row = upd["_row"]
        logger.info("--- update %s [%d] %s", upd["_why"], upd["id"], upd["notes"]["source"])
        logger.info("    title  %r -> %r", upd["notes"]["old_title"][:60], upd["title"][:60])
        logger.info("    body   %r -> %r", upd["old_body"][:50], upd["body"][:60])
    ins = list(out["inserts"])
    random.Random(args.seed + 1).shuffle(ins)
    for i in ins[:args.show]:
        logger.info("--- insert %s  [%s, %d words, by %r, capture %s]", i["url"].split("tribuneindia.com/")[1],
                    i["date"], len(i["body"].split()), i["author"], i["capture"])
        logger.info("    %r", i["title"][:80])
        logger.info("    %r ... %r", i["body"][:90], i["body"][-60:])

    if args.dry_run and args.check_idempotent:
        apply_overlay(rows, state, out)
        second = new_out()
        run_pass(keys, rows, pages, state, args.insert_unclaimed, second)
        logger.info("second run on top of the first: %d updates, %d inserts; %s",
                    len(second["updates"]), len(second["inserts"]), dict(second["outcome"]))
    if args.dry_run:
        logger.info("dry run: nothing written")
    else:
        logger.info("written: %s. Bodies changed and rows added: run `make clean-db`", dict(counts))


if __name__ == "__main__":
    main()
