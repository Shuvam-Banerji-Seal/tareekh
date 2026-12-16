"""Second-pass exclusion of rows whose body is not this article's text.

`flag_junk_articles.py` caught login walls, 404s and nav dumps by reading the
body. Hashing the corpus with the title stripped off the front exposed four more
families it could not see, because each row's body looks like prose:

  cloudflare_labyrinth  Cloudflare serves LLM-written decoy pages to suspected
                        bots under /cdn-cgi/. The Countercurrents crawl walked
                        into it and stored 6k decoys as articles. They read as
                        fluent essays on "Xenobotany" and "Tribology", so no
                        error-string test finds them; the URL is the giveaway.
  fabricated            Rows whose URL host is built from the outlet slug
                        (toi.com, the_hindu.com) and whose body is one generated
                        period summary shared by every row in the batch; and
                        rows whose body is a string literal in this repository's
                        own code: archive/scrapers/batch_2009_cdx_*.py,
                        batch_2010_articles*.py and curate_2009_*.py wrote 578
                        such "stories" as source_type 'wayback' with plausible
                        URLs and no capture (found 29 October 2026).
  author_bio            The journalist's staff-bio page extracted in place of
                        the article. Real prose, right outlet, wrong text.
  section_or_index      Section fronts and ?page=N listings, whose body is a
                        run of teasers.

Pages added on 29 October 2026, from the most repeated titles of complete
stories and a reviewer's reading:

  section_or_index      also listings, galleries, market tables and archive
                        indexes ("Top 5 Trending Stocks", "Get a Quote",
                        Outlook's contents pages, The Tribune's dated index
                        and its 2000-08 section pages stored whole)
  whole_page_dump       a 2025-26 site header and navigation stored as the
                        body of an old story's URL (Hindustan Times, 249)
  section_or_index      also, from 30 October 2026, a body that is a run of
                        teasers each followed by its own "Published on Oct 2,
                        2026 19:17 IST" stamp: a Hindustan Times listing served
                        at a removed story's URL, or a section front (5 rows)
                        and The Hindu's 2010-11 slideshow pages, whose body is
                        the list "Latest slideshows in this section" and no
                        caption of their own (303 rows, found by a retrieval
                        assessor)
  section_or_index,     also, from 31 October 2026, author and topic listings,
  author_bio, site_page section roots, player profiles, account and API
                        endpoints, and bodies opening with a 2025-26 site header
                        ("skip to content ..."; whole_page_dump)
  video_or_cartoon      video pages and cartoons, whose text is a caption or
                        other items' teasers
  too_short             fewer than 30 words. The collectors of this release
                        require 90; earlier crawls stored shorter rows, and the
                        13,000 of 30-89 words are mostly real news briefs
                        ("3 more held in Godhra case"), so they are kept

and one that is a straight extraction failure:

  shared_boilerplate    Three or more rows whose bodies are byte-identical once
                        the title is removed, and which point at three or more
                        *different documents*. Identity is the article id in the
                        URL where there is one, the path otherwise, so the many
                        variants of a single story --- ?q_id=33, :80, ?textsize=large,
                        an updated slug in front of the same article5374757.ece ---
                        collapse to one document and are treated as duplicates,
                        while three genuinely different articles sharing one body
                        are an extraction failure and are excluded.

Rows are flagged, never deleted: `is_complete = 0` plus an `exclusion_reason`
so every excluded row explains itself in the release. Run --dry-run first.
"""

import argparse
import collections
import hashlib
import logging
import re
import sqlite3
import urllib.parse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from titles import headline_of, is_nav_heading  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
WS = re.compile(r"\s+")

NON_NEWS_HOSTS = {
    "archive.org", "web.archive.org", "en.wikipedia.org", "wikipedia.org",
    "eci.gov.in", "indiabudget.gov.in", "icc-cricket.com", "api.whatsapp.com",
    "dmca.com", "telegram.me", "plus.google.com", "itunes.apple.com",
    "form.netscape.com", "vip.wordpress.com", "wpvip.com", "motilaloswalmf.com",
    "ezmall.com", "news18.onelink.me", "dubeat.com", "facebook.com",
    "m.facebook.com", "twitter.com", "x.com", "linkedin.com",
}

# Hostnames assembled from an outlet slug rather than the outlet's real domain.
FABRICATED_HOSTS = {
    "toi.com", "the_hindu.com", "outlook.com", "india_today.com",
    "deccan_herald.com", "the_tribune.com", "economic_times.com",
    "indian_express.com", "hindustan_times.com", "the-statesman.net",
}

IP_HOST = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")

# The Internet Archive's own description of a crawl, stored as the article.
ARCHIVE_NOTICE = re.compile(
    r"crawler configuration|crawl start date|number of unique urls"
    r"|wide crawl with initial seedlist|these crawls are part of an effort"
    r"|the main site for archive team"
    r"|alexa internet has been donating their crawl data"
    r"|the internet archive discovers and captures web pages", re.I)

INDEX_TITLE = re.compile(
    r"page \d+ of \d+"
    r"|archives?\s*[-–]\s*page \d+"
    r"|\bnews archives\b"
    r"|breaking news headlines"
    r"|latest (english |hindi )?news[,|].{0,40}breaking news"
    r"|^(latest|top) .{0,40}news, .{0,40}(news|updates)$",
    re.I,
)

ARTICLE_ID = re.compile(r"\d{5,}")

# The same pages recognised by their whole title once the brand is stripped:
# "About Us : HindustanTimes.com" is the site's About page, not a story.
SITE_TITLE = re.compile(
    r"^\s*(?:(?i:about us|contact us|online contact us|press releases?|privacy policy|"
    r"terms of (?:use|service)|terms (?:and|&) conditions|advertise with us|careers|feedback|"
    r"disclaimer|site ?map|subscribe|newsletter sign ?up|editorial policy)"
    r"|About [A-Z]{2,}[\w.]*)\s*$")

# Site pages at the root of the path: policy, about, subscription. Title rules
# were tried and rejected, since "Code of ethics for digital news websites" and
# "Iran-Israel war latest news: ..." are real stories; the URL is unambiguous.
SITE_PAGE = re.compile(
    r"^/(?:editorial-policy|privacy-policy|privacy|terms-and-conditions|terms-of-use|"
    r"terms-of-service|about-us|about|contact-us|contact|cookie-policy|disclaimer|"
    r"advertise-with-us|advertise|careers|subscribe[\w-]*|methodology[\w-]*|"
    r"code-of-conduct|grievance[\w-]*|full-coverage|our-team|team|support-us|donate)/?$", re.I)

INDEX_URL = re.compile(
    r"[?&]page=\d+"
    r"|/page/\d+"
    r"|[?&]modal=login"
    r"|10question\.asp"
    r"|[?&]listauth="
    # The Hindu's per-page headline indexes (/2002/10/12/01hdline.htm) and the
    # dated index pages of other date-path outlets: a run of teasers, no story
    r"|/\d{2}hdline\.htm$"
    r"|/(?:index|default)\.(?:s?html?|asp|php)$"
    r"|/share\.php\?"
    r"|/sharer(\.php)?\?"
    # listings, galleries, quote pages and archive indexes
    r"|/articlelist/|/archivelist/|/news-topic/|/companyid-\d+|archivecontents\.asp"
    # topic and news-list pages (Economic Times, Outlook, Scroll, Aaj Tak), found
    # by the re-fetch check of 30 October 2026
    r"|/newslist/|/topic/"
    r"|/day-in-pictures/|ndtv\.com(?::\d+)?/album/|boomlive\.in/fact-check/?$"
    r"|tribuneindia\.com(?::\d+)?/\d{4}/\d{2}[a-z]{3}\d{2}/?$",
    re.I,
)

# Whole titles of the same pages, where the URL does not give them away.
LISTING_TITLE = {
    "top 5 trending stocks", "images from india and around the world", "images from news events of the day",
    "latest slideshows in this section", "get a quote", "outlookindia.com : contents of the outlook magazine",
    "tribuneindia...index", "the times of india: archives", "news headings", "epaper: online replica of print",
    "companies name prev_close closing", "risc corporate announcements", "a quick view",
    "fact check: debunking fake news, ai deepfakes & viral claims | boom",
    "tweets by timeslitfestdeltweets by timeslitfestkol", "for the latest news from india", "ndtv.com",
}

# The Tribune's 2000-08 section pages, stored whole under the masthead title:
# a page of this length holds several stories, not one.
TRIBUNE_PAGE = re.compile(r"^\s*the tribune,? chandigarh,? india\s*$", re.I)
TRIBUNE_PAGE_WORDS = 1500

# A 2025-26 site header in front of an old URL's body: the live page's chrome
# ("Fri, Oct 2, 2026 / New Delhi / ... / E-Paper / Subscribe ...") extracted
# in place of the story.
PAGE_CHROME = re.compile(r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun), [A-Z][a-z]{2} \d{1,2}, 20\d\d\n")

# A run of teasers, each with its own stamp line: a listing, not a story. No
# story of the collection prints more than one such line.
TEASER_STAMP = re.compile(r"^(?:Published|Updated) on [A-Z][a-z]{2} \d{1,2}, \d{4}", re.M)
TEASER_STAMPS = 3
# The Hindu's slideshow pages: a list of other slideshows, then navigation
SLIDESHOW_LIST = re.compile(r"^\s*Latest slideshows in this section\b", re.I)

# Pages that are not stories, found by a reviewer's URL scan on 31 October
# 2026: author and topic listings (Alt News, Countercurrents), a player's
# profile dated by his birthday (NDTV), account and API endpoints (EPW's
# /user/password, The Quint's /api/v1/), section roots (/international/), video
# pages (The Quint, The Times of India's videoshow, India Today; the text is a
# caption or other videos' teasers) and cartoons
LISTING_URL = re.compile(r"/topics?/[^/?#]+/?$"
                         r"|^https?://[^/]+/(?:[a-z-]+/)?(?:news|international|world|india|national|"
                         r"sports?|business|entertainment|opinion)/?$", re.I)
PROFILE_URL = re.compile(r"/author/[^/?#]+/?$|playerprofile", re.I)
ENDPOINT_URL = re.compile(r"/user/(?:login|logout|password|register)\b|/api/", re.I)
MEDIA_URL = re.compile(r"/videos?/|/videoshow/|/cartoon/", re.I)
# Sify's shopping pages (product, category and affiliate listings) and its
# home page under tracking parameters, collected as stories by the earlier crawls
SHOP_URL = re.compile(r"sify\.com(?::\d+)?/(?:[^?#]*/)?(?:affiliates/|product_detail\.php|category\.php)"
                      r"|sify\.com(?::\d+)?/?\?reason=", re.I)
# a 2025-26 Indian Express header in front of an old story's body
SKIP_TO_CONTENT = re.compile(r"^\s*skip to content\b", re.I)

MIN_WORDS = 30


def code_literals(root):
    """Opening 120 characters (whitespace-normalised, lower-cased) of every
    string literal of 150 characters or more in the repository's Python code.
    A body that opens with one was written by a script, not collected."""
    import ast
    skip = {".git", ".venv", ".venv-dense", "data", "node_modules", "artifact-anon", "__pycache__"}
    out = {}
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skip]
        for fn in files:
            if not fn.endswith(".py"):
                continue
            path = os.path.join(base, fn)
            try:
                tree = ast.parse(open(path, encoding="utf-8", errors="replace").read())
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) >= 150:
                    n = WS.sub(" ", node.value).strip().lower()
                    if len(n) >= 150 and " " in n:
                        out[n[:120]] = os.path.relpath(path, root)
    return out


def written_by_code(title, body, literals):
    b = WS.sub(" ", body).strip().lower()
    t = WS.sub(" ", title or "").strip().lower()
    if b[:120] in literals:
        return True
    return bool(t and b.startswith(t) and b[len(t):].lstrip(" .:-—–")[:120] in literals)

# Indic text in a legacy font (Hindustan Dainik's 2000s pages): Devanagari
# mapped onto Latin-1 code points, unreadable as text. Same test as the
# collector's legacy_font(): over 15% of the first 3,000 characters' letters in
# the range À-ÿ, with at least 200 letters.
LATIN1_LETTER = re.compile(r"[\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff]")
ANY_LETTER = re.compile(r"[A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff]")


# UTF-8 Devanagari read as Latin-1 leaves "à¤"/"à¥" (lead bytes E0 A4/A5): a
# different defect, often a few Hindi words inside an English story, and not
# grounds for exclusion
DEVANAGARI_MOJIBAKE = re.compile(r"à[¤¥]")


def legacy_font(body):
    head = (body or "")[:3000]
    hi = len(LATIN1_LETTER.findall(head))
    if hi < 30 or len(DEVANAGARI_MOJIBAKE.findall(head)) >= 5:
        return False
    # a font encoding uses many distinct Latin-1 letters (æ Ú Ü × ¿ Õ ...);
    # mojibake of UTF-8 Indic text or of dropped-byte runs is dominated by its
    # lead byte ("à" for Telugu or Malayalam, "â" for a ──── rule)
    found = collections.Counter(LATIN1_LETTER.findall(head))
    if len(found) < 8 or found.most_common(1)[0][1] > 0.5 * hi:
        return False
    letters = len(ANY_LETTER.findall(head))
    return letters >= 200 and hi / letters > 0.15


# Reader-comment pages: the Times of India's 2005 /opinions/<id>.cms pages are
# the comment thread under a story, stored with the thread's placeholder as the
# title and the site's navigation as the body.
COMMENT_TITLE = re.compile(
    r"^\s*(?:no comment has been posted for this article yet|"
    r"be the first to post an opinion on this article)\.?\s*$", re.I)
COMMENT_URL = re.compile(r"timesofindia\.indiatimes\.com(?::\d+)?/opinions/-?\d+\.cms", re.I)

# Paid and press-release sections, which outlets publish but do not report:
# Deccan Herald's Brandspot ("Buy Gmail Accounts in Bulk"), The Quint's Brand
# Studio, The Hindu's BrandHub, ET Brandwire, ThePrint's BrandIt and ANI press
# releases, Indian Express /article/brand/ fundraisers. Matched on a whole path
# section, so a news story whose slug says "sponsored" is not touched.
SPONSORED_URL = re.compile(
    r"(?:deccanherald\.com/(?:brandspot|brandpr|dhbrandpr[a-z-]*|dhbrandspot[a-z-]*)/"
    r"|hindustantimes\.com/(?:brand-post|brand-stories|advertorial)/"
    r"|indianexpress\.com/article/(?:brand/|(?:[a-z0-9-]+/)*sponsored-[a-z0-9-]+/[a-z0-9])"
    r"|indiatimes\.com/(?:[^/?#]+/)*(?:sponsored-articles|brandwire)/"
    r"|thequint\.com/brandstudio/"
    r"|thehindu\.com/(?:brandhub/|(?:[^/?#]+/)*pr-release/)"
    r"|theprint\.in/(?:brandit|ani-press-releases)/"
    r"|newindianexpress\.com/(?:[^/?#]+/)*press-releases/"
    r"|morungexpress\.com/advertorial-)", re.I)

# "<Name> is a Senior Correspondent at The Indian Express, based in Pune..."
BIO_OPENING = re.compile(
    r"^[A-Z][\w.’'-]+(?:\s+[A-Z][\w.’'-]+){0,3}\s+is\s+(?:an?|the)\s+"
    r"(?:[\w-]+\s+){0,4}"
    r"(?:Correspondent|Editor|Reporter|Journalist|Writer|Anchor|Columnist|Photojournalist)\b",
    re.I,
)
BIO_EMPLOYER = re.compile(
    r"\b(?:at|with|for)\s+(?:The\s+)?"
    r"(?:Indian Express|Hindustan Times|The Hindu|Times of India|NDTV|The Quint|"
    r"The Print|The Wire|BOOM|Deccan Herald|Business Standard)\b",
    re.I,
)


def host_of(url):
    m = re.match(r"https?://([^/?#]+)", url or "")
    if not m:
        return ""
    h = m.group(1).lower()
    h = re.sub(r"^www\d*\.", "", h)
    return re.sub(r":\d+$", "", h)


def registrable(host):
    p = host.split(".")
    if len(p) <= 2:
        return host
    if p[-1] == "in" and p[-2] in ("co", "com", "net", "org", "gov", "ac"):
        return ".".join(p[-3:])
    return ".".join(p[-2:])


def document_key(url):
    """What document a URL points at, ignoring the ways one can be spelled."""
    u = re.sub(r"[?#].*$", "", url or "")
    u = re.sub(r"^https?://", "", u)
    u = re.sub(r"^www\d*\.", "", u)
    u = re.sub(r":\d+", "", u, count=1)
    ids = ARTICLE_ID.findall(u)
    return ("id", ids[-1]) if ids else ("path", u.rstrip("/").lower())


# One story under several paths (nested date paths, several city sections, its
# AMP and API copies) shares its headline and its URL's slug: a duplicate
# capture, not boilerplate, and mark_duplicates.py keeps one copy. A slug counts
# with three or more words, or with two that both stand in the headline (a
# front_page.htm shared by many dates does not). Listings, galleries and venue
# pages share both too, so their paths stay with the boilerplate rule, as do
# pages under ONE_STORY_MIN_WORDS.
LISTING_PATH = re.compile(r"/(news-topic|tags?|topics?|authors?|search|category|venues?|videos?|photos?|"
                          r"photogallery|gallery|slideshow|articleshowpics)/", re.I)
ONE_STORY_MIN_WORDS = 90
# a page named for its subject (a ground, a player) repeats its slug as its
# headline; as a story it needs more words than a reference card has
NAMED_PAGE_MIN_WORDS = 300
# a product's description standing in for a weekly column's body (ET)
PRODUCT_BLURB = re.compile(r"^\s*Stock Reports Plus, powered by Refinitiv")


def url_slug(url):
    """The URL path's wordiest segment, without extension or trailing id: the slug."""
    path = urllib.parse.urlsplit(re.sub(r"^(https?:)?//", "https://", url or "")).path
    best = None
    for seg in path.split("/"):
        s = re.sub(r"\.(html?|cms|ece|php|aspx?)$", "", seg.lower())
        s = re.sub(r"[-_]?(article)?\d{5,}$", "", s)
        s = re.sub(r"-\d{1,2}$", "", s)      # french-connection-2: a later copy's slug
        words = [w for w in re.split(r"[-_]+", s) if w and not w.isdigit()]
        if len(words) >= 2 and (best is None or len(words) > len(best[1])):
            best = (s, words)
    return best


def one_story(members):
    """members: (title, url, words, body opening) of rows sharing a title-stripped body."""
    if any(PRODUCT_BLURB.match(b or "") for _, _, _, b in members):
        return False
    titles = {WS.sub(" ", t or "").strip().lower() for t, _, _, _ in members}
    if len(titles) != 1 or not next(iter(titles)):
        return False
    slugs = [url_slug(u) for _, u, _, _ in members]
    if None in slugs or len({sl[0] for sl in slugs}) != 1:
        return False
    words = slugs[0][1]
    title_words = set(re.findall(r"[a-z0-9]+", next(iter(titles))))
    if len(words) < 3 and not all(w in title_words for w in words):
        return False
    least = min(n for _, _, n, _ in members)
    if set(words) == title_words and least < NAMED_PAGE_MIN_WORDS:
        return False
    return not any(LISTING_PATH.search(u or "") for _, u, _, _ in members) and least >= ONE_STORY_MIN_WORDS


def tail_hash(title, body):
    """sha256 of the body with a leading copy of the title removed."""
    if not body:
        return None
    b = WS.sub(" ", body).strip()
    t = WS.sub(" ", title or "").strip()
    if t and b.lower().startswith(t.lower()):
        b = b[len(t):].lstrip(" .:-—–")
    if len(b) < 120:
        return None
    return hashlib.sha256(b.encode("utf-8", "replace")).hexdigest()


SAME_ARTICLE = re.compile(r"(?:/article1?-?|/articleshow/)(\d{5,})\.(?:ece|aspx|cms)\b", re.I)


def restorable(conn):
    """Groups of rows excluded as shared_boilerplate that the rule as it now stands
    would keep: one story under several paths (one_story(), added after the first
    runs), or one article id under every URL (an earlier run counted its paths as
    different articles; found by the twenty-second review, 2 November 2026).
    Returns a list of groups, each a list of (article_id, (title, url, words, opening))."""
    groups = collections.defaultdict(list)
    for aid, url, title, body in conn.execute(
            """SELECT article_id, canonical_url, title, body_text FROM articles
               WHERE exclusion_reason = 'shared_boilerplate'"""):
        k = tail_hash(title, body)
        if k:
            groups[k].append((aid, (title, url, len((body or "").split()), (body or "")[:200])))

    def kept_now(ms):
        if one_story([m for _, m in ms]):
            return True
        # one document: every URL names the same article id, in a form that is
        # surely one (document_key() also reads a date folder or "Apr12006" as an
        # id, and loses one carried in a query, so it is not trusted here)
        ids = {(SAME_ARTICLE.search(m[1] or "") or [None, None])[1] for _, m in ms}
        return len(ids) == 1 and None not in ids
    return [ms for ms in groups.values() if kept_now(ms)]


def restore_one_story(conn, dry_run):
    """Return to the collection the rows restorable() finds (is_complete = 1, no
    exclusion reason); mark_duplicates.py then keeps one copy. The kept copy also
    needs the title, crawl-date and evidence passes: run the rest of make clean-db."""
    groups = restorable(conn)
    back = [(aid, m) for ms in groups for aid, m in ms]
    logger.info("%d groups the rule now keeps (one story under several paths or one document), %d rows",
                len(groups), len(back))
    for aid, (title, url, _, _) in sorted(back):
        logger.info("  %d  %s  %s", aid, (title or "")[:50], (url or "")[-60:])
    if dry_run:
        logger.info("dry run: nothing written")
        return
    import datetime
    import json
    at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    with conn:
        conn.executemany("UPDATE articles SET is_complete = 1, exclusion_reason = NULL WHERE article_id = ?",
                         [(aid,) for aid, _ in back])
        conn.executemany(
            """INSERT INTO provenance (article_id, source_url, source_type, crawl_id, fetched_at, parser_version, notes)
               VALUES (?, ?, 'exclusion_review', 'restore_one_story', ?, 'flag_nonarticle_rows/one_story', ?)""",
            [(aid, f"restore-one-story:{url}", at, json.dumps({"old_exclusion_reason": "shared_boilerplate",
                                        "rule": "one story under several paths, or one document: the rule now keeps it"}))
             for aid, (_, url, _, _) in back])
    logger.info("restored %d rows; run mark_duplicates.py next", len(back))


def refile_manual(conn, dry_run):
    """File as `fabricated` the rows a script wrote straight into the table
    (source_type 'manual') that an earlier run had excluded as non_news_source.

    The September pass excluded 1996 summaries that generate_1996_synthetic*.py,
    create_1996_articles.py and scrape_1996_v3.py (archive/scrapers/) wrote under
    election-office, Wikipedia, archive.org/details and similar URLs as pages of
    non-news hosts; they were never collected, so the release withholds their
    text like any fabricated row (round-41 review). Each row gets a provenance
    record with its old reason. Idempotent: rows already filed are left alone."""
    import datetime
    import json
    rows = conn.execute("""SELECT article_id, canonical_url FROM articles
                           WHERE source_type = 'manual' AND is_complete = 0
                             AND exclusion_reason = 'non_news_source'""").fetchall()
    logger.info("%d script-written rows filed as non_news_source to re-file as fabricated", len(rows))
    if dry_run or not rows:
        return len(rows)
    at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    with conn:
        conn.executemany("UPDATE articles SET exclusion_reason = 'fabricated' WHERE article_id = ?",
                         [(aid,) for aid, _ in rows])
        conn.executemany(
            """INSERT INTO provenance (article_id, source_url, source_type, crawl_id, fetched_at, parser_version, notes)
               VALUES (?, ?, 'exclusion_review', 'refile_manual', ?, 'flag_nonarticle_rows/refile_manual', ?)""",
            [(aid, f"refile-manual:{url}", at, json.dumps({"old_exclusion_reason": "non_news_source",
                                        "rule": "source_type manual: written by a script, not collected"}))
             for aid, url in rows])
    logger.info("re-filed %d rows as fabricated", len(rows))
    return len(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--restore-one-story", action="store_true",
                    help="return to the collection the rows an earlier run excluded as shared_boilerplate "
                         "that one_story() finds to be one story under several paths (mark_duplicates.py "
                         "then keeps one copy); each restored row gets a provenance record")
    ap.add_argument("--refile-manual", action="store_true",
                    help="only re-file as fabricated the script-written (manual) rows an earlier run "
                         "excluded as non_news_source; main runs this step too")
    ap.add_argument("--min-group", type=int, default=3,
                    help="rows sharing a title-stripped body before it counts as boilerplate")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA journal_mode=WAL")

    cols = {r[1] for r in conn.execute("PRAGMA table_info(articles)")}
    if "exclusion_reason" not in cols and not args.dry_run:
        logger.info("adding articles.exclusion_reason")
        conn.execute("ALTER TABLE articles ADD COLUMN exclusion_reason TEXT")
        conn.commit()

    if args.restore_one_story:
        restore_one_story(conn, args.dry_run)
        return
    refile_manual(conn, args.dry_run)
    if args.refile_manual:
        return

    rows = conn.execute(
        "SELECT article_id, canonical_url, title, body_text, source_type FROM articles WHERE is_complete = 1"
    ).fetchall()
    logger.info("scanning %d rows currently marked complete", len(rows))

    reason = {}
    groups = collections.defaultdict(list)
    # a title repair_title_echo.py cleared still tells what the page was
    old_title = {aid: t for aid, t in conn.execute(
        """SELECT article_id, json_extract(notes, '$.old_title') FROM provenance
           WHERE parser_version LIKE 'repair_title_echo/%' AND json_valid(notes)
             AND json_extract(notes, '$.old_title') IS NOT NULL""")}
    literals = code_literals(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    logger.info("%d long string literals in the repository's code", len(literals))

    for aid, url, title, body, source in rows:
        u = url or ""
        h = host_of(u)
        r = None
        if body and written_by_code(title, body, literals):
            r = "fabricated"
        elif "/cdn-cgi/" in u:
            r = "cloudflare_labyrinth"
        elif h in FABRICATED_HOSTS:
            r = "fabricated"
        elif source == "manual":
            # ten 1996 "stories" written into the table by hand-run scripts,
            # not collected: invented URLs (indianexpress.com/article/politics/
            # 1996-...), ~200-word summaries, no capture and no collection date,
            # one titled "Latur Earthquake Rehabilitation: One Year Later" in
            # 1996 for an earthquake of 1993
            r = "fabricated"
        elif h in NON_NEWS_HOSTS or registrable(h) in NON_NEWS_HOSTS or IP_HOST.match(h):
            r = "non_news_source"
        elif SPONSORED_URL.search(u):
            r = "sponsored_or_press_release"
        elif INDEX_URL.search(u) or (title and INDEX_TITLE.search(title)):
            r = "section_or_index"
        elif LISTING_URL.search(u):
            r = "section_or_index"
        elif PROFILE_URL.search(u):
            r = "author_bio"
        elif ENDPOINT_URL.search(u) or SHOP_URL.search(u):
            r = "site_page"
        elif MEDIA_URL.search(u):
            r = "video_or_cartoon"
        elif body and SKIP_TO_CONTENT.match(body):
            r = "whole_page_dump"
        elif WS.sub(" ", title or old_title.get(aid) or "").strip().lower() in LISTING_TITLE:
            r = "section_or_index"
        elif (TRIBUNE_PAGE.match(title or old_title.get(aid) or "")
              and len((body or "").split()) >= TRIBUNE_PAGE_WORDS):
            r = "section_or_index"
        elif body and (len(TEASER_STAMP.findall(body)) >= TEASER_STAMPS or SLIDESHOW_LIST.match(body)):
            r = "section_or_index"
        elif body and PAGE_CHROME.match(body) and "E-Paper" in body[:600]:
            r = "whole_page_dump"
        elif SITE_PAGE.match(urllib.parse.urlsplit(u).path or "/"):
            r = "site_page"
        elif title and SITE_TITLE.match(headline_of(title) or title):
            r = "site_page"
        elif title and (COMMENT_TITLE.match(title) or (COMMENT_URL.search(u) and is_nav_heading(title))):
            r = "comment_page"
        elif body and legacy_font(body):
            r = "legacy_font"
        elif body and ARCHIVE_NOTICE.search(body[:400]):
            r = "archive_crawl_notice"
        elif body and BIO_OPENING.match(WS.sub(" ", body[:300]).strip()) and BIO_EMPLOYER.search(body[:700]):
            r = "author_bio"
        elif len((body or "").split()) < MIN_WORDS:
            r = "too_short"

        if r:
            reason[aid] = r
        else:
            k = tail_hash(title, body)
            if k:
                groups[k].append((aid, document_key(u), (title, u, len((body or "").split()), (body or "")[:200])))

    for k, members in groups.items():
        if len(members) < args.min_group:
            continue
        if len({d for _, d, _ in members}) < args.min_group:
            continue  # one document spelled several ways = a duplicate capture
        if one_story([m for _, _, m in members]):
            continue  # one story under several paths = a duplicate capture
        for aid, _, _ in members:
            reason[aid] = "shared_boilerplate"

    counts = collections.Counter(reason.values())
    logger.info("flagging %d rows", len(reason))
    for k, v in counts.most_common():
        logger.info("  %-22s %6d", k, v)

    by_outlet = collections.Counter(
        r[0] for r in conn.execute(
            "SELECT o.slug FROM articles a JOIN outlets o USING(outlet_id) WHERE a.article_id IN (%s)"
            % ",".join(str(i) for i in list(reason)[:100000])
        )
    ) if reason else collections.Counter()
    logger.info("most affected outlets: %s", by_outlet.most_common(8))

    if args.dry_run:
        logger.info("dry run: nothing written")
        return

    with conn:
        conn.executemany(
            "UPDATE articles SET is_complete = 0, exclusion_reason = ? WHERE article_id = ?",
            [(r, a) for a, r in reason.items()],
        )
        # Explain the rows the first pass excluded, so no excluded row is unlabelled.
        conn.execute(
            "UPDATE articles SET exclusion_reason = 'junk_first_pass' "
            "WHERE is_complete = 0 AND exclusion_reason IS NULL"
        )

    usable, total = conn.execute(
        "SELECT SUM(is_complete), COUNT(*) FROM articles"
    ).fetchone()
    logger.info("usable %d of %d (%.1f%%)", usable, total, 100 * usable / total)
    conn.close()


if __name__ == "__main__":
    main()
