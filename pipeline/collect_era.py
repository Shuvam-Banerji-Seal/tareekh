"""Fill thin (outlet, year) cells from archived captures, era by era.

This replaces collect_panel.py for historical filling, which could not reach
the years it was written for. Its prefixes were the outlets' post-2010 URL
schemes, its generic article test rejected the older ones (Rediff's
/news/1998/0511pok.htm and Times of India's articleshow.cms?art_id= both fail
it), and its single prefix per outlet let the CDX index's alphabetical
truncation reduce a year to its first few weeks. era_sources.py explains the
sharding; this module is the fetch, parse and write side.

Three choices are made for provenance rather than speed.

  * The archived capture is fetched first, and the live page only as a
    fallback. The capture is the version that existed at the time, its
    timestamp is recorded in wayback_timestamp, and it puts no load on the
    publisher. A row from a capture cites an immutable snapshot; where no
    capture serves, the live page is read instead (about 70 rows, recorded
    with source_type 'live' in provenance), without a robots.txt check.
  * Publication dates come from the URL where the scheme encodes one, then from
    the page's printed dateline, then from its metadata (refused when it says
    1 January), and are otherwise left NULL (choose_date). The previous collector
    wrote "<year>-06-15" when no date was found, which counted a story in the
    year it happened to be archived; a NULL keeps it out of the panel instead.
  * Outlets are never created. Every URL comes from a prefix belonging to the
    cell's outlet, so the outlet is known; the old resolver minted a new outlet
    for every unrecognised host (www1.timesofindia..., host:port strings).

One writer at a time, briefly: worker threads only fetch and parse, and each
cell's inserts happen on the main thread under an exclusive lock on
data/.writer.lock, held for those inserts only (WriterLock), so other writers
such as collect_live.py --ingest get in between cells. Touch data/ecir/STOP to
stop after the current cell.
"""

import argparse
import calendar
import collections
import datetime
import fcntl
import html
import json
import logging
import os
import random
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import ftfy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collect_topic_articles import QUALITY_SQL, compute_hash, parse_html  # noqa: E402
from era_sources import LIVE_COVERED, MONTH_ABBR, SOURCES  # noqa: E402
from titles import headline_of, is_nav_heading  # noqa: E402
from datelines import dateline, html_text  # noqa: E402
# pacing, the breaker and charset handling are shared with the recovery passes
from pacing import (BREAKER, CDX_INTERVAL, LIVE_INTERVAL, PACER, UA,  # noqa: E402,F401
                    WAYBACK_INTERVAL, Redirected, decode, http_get)

DB_PATH = "data/news.db"
LOCK_PATH = "data/.writer.lock"
STATE_DIR = "data/ecir"
STOP_FILE = os.path.join(STATE_DIR, "STOP")
CELL_LOG = os.path.join(STATE_DIR, "collect_cells.jsonl")
PARSER_VERSION = "collect_era/7"
# Below this a page is a teaser, splash or stub. The corpus's tenth percentile
# is 131 words, so the floor costs few genuine briefs.
MIN_WORDS = 90

# Outlet names in era_sources -> outlet slugs in the database. Names were
# rewritten by canonicalize_outlets.py, slugs were not.
OUTLET_SLUG = {
    "The Hindu": "the_hindu", "The Telegraph": "the_telegraph", "Rediff": "rediff",
    "Times of India": "toi", "Indian Express": "indian_express",
    "Hindustan Times": "hindustan_times",
}

os.makedirs(STATE_DIR, exist_ok=True)
# force=True: collect_topic_articles configures logging at import time, and
# without it every line from this collector went to collect_topics.log instead.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(os.path.join(STATE_DIR, "collect_era.log")),
              logging.StreamHandler()],
    force=True,
)
logger = logging.getLogger("collect_era")


# ------------------------------------------------------------------ discovery
CHARS = "abcdefghijklmnopqrstuvwxyz0123456789"


def shard_prefixes(spec, year):
    """Top-level shards for one year: months for date paths, characters otherwise."""
    tpl, shard = spec["prefix"], spec["shard"]
    base = {"Y": f"{year}", "yy": f"{year % 100:02d}"}
    if shard == "days":
        # the template ends in {D}; dropping it gives the month-level prefix,
        # which on most outlets holds fewer captures than one query returns
        for m in range(1, 13):
            fill = dict(base, M=f"{m:02d}", mon=MONTH_ABBR[m - 1])
            yield tpl.replace("{D}", "").format(**fill), ("days", fill)
    elif shard == "letters":
        for c in CHARS:
            yield tpl.format(**base, L=c), ("chars", tpl.format(**base, L=c))
    elif shard == "digits":
        for d in "123456789":
            yield tpl.format(**base, d=d), ("chars", tpl.format(**base, d=d))
    else:
        yield tpl.format(**base), (None, None)


def split(spec, year, how, ctx):
    """Sub-shards of a top-level shard whose query came back truncated."""
    if how == "days":
        last = calendar.monthrange(year, int(ctx["M"]))[1]
        return [spec["prefix"].format(**ctx, D=f"{d:02d}") for d in range(1, last + 1)]
    if how == "chars":
        return [ctx + c for c in CHARS]
    return []


def discover(spec, year, stats, enough, rng, top_limit=1500, sub_limit=400):
    """Archived URLs under a spec for one year, as [(timestamp, original)].

    Two phases, so dense modern outlets do not cost a thousand queries a cell.
    Every top-level shard (month or leading character) is queried first, in
    random order, without splitting. Only if that leaves fewer than `enough`
    rows are the saturated shards split, again in random order, until it does.
    Sparse archives are therefore still read exhaustively, and a saturated
    shard is only ever truncated when the cell already has plenty."""
    rows_out, saturated = [], []
    top = list(shard_prefixes(spec, year))
    rng.shuffle(top)
    for prefix, (how, ctx) in top:
        stats["queries"] += 1
        rows = cdx(prefix, year, spec["capture_filter"], top_limit)
        if rows is None:
            stats["failed"] += 1
            continue
        stats["raw"] += len(rows)
        rows_out.extend(rows)
        if len(rows) >= top_limit and how:
            saturated.append((how, ctx))
    stats["saturated"] += len(saturated)
    rng.shuffle(saturated)
    for how, ctx in saturated:
        if len(rows_out) >= enough:
            break
        subs = split(spec, year, how, ctx)
        rng.shuffle(subs)
        for sub in subs:
            if len(rows_out) >= enough:
                break
            stats["queries"] += 1
            sub_rows = cdx(sub, year, spec["capture_filter"], sub_limit)
            if sub_rows is None:
                stats["failed"] += 1
                continue
            if len(sub_rows) >= sub_limit:
                stats["sub_saturated"] += 1
            stats["raw"] += len(sub_rows)
            rows_out.extend(sub_rows)
    return rows_out


def cdx(prefix, year, capture_filter, limit):
    params = [("url", prefix), ("matchType", "prefix"), ("collapse", "urlkey"),
              ("output", "json"), ("limit", limit), ("fl", "timestamp,original"),
              ("filter", "statuscode:200"), ("filter", "mimetype:text/html")]
    if capture_filter:
        params += [("from", f"{year}0101"), ("to", f"{year}1231")]
    url = "http://web.archive.org/cdx/search/cdx?" + urllib.parse.urlencode(params)
    for attempt in range(4):
        try:
            body = http_get(url, timeout=180, interval=CDX_INTERVAL)
        except Exception as e:
            logger.debug("cdx %s attempt %d: %s", prefix, attempt + 1, e)
            time.sleep(6 * (attempt + 1))
            continue
        if not body.lstrip().startswith("["):
            time.sleep(6 * (attempt + 1))
            continue
        try:
            rows = json.loads(body)
        except json.JSONDecodeError:
            time.sleep(6 * (attempt + 1))
            continue
        return [(r[0], r[1]) for r in rows[1:]]
    return None   # None = the query failed, as distinct from [] = nothing archived


NOISE_PARAMS = ("utm_", "fbclid", "gclid", "zcc", "ref", "headline", "textsize",
                "test", "service", "q_id", "pn", "from", "cmp", "ito", "src")


def dedupe_key(url):
    """One key per document however it was spelled: no scheme, port or www,
    and only the query parameters that identify an article."""
    p = urllib.parse.urlsplit(url)
    host = re.sub(r"^(www\d*|m|amp)\.", "", p.netloc.lower().split(":")[0])
    # Drop the parameters that vary between captures of one page; keep the rest,
    # since on several older schemes (fodname=, art_id=) the query is the identity.
    keep = sorted((k.lower(), v) for k, v in urllib.parse.parse_qsl(p.query)
                  if not k.lower().startswith(NOISE_PARAMS))
    q = "&".join(f"{k}={v}" for k, v in keep)
    return host + p.path.rstrip("/").lower() + ("?" + q if q else "")


def clean_url(url):
    """Canonical form to store: https, no port, no tracking parameters."""
    p = urllib.parse.urlsplit(url)
    host = p.netloc.lower().split(":")[0]
    query = urllib.parse.urlencode(
        [(k, v) for k, v in urllib.parse.parse_qsl(p.query)
         if not k.lower().startswith(("utm_", "fbclid", "gclid", "zcc", "ref"))])
    return urllib.parse.urlunsplit(("https" if p.scheme == "https" else "http",
                                    host, p.path, query, ""))


# ---------------------------------------------------------------------- dates
DATE_PATTERNS = [
    # /2007/01/31223755/...   (LiveMint: day and filing time after the month;
    # first, as the generic /YYYYMMDD/ below would read 31223755 as a date)
    (re.compile(r"livemint\.com(?::\d+)?/((?:19|20)\d{2})/(\d{2})/(\d{2})\d{6}/"), lambda m: (m[1], m[2], m[3])),
    # /news/1996/1511vir.htm   (Rediff in 1996 put the day first: 175 of its
    # URLs read only as day-month, none only as month-day)
    (re.compile(r"rediff\.com(?::\d+)?/(?:[a-z0-9_-]+/)+(1996)/(\d{2})(\d{2})[a-z]"), lambda m: (m[1], m[3], m[2])),
    # /2003/05/01/   (The Hindu, generic)
    (re.compile(r"/((?:19|20)\d{2})/(\d{2})/(\d{2})/"), lambda m: (m[1], m[2], m[3])),
    # /2006/20060501/   (The Tribune)
    (re.compile(r"/((?:19|20)\d{2})(\d{2})(\d{2})/"), lambda m: (m[1], m[2], m[3])),
    # /1060501/asp/, /archive/1000107/   (The Telegraph: 1 + yy + MM + DD)
    (re.compile(r"telegraphindia\.com(?::\d+)?/(?:archive/)?1(\d{2})(\d{2})(\d{2})/"),
     lambda m: (f"20{m[1]}", m[2], m[3])),
    # /news/2003/may/01assam.htm   (Rediff, 2000s)
    (re.compile(r"/news/((?:19|20)\d{2})/([a-z]{3})/(\d{2})[a-z]"),
     lambda m: (m[1], f"{MONTH_ABBR.index(m[2]) + 1:02d}" if m[2] in MONTH_ABBR else None, m[3])),
    # /news/1998/0511pok.htm   (Rediff, 1990s)
    (re.compile(r"/news/((?:19|20)\d{2})/(\d{2})(\d{2})[a-z]"), lambda m: (m[1], m[2], m[3])),
    # fodname=20020916   (Outlook)
    (re.compile(r"fodname=((?:19|20)\d{2})(\d{2})(\d{2})"), lambda m: (m[1], m[2], m[3])),
    # /money/1999/nov/15dalal.htm, /sports/..., /broadband/...   (Rediff, every
    # section, not only /news/; Tehelka's /channels/ane/2000/nov/18/, The New
    # Indian Express's /nation/2025/jul/01/ and Hindustan Times's /2002/Aug/05/
    # the same)
    (re.compile(r"(?:rediff\.com|tehelka\.com|newindianexpress\.com|hindustantimes\.com)(?::\d+)?/"
                r"(?:[a-z0-9_-]+/)*((?:19|20)\d{2})/([a-z]{3})/(\d{1,2})(?!\d)", re.I),
     lambda m: (m[1], f"{MONTH_ABBR.index(m[2].lower()) + 1:02d}" if m[2].lower() in MONTH_ABBR else None, m[3])),
    # /1998/98aug29/sports.htm   (The Tribune, 1998-2000)
    (re.compile(r"tribuneindia\.com(?::\d+)?/((?:19|20)\d{2})/\d{2}([a-z]{3})(\d{2})/"),
     lambda m: (m[1], f"{MONTH_ABBR.index(m[2]) + 1:02d}" if m[2] in MONTH_ABBR else None, m[3])),
    # /story/...-2477379-2023-11-28   (India Today: the slug ends in the date)
    (re.compile(r"indiatoday\.in/.*-\d+-((?:19|20)\d{2})-(\d{2})-(\d{2})/?(?:[?#]|$)"), lambda m: (m[1], m[2], m[3])),
    # /money/1998/0511a.htm   (Rediff, 1990s, every section)
    (re.compile(r"rediff\.com(?::\d+)?/(?:[a-z0-9_-]+/)+((?:19|20)\d{2})/(\d{2})(\d{2})[a-z]"),
     lambda m: (m[1], m[2], m[3])),
    # /news/.../slide-show-1-.../20110527.htm   (Rediff slide shows)
    (re.compile(r"rediff\.com(?::\d+)?/.*/((?:19|20)\d{2})(\d{2})(\d{2})\.htm"), lambda m: (m[1], m[2], m[3])),
    # ...-vd-satheesan20260515214536   (ANI: the slug ends in the filing time)
    (re.compile(r"aninews\.in/.*?((?:19|20)\d{2})(\d{2})(\d{2})\d{6}/?(?:[?#]|$)"), lambda m: (m[1], m[2], m[3])),
    # /fl2106/stories/20040326000106600.htm   (Frontline: the issue's cover date,
    # up to a month after the story went online; see URL_TOLERANCE_DAYS)
    (re.compile(r"frontline\.in(?::\d+)?/fl\d{4}/stories/((?:19|20)\d{2})(\d{2})(\d{2})\d+\.htm"),
     lambda m: (m[1], m[2], m[3])),
]
# A URL date that is an issue's cover date rather than the day of filing
URL_TOLERANCE_DAYS = [(re.compile(r"frontline\.in(?::\d+)?/fl\d{4}/stories/"), 31)]


def date_from_url(url):
    for pat, parts in DATE_PATTERNS:
        m = pat.search(url)
        if not m:
            continue
        y, mo, d = parts(m)
        if not mo:
            continue
        try:
            return datetime.date(int(y), int(mo), int(d)).isoformat()
        except ValueError:
            continue
    return None


def plausible(iso, today=None):
    try:
        d = datetime.date.fromisoformat(iso[:10])
    except (TypeError, ValueError):
        return False
    return datetime.date(1995, 1, 1) <= d <= (today or datetime.date.today())


def choose_date(url, extracted, printed=None, not_after=None):
    """URL, then the page's printed dateline, then metadata, else nothing.

    Metadata comes last and is refused when it says 1 January: that is
    trafilatura's fallback, and measured on the corpus its year was usually
    wrong, most often the archive capture year (fix_placeholder_dates; the
    paper's profile, e01_ecir_profile.py, gives the current share).

    not_after is the day the page was read (the capture's day, or today for a
    live fetch). A story cannot be dated after it, and stored stories were (the
    profile counts them), by a future event in their text ("re-exam on June 21"). A printed date that
    falls on that very day while the metadata gives an earlier one is the
    site's header date, not the story's: Hindustan Times pages print today's
    date at the top, and all 8 HT pages in the 2 October live validation did."""
    from_url = date_from_url(url)
    if from_url and plausible(from_url):
        return from_url, "day", "url"
    meta = extracted[:10] if extracted and plausible(extracted) and extracted[5:10] != "01-01" else None
    if not_after:
        limit = (datetime.date.fromisoformat(not_after) + datetime.timedelta(days=1)).isoformat()
        printed = printed if printed and printed <= limit else None
        meta = meta if meta and meta <= limit else None
        if printed == not_after and meta and meta < printed:
            printed = None
    if printed and plausible(printed):
        return printed, "day", "dateline"
    if meta:
        return meta, "day", "metadata"
    return None, None, None


# --------------------------------------------------------------------- guards
INDEX_TITLE = re.compile(
    r"\b(page \d+ of \d+|headlines?|index|archives?|home ?page|front ?page|"
    r"latest news|breaking news)\b", re.I)
DECOY_TITLE = re.compile(
    r"(journey into the realm|delving into|a deep dive into|unveiling the secrets|"
    r"the uncharted realm|a symphony of)", re.I)


def reject_reason(url, data):
    if "/cdn-cgi/" in url:
        return "cloudflare_labyrinth"
    if not data:
        return "no_body"
    title = data.get("title") or ""
    if DECOY_TITLE.search(title):
        return "decoy_title"
    # Rediff's "Welcome to Rediff.com" interstitial is caught by length, not by
    # its title: Outlook used the same title on hundreds of real articles
    if len(data["body"].split()) < MIN_WORDS:
        return "too_short"
    if len(title) < 60 and INDEX_TITLE.search(title):
        return "index_title"
    lang = (data.get("language") or "en").lower()
    if not lang.startswith("en"):
        return "not_english"
    if legacy_font(data["body"]):
        return "legacy_font"
    return None


def legacy_font(text):
    """Indic text typed in a legacy font rather than Unicode.

    Hindustan Dainik's 2000s pages, archived under hindustantimes.com, set Hindi
    in a font that maps Devanagari onto Latin-1 code points, so the stored text
    reads "¿æÚ ÎàæXUUUU" and passes both the English and the Unicode-script
    language checks. Western European text uses accented letters sparingly;
    more than 15% of letters in À-ÿ marks the font encoding."""
    head = (text or "")[:3000]
    # UTF-8 Devanagari read as Latin-1 ("à¤¸à¥") is mojibake, not a font
    if head.count("à¤") + head.count("à¥") >= 5:
        return False
    letters = [ch for ch in head if ch.isalpha()]
    if len(letters) < 200:
        return False
    hi = collections.Counter(ch for ch in letters if "\u00c0" <= ch <= "\u00ff")
    n = sum(hi.values())
    # a font encoding uses many distinct Latin-1 letters; mojibake is
    # dominated by its lead byte ("à", "â")
    if len(hi) < 8 or hi.most_common(1)[0][1] > 0.5 * n:
        return False
    return n / len(letters) > 0.15



# --------------------------------------------------------------------- titles
# Pre-2010 pages often wrap the headline in a branded <title> ("The Hindu :
# Cities / Bangalore : <headline>") or replace it with the brand ("The Hindu").
# titles.headline_of strips the brand and desk path; when nothing headline-like
# is left, the headline is read from the page's own heading markup.
HEADING = re.compile(
    r"<(h1|h2|h3)[^>]*>(.*?)</\1>"
    r"|<(?:font|span|div|p|td)[^>]*class=[\"']?[^\"'>]*(?:head|title)[^\"'>]*[\"']?[^>]*>(.*?)</",
    re.I | re.S)
TAG = re.compile(r"<[^>]+>")


def headline_from_html(raw):
    """First heading-like element that reads as a headline, or None."""
    for m in HEADING.finditer(raw or ""):
        text = TAG.sub(" ", m.group(2) or m.group(3) or "")
        text = re.sub(r"\s+", " ", html.unescape(text)).strip(" -|:")
        if is_nav_heading(text):
            continue
        if 12 <= len(text) <= 220 and len(text.split()) >= 3 and headline_of(text):
            return headline_of(text)
    m = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', raw or "", re.I)
    return headline_of(html.unescape(m.group(1))) if m else None


# where the body's first line was checked to be the headline (repair_text.py
# found it misfiring on about 3 in 8 pages elsewhere)
FIRST_LINE_OK = re.compile(r"telegraphindia\.com(?::\d+)?/1\d{6}/")


def settle_title(data, raw, url="", prefer_heading=False):
    """Set data['title'] to the headline and record where it came from.

    prefer_heading (an era spec's title="heading") reads the page heading
    before <title>, for eras whose <title> was the section name: Hindustan
    Times pages of 2000-2008 are titled "Project Kashmir", "Budget 2003-04"."""
    title = data.get("title") or ""
    if prefer_heading:
        head = headline_from_html(raw)
        if head:
            data["title"], data["title_source"] = head, "heading"
            return
    head = headline_of(title)
    if head and is_nav_heading(head):
        head, title = None, ""
    if head:
        data["title"], data["title_source"] = head, ("title" if head == title.strip() else "title_stripped")
        return
    head = headline_from_html(raw)
    if head:
        data["title"], data["title_source"] = head, "heading"
        return
    # The Telegraph's 2000s pages carry the headline in no heading markup at all,
    # but trafilatura puts it as the first line of the body ("Death bid in court")
    first = (data.get("body") or "").split("\n", 1)[0].strip()
    if (FIRST_LINE_OK.search(url) and 3 <= len(first.split()) <= 20 and len(first) <= 160
            and not first.endswith((".", ":")) and not is_nav_heading(first) and headline_of(first)):
        data["title"], data["title_source"] = first, "first_line"
        return
    # a brand or a navigation label is worse than no title for retrieval
    data["title"], data["title_source"] = (None, "none") if not headline_of(title) else (title, "generic")


# ---------------------------------------------------------------------- fetch
def fetch(item):
    """Archived capture first, live page second. Returns (data, how) or (None, why).

    Both requests refuse a redirect to a different page (pacing.same_page): a
    dead article URL on the live site that lands on the homepage would
    otherwise be stored under the article's URL."""
    url, ts, prefer_heading = item
    attempts = []
    if ts:
        attempts.append(("wayback", f"https://web.archive.org/web/{ts}id_/{url}", 60, WAYBACK_INTERVAL))
    attempts.append(("live", url, 30, LIVE_INTERVAL))
    redirected = False
    for how, target, timeout, interval in attempts:
        raw = None
        for attempt in range(2 if how == "wayback" else 1):
            try:
                raw = http_get(target, timeout=timeout, interval=interval, check_redirect=True)
                break
            except Redirected:
                redirected = True
                break
            except urllib.error.HTTPError as e:
                if e.code not in (429, 503):
                    break
            except Exception:
                time.sleep(5)
        if raw is None:
            continue
        data = parse_html(raw)
        if not data:
            continue
        # mis-decoded text on the page itself ("â€™"); same repair as repair_text.py
        data["body"] = ftfy.fix_encoding(data["body"])
        if data.get("title"):
            data["title"] = ftfy.fix_encoding(data["title"])
        settle_title(data, raw, url, prefer_heading)
        data["dateline"] = dateline(html_text(raw))[0]
        return data, how
    return None, ("redirected" if redirected else "fetch_failed")


# ----------------------------------------------------------------------- main
def spread_by_month(cands, want, rng):
    by_month = collections.defaultdict(list)
    for c in cands:
        by_month[c["month"]].append(c)
    for v in by_month.values():
        rng.shuffle(v)
    months, picked = sorted(by_month), []
    while len(picked) < want and any(by_month[m] for m in months):
        for m in months:
            if by_month[m] and len(picked) < want:
                picked.append(by_month[m].pop())
    return picked


def stop_requested():
    return os.path.exists(STOP_FILE)


class WriterLock:
    """data/.writer.lock for the duration of one cell's writes.

    The collector used to hold the lock for its whole run, hours with eight
    cells, which left collect_live.py's staged stories and every other writer
    waiting. Fetching needs no lock; only the inserts do. It waits for the lock
    rather than giving up: a check-then-start leaves a gap another writer can
    take, and on 2 October that gap cost a whole validation cell."""

    def __init__(self, wait):
        self.wait = wait

    def __enter__(self):
        self.f = open(LOCK_PATH, "w")
        deadline = time.time() + self.wait
        while True:
            try:
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                if time.time() > deadline:
                    self.f.close()
                    raise SystemExit(f"writer lock still held after {self.wait}s")
                time.sleep(5)

    def __exit__(self, *exc):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", default="1996-2026")
    ap.add_argument("--target", type=int, default=400, help="stories per outlet-year")
    ap.add_argument("--outlets", help="comma-separated subset of era_sources outlets")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--max-cells", type=int, default=0)
    ap.add_argument("--oversample", type=float, default=1.6,
                    help="candidates fetched per story still needed, since some fail")
    ap.add_argument("--probe", action="store_true",
                    help="discovery only: report keep rates and samples, write nothing")
    ap.add_argument("--max-new", type=int, default=0,
                    help="store at most N stories per cell (validation runs)")
    ap.add_argument("--lock-wait", type=int, default=7200,
                    help="seconds to wait for data/.writer.lock before giving up")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--skip-live", action="store_true",
                    help="leave outlet-years in era_sources.LIVE_COVERED to collect_live.py")
    args = ap.parse_args()

    lo, hi = (int(x) for x in args.years.split("-"))
    wanted = {o.strip() for o in args.outlets.split(",")} if args.outlets else set(SOURCES)
    rng = random.Random(args.seed or None)
    run_id = "era-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S")

    conn = sqlite3.connect(DB_PATH, timeout=600)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=600000")
    conn.execute("PRAGMA synchronous=NORMAL")

    slug_id = dict(conn.execute("SELECT slug, outlet_id FROM outlets"))
    missing = [o for o in wanted if OUTLET_SLUG.get(o) not in slug_id]
    if missing:
        raise SystemExit(f"no outlet row for {missing}")

    logger.info("run %s: loading existing URLs", run_id)
    existing = {dedupe_key(u) for (u,) in conn.execute(
        "SELECT canonical_url FROM articles WHERE canonical_url IS NOT NULL")}
    have = collections.Counter()
    for oid, year, n in conn.execute(
        """SELECT outlet_id, substr(published_date,1,4), COUNT(*) FROM articles
           WHERE is_complete = 1 AND duplicate_of IS NULL
             AND published_date GLOB '[12][0-9][0-9][0-9]*' GROUP BY 1, 2"""):
        have[(oid, int(year))] = n

    cells = []
    for outlet in wanted:
        oid = slug_id[OUTLET_SLUG[outlet]]
        for year in range(lo, hi + 1):
            specs = [s for s in SOURCES[outlet] if s["years"][0] <= year <= s["years"][1]]
            live = LIVE_COVERED.get(outlet)
            if args.skip_live and live and live[0] <= year <= live[1]:
                continue
            if specs and have[(oid, year)] < args.target:
                cells.append((have[(oid, year)], outlet, oid, year, specs))
    cells.sort(key=lambda c: (c[0], c[3]))
    if args.max_cells:
        cells = cells[: args.max_cells]
    logger.info("run %s: %d cells below %d stories, %d URLs already held",
                run_id, len(cells), args.target, len(existing))

    totals = collections.Counter()
    for held, outlet, oid, year, specs in cells:
        if stop_requested():
            logger.info("STOP file present; stopping before %s %d", outlet, year)
            break
        t0 = time.time()
        need = args.target - held
        if args.max_new:
            need = min(need, args.max_new)
        found, qstats = [], collections.Counter()
        for spec in specs:
            keep = re.compile(spec["keep"], re.I)
            # raw rows wanted before splitting stops: most are kept by the
            # pattern on date-path schemes, far fewer on slug schemes
            enough = max(int(need * args.oversample * 8), 1500)
            for ts, original in discover(spec, year, qstats, enough, rng):
                p = urllib.parse.urlsplit(original)
                target = p.path + ("?" + p.query if p.query else "")
                if not keep.search(target):
                    continue
                key = dedupe_key(original)
                if key in existing:
                    continue
                found.append({"ts": ts, "url": original, "key": key,
                              "prefer_heading": spec.get("title") == "heading",
                              "month": (date_from_url(original) or ts[:4] + "-" + ts[4:6])[5:7]})
        n_queries, failed_queries, raw_seen = qstats["queries"], qstats["failed"], qstats["raw"]
        uniq = {c["key"]: c for c in found}
        cands = list(uniq.values())
        if args.probe:
            logger.info("PROBE %-15s %d  queries=%d (failed %d, saturated %d/%d) raw=%d kept=%d new",
                        outlet, year, n_queries, failed_queries, qstats["saturated"],
                        qstats["sub_saturated"], raw_seen, len(cands))
            for c in rng.sample(cands, min(4, len(cands))):
                logger.info("      %s  [%s]", c["url"][:110], date_from_url(c["url"]))
            continue

        picked = spread_by_month(cands, int(need * args.oversample), rng)
        logger.info("  %s %d: %d candidates from %d queries (%d failed) in %.0fs; fetching %d",
                    outlet, year, len(cands), n_queries, failed_queries, time.time() - t0, len(picked))
        why = collections.Counter()
        stored, samples, accepted = 0, [], []
        rejected = collections.defaultdict(list)
        # once the cell is full the remaining queued fetches are skipped, not
        # made: the oversample used to cost about a fifth of a cell's requests
        enough = threading.Event()

        def fetch_unless_full(item):
            return (None, "over_target") if enough.is_set() else fetch(item)

        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for i, (c, (data, how)) in enumerate(zip(picked, pool.map(
                    fetch_unless_full, [(c["url"], c["ts"], c["prefer_heading"]) for c in picked])), 1):
                if i % 50 == 0:
                    # a slow cell should be visible in the log, not an hour of silence
                    logger.info("  %s %d: %d/%d fetched, %d accepted, %.0fs; %s", outlet, year, i,
                                len(picked), len(accepted), time.time() - t0, dict(why.most_common(4)))
                if len(accepted) >= need or how == "over_target":
                    why["over_target"] += 1
                    continue
                reason = reject_reason(c["url"], data) if data else how
                if reason:
                    why[reason] += 1
                    # a few of each, so a check-in can see whether a rule is
                    # rejecting real stories
                    if len(rejected[reason]) < 3:
                        rejected[reason].append([c["url"][:160], ((data or {}).get("title") or "")[:90]])
                    continue
                read_on = (f"{c['ts'][:4]}-{c['ts'][4:6]}-{c['ts'][6:8]}" if how == "wayback"
                           else datetime.date.today().isoformat())
                date, precision, date_src = choose_date(c["url"], data.get("date"), data.get("dateline"),
                                                        not_after=read_on)
                accepted.append((c, data, how, date, precision, date_src))
                if len(accepted) >= need:
                    enough.set()

        # the writer lock is held for this cell's inserts only
        with WriterLock(args.lock_wait):
            for c, data, how, date, precision, date_src in accepted:
                body = data["body"]
                url = clean_url(c["url"])
                cur = conn.execute(
                    """INSERT OR IGNORE INTO articles
                       (canonical_url, content_hash, outlet_id, published_date,
                        published_date_precision, title, author, body_text, source_type,
                        collection_date, wayback_timestamp, language, word_count,
                        is_complete, article_type)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1,'news')""",
                    (url, compute_hash(body), oid, date, precision,
                     data.get("title") or None, data.get("author"), body,
                     "wayback" if how == "wayback" else "direct_scrape",
                     datetime.datetime.now().isoformat(timespec="seconds"),
                     c["ts"] if how == "wayback" else None,
                     (data.get("language") or "en")[:5], len(body.split())))
                if not (cur.rowcount and cur.lastrowid):
                    why["duplicate_url"] += 1
                    continue
                aid = cur.lastrowid
                conn.execute(QUALITY_SQL, (aid,))
                conn.execute(
                    """INSERT OR IGNORE INTO provenance
                       (article_id, source_url, source_type, crawl_id, raw_response_code,
                        content_type, fetched_at, parser_version, notes)
                       VALUES (?,?,?,?,?,?,?,?,?)""",
                    (aid, (f"https://web.archive.org/web/{c['ts']}/{c['url']}"
                           if how == "wayback" else c["url"]),
                     how, run_id, 200, "text/html",
                     datetime.datetime.now().isoformat(timespec="seconds"), PARSER_VERSION,
                     json.dumps({"cell": [outlet, year], "date_source": date_src,
                                 "title_source": data.get("title_source")})))
                existing.add(c["key"])
                stored += 1
                if len(samples) < 4:
                    samples.append({"id": aid, "url": url[:160], "title": (data.get("title") or "")[:90],
                                    "date": date, "date_src": date_src, "words": len(body.split()),
                                    "title_src": data.get("title_source")})
                why["stored_" + (date_src or "undated")] += 1
            conn.commit()
        totals["stored"] += stored
        totals["cells"] += 1
        rec = {"run": run_id, "outlet": outlet, "year": year, "held_before": held,
               "need": need, "queries": n_queries, "failed_queries": failed_queries,
               "raw": raw_seen, "saturated": qstats["saturated"],
               "sub_saturated": qstats["sub_saturated"], "candidates": len(cands), "fetched": len(picked),
               "stored": stored, "outcomes": dict(why), "samples": samples,
               "rejected_samples": dict(rejected),
               "seconds": round(time.time() - t0, 1),
               "at": datetime.datetime.now().isoformat(timespec="seconds")}
        with open(CELL_LOG, "a") as f:
            f.write(json.dumps(rec) + "\n")
        logger.info("%-15s %d  +%d (had %d, need %d; %d candidates, %d fetched; %s) %.0fs",
                    outlet, year, stored, held, need, len(cands), len(picked),
                    ", ".join(f"{k}={v}" for k, v in why.most_common(5)), time.time() - t0)

    logger.info("run %s done: %d cells, %d stories stored", run_id, totals["cells"], totals["stored"])
    conn.close()


if __name__ == "__main__":
    main()
