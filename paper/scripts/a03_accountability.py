"""Does a politician's criminal record change how much the press writes about them?

This is the join the corpus exists to make: 2,882 politicians are linked to
stories, and 4,105 of the 6,268 in the affidavit table carry at least one court
case, with the IPC sections attached. Nothing else lets you ask the question at
this scale for India.

The obvious confound is prominence. A politician with many cases is usually also
a politician who has contested and won more, and winners are covered more
whatever their record; the gazetteer compounds it, because only Lok Sabha winners
are matched on name alone (everyone else needs their party, state or
constituency in the same article), so prominence enters the linkage itself. The
model therefore carries electoral prominence explicitly — ever won a Lok Sabha
seat, number of contests, best vote share — and party fixed effects, and the
case coefficients are read as "holding electoral standing constant".

A second, narrower question avoids the confound entirely: *given* that a story
mentions a politician, is it more likely to be a crime story when that politician
has a serious charge? That is a within-politician-set comparison of story
content, not of story volume.

Writes data/accountability.json.
"""

import collections
import json
import math
import os
import re
import sqlite3

import numpy as np
import pandas as pd
import statsmodels.api as sm

DB = os.environ.get("NEWS_DB", "../../data/news.db")
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "data")
STORY = "a.is_complete = 1 AND a.duplicate_of IS NULL"

# Sections that make a charge serious under Indian law, as the Representation of
# the People Act and ADR's own reporting treat them.
SERIOUS = {
    "302": "murder", "307": "attempt to murder", "376": "rape",
    "395": "dacoity", "396": "dacoity with murder", "397": "robbery with attempt to kill",
    "120B": "criminal conspiracy", "121": "waging war against the state",
    "153A": "promoting enmity", "304": "culpable homicide", "364": "kidnapping for murder",
    "365": "abduction", "409": "criminal breach of trust by public servant",
    "420": "cheating", "467": "forgery of valuable security", "468": "forgery for cheating",
}
SERIOUS_CORE = {"302", "307", "376", "395", "396", "120B", "121", "304", "364"}

# Crime-and-courts vocabulary, matched on word boundaries. The earlier analysis
# used an unanchored alternation that included "ed", so every article containing
# "reported" scored as crime coverage and the reported rate was 99.1%.
CRIME_TERMS = [
    "murder", "rape", "assault", "robbery", "kidnap", "abduct", "fraud", "forgery",
    "corruption", "bribery", "bribe", "embezzle", "extortion", "smuggling",
    "homicide", "arson", "perjury", "conspiracy", "molest", "dacoity",
    "chargesheet", "charge sheet", "acquitted", "acquittal", "convicted", "conviction",
    "arrested", "arrest", "remand", "bail", "custody", "fir", "indicted",
    "prosecution", "prosecuted", "cbi", "enforcement directorate", "vigilance",
    "scam", "scandal", "probe", "graft", "money laundering", "disproportionate assets",
]
CRIME_RE = re.compile(r"(?<![A-Za-z])(?:" + "|".join(re.escape(t) for t in CRIME_TERMS) + r")(?![A-Za-z])", re.I)


def sections_of(text):
    if not text:
        return set()
    return {s.strip().upper() for s in re.split(r"[,;/ ]+", text) if s.strip()}


def main():
    conn = sqlite3.connect(DB)
    res = {}

    # ---- per-politician table -------------------------------------------
    pol = {}
    for pid, name, party, state, gender in conn.execute(
            "SELECT politician_id, name, party, state, gender FROM politicians"):
        pol[pid] = {"politician_id": pid, "name": name, "party": party or "UNKNOWN",
                    "state": state or "UNKNOWN", "gender": gender,
                    "cases": 0, "convicted": 0, "pending": 0,
                    "serious": 0, "serious_core": 0, "stories": 0, "crime_stories": 0,
                    "contests": 0, "wins": 0, "ls_wins": 0, "best_vote_share": 0.0}

    for pid, status, ipc, other in conn.execute(
            "SELECT politician_id, case_status, ipc_sections, other_sections FROM politician_cases"):
        if pid not in pol:
            continue
        d = pol[pid]
        d["cases"] += 1
        if status == "convicted":
            d["convicted"] += 1
        elif status == "pending":
            d["pending"] += 1
        secs = sections_of(ipc) | sections_of(other)
        if secs & set(SERIOUS):
            d["serious"] += 1
        if secs & SERIOUS_CORE:
            d["serious_core"] += 1

    for pid, etype, won, vs in conn.execute(
            "SELECT politician_id, election_type, won, vote_share FROM election_results "
            "WHERE politician_id IS NOT NULL"):
        if pid not in pol:
            continue
        d = pol[pid]
        d["contests"] += 1
        if won:
            d["wins"] += 1
            if etype == "lok_sabha":
                d["ls_wins"] += 1
        if vs:
            d["best_vote_share"] = max(d["best_vote_share"], float(vs))

    # story counts and how many of those stories are crime stories
    for pid, n in conn.execute(f"""
            SELECT ap.politician_id, COUNT(*) FROM article_politicians ap
            JOIN articles a USING(article_id) WHERE {STORY} GROUP BY 1"""):
        if pid in pol:
            pol[pid]["stories"] = n

    logged = 0
    for pid, title, body in conn.execute(f"""
            SELECT ap.politician_id, a.title, a.body_text FROM article_politicians ap
            JOIN articles a USING(article_id) WHERE {STORY}"""):
        if pid not in pol:
            continue
        logged += 1
        if CRIME_RE.search(f"{title or ''} {body or ''}"):
            pol[pid]["crime_stories"] += 1
    res["politician_story_links_scanned"] = logged

    df = pd.DataFrame(pol.values())
    df["any_case"] = (df["cases"] > 0).astype(int)
    df["any_serious"] = (df["serious_core"] > 0).astype(int)
    df["any_conviction"] = (df["convicted"] > 0).astype(int)
    df["covered"] = (df["stories"] > 0).astype(int)
    df["ever_won_ls"] = (df["ls_wins"] > 0).astype(int)
    df["crime_share"] = np.where(df["stories"] > 0, df["crime_stories"] / df["stories"], np.nan)

    res["n_politicians"] = int(len(df))
    res["n_with_case"] = int(df["any_case"].sum())
    res["n_with_serious"] = int(df["any_serious"].sum())
    res["n_covered"] = int(df["covered"].sum())
    res["cases_total"] = int(df["cases"].sum())
    res["convicted_total"] = int(df["convicted"].sum())
    res["pending_total"] = int(df["pending"].sum())

    # descriptive: coverage by case bucket, among politicians the corpus reaches
    cov = df[df["covered"] == 1].copy()
    bins = [0, 1, 2, 3, 6, 11, 10_000]
    labels = ["0", "1", "2", "3-5", "6-10", "11+"]
    cov["case_bucket"] = pd.cut(cov["cases"], bins=bins, right=False, labels=labels)
    res["coverage_by_case_bucket"] = {
        str(k): {"politicians": int(v["stories"].count()),
                 "median_stories": float(v["stories"].median()),
                 "mean_stories": round(float(v["stories"].mean()), 1),
                 "mean_crime_share": round(float(v["crime_share"].mean()), 3)}
        for k, v in cov.groupby("case_bucket", observed=True)
    }

    # ---- model ------------------------------------------------------------
    m = cov.copy()
    m["log_stories"] = np.log(m["stories"])
    top_parties = m["party"].value_counts().head(10).index.tolist()
    for p in top_parties[1:]:
        m[f"party_{p}"] = (m["party"] == p).astype(int)
    X_cols = (["cases", "any_serious", "any_conviction", "ever_won_ls", "contests",
               "best_vote_share"] + [f"party_{p}" for p in top_parties[1:]])
    X = sm.add_constant(m[X_cols].astype(float))
    fit = sm.OLS(m["log_stories"], X).fit(cov_type="HC1")
    res["model_log_stories"] = {
        "n": int(fit.nobs), "r2": round(float(fit.rsquared), 3),
        "baseline_party": top_parties[0],
        "terms": {k: {"coef": round(float(fit.params[k]), 4),
                      "se": round(float(fit.bse[k]), 4),
                      "p": float(fit.pvalues[k])} for k in X.columns},
    }

    # ---- within-coverage content question ---------------------------------
    g_serious = cov[cov["any_serious"] == 1]["crime_share"].dropna()
    g_clean = cov[cov["any_case"] == 0]["crime_share"].dropna()
    g_case_only = cov[(cov["any_case"] == 1) & (cov["any_serious"] == 0)]["crime_share"].dropna()
    from scipy import stats
    u = stats.mannwhitneyu(g_serious, g_clean, alternative="greater")
    res["crime_share_by_record"] = {
        "no_case": {"n": int(len(g_clean)), "mean": round(float(g_clean.mean()), 3),
                    "median": round(float(g_clean.median()), 3)},
        "case_not_serious": {"n": int(len(g_case_only)), "mean": round(float(g_case_only.mean()), 3),
                             "median": round(float(g_case_only.median()), 3)},
        "serious_case": {"n": int(len(g_serious)), "mean": round(float(g_serious.mean()), 3),
                         "median": round(float(g_serious.median()), 3)},
        "mannwhitney_serious_vs_none": {"U": float(u.statistic), "p": float(u.pvalue)},
    }

    # ---- party-level record ------------------------------------------------
    party = df.groupby("party").agg(
        politicians=("politician_id", "count"), cases=("cases", "sum"),
        serious=("serious_core", "sum"), convicted=("convicted", "sum"),
        covered=("covered", "sum"), stories=("stories", "sum")).reset_index()
    party = party[party["politicians"] >= 40].copy()
    party["cases_per_politician"] = (party["cases"] / party["politicians"]).round(2)
    party["pct_with_serious"] = (100 * party["serious"] / party["politicians"]).round(1)
    party["stories_per_politician"] = (party["stories"] / party["politicians"]).round(1)
    res["by_party"] = party.sort_values("cases", ascending=False).to_dict("records")

    # ---- most-charged sections --------------------------------------------
    sec_counts = collections.Counter()
    for (ipc, other) in conn.execute("SELECT ipc_sections, other_sections FROM politician_cases"):
        for s in sections_of(ipc) | sections_of(other):
            if s.rstrip("ABC").isdigit() or s in SERIOUS:
                sec_counts[s] += 1
    res["top_sections"] = [{"section": s, "cases": c, "label": SERIOUS.get(s, "")}
                           for s, c in sec_counts.most_common(20)]

    # ---- how exposed the linking is to name collisions --------------------
    # This measures collisions *inside* the politician table only. The larger
    # risk, a politician sharing a name with someone who is not a politician,
    # is not measurable from these tables and is stated as a limitation.
    import re as _re
    norm = lambda x: _re.sub(r"[^a-z ]", "", (x or "").lower()).strip()
    by_name = collections.defaultdict(set)
    for pid, name in conn.execute("SELECT politician_id, name FROM politicians"):
        by_name[norm(name)].add(pid)
    shared = {n: p for n, p in by_name.items() if len(p) > 1}
    shared_pids = {p for v in shared.values() for p in v}
    tot = sum(int(v) for v in df["stories"])
    hit = int(df[df["politician_id"].isin(shared_pids)]["stories"].sum())
    res["name_ambiguity"] = {
        "distinct_names": len(by_name),
        "shared_names": len(shared),
        "politicians_with_shared_name": len(shared_pids),
        "links_total": tot,
        "links_to_shared_name": hit,
        "pct_links_to_shared_name": round(100 * hit / tot, 2) if tot else 0,
    }

    os.makedirs(OUT, exist_ok=True)
    df.to_csv(os.path.join(OUT, "politicians_panel.csv"), index=False)
    with open(os.path.join(OUT, "accountability.json"), "w") as f:
        json.dump(res, f, indent=2, default=str)

    print(f"politicians            {res['n_politicians']:,}")
    print(f"  with a case          {res['n_with_case']:,}  ({res['cases_total']:,} cases; "
          f"{res['convicted_total']:,} convicted, {res['pending_total']:,} pending)")
    print(f"  with a serious charge{res['n_with_serious']:>6,}")
    print(f"  reached by the corpus{res['n_covered']:>6,}")
    print("\nCOVERAGE BY NUMBER OF CASES (politicians the corpus reaches)")
    for k, v in res["coverage_by_case_bucket"].items():
        print(f"  {k:>5s} cases  n={v['politicians']:>4d}  median {v['median_stories']:>5.0f} "
              f"mean {v['mean_stories']:>7.1f} stories   crime-vocabulary share {v['mean_crime_share']}")
    mm = res["model_log_stories"]
    print(f"\nOLS on log(stories), n={mm['n']}, R2={mm['r2']} (party baseline {mm['baseline_party']})")
    for k in ["cases", "any_serious", "any_conviction", "ever_won_ls", "contests", "best_vote_share"]:
        t = mm["terms"][k]
        print(f"  {k:18s} {t['coef']:+8.4f}  (se {t['se']:.4f}, p={t['p']:.3g})")
    c = res["crime_share_by_record"]
    print(f"\nshare of a politician's stories using crime vocabulary:")
    print(f"  no case        {c['no_case']['mean']}  (n={c['no_case']['n']})")
    print(f"  case, not serious {c['case_not_serious']['mean']}  (n={c['case_not_serious']['n']})")
    print(f"  serious charge {c['serious_case']['mean']}  (n={c['serious_case']['n']})")
    print(f"  Mann-Whitney serious > none: p={c['mannwhitney_serious_vs_none']['p']:.3g}")


if __name__ == "__main__":
    main()
