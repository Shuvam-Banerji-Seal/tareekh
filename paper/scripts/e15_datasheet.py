"""The datasheet of the ECIR release, with every number filled from the data.

docs/ecir/datasheet.template.md answers the questions of Gebru et al.,
"Datasheets for Datasets" (CACM 64(12), 2021), for the release the ECIR paper
describes. It types no count, share or score: each is a placeholder naming a
value in the JSON files the paper's own macros come from, so the datasheet
moves with the paper whenever those files are rebuilt. This script fills the
placeholders and writes docs/ecir/datasheet.md.

Sources, under paper/data/, all optional but the first:
  ecir_profile.json    the collection (e01_ecir_profile.py)        {stories}
  ecir_dating.json     document dating (e03_dating.py)             {dating.n_test}
  ecir_wire.json       wire attribution (e10_wire.py)              {wire.sizes[test]}
  ecir_retrieval.json  topics, runs and pools (e05_retrieval.py)   {retrieval.topics}
  ecir_judged.json     graded pool (e11_eval_retrieval.py)         {judged.author_sample}
  ecir_robots.json     robots.txt today (pipeline/check_robots.py) {robots.disallowed}
  ecir_refetch.json    stories fetched again (e17_refetch.py)      {refetch.all[fetched]}
  ecir_release.json    the release export (export_ecir_release.py) {release.counts[stories]}
  ecir_topics.json     the topics themselves: their years, references and
                       the events earlier crawls collected for
  events.json          the events the earlier crawls tracked (a05_events.py)

Placeholders. A bare name is a key of the profile or a value derived below;
brackets index into it, a mapping by key and a list by position
({exclusion_reasons[fabricated]}, {dating.years[-1]}). After a colon comes a
Python format spec ({x:.1f}; a year takes {y:d}, so that it gets no thousands
separator), "len" for the size of a list or mapping, or "code" for a list of
names set in backticks. Otherwise integers get thousands separators, floats
keep the rounding of their source, and a list of names is joined with commas.

Derived values are computed here only from those files, and only when their
inputs exist: shares of stories (date_evidence_pct, source_pct), the years
spanned, the 1 January repairs in total, the agencies of the wire task, the
largest drop of the leave-one-run-out test, and the topics' years and
references. {exclusion_reasons_unlisted} names any exclusion reason the
profile counts but the template does not list, so a new reason cannot go
unreported.

Nothing is invented. A placeholder whose file or key is missing renders as
"(pending)", and a "%" right after it is dropped. The one exception is a tally
of rows by category (exclusion_reasons, date_evidence, stories_by_source,
text_repairs, jan1, the judges' grades): a category the tally does not list
has no rows, and renders as 0. A decision the authors have not made is fixed
text here, never a value: {takedown_contact} renders as "(to be announced
with the release)". An unknown namespace, a value that cannot be formatted, or
a brace left unfilled stops the script.

Usage: python3 e15_datasheet.py
Writes ../../docs/ecir/datasheet.md and lists the placeholders still pending.
"""

import json
import os
import re
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
DATA = os.path.join(HERE, "..", "data")
TEMPLATE = os.path.join(ROOT, "docs", "ecir", "datasheet.template.md")
OUT = os.path.join(ROOT, "docs", "ecir", "datasheet.md")

# namespace -> file; the profile's keys are used bare
SOURCES = {"profile": "ecir_profile.json", "dating": "ecir_dating.json", "wire": "ecir_wire.json",
           "retrieval": "ecir_retrieval.json", "judged": "ecir_judged.json",
           "topics": "ecir_topics.json", "events": "events.json",
           "robots": "ecir_robots.json", "refetch": "ecir_refetch.json", "release": "ecir_release.json",
           "audit": "ecir_audit.json", "byline": "ecir_byline.json", "evstory": "ecir_events.json"}
NAMESPACES = ("dating", "wire", "retrieval", "judged", "robots", "refetch", "release", "audit", "byline", "evstory")
# counts of rows by category: a category absent from a present tally has no rows
TALLIES = {"exclusion_reasons", "date_evidence", "date_evidence_pct", "stories_by_source", "source_pct",
           "text_repairs", "jan1", "judged.grades_primary"}
# decisions not yet made, as the text the datasheet shows until they are
OPEN = {"takedown_contact": "sbs22ms076@iiserkol.ac.in (first author), or an issue on the GitHub repository"}
PENDING = "(pending)"
MISSING = object()

TOKEN = re.compile(r"\{([a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)?)((?:\[[^\[\]{}\n]+\])*)(?::([^{}\n]+))?\}(%?)")
INDEX = re.compile(r"\[([^\[\]]+)\]")


def load():
    src = {}
    for ns, fn in SOURCES.items():
        path = os.path.join(DATA, fn)
        src[ns] = json.load(open(path)) if os.path.exists(path) else None
    if src["profile"] is None:
        sys.exit(f"{SOURCES['profile']} is missing: run e01_ecir_profile.py first")
    return src


def derive(src):
    """Values the datasheet needs that no file holds as such, each computed
    from the files only when its inputs are there."""
    p, d = src["profile"], {}
    s = p.get("stories")
    bc = p.get("by_collector") or {}
    if bc:
        d["by_collector_release_pct"] = 100 * (bc.get("release_archive", 0) + bc.get("release_publisher", 0)) / sum(bc.values())
    years = sorted(int(y) for y in p.get("stories_by_year") or {})
    if years:
        d["first_year"], d["last_year"] = years[0], years[-1]
        d["span_years"] = years[-1] - years[0] + 1
    for tally, share in (("date_evidence", "date_evidence_pct"), ("stories_by_source", "source_pct")):
        if s and isinstance(p.get(tally), dict):
            d[share] = {k: round(100 * v / s, 1) for k, v in p[tally].items()}
    if p.get("words_total") is not None:
        d["words_millions"] = round(p["words_total"] / 1e6)
    st = ((src.get("refetch") or {}).get("stratified") or {})
    if st.get("same_day") is not None:
        d["refetch_stratified_day_pct"] = 100 * st["same_day"]
        d["refetch_stratified_year_pct"] = 100 * st["same_year"]
    if p.get("archive_stories") and p.get("archive_with_timestamp") is not None:
        d["pct_archive_with_timestamp"] = 100 * p["archive_with_timestamp"] / p["archive_stories"]
    j = p.get("jan1")
    if isinstance(j, dict):
        d["jan1_redated"] = j.get("dateline_other_year", 0) + j.get("dateline_same_year", 0)
        d["jan1_changed"] = d["jan1_redated"] + j.get("set_null", 0)
    if p.get("tracked_events") is not None:
        d["tracked_events"] = p["tracked_events"]
    elif (src["events"] or {}).get("summary", {}).get("topics_total") is not None:
        d["tracked_events"] = src["events"]["summary"]["topics_total"]
    w = src["wire"]
    if w:
        if w.get("classes"):
            d["wire_agencies"] = [c for c in w["classes"] if c != "staff"]
        if w.get("available"):
            d["wire_agency_stories"] = sum(v for k, v in w["available"].items() if k != "staff")
        if w.get("agency_named_pct"):
            d["wire_named_min"] = min(w["agency_named_pct"].values())
            d["wire_named_max"] = max(w["agency_named_pct"].values())
    jd = src["judged"]
    if jd and jd.get("leave_one_run_out"):
        d["judged_loro_max_ndcg_drop"] = max(v["ndcg10_drop"] for v in jd["leave_one_run_out"].values())
    if jd and jd.get("leave_family_out"):
        d["judged_lfo_max_ndcg_drop"] = max(v["ndcg10_drop"] for ms in jd["leave_family_out"].values()
                                            for v in ms.values())
    t = src["topics"]
    if t:
        d["topic_first_year"] = min(x["year"] for x in t)
        d["topic_last_year"] = max(x["year"] for x in t)
        d["topics_collected_for_event"] = sum(1 for x in t if x.get("collected_for_event"))
        d["topics_wikipedia"] = sum(1 for x in t if urllib.parse.urlsplit(x.get("source") or "").hostname
                                    and urllib.parse.urlsplit(x["source"]).hostname.endswith("wikipedia.org"))
    return d


def lookup(name, index, src, derived):
    if "." in name:
        ns, key = name.split(".", 1)
        if ns not in NAMESPACES:
            raise SystemExit(f"unknown namespace in {{{name}}}")
        v = MISSING if src[ns] is None else src[ns].get(key, MISSING)
    elif name in OPEN:
        return OPEN[name]
    else:
        v = derived.get(name, src["profile"].get(name, MISSING))
    for depth, part in enumerate(INDEX.findall(index)):
        if v is MISSING:
            return MISSING
        if isinstance(v, dict):
            if part in v:
                v = v[part]
            else:
                v = 0 if depth == 0 and name in TALLIES else MISSING
        elif isinstance(v, list):
            try:
                v = v[int(part)]
            except (ValueError, IndexError):
                v = MISSING
        else:
            raise SystemExit(f"cannot index {{{name}{index}}}: {type(v).__name__}")
    return v


def fmt(v, spec, where):
    try:
        if spec == "len":
            return f"{len(v):,}"
        if spec == "code":
            return ", ".join(f"`{x}`" for x in v)
        if spec:
            return format(v, spec)
        if isinstance(v, bool):
            raise TypeError("a flag, not a number")
        if isinstance(v, (int, float)):
            return format(v, ",")
        if isinstance(v, str):
            return v
        if isinstance(v, list) and all(isinstance(x, str) for x in v):
            return ", ".join(v)
        raise TypeError(f"a {type(v).__name__} needs a format")
    except (TypeError, ValueError) as e:
        raise SystemExit(f"cannot format {where}: {e}")


def main():
    src = load()
    derived = derive(src)
    text = open(TEMPLATE).read()
    # the template's note to its editors is not part of the datasheet
    if text.startswith("<!-- TEMPLATE"):
        text = text[text.index("-->") + 3:].lstrip("\n")
    listed = {k for name, index, _, _ in TOKEN.findall(text) if name == "exclusion_reasons"
              for k in INDEX.findall(index)[:1]}
    reasons = src["profile"].get("exclusion_reasons")
    if isinstance(reasons, dict):
        rest = sorted((k for k in reasons if k not in listed), key=lambda k: -reasons[k])
        derived["exclusion_reasons_unlisted"] = (", ".join(f"`{k}` ({reasons[k]:,})" for k in rest)
                                                 or "none")
    derived["sources_read"] = ", ".join(f"`{SOURCES[ns]}`" for ns in SOURCES if src[ns] is not None)
    derived["sources_missing"] = ", ".join(f"`{SOURCES[ns]}`" for ns in SOURCES if src[ns] is None) or "none"

    pending, filled = [], 0

    def fill(m):
        nonlocal filled
        name, index, spec, pct = m.groups()
        v = lookup(name, index, src, derived)
        if v is MISSING:
            pending.append(m.group(0).rstrip("%"))
            return PENDING
        filled += 1
        return fmt(v, spec, m.group(0)) + pct

    out = TOKEN.sub(fill, text)
    left = re.search(r"\{[^{}\n]*\}", out)
    if left:
        raise SystemExit(f"unfilled brace in the template: {left.group(0)}")
    head = ("<!-- Generated by paper/scripts/e15_datasheet.py from docs/ecir/datasheet.template.md "
            "and paper/data/ -- do not edit; edit the template and re-run. -->\n")
    with open(OUT, "w") as f:
        f.write(head + out)
    seen = sorted(set(pending))
    print(f"wrote {os.path.relpath(OUT, ROOT)}: {filled} values filled, {len(pending)} pending "
          f"({len(seen)} distinct)")
    for p in seen:
        print(f"  pending {p}")


if __name__ == "__main__":
    main()
