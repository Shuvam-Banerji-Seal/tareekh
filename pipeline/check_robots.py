"""Check every story fetched from a publisher's own site against that site's
robots.txt as it stands today.

The collectors of the ECIR release (collect_live.py) read robots.txt before
fetching and kept to the paths it allows. The project's earlier crawls did not
consult it, and until 30 October 2026 every crawler sent a desktop browser's
User-Agent string (pacing.py now names the crawler). This pass asks, for each
story whose text came from the publisher's site (not from an Internet Archive
capture, and not from Common Crawl), whether robots.txt now disallows its URL
to a generic crawler ("*"). robots.txt is read as RFC 9309 says: a missing file
(4xx) allows everything, and one that cannot be read (5xx, network failure)
disallows everything. A 403 on robots.txt may also be a refusal of the crawler,
so the stories on hosts whose file could not be read are counted apart
("unread_stories"), not counted as checked against a file.

The release withholds the text of a disallowed story and keeps its metadata
(export_ecir_release.py). Nothing in the database changes.

Writes data/ecir/robots_check.json (each host's status and the disallowed
article ids) and paper/data/ecir_robots.json (counts only, for the paper).
Fetches through pacing.py, one request a second per host.

Usage: python3 pipeline/check_robots.py [--db data/news.db]
"""

import argparse
import collections
import datetime
import json
import logging
import os
import sqlite3
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pacing import robots_for  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("check_robots")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORY = "a.is_complete = 1 AND a.duplicate_of IS NULL"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(ROOT, "data", "news.db"))
    args = ap.parse_args()
    conn = sqlite3.connect(f"file:{os.path.abspath(args.db)}?mode=ro", uri=True)
    rows = []
    # the routes as e01_ecir_profile.py counts them: "sitemap" (this release's
    # collectors) and "live" (earlier crawls); archive captures are left out
    for aid, url, cc, sitemap in conn.execute(f"""
            SELECT a.article_id, a.canonical_url, a.source_type = 'common_crawl',
                   EXISTS (SELECT 1 FROM provenance pv WHERE pv.article_id = a.article_id
                           AND pv.parser_version LIKE 'collect_live/%')
            FROM articles a
            WHERE {STORY} AND a.wayback_timestamp IS NULL AND a.source_type != 'wayback'"""):
        if cc or not url:
            continue
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            continue
        rows.append((aid, url, parts.scheme, parts.netloc.lower(), "sitemap" if sitemap else "live"))
    hosts = sorted({(h, sch) for _, _, sch, h, _ in rows}, key=lambda x: x[0])
    hosts = list(dict(hosts).items())
    logger.info("%d stories from %d hosts", len(rows), len(hosts))
    with ThreadPoolExecutor(max_workers=8) as pool:
        parsed = dict(zip([h for h, _ in hosts], pool.map(lambda hs: robots_for(hs[0], hs[1]), hosts)))
    disallowed, counts = [], collections.defaultdict(collections.Counter)
    by_host, unread = collections.Counter(), collections.Counter()
    for aid, url, _, host, route in rows:
        rp, st = parsed[host]
        ok = rp.can_fetch("*", url)
        counts[route]["checked"] += 1
        if not st.startswith("read"):
            unread[host] += 1
        if not ok:
            counts[route]["disallowed"] += 1
            disallowed.append(aid)
            by_host[host] += 1
    status = collections.Counter(st.split(" ")[0] for _, st in parsed.values())
    summary = {"checked_on": datetime.date.today().isoformat(), "agent": "*",
               "hosts": len(hosts), "host_status": dict(status),
               "by_route": {r: dict(c) for r, c in counts.items()},
               "checked": len(rows), "disallowed": len(disallowed),
               "disallowed_hosts": len(by_host), "top_disallowed_hosts": by_host.most_common(10),
               # stories on hosts whose robots.txt could not be read today, and
               # so were judged by RFC 9309's default rather than by a file
               "unread_hosts": len(unread), "unread_stories": sum(unread.values()),
               "unread_by_host": {h: {"stories": n, "status": parsed[h][1]} for h, n in unread.most_common()}}
    os.makedirs(os.path.join(ROOT, "data", "ecir"), exist_ok=True)
    with open(os.path.join(ROOT, "data", "ecir", "robots_check.json"), "w") as f:
        json.dump({**summary, "host_detail": {h: st for h, (_, st) in parsed.items()},
                   "disallowed_ids": sorted(disallowed)}, f, indent=1)
    with open(os.path.join(ROOT, "paper", "data", "ecir_robots.json"), "w") as f:
        json.dump(summary, f, indent=1)
    logger.info("%s", json.dumps(summary))


if __name__ == "__main__":
    main()
