"""Re-fetch a stratified random sample of stories and compare each with the
collection: a measured check, independent of the passes that built it.

For each class of date evidence (url, sitemap, printed_dateline, metadata,
earlier_crawl), PER_CLASS stories are drawn at random (seeded) from the
collection. Each is fetched again from where it came: an archived story from
its recorded capture, or else the capture nearest its date; any other story from
the publisher's live URL, if that site's robots.txt allows this crawler. The
page is reduced to text with trafilatura, as the collectors did, and compared
with the stored story:

  text    the share of the stored body's opening 300 words that the fetched
          page contains in order (difflib's matching blocks), in trafilatura's
          main text or, for pages that hold several stories (The Tribune's
          2000-05 archive), in the page's whole visible text; a match at 0.8
  date    the page's own original date as htmldate reads it from markup and
          metadata, against the stored date: same day, same year, or no date
          on the page; a 1 January date counts as none, since that is
          htmldate's fallback when it finds only a year (Section 4)

A page that has gone (404, 410), now redirects to another page, is closed to
the crawler by robots.txt, or fails to load twice is counted as such and not
compared. Fetched pages are cached in data/ecir/refetch_cache, so a rerun
compares again without fetching. Reported per class and overall in paper/data/ecir_refetch.json;
each story's outcome in data/ecir/refetch_sample.jsonl. All fetches go
through pipeline/pacing.py (one request a second per publisher, one every
1.5 s to the archive).

Since 30 October 2026 a sixth stratum, PER_CLASS archived earlier-crawl
stories drawn apart from the others, checks the class whose dates the crawls
took from the capture (fix_crawl_dates.py): its result is reported as
earlier_crawl_archived, and is not part of the overall figures, which stay
one stratum per evidence class.

The overall figure that stands for the collection is "stratified": one stratum
per kind of evidence, weighted by its share of stories, with the dates read
from the page's own markup left out, since they agree by construction (metadata,
and sitemap dates the page confirms: collect_live.page_confirms), and the
earlier crawls' live pages left out and reported apart, since most of them were
dated from the same markup. An archived story is read from its recorded
capture only where one exists ("recorded_capture"); otherwise from the capture
nearest its stored date.

Usage: python3 e17_refetch.py [--per-class 60]
       python3 e17_refetch.py --summarise   (re-summarise the saved sample; no fetching)
"""

import argparse
import collections
import datetime
import difflib
import json
import os
import random
import re
import sqlite3
import sys
import urllib.error
from concurrent.futures import ThreadPoolExecutor

import gzip

import htmldate
import trafilatura

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
from pacing import Redirected, fetch_capture, http_get, robots_allows  # noqa: E402

DB = os.environ.get("NEWS_DB", os.path.join(ROOT, "data", "news.db"))
OUT = os.path.join(HERE, "..", "data", "ecir_refetch.json")
DETAIL = os.path.join(ROOT, "data", "ecir", "refetch_sample.jsonl")
CACHE = os.path.join(ROOT, "data", "ecir", "refetch_cache")
CLASSES = ("url", "sitemap", "printed_dateline", "metadata", "earlier_crawl")
SEED, WORDS, MATCH = 29, 300, 0.8


def words(t):
    return re.findall(r"\w+", (t or "").lower())


def containment(stored, fetched):
    a, b = words(stored)[:WORDS], words(fetched)[:5000]
    if not a or not b:
        return 0.0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return sum(m.size for m in sm.get_matching_blocks()) / len(a)


def fetch(url, date, ts, archived):
    if archived:
        when = ts or (date or "")[:10].replace("-", "") or "1996"
        return fetch_capture(url, when=when)[0]
    return http_get(url, check_redirect=True)


def check(row):
    aid, url, body, date, ts, archived, ev = row
    out = {"article_id": aid, "evidence": ev, "archived": bool(archived), "stored_date": date}
    cached = os.path.join(CACHE, f"{aid}.html.gz")
    if os.path.exists(cached):
        html = gzip.open(cached, "rt", encoding="utf-8").read()
    else:
        if not archived and not robots_allows(url):
            return {**out, "outcome": "robots"}
        html = None
        for attempt in range(2):
            try:
                html = fetch(url, date, ts, archived)
                break
            except Redirected:
                return {**out, "outcome": "redirected"}
            except urllib.error.HTTPError as e:
                if e.code in (404, 410):
                    return {**out, "outcome": "gone", "status": e.code}
                err = {"outcome": "error", "status": e.code}
            except Exception as e:  # network failures, timeouts, decoding
                err = {"outcome": "error", "error": type(e).__name__}
        if html is None:
            return {**out, **err}
        with gzip.open(cached, "wt", encoding="utf-8") as f:
            f.write(html)
    main = trafilatura.extract(html, include_comments=False) or ""
    whole = trafilatura.html2txt(html) or ""
    out["outcome"] = "fetched"
    out["text_share"] = round(max(containment(body, main), containment(body, whole)), 3)
    try:
        found = htmldate.find_date(html, original_date=True, extensive_search=False, outputformat="%Y-%m-%d")
    except Exception:
        found = None
    out["page_date"] = None if found and found[5:] == "01-01" else found
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-class", type=int, default=60)
    args = ap.parse_args()
    conn = sqlite3.connect(f"file:{os.path.abspath(DB)}?mode=ro", uri=True)
    by_class = collections.defaultdict(list)
    for aid, ev, wb in conn.execute("""SELECT article_id, date_evidence,
                                          wayback_timestamp IS NOT NULL OR source_type = 'wayback' FROM articles
                                   WHERE is_complete = 1 AND duplicate_of IS NULL AND date_evidence IS NOT NULL"""):
        by_class[ev].append(aid)
        if ev == "earlier_crawl" and wb:
            by_class["earlier_crawl_archived"].append(aid)
    rng = random.Random(SEED)
    picked = {c: sorted(rng.sample(sorted(by_class[c]), min(args.per_class, len(by_class[c])))) for c in CLASSES}
    # the extra stratum, drawn after the others so that their samples are unchanged
    extra = set(a for ids in picked.values() for a in ids)
    pool_ea = [a for a in sorted(by_class["earlier_crawl_archived"]) if a not in extra]
    picked["earlier_crawl_archived"] = sorted(rng.sample(pool_ea, min(args.per_class, len(pool_ea))))
    rows = []
    for c, ids in picked.items():
        q = ",".join(map(str, ids))
        for aid, url, body, date, ts, wb in conn.execute(
                f"""SELECT article_id, canonical_url, body_text, published_date, wayback_timestamp,
                           wayback_timestamp IS NOT NULL OR source_type = 'wayback'
                    FROM articles WHERE article_id IN ({q})"""):
            rows.append((aid, url, body, date, ts, wb, c))
    os.makedirs(CACHE, exist_ok=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        checked = list(pool.map(check, rows))
    results = [r for r, row in zip(checked, rows) if row[6] != "earlier_crawl_archived"]
    extra_results = [r for r, row in zip(checked, rows) if row[6] == "earlier_crawl_archived"]
    os.makedirs(os.path.dirname(DETAIL), exist_ok=True)
    with open(DETAIL, "w") as f:
        for r, row in zip(checked, rows):
            f.write(json.dumps(dict(r, stratum=row[6])) + "\n")

    res = summary(conn, results, extra_results, datetime.date.today().isoformat(), args.per_class)
    with open(OUT, "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res["all"]), json.dumps(res["archived"]), json.dumps(res["live"]), sep="\n")


def summarise(rs):
    fetched = [r for r in rs if r["outcome"] == "fetched"]
    dated = [r for r in fetched if r.get("page_date") and r.get("stored_date")]
    return {"sampled": len(rs), "outcomes": dict(collections.Counter(r["outcome"] for r in rs)),
            "fetched": len(fetched),
            "text_match": sum(1 for r in fetched if r["text_share"] >= MATCH),
            "page_dated": len(dated),
            "same_day": sum(1 for r in dated if r["page_date"] == r["stored_date"][:10]),
            "same_year": sum(1 for r in dated if r["page_date"][:4] == r["stored_date"][:4])}


def stratified(conn, results, extra_results):
    """Same-day agreement for the whole dated collection, one stratum per kind of
    evidence weighted by its share of stories. Stories whose date was read from the
    page's own markup are left out: htmldate reads the same markup back, so they
    agree by construction. The earlier crawls' live pages are left out too: their
    1 January fallback is htmldate's, so most were dated from the same markup
    (the crawls that stored the day they read a page were re-dated from URLs and
    sit in the url stratum); their agreement is measured and reported apart
    (earlier_crawl_live), not weighted in, so that the estimate covers dates
    with evidence independent of the markup (round 23; round 22 had weighted them
    in). Their archived pages are kept, since a date read from a capture can
    differ from the page's own: estimated from the main sample's archived
    earlier-crawl stories together with the stratum drawn apart."""
    weight = collections.Counter()
    for ev, wb, n in conn.execute(
            """SELECT date_evidence, wayback_timestamp IS NOT NULL OR source_type = 'wayback', COUNT(*)
               FROM articles WHERE is_complete = 1 AND duplicate_of IS NULL AND date_evidence IS NOT NULL
               GROUP BY 1, 2"""):
        weight[ev + ("_archived" if ev == "earlier_crawl" and wb else "_live" if ev == "earlier_crawl" else "")] += n
    # a sitemap date that the story's own page confirms (collect_live.page_confirms:
    # date_source "sitemap+page", or a monthly lastmod that a page date in the
    # month equals) agrees with the page by construction: left out of the sample
    # and of the stratum's weight alike
    own = page_confirmed(conn, [r["article_id"] for r in results if r["evidence"] == "sitemap"])
    page_read = len(page_confirmed(conn))
    weight["sitemap"] -= page_read
    weight["sitemap_page"] = page_read
    rows = {k: [r for r in results if r["evidence"] == k and r["article_id"] not in own]
            for k in ("url", "sitemap", "printed_dateline")}
    rows["earlier_crawl_archived"] = ([r for r in results if r["evidence"] == "earlier_crawl" and r["archived"]]
                                      + list(extra_results))
    strata = {k: dict(summarise(v), weight=weight[k]) for k, v in rows.items()}
    used = {k: v for k, v in strata.items() if v["page_dated"]}
    total = sum(v["weight"] for v in used.values())
    est = sum(v["weight"] * v["same_day"] / v["page_dated"] for v in used.values()) / total if total else None
    est_year = sum(v["weight"] * v["same_year"] / v["page_dated"] for v in used.values()) / total if total else None
    # a 95% interval: each stratum's rate drawn from its Beta posterior
    # (Jeffreys prior), weighted as above, 20,000 draws
    rng = random.Random(SEED)
    draws = sorted(sum(v["weight"] * rng.betavariate(v["same_day"] + 0.5, v["page_dated"] - v["same_day"] + 0.5)
                       for v in used.values()) / total for _ in range(20000)) if total else []
    return {"strata": strata, "same_day": est, "same_year": est_year,
            "same_day_ci": [draws[500], draws[19499]] if draws else None,
            "left_out": {"metadata": weight["metadata"], "sitemap_page": weight["sitemap_page"],
                         "earlier_crawl_live": weight["earlier_crawl_live"]},
            "earlier_crawl_live": dict(summarise([r for r in results if r["evidence"] == "earlier_crawl" and not r["archived"]]),
                                       weight=weight["earlier_crawl_live"])}


def page_confirmed(conn, ids=None):
    """Stories (of ids, or all current sitemap-evidence stories) whose stored date
    their own page confirms, by the collector's rule (collect_live.page_confirms):
    the collector took the day from the page, or a page date in a monthly
    sitemap's month is the lastmod itself."""
    from collect_live import page_confirms
    where = f"AND a.article_id IN ({','.join(map(str, ids))})" if ids else "AND a.date_evidence = 'sitemap'"
    if ids is not None and not ids:
        return set()
    out = set()
    for aid, notes, pd in conn.execute(
            f"""SELECT pv.article_id, pv.notes, a.published_date FROM provenance pv JOIN articles a USING(article_id)
                WHERE pv.parser_version LIKE 'collect_live/%' AND json_valid(pv.notes)
                  AND a.is_complete = 1 AND a.duplicate_of IS NULL {where}"""):
        if page_confirms(json.loads(notes), pd):
            out.add(aid)
    return out


def independent(conn, results):
    """Day and year agreement where the stored date came from the URL, a sitemap
    filing or a dateline, leaving out sitemap dates confirmed by the page."""
    own = page_confirmed(conn, [r["article_id"] for r in results if r["evidence"] == "sitemap"])
    out = summarise([r for r in results if r["evidence"] in ("url", "sitemap", "printed_dateline")
                     and r["article_id"] not in own])
    out["left_out_page_confirmed"] = len(own)
    out["page_confirmed_ids"] = sorted(own)
    return out


def recorded_capture(conn, results, extra_results):
    """How many archived stories in either sample were fetched from a recorded
    capture rather than the capture nearest their stored date."""
    ids = [r["article_id"] for r in list(results) + list(extra_results) if r["archived"]]
    if not ids:
        return {"archived_sampled": 0, "with_capture": 0}
    q = ",".join(map(str, ids))
    n = conn.execute(f"SELECT COUNT(*) FROM articles WHERE article_id IN ({q}) AND wayback_timestamp IS NOT NULL").fetchone()[0]
    return {"archived_sampled": len(ids), "with_capture": n}


def summary(conn, results, extra_results, run_on, per_class):
    return {"run_on": run_on, "per_class": per_class, "seed": SEED,
            "match_threshold": MATCH, "all": summarise(results),
            "archived": summarise([r for r in results if r["archived"]]),
            "live": summarise([r for r in results if not r["archived"]]),
            "by_evidence": {c: summarise([r for r in results if r["evidence"] == c]) for c in CLASSES},
            "earlier_crawl_archived": summarise(extra_results),
            "stratified": stratified(conn, results, extra_results),
            "independent": independent(conn, results),
            "recorded_capture": recorded_capture(conn, results, extra_results)}


def resummarise():
    """Rebuild the summary from data/ecir/refetch_sample.jsonl and the database,
    without fetching anything."""
    prev = json.load(open(OUT))
    rows = [json.loads(x) for x in open(DETAIL)]
    conn = sqlite3.connect(f"file:{os.path.abspath(DB)}?mode=ro", uri=True)
    # only rows that are still stories: some sampled rows were later excluded
    # (cartoons, section pages) or found to be copies
    q = ",".join(str(r["article_id"]) for r in rows)
    current = {a for (a,) in conn.execute(f"""SELECT article_id FROM articles WHERE article_id IN ({q})
                                              AND is_complete = 1 AND duplicate_of IS NULL""")}
    rows = [r for r in rows if r["article_id"] in current]
    results = [r for r in rows if r["stratum"] != "earlier_crawl_archived"]
    extra_results = [r for r in rows if r["stratum"] == "earlier_crawl_archived"]
    res = summary(conn, results, extra_results, prev["run_on"], prev["per_class"])
    with open(OUT, "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res["stratified"], indent=1), json.dumps(res["recorded_capture"]), sep="\n")


if __name__ == "__main__":
    if "--summarise" in sys.argv:
        resummarise()
    else:
        main()
