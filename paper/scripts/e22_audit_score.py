"""Error rates from the hand audit of the released stories.

Reads the sheet that e14_audit_sample.py drew and the authors filled (by hand
or through annotate/app.py): data/ecir/audit/audit_sample.csv, 396 stories,
33 in each of twelve strata (collection route x era), with each stratum's size
in the collection in audit_sample_key.json. For each story the checker says:

  is_story  y / n           a single news story, column or editorial
  title_ok  y / n / missing the stored title is the story's headline
  body_ok   y / partial / n the body is the story's text, complete
  date_ok   y / n / unknown the stored date is the publication date

Rates: not a story, over every checked row; a wrong or missing title, and a
wrong or incomplete body (n or partial), over the rows that are stories; a
wrong date over the stories whose page gives a date (unknown left out).

The sample is scored as drawn: each row keeps the stratum it was drawn from
and each stratum its size at drawing (audit_sample_key.json), the design the
inclusion probabilities come from. A row that a later pass excluded, undated
or re-dated still counts, with the checker's answer: the audit measures what
the passes had missed when it was drawn. Each rate is estimated per stratum
and weighted by the number of rows the rate is over that the stratum holds
(its size times the share of its checked rows that qualify), so that the thin
early strata, sampled as heavily as the rest, count for what they hold; the
frame is the dated stories of 1997-2026. The 95% interval is the normal one on
the weighted estimate, with each stratum's variance taken at (x+1)/(n+2) so
that a stratum with no errors still contributes some. Rates per route and per
era are weighted the same way within them.

The annotation site stores, with each answer, a fingerprint of the record the
checker was shown (sha1 of title, date and body; the judged_record_sha1
column). Rows whose record has changed since, or that are no longer stories,
are counted and reported beside the rates.

Nothing is reported until 95% of the rows are checked ("complete" in the
output is false and no macro is made), so a half-filled sheet cannot reach
the paper.

Usage: python3 e22_audit_score.py
Writes paper/data/ecir_audit.json.
"""

import collections
import csv
import hashlib
import json
import math
import os
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
SHEET = os.environ.get("AUDIT_SHEET", os.path.join(ROOT, "data", "ecir", "audit", "audit_sample.csv"))
KEY = os.path.join(ROOT, "data", "ecir", "audit", "audit_sample_key.json")
OUT = os.environ.get("AUDIT_OUT", os.path.join(HERE, "..", "data", "ecir_audit.json"))
DB = os.environ.get("NEWS_DB", os.path.join(ROOT, "data", "news.db"))
COLS = {"is_story": "is_story_y_n", "title_ok": "title_ok_y_n_missing",
        "body_ok": "body_ok_y_partial_n", "date_ok": "date_ok_y_n_unknown"}
VALID = {"is_story": {"y", "n"}, "title_ok": {"y", "n", "missing"},
         "body_ok": {"y", "partial", "n"}, "date_ok": {"y", "n", "unknown"}}

# each rate: (name, which rows count, which of them are errors)
RATES = (
    ("not_story", lambda r: True, lambda r: r["is_story"] == "n"),
    ("title", lambda r: r["is_story"] == "y", lambda r: r["title_ok"] in ("n", "missing")),
    ("body", lambda r: r["is_story"] == "y", lambda r: r["body_ok"] in ("n", "partial")),
    ("body_wrong", lambda r: r["is_story"] == "y", lambda r: r["body_ok"] == "n"),
    ("date", lambda r: r["is_story"] == "y" and r["date_ok"] != "unknown", lambda r: r["date_ok"] == "n"),
    ("date_unknown", lambda r: r["is_story"] == "y", lambda r: r["date_ok"] == "unknown"),
)


def weighted(groups, sizes, base, err):
    """Stratified estimate of the share of rows meeting err among rows meeting
    base: each stratum weighted by its size times its share of checked rows
    that meet base, i.e. by the estimated number of such rows it holds."""
    held = {s: sizes[s] * sum(1 for r in rs if base(r)) / len(rs) for s, rs in groups.items() if rs}
    total = sum(held.values())
    if not total:
        return None
    est, var, rows, errors = 0.0, 0.0, 0, 0
    for s, rs in groups.items():
        sel = [r for r in rs if base(r)]
        if not sel:
            continue
        x, n, w = sum(1 for r in sel if err(r)), len(sel), held[s] / total
        p, pv = x / n, (x + 1) / (n + 2)
        est += w * p
        var += w * w * pv * (1 - pv) / n
        rows, errors = rows + n, errors + x
    half = 1.96 * math.sqrt(var)
    return {"pct": round(100 * est, 1), "lo": round(100 * max(0.0, est - half), 1),
            "hi": round(100 * min(1.0, est + half), 1), "rows": rows, "errors": errors}


def record_sha1(title, date, body):
    """The fingerprint the annotation site stores with each answer."""
    return hashlib.sha1("\x1f".join((title or "", date or "", body or "")).encode("utf-8")).hexdigest()


def changed_since(rows):
    """How many answered rows are no longer stories, and how many have a record
    that differs from the one the checker was shown (where that is known)."""
    if not os.path.exists(DB):
        return {}
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    gone = changed = known = drift = shown_drift = 0
    for r in rows:
        got = conn.execute("""SELECT title, published_date, body_text, is_complete = 1 AND duplicate_of IS NULL
                              FROM articles WHERE article_id = ?""", (r["aid"],)).fetchone()
        if not got or not got[3]:
            gone += 1
        if r["judged"] and got:
            known += 1
            changed += record_sha1(*got[:3]) != r["judged"]
        if r.get("drawn") and got:
            drift += record_sha1(*got[:3]) != r["drawn"]            # changed since drawing
            shown_drift += bool(r["judged"]) and r["judged"] != r["drawn"]   # judged a record other than the one drawn
    conn.close()
    return {"no_longer_stories": gone, "judged_record_known": known, "changed_after_judging": changed,
            "changed_since_drawn": drift, "judged_other_than_drawn": shown_drift}


def main():
    if not (os.path.exists(KEY) and os.path.exists(SHEET)):
        # the sheet is not shipped with the release: nothing to score
        json.dump({"items": 0, "checked": 0, "complete": False}, open(OUT, "w"), indent=1)
        print("no audit sheet: nothing scored")
        return
    key = json.load(open(KEY))
    items = key["items"]
    answered = []
    with open(SHEET, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            k = items.get(str(r["item"]))
            if not k:
                continue
            v = {name: (r.get(col) or "").strip().lower() for name, col in COLS.items()}
            if all(v[name] in VALID[name] for name in COLS):
                answered.append((k["article_id"], v, k, (r.get("judged_record_sha1") or "").strip()))
    sizes = key["strata_sizes"]
    out = {"items": len(items), "checked": len(answered), "complete": len(answered) >= 0.95 * len(items),
           "drawn": key.get("drawn"), "frame_stories": sum(sizes.values())}
    rows = []
    if out["complete"]:
        for aid, v, k, judged in answered:
            rows.append({**v, "aid": aid, "judged": judged, "drawn": k.get("drawn_sha1", ""),
                         "stratum": f'{k["route"]} {k["era"]}',
                         "route": k["route"], "era": k["era"]})
        out.update({"scored": len(rows), "strata_sizes": sizes, **changed_since(rows)})
        groups = collections.defaultdict(list)
        for r in rows:
            groups[r["stratum"]].append(r)
        out["overall"] = {name: weighted(groups, sizes, base, err) for name, base, err in RATES}
        for dim in ("route", "era"):
            out["by_" + dim] = {}
            for val in sorted({r[dim] for r in rows}):
                sub = {s: rs for s, rs in groups.items() if rs and rs[0][dim] == val}
                out["by_" + dim][val] = {name: weighted(sub, sizes, base, err) for name, base, err in RATES}
    json.dump(out, open(OUT, "w"), indent=1)
    print(f"{out['checked']} of {out['items']} rows checked; complete: {out['complete']}")
    if out["complete"]:
        for name, v in out["overall"].items():
            print(f"  {name:13s} {v['pct']:5.1f}% ({v['lo']}-{v['hi']}) over {v['rows']} rows")


if __name__ == "__main__":
    main()
