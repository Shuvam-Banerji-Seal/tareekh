"""Mark re-captures of the same article so counts can be taken per story.

19,242 bodies appear more than once, always inside a single outlet and never
across two — so this is the same article fetched twice (a Wayback snapshot plus
the live page, http:// and https:// forms of one URL, a ?ref= variant), not
syndication. Since 30 October 2026 two captures are also joined when their URLs
agree once tracking parameters and AMP suffixes are dropped, or when they share
outlet, title, day and opening although their bodies differ by a line: such
pairs turned up in the retrieval pool, graded twice. Left alone it inflates every per-outlet and per-year count by about
8%.

One row per body is elected canonical: the one that carries the most metadata
(date, then byline, then longest body, then lowest id). The rest get
`duplicate_of` pointing at it. Nothing is deleted and `is_complete` is not
touched, so a user can work per-capture or per-story:

    WHERE is_complete = 1                      -- every usable capture
    WHERE is_complete = 1 AND duplicate_of IS NULL   -- one row per story
"""

import argparse
import collections
import hashlib
import logging
import re
import sqlite3

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
WS = re.compile(r"\s+")
OPENING = re.compile(r"[^a-z0-9]+")
MIN_BODY = 200
# query parameters that track a click rather than name a page
TRACKING = re.compile(r"^(utm_\w+|ref|amp|from|fbclid|gclid|cid|ito|mod|src|source|frmapp|pfrom|tid|ncode|"
                      r"cmpid|t_source|t_medium|t_campaign|campaign|medium|infinitescroll|outputtype)$", re.I)


def normal_url(url):
    """The URL with scheme, port, www, tracking parameters and AMP suffixes
    dropped; the fragment is kept, since The Tribune's re-parsed stories are
    told apart by it."""
    import urllib.parse
    p = urllib.parse.urlsplit(url.strip())
    host = (p.hostname or "").lower().removeprefix("www.")
    path = re.sub(r"(/amp)+/?$|/+$", "", p.path) or "/"
    query = "&".join(q for q in p.query.split("&") if q and not TRACKING.match(q.split("=")[0]))
    return f"{host}{path}?{query}#{p.fragment}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=600)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(articles)")}
    if "duplicate_of" not in cols and not args.dry_run:
        conn.execute("ALTER TABLE articles ADD COLUMN duplicate_of INTEGER REFERENCES articles(article_id)")
        conn.commit()

    # captures are joined when any key matches: the same body; the same outlet
    # and URL once tracking parameters and AMP suffixes are dropped; or the same
    # outlet, title, day and opening (a capture whose body differs by a line)
    parent, info = {}, {}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    first = {}
    for aid, title, body, date, author, outlet, url in conn.execute(
        "SELECT article_id, title, body_text, published_date, author, outlet_id, canonical_url "
        "FROM articles WHERE is_complete = 1"
    ):
        if not body:
            continue
        b = WS.sub(" ", body).strip()
        if len(b) < MIN_BODY:
            continue
        parent[aid] = aid
        info[aid] = (aid, len(b), bool(date), bool(author and author.strip()))
        keys = [("body", hashlib.sha256(b.lower().encode("utf-8", "replace")).hexdigest())]
        if url:
            keys.append(("url", outlet, normal_url(url)))
        t = WS.sub(" ", (title or "").lower()).strip()
        if len(t) > 15 and date:
            keys.append(("title", outlet, t, date[:10], OPENING.sub("", b.lower())[:200]))
        for k in keys:
            if k in first:
                ra, rb = find(first[k]), find(aid)
                if ra != rb:
                    parent[rb] = ra
            else:
                first[k] = aid
    groups = collections.defaultdict(list)
    for aid in parent:
        groups[find(aid)].append(info[aid])

    pairs = []
    for k, members in groups.items():
        if len(members) < 2:
            continue
        # richest metadata wins; ties break on the oldest row so the id is stable
        canonical = max(members, key=lambda m: (m[2], m[3], m[1], -m[0]))[0]
        for aid, _, _, _ in members:
            if aid != canonical:
                pairs.append((canonical, aid))

    logger.info("duplicate groups %d, rows marked %d", 
                sum(1 for v in groups.values() if len(v) > 1), len(pairs))

    if args.dry_run:
        logger.info("dry run: nothing written")
        return

    with conn:
        conn.execute("UPDATE articles SET duplicate_of = NULL")
        conn.executemany("UPDATE articles SET duplicate_of = ? WHERE article_id = ?", pairs)

    n = conn.execute(
        "SELECT COUNT(*) FROM articles WHERE is_complete = 1 AND duplicate_of IS NULL"
    ).fetchone()[0]
    logger.info("distinct usable stories: %d", n)
    conn.close()


if __name__ == "__main__":
    main()
