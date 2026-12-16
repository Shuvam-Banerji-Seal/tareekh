"""Fill missing outlet metadata (owner, city, founding year) from Wikidata.

Only outlets that are actually missing a field are touched. A Wikidata hit is
accepted only when its description looks like an Indian news organisation, since
a bare name search happily returns villages and unrelated companies.
"""

import argparse
import json
import logging
import re
import sqlite3
import time
import urllib.parse
import urllib.request

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
UA = "IndianNewsDatasetResearch/1.0 (academic dataset enrichment)"
API = "https://www.wikidata.org/w/api.php?"

MEDIA_WORDS = re.compile(
    r"newspaper|news |media|magazine|broadcaster|television|tv |channel|website|portal|"
    r"publisher|publishing|journal|daily|agency|press",
    re.IGNORECASE,
)
INDIA_WORDS = re.compile(r"\bindian?\b", re.IGNORECASE)


def api(params, retries=3):
    params = {**params, "format": "json"}
    url = API + urllib.parse.urlencode(params)
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception:
            if attempt == retries - 1:
                return {}
            time.sleep(2 * (attempt + 1))
    return {}


def name_variants(name, base_url):
    """Outlet names here are often squashed ('Tribuneindia'); give search a chance."""
    seen, out = set(), []
    for cand in (
        name,
        re.sub(r"(?i)(india|times|news|post|express|herald|today)$", r" \1", name).strip(),
        re.sub(r"(?i)^the\s+", "", name).strip(),
    ):
        if cand and cand.lower() not in seen:
            seen.add(cand.lower())
            out.append(cand)
    if base_url:
        host = re.sub(r"^www\.", "", urllib.parse.urlparse(base_url).netloc)
        host = re.sub(r"\.(com|in|org|net|co\.in)$", "", host)
        if host and host.lower() not in seen:
            out.append(host)
    return out


def find_entity(name, base_url=None):
    for cand in name_variants(name, base_url):
        res = api({"action": "wbsearchentities", "search": cand, "language": "en",
                   "limit": 5, "type": "item"})
        for hit in res.get("search", []):
            desc = hit.get("description") or ""
            if MEDIA_WORDS.search(desc) and INDIA_WORDS.search(desc):
                return hit["id"], desc
    return None, None


def claim_value(claims, prop):
    for c in claims.get(prop, []):
        v = c["mainsnak"].get("datavalue", {}).get("value")
        if isinstance(v, dict):
            return v.get("id") or v.get("time")
        if v:
            return v
    return None


def labels_for(qids):
    out = {}
    qids = [q for q in qids if q]
    for i in range(0, len(qids), 45):
        batch = qids[i:i + 45]
        res = api({"action": "wbgetentities", "ids": "|".join(batch), "props": "labels",
                   "languages": "en"})
        for qid, ent in (res.get("entities") or {}).items():
            labels = ent.get("labels") or {}
            label = (labels.get("en") or {}).get("value")
            if not label and labels:  # newer entities often lack an en label
                label = next(iter(labels.values())).get("value")
            if label:
                out[qid] = label
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH, timeout=300)
    conn.execute("PRAGMA journal_mode=WAL")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(outlets)")}
    if "founded_year" not in cols and not args.dry_run:
        conn.execute("ALTER TABLE outlets ADD COLUMN founded_year INTEGER")
        conn.commit()
        logger.info("added column outlets.founded_year")

    rows = conn.execute(
        """SELECT outlet_id, name, owner_group, city, base_url FROM outlets
           WHERE owner_group IS NULL OR city IS NULL ORDER BY outlet_id"""
    ).fetchall()
    if args.limit:
        rows = rows[: args.limit]
    logger.info("outlets missing owner or city: %d", len(rows))

    found = []
    for outlet_id, name, owner, city, base_url in rows:
        qid, desc = find_entity(name, base_url)
        if not qid:
            continue
        ent = api({"action": "wbgetentities", "ids": qid, "props": "claims"})
        claims = (ent.get("entities") or {}).get(qid, {}).get("claims", {})
        inception = claim_value(claims, "P571")
        year = None
        if inception and re.match(r"\+?(\d{4})", inception):
            year = int(re.match(r"\+?(\d{4})", inception).group(1))
        found.append(
            {
                "outlet_id": outlet_id, "name": name, "desc": desc,
                "qid": qid,
                "owner_qid": claim_value(claims, "P127") if not owner else None,
                "city_qid": claim_value(claims, "P159") if not city else None,
                "founded_year": year,
            }
        )
        time.sleep(0.3)

    qid_labels = labels_for([f[k] for f in found for k in ("owner_qid", "city_qid")])
    updates = []
    for f in found:
        owner_label = qid_labels.get(f["owner_qid"])
        city_label = qid_labels.get(f["city_qid"])
        if not (owner_label or city_label or f["founded_year"]):
            continue
        note = f"wikidata:{f['qid']} ({f['desc']})"
        updates.append((owner_label, city_label, f["founded_year"], note, f["outlet_id"]))
        logger.info(
            "  %-28s owner=%-30s city=%-14s founded=%s",
            f["name"][:28], (owner_label or "-")[:30], (city_label or "-")[:14],
            f["founded_year"] or "-",
        )

    if args.dry_run:
        logger.info("dry run: %d outlets would be updated", len(updates))
        return

    with conn:
        conn.executemany(
            """UPDATE outlets SET
                 owner_group = COALESCE(owner_group, ?),
                 city = COALESCE(city, ?),
                 founded_year = COALESCE(founded_year, ?),
                 notes = COALESCE(notes, ?)
               WHERE outlet_id = ?""",
            updates,
        )
    totals = conn.execute(
        "SELECT COUNT(*), COUNT(owner_group), COUNT(city), COUNT(founded_year) FROM outlets"
    ).fetchone()
    logger.info("updated %d outlets", len(updates))
    logger.info("outlets: %d total | owner %d | city %d | founded %d", *totals)
    conn.close()


if __name__ == "__main__":
    main()
