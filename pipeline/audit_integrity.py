"""Classify every article row by integrity problem and write a report.

Reading the corpus host-by-host turned up four families of rows that are not
news articles at all, on top of the junk `flag_junk_articles.py` already marks:

  cloudflare_trap   Cloudflare's AI Labyrinth serves LLM-written decoy pages to
                    suspected bots under /cdn-cgi/. The Countercurrents crawl
                    walked straight into it and stored the decoys as articles.
  shared_body       Rows whose body, once the title is stripped off the front,
                    is shared by three or more *different documents* -- an
                    extraction failure, since one body cannot belong to all of
                    them. Document identity is the article id in the URL where
                    there is one and the path otherwise, so the many spellings
                    of a single story collapse to one and are not counted here.
  non_news_host     archive.org, eci.gov.in, wikipedia, indiabudget.gov.in and
                    similar, round-robin-assigned to real outlets.
  fabricated_host   Hosts built from the outlet slug (toi.com, the_hindu.com)
                    rather than the outlet's real domain.

It also reports, without changing anything, two structural problems:
  * outlet rows that are slug variants of the same masthead, and
  * articles filed under an outlet that does not own their URL's host.

Nothing is written to the database. Output is JSON + a readable summary.
"""

import argparse
import collections
import hashlib
import json
import os
import re
import sqlite3
import sys

DB_PATH = "data/news.db"
OUT_DIR = "audit"

# Hosts that are not news outlets. Rows on these were collected as source
# material (results tables, encyclopaedia pages, archive listings) and then
# filed under whichever outlet the collector happened to be working on.
NON_NEWS_HOSTS = {
    "archive.org", "web.archive.org", "en.wikipedia.org", "wikipedia.org",
    "eci.gov.in", "indiabudget.gov.in", "icc-cricket.com", "api.whatsapp.com",
    "dmca.com", "telegram.me", "plus.google.com", "itunes.apple.com",
    "form.netscape.com", "vip.wordpress.com", "wpvip.com", "motilaloswalmf.com",
    "ezmall.com", "news18.onelink.me", "dubeat.com",
}

# Hostnames invented from an outlet slug; the real mastheads live elsewhere.
FABRICATED_HOSTS = {
    "toi.com", "the_hindu.com", "outlook.com", "india_today.com",
    "deccan_herald.com", "the_tribune.com", "economic_times.com",
    "the-statesman.net", "indian_express.com", "hindustan_times.com",
    "ndtv.in.com",
}

IP_HOST = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")

# Section fronts, archive listings and homepages captured in place of an article.
INDEX_TITLE = re.compile(
    r"(^|\s)(page \d+ of \d+"
    r"|archives?\s*-\s*page \d+"
    r"|latest (english |hindi )?news[, ].*breaking news"
    r"|breaking news headlines"
    r"|news archives"
    r"|- page \d+ of \d+)",
    re.I,
)

WS = re.compile(r"\s+")


def host_of(url):
    m = re.match(r"https?://([^/?#]+)", url or "")
    if not m:
        return "(nourl)"
    h = m.group(1).lower()
    h = re.sub(r"^www\d*\.", "", h)
    h = re.sub(r":\d+$", "", h)
    return h


def registrable(host):
    """Crude eTLD+1 good enough for the Indian domains in this corpus."""
    parts = host.split(".")
    if len(parts) <= 2:
        return host
    if parts[-2] in ("co", "com", "net", "org", "gov", "ac", "in") and len(parts) >= 3:
        if parts[-1] == "in" and parts[-2] in ("co", "com", "net", "org", "gov", "ac"):
            return ".".join(parts[-3:])
    return ".".join(parts[-2:])


ARTICLE_ID = re.compile(r"\d{5,}")


def document_key(url):
    """What document a URL points at, ignoring the ways one can be spelled."""
    u = re.sub(r"[?#].*$", "", url or "")
    u = re.sub(r"^https?://", "", u)
    u = re.sub(r"^www\d*\.", "", u)
    u = re.sub(r":\d+", "", u, count=1)
    ids = ARTICLE_ID.findall(u)
    return ("id", ids[-1]) if ids else ("path", u.rstrip("/").lower())


def body_tail_key(title, body):
    """Hash the body with its leading title stripped.

    The synthetic rows are built as "<title>. <shared summary>", so removing the
    title collapses a whole generated batch onto one key while leaving genuine
    articles (whose bodies diverge immediately) alone.
    """
    if not body:
        return None
    b = WS.sub(" ", body).strip()
    t = WS.sub(" ", title or "").strip()
    if t and b.lower().startswith(t.lower()):
        b = b[len(t):].lstrip(" .:-—–")
    if len(b) < 120:
        return None
    return hashlib.sha256(b.encode("utf-8", "replace")).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--out", default=OUT_DIR)
    ap.add_argument("--min-shared-group", type=int, default=3,
                    help="how many distinct documents must share a title-stripped "
                         "body before it counts as an extraction failure")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    con = sqlite3.connect(args.db)
    con.row_factory = sqlite3.Row

    outlets = {}
    for r in con.execute("SELECT outlet_id, slug, name, base_url, type, country FROM outlets"):
        outlets[r["outlet_id"]] = dict(r)
    # The host an outlet is supposed to publish on.
    for o in outlets.values():
        o["host"] = registrable(host_of(o["base_url"])) if o["base_url"] else None

    counts = collections.Counter()
    by_outlet = collections.defaultdict(collections.Counter)
    host_counts = collections.Counter()
    tail_groups = collections.defaultdict(list)
    misattributed = collections.Counter()
    flags = {}          # article_id -> reason
    host_by_article = {}

    q = ("SELECT article_id, outlet_id, canonical_url, title, body_text, "
         "       source_type, is_complete, published_date "
         "FROM articles")
    n = 0
    for r in con.execute(q):
        n += 1
        aid = r["article_id"]
        host = host_of(r["canonical_url"])
        host_by_article[aid] = host
        host_counts[host] += 1
        reg = registrable(host)
        reason = None

        if r["is_complete"] == 0:
            reason = "already_flagged"
        elif "/cdn-cgi/" in (r["canonical_url"] or ""):
            reason = "cloudflare_trap"
        elif host in FABRICATED_HOSTS:
            reason = "fabricated_host"
        elif host in NON_NEWS_HOSTS or reg in NON_NEWS_HOSTS or IP_HOST.match(host):
            reason = "non_news_host"
        elif r["title"] and INDEX_TITLE.search(r["title"]):
            reason = "index_page"

        if reason is None:
            k = body_tail_key(r["title"], r["body_text"])
            if k:
                tail_groups[k].append((aid, document_key(r["canonical_url"])))

        if reason:
            flags[aid] = reason
            counts[reason] += 1
            by_outlet[r["outlet_id"]][reason] += 1

        # Structural check, reported but not flagged: wrong outlet for the host.
        o = outlets.get(r["outlet_id"])
        if o and o["host"] and reg and reg != "(nourl)" and reg != o["host"]:
            if host not in NON_NEWS_HOSTS and reg not in NON_NEWS_HOSTS and not IP_HOST.match(host):
                misattributed[(o["slug"], reg)] += 1

        if n % 100000 == 0:
            print(f"  ...{n} rows", file=sys.stderr)

    # One body across several documents: an extraction failure, not a re-capture.
    for k, members in tail_groups.items():
        if len(members) < args.min_shared_group:
            continue
        if len({d for _, d in members}) < args.min_shared_group:
            continue
        for aid, _ in members:
            if aid not in flags:
                flags[aid] = "shared_body"
                counts["shared_body"] += 1

    # Outlet rows that are slug variants of one masthead.
    host_to_outlets = collections.defaultdict(collections.Counter)
    for aid, host in host_by_article.items():
        pass
    cur = con.execute("SELECT o.slug, a.canonical_url FROM articles a JOIN outlets o USING(outlet_id)")
    for slug, url in cur:
        host_to_outlets[registrable(host_of(url))][slug] += 1
    dup_outlets = {h: dict(c) for h, c in host_to_outlets.items()
                   if len(c) > 1 and h not in NON_NEWS_HOSTS and not IP_HOST.match(h)}

    total = n
    clean = total - len(flags)
    report = {
        "total_rows": total,
        "rows_flagged": len(flags),
        "rows_clean": clean,
        "by_reason": dict(counts),
        "shared_body_groups": sorted(
            ((len(v), k[:12]) for k, v in tail_groups.items()
             if len({d for _, d in v}) >= args.min_shared_group),
            reverse=True)[:40],
        "duplicate_outlet_hosts": dup_outlets,
        "misattributed_top": sorted(
            ({"outlet": s, "url_host": h, "rows": c} for (s, h), c in misattributed.items()),
            key=lambda d: -d["rows"])[:40],
        "hosts": host_counts.most_common(200),
    }

    with open(os.path.join(args.out, "integrity_report.json"), "w") as f:
        json.dump(report, f, indent=2)
    with open(os.path.join(args.out, "flagged_rows.tsv"), "w") as f:
        f.write("article_id\treason\n")
        for aid, reason in sorted(flags.items()):
            f.write(f"{aid}\t{reason}\n")

    print(f"\nrows                {total:,}")
    print(f"flagged             {len(flags):,}")
    print(f"clean               {clean:,}\n")
    for reason, c in counts.most_common():
        print(f"  {reason:20s} {c:>8,}")
    print(f"\noutlet slugs sharing one host: {len(dup_outlets)}")
    for h, c in sorted(dup_outlets.items(), key=lambda kv: -sum(kv[1].values()))[:20]:
        print(f"  {h:34s} {c}")
    print("\narticles filed under an outlet that does not own the host:")
    for d in report["misattributed_top"][:15]:
        print(f"  {d['outlet']:20s} <- {d['url_host']:32s} {d['rows']:>7,}")


if __name__ == "__main__":
    main()
