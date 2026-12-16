"""Read the publication date a page prints about itself.

trafilatura's date is not reliable on pre-2015 Indian pages. When it finds no
machine-readable date it often returns the first of January of some year, and
on 2 October 2026 the corpus held 17,600 stories dated 1 January against about
1,100 expected. Reading the pages showed the year can be wrong as well as the
day: an Indian Express story whose page says "Posted: Dec 17, 2008" was stored
as 2009-01-01, and one saying "Posted: Friday , Oct 16, 2009" as 2010-01-01.

The visible dateline is the publisher's own statement, so this module looks
for it: a cue word (Posted, Updated, Published, Dated, First published, Last
updated) followed within a short distance by a date in any of the forms Indian
outlets used. A bare date with no cue is accepted only at the very head of the
text, where Rediff and The Hindu printed the edition date. A date followed by
a time in IST counts anywhere in the searched windows: the Times of India
printed "31 Dec 2008, 0000 hrs IST" with no cue word from about 2006 to 2013,
and a date stamped with the hour and the time zone is a dateline, not a
mention of some other day.
"""

import datetime
import re

MONTH = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
MON = (r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
       r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
WEEKDAY = r"(?:(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?\s*,?\s*)?"
YEAR = r"((?:19|20)\d{2})"
DAY = r"(\d{1,2})(?:st|nd|rd|th)?"

# "Dec 17, 2008" / "Friday , Oct 16, 2009" / "17 December 2008" / "17-12-2008"
FORMS = [
    (re.compile(WEEKDAY + MON + r"\s+" + DAY + r",?\s+" + YEAR, re.I), ("mon", "day", "year")),
    (re.compile(WEEKDAY + DAY + r"\s+" + MON + r",?\s+" + YEAR, re.I), ("day", "mon", "year")),
]
# ", 0000 hrs IST" / " 10:20 IST" / ", 10.20 am IST" right after the date
IST_TRAILER = re.compile(r"\s*,?\s*(?:\d{1,2}[:.]?\d{2}\s*(?:hrs?|am|pm|a\.m\.|p\.m\.)?\s*)?IST\b", re.I)
CUE = re.compile(
    r"\b(posted(?:\s+online)?|updated(?:\s+on)?|last\s+updated|published(?:\s+on)?|"
    r"first\s+published|dated|date)\s*[:\-]?\s*", re.I)


def _parse(m, order):
    parts = dict(zip(order, m.groups()))
    try:
        return datetime.date(int(parts["year"]), MONTH[parts["mon"].lower()[:3]],
                             int(parts["day"])).isoformat()
    except (KeyError, ValueError):
        return None


def _date_at(text, pos, span=60):
    window = text[pos:pos + span]
    best = None
    for pat, order in FORMS:
        m = pat.search(window)
        if m and (best is None or m.start() < best[0]):
            d = _parse(m, order)
            if d:
                best = (m.start(), d)
    return best[1] if best else None


def plausible(iso, lo=datetime.date(1995, 1, 1)):
    try:
        d = datetime.date.fromisoformat(iso)
    except (TypeError, ValueError):
        return False
    return lo <= d <= datetime.date.today()


def dateline(text, head_chars=1500, tail_chars=800):
    """The page's own publication date as ISO, with how it was found, or (None, None).

    Searches the head of the text, where datelines sit, and the tail, where some
    outlets put "First published ...". A cue-word date anywhere in those windows
    wins; a bare date counts only in the first 160 characters."""
    if not text:
        return None, None
    text = re.sub(r"\s+", " ", text)
    # A page can print both: The Hindu's migrated archive reads "Updated -
    # November 28, 2021 09:05 pm IST Published - <2010 date>", and taking the
    # first cue dated a 2010 story to 2021. A publication cue wins; an update
    # cue is used only when no publication cue carries a date.
    for window in (text[:head_chars], text[-tail_chars:]):
        update = None
        for m in CUE.finditer(window):
            d = _date_at(window, m.end())
            if not (d and plausible(d)):
                continue
            if re.match(r"(?i)(?:last\s+)?updated", m.group(1)):
                update = update or d
                continue
            return d, "dateline_cue"
        if update:
            return update, "dateline_cue"
    for window in (text[:head_chars], text[-tail_chars:]):
        for pat, order in FORMS:
            for m in pat.finditer(window):
                if IST_TRAILER.match(window, m.end()):
                    d = _parse(m, order)
                    if d and plausible(d):
                        return d, "dateline_ist"
    head = text[:160]
    for pat, order in FORMS:
        m = pat.search(head)
        if m:
            d = _parse(m, order)
            if d and plausible(d):
                return d, "dateline_head"
    return None, None


def html_text(raw):
    """Visible text of an HTML page, for dateline search."""
    raw = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", raw or "")
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw))
