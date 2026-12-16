"""Separate a story's headline from the site and desk names wrapped around it.

Older pages put the headline inside a site-branded <title>:

    The Hindu : Cities / Bangalore : Common mobility card for Metro, BMTC
    The Hindu : Sport / Cricket : It's now time for multi-coloured cricket
    rediff.com: NRI boost for Kerala women's hockey
    The Times of India: Latest News India, World ...

and sometimes the <title> is the brand alone ("The Hindu", "The Hindu : National",
"The Telegraph - Calcutta"), with the headline only in the page's heading markup.

`headline_of(title)` strips the brand and desk path and returns what is left
if it reads as a headline, else None. A title for which it returns None is
generic: it names the site or a desk, not the story.
"""

import html as _html
import re

# Brand prefixes, longest first. The separator after a brand is ':', '|', '-' or
# an en dash, with or without spaces.
BRANDS = [
    "the hindu businessline", "the hindu", "hinduonnet", "frontline",
    "the times of india", "times of india", "the economic times", "economic times",
    "the indian express", "indian express", "express india", "the financial express",
    "hindustan times", "hindustantimes", "httabloid", "the telegraph - calcutta", "the telegraph", "telegraph india",
    "rediff.com", "rediff news", "rediff", "the tribune", "tribune india",
    "outlook india", "outlook", "deccan herald", "the statesman", "ndtv.com", "ndtv",
    "india today", "the asian age", "dna india", "mid-day", "the pioneer",
]
# Brands per outlet slug. A brand is stripped only from its own outlet's titles,
# so that an Economic Times headline beginning "Outlook: ..." keeps its first word.
OUTLET_BRANDS = {
    "the_hindu": ["the hindu businessline", "the hindu", "hinduonnet"],
    "frontline": ["frontline", "the hindu"],
    "toi": ["the times of india", "times of india"],
    "economic_times": ["the economic times", "economic times"],
    "indian_express": ["the indian express", "indian express", "express india"],
    "new_indian_express": ["the new indian express", "new indian express"],
    "hindustan_times": ["hindustan times", "hindustantimes.com", "hindustantimes", "httabloid.com", "httabloid"],
    "livemint": ["livemint", "mint"],
    "the_telegraph": ["the telegraph - calcutta", "the telegraph", "telegraph india"],
    "rediff": ["rediff on the net", "rediff.com", "rediff news", "rediff"],
    "the_tribune": ["the tribune", "tribune india"],
    "outlook": ["outlook india", "outlook"],
    "deccan_herald": ["deccan herald"],
    "the_statesman": ["the statesman"],
    "ndtv": ["ndtv.com", "ndtv"],
    "india_today": ["india today"],
    "asian_age": ["the asian age"],
    "dna_india": ["dna india"],
    "the_pioneer": ["the pioneer"],
    "financial_express": ["the financial express", "financial express"],
    "the_wire": ["the wire"],
    "wire_science": ["the wire science", "the wire"],
    "the_quint": ["the quint", "quint"],
    "the_print": ["theprint", "the print"],
    "scroll": ["scroll.in", "scroll"],
    "alt_news": ["alt news"],
    "firstpost": ["firstpost"],
    "news18": ["news18.com", "news18"],
    "moneycontrol": ["moneycontrol.com", "moneycontrol"],
    "business_standard": ["business standard"],
    "thenewsminute-com": ["the news minute", "tnm"],
    "opindia-com": ["opindia"],
    "newslaundry": ["newslaundry"],
    "countercurrents": ["countercurrents.org", "countercurrents"],
    "medianama": ["medianama"],
    "deccan_chronicle": ["deccan chronicle"],
    "siasat": ["siasat.com", "siasat"],
    "ani": ["ani news", "ani"],
    "sify": ["sify.com", "sify news", "sify"],
    "tehelka": ["tehelka.com", "tehelka"],
    "kashmir_observer": ["kashmir observer"],
    "hans_india": ["the hans india", "hans india"],
    "republic": ["republic world", "republic tv"],
    "aaj_tak": ["aaj tak"],
    "the_ken": ["the ken"],
}
SEP = "[:|\\-–—]"


def _brand_res(brands):
    alt = "|".join(re.escape(b) for b in sorted(brands, key=len, reverse=True))
    # a domain-form brand needs no separator to be recognisable as one:
    # "Budget 2003-04 HindustanTimes.com"
    dotted = "|".join(re.escape(b) for b in sorted(brands, key=len, reverse=True) if "." in b)
    suffix = r"\s*" + SEP + r"\s*(?:" + alt + r")(?:\.com)?\s*$"
    if dotted:
        suffix = r"(?:" + suffix + r"|\s+(?:" + dotted + r")\s*$)"
    return (re.compile(r"^\s*(?:" + alt + r")\s*(?:" + SEP + r"\s*|$)", re.I),
            re.compile(suffix, re.I))


BRAND_RE, BRAND_SUFFIX_RE = _brand_res(BRANDS)
_OUTLET_RES = {slug: _brand_res(b) for slug, b in OUTLET_BRANDS.items()}

# Mastheads followed by a desk name and then the separator, which the brand
# rule above cannot see: Rediff's 1996-2000 "Rediff On The NeT Business News:
# <headline>" (4,898 stories). Applied only for that outlet, or with no outlet.
BANNER_RES = {
    "rediff": re.compile(r"^\s*(?:rediff on the net|rediff\.com)(?:\s+[^:|]{1,40}?)?\s*:\s*", re.I),
    # The Telegraph's 2008-2016 pages: "Calcutta (Kolkata) | Nation | <headline>",
    # and for 786 stories only "Calcutta (Kolkata) | Nation", no headline at all
    "the_telegraph": re.compile(r"^\s*(?:the telegraph\s*[-|:]\s*)?calcutta\s*\(kolkata\)\s*\|\s*"
                                r"[^|]{1,40}?\s*(?:\|\s*|$)", re.I),
}

# A title that is only a dateline, "Chennai, January 7": The Tribune's archive
# (3,165 stories) put the dateline where the headline should be. Generic, so
# recover_titles.py fetches the heading from the page.
DATELINE_TITLE = re.compile(
    r"^[A-Z][A-Za-z .'-]{1,30},\s+(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|"
    r"june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
    r"\s+\d{1,2}$", re.I)

DESK_SUFFIX_RE = re.compile(r"\s+[|\-\u2013\u2014]\s+[A-Z][\w.&' ]{1,30}\sNews\s*$")

# Desk and page names that are not headlines on their own.
DESK_WORDS = {
    "national", "international", "world", "front page", "frontpage", "opinion", "editorial",
    "editorials", "business", "sport", "sports", "cities", "states", "news", "today's paper",
    "archives", "archive", "homepage", "home", "latest news", "breaking news", "calcutta",
    "kolkata", "delhi", "mumbai", "chennai", "bangalore", "hyderabad", "sci-tech",
    "entertainment", "features", "magazine", "market report", "ipo analysis", "columns",
    "letters", "miscellaneous", "southern states", "other states", "elections",
}


def _looks_like_desk(seg):
    s = re.sub(r"\s+", " ", seg.strip().lower()).strip(" :/|-")
    if not s:
        return True
    if s in DESK_WORDS:
        return True
    # "Cities / Bangalore", "Sci-Tech / Energy & Environment", "Today's Paper / BUSINESS"
    parts = [p.strip() for p in s.split("/")]
    if len(parts) > 1 and all(len(p.split()) <= 3 for p in parts):
        return True
    # "Latest News India, World ..." and similar navigation strings
    if re.match(r"^(latest|breaking|top) (news|stories|headlines)\b", s):
        return True
    # "Sport News", "Tamil Nadu / Nagercoil News", "Today's Paper News"
    if re.fullmatch(r"[a-z'&., ]{2,40} news", s) and len(s.split()) <= 4:
        return True
    return False


NAV_HEADING = re.compile(
    r"^(in today'?s paper|today'?s paper|weekly features|city newslines|search|top stories|"
    r"more stories|related stories|related news|latest news(?: from \w+)?|most read|most popular|"
    r"trending|also read|headlines|editor'?s pick|advertisement|sponsored|recommended|you may like|"
    r"from the archives|archives|home|navigation|menu|follow us|share this|top article|"
    r"skip to (?:main )?content|live tv|watch live)\b", re.I)


# Titles that are a whole site's banner or navigation bar, not a story's:
# The Hindu's 2002 archive ("Online edition of India's National Newspaper
# Friday, January 18, 2002 |", 395 stories), Rediff's 1998-2000 bar
# ("NEWSLINKS US EDITION SOUTH ASIA COLUMNISTS ...", 319), and the Hindustan
# Times cricket section's own description.
SITE_BANNER_TITLE = re.compile(
    r"^\s*(?:online edition of india.s national newspaper|newslinks\b|.*\bus edition south asia\b|"
    r"hindustantimes\.com brings you\b)", re.I)

# Whole titles that name the site, edition or a page widget rather than the
# story, found as the most repeated titles of complete stories on 29 October
# 2026: The Tribune's 2000-08 pages ("The Tribune, Chandigarh, India", 790),
# Deccan Herald's 1998 dated banner, the Pioneer's edition banners, and an
# Economic Times fund widget whose name stood in for 81 stories' headlines.
MASTHEAD_TITLE = re.compile(
    r"^\s*(?:the tribune,? chandigarh,? india|the hindustan times|the pioneer\s*(?:>|::)\s*(?:online edition|home)"
    r"|daily pioneer|the statesman news|ndtv cricket|tehelka\.com|\|?\s*deccan herald\s*\|.*"
    r"|.*\bfund direct-growth|\|+)\s*$", re.I)


def drop_title_echo(title, body):
    """The body without the headline that pages repeat inside the article
    container: as its first line, or as the second to fourth line below short
    furniture (Rediff's "Home > News > PTI" breadcrumb, The Hindu's section
    label, Frontline's "COVER STORY"), which goes with it. The result is always
    a suffix of the body, so the removed prefix restores it."""
    if not title or not body:
        return body
    if body.startswith(title + "\n"):
        return body[len(title) + 1:].lstrip("\n")
    t = title.strip()
    # a label and the headline on one line: "Opinion <headline>" (Indian
    # Express), "Front Page <headline>" (The Hindu, 2008)
    first, sep, rest = body.partition("\n")
    if sep and rest.strip() and len(t) >= 15 and first.strip() != t and first.strip().endswith(t):
        label = first.strip()[: -len(t)].strip()
        if label and len(label.split()) <= 6:
            return rest.lstrip("\n")
    lines = body.split("\n", 4)
    for k in (1, 2, 3):
        if k < len(lines) - 1 and lines[k].strip() == t and all(len(x.split()) <= 6 for x in lines[:k]):
            return "\n".join(lines[k + 1:]).lstrip("\n")
    return body


def is_body_prefix(title, body):
    """True for a title that is the body's opening cut mid-line, which
    extraction falls back to when a page has no headline markup."""
    return bool(title and body and len(title) >= 150 and body.startswith(title)
                and body[len(title):len(title) + 1] not in ("\n", ""))


def is_nav_heading(text):
    """Site furniture: navigation labels, and the all-capitals column and desk
    names older pages used as titles ("SPIRITUAL NUGGETS", "ON THE RACK")."""
    t = (text or "").strip()
    m = NAV_HEADING.match(t)
    # the label must be (nearly) the whole text: "Home Minister slams ..." and
    # "Search operation continues at Pathankot" are headlines, not navigation
    if m and len(t[m.end():].split()) <= 2:
        return True
    words = t.split()
    return 0 < len(words) <= 4 and t.isupper()


def headline_of(title, outlet=None):
    """The headline inside a branded title, or None if the title is generic.

    With `outlet` (a slug), only that outlet's brands are stripped, and an
    outlet with no brand list strips none. Without it, any known brand is
    stripped, which suits the collector, whose pages come from known mastheads."""
    if not title:
        return None
    # "Welcome To Outlook Online" heads hundreds of real Outlook pieces: the
    # page title, not the headline
    if (re.match(r"\s*welcome to\b", title, re.I) or is_nav_heading(title) or SITE_BANNER_TITLE.match(title)
            or MASTHEAD_TITLE.match(title)):
        return None
    if DATELINE_TITLE.match(title.strip()):
        return None
    brand_re, suffix_re = (_OUTLET_RES.get(outlet, (None, None)) if outlet
                           else (BRAND_RE, BRAND_SUFFIX_RE))
    t = _html.unescape(re.sub(r"\s+", " ", title)).strip()
    stripped = False
    for slug, banner in BANNER_RES.items():
        if outlet in (None, slug):
            m = banner.match(t)
            if m and len(t[m.end():].split()) >= 2:
                t, stripped = t[m.end():].strip(), True
                break
            if m and not t[m.end():].strip():
                return None         # the banner and nothing else
    m = brand_re.match(t) if brand_re else None
    if m:
        t = t[m.end():].strip()
        stripped = True
    t2 = suffix_re.sub("", t).strip() if suffix_re else t
    if t2 != t:
        t, stripped = t2, True
    # a desk name after the headline: "... | Chandigarh News", "... - India News"
    t2 = DESK_SUFFIX_RE.sub("", t).strip()
    if t2 != t and len(t2.split()) >= 2:
        t, stripped = t2, True
    if not t:
        return None
    if stripped:
        # what follows the brand is a chain of desk names ending in the
        # headline. Cut leading segments while they read as desks, at their
        # separators, so the headline's own colons are left as written.
        while True:
            m = re.search(r"\s*:\s+", t)
            if not m or not _looks_like_desk(t[:m.start()]):
                break
            t = t[m.end():].strip()
        if not t or _looks_like_desk(t):
            return None
    if len(t) < 8 or len(t.split()) < 2:
        return None
    return t


def is_generic(title, outlet=None):
    return headline_of(title, outlet) is None


BYLINE = re.compile(r"^(by|from|written by|posted by|reported by|our (staff|special|own)|staff reporter|"
                    r"special correspondent|agencies|pti|ians|ani|reuters|afp)\b", re.I)


def headline_from_body(body):
    """The body's first line when it reads as a headline, else None.

    Several archives put the headline as the first line of the extracted text
    and nowhere in heading markup (The Telegraph's 2000s pages, Outlook's). A
    first line is accepted only if it is 3-20 words, at most 160 characters,
    does not end like a sentence, and is not a byline, a dateline, a row of
    navigation or a capitalised desk name."""
    from datelines import dateline
    for raw in (body or "").split("\n")[:3]:
        line = re.sub(r"\s+", " ", raw).strip(" |")
        if not line:
            continue
        words = line.split()
        if len(words) < 3:
            continue          # a desk label above the headline ("Punjab")
        if len(words) > 20 or len(line) > 160:
            return None
        if line.endswith((".", ":", ",", ";")) or "|" in line or BYLINE.match(line):
            return None
        if line[0].islower():
            return None       # a fragment from mid-sentence ("for IPCL a")
        if dateline(line)[0] or is_nav_heading(line) or line.isupper():
            return None
        return headline_of(line)
    return None
