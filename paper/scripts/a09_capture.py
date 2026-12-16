"""Does attention to economic hardship track economic conditions, and does that
relationship change as press-freedom assessments of India deteriorate?

The question this module addresses is whether the Indian English-language press
under-reports economic distress, and whether any such shift moves together with
partisan attention asymmetry and with India's standing in the RSF World Press
Freedom Index. That is a claim about media capture, and it is worth being
explicit about what this corpus can and cannot establish.

WHAT IT CAN DO. Attention is measurable. For each (outlet, year) cell we compute
the share of stories that use hardship vocabulary, promotional vocabulary and
scrutiny vocabulary, and the share of party mentions going to the governing
party. Because the corpus is an unbalanced panel, every quantity is a rate
inside a cell of at least MIN_CELL stories and every trend is tested within
outlets, exactly as in a04.

The central test is not a trend but an elasticity. If the press reports economic
distress in proportion to how much distress there is, then hardship coverage
should rise with inflation. Regressing the hardship rate on contemporaneous
inflation, with an interaction for the post-2014 period, asks whether that
responsiveness changed. A fall in the interaction term is evidence of
under-reporting relative to conditions, which is a stronger and much harder
claim to fake than a fall in the level of coverage, since the level moves with
the news cycle while the elasticity does not.

WHAT IT CANNOT DO. It cannot attribute any change to a cause. Ownership
pressure, advertiser pressure, editorial self-selection, changes in what
audiences click on, and changes in the corpus itself all produce the same
signature in attention data, and nothing here distinguishes them. The RSF
comparison is descriptive and weak by construction: there are at most fourteen
annual observations, both series trend, and RSF replaced its methodology for the
2022 edition and states that ranks either side of that break should not be
compared. We therefore report the RSF relationship separately for each
methodology era, report the sample size next to every coefficient, and do not
interpret a correlation over so few autocorrelated points as evidence of
anything causal.

Writes data/capture.json.
"""

import collections
import csv
import json
import multiprocessing as mp
import os
import re
import sqlite3
import statistics

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats

DB = os.environ.get("NEWS_DB", "../../data/news.db")
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "data")
REF = os.path.join(HERE, "..", "data", "reference")

STORY = "a.is_complete = 1 AND a.duplicate_of IS NULL"
MIN_CELL = 30
MIN_YEARS = 6
FIRST_YEAR = 2005           # before this the panel is too thin for rate work

# ---------------------------------------------------------------- lexicons
# Every term is matched on word boundaries. Multi-word terms are matched as
# phrases. The lists were checked against sampled matches before use; the
# failure mode to avoid is the one that produced a 99.1% "crime coverage" rate
# in an earlier analysis, namely an unanchored alternation.

ECON_SUBJECT = [
    "economy", "economic", "gdp", "inflation", "unemployment", "jobless",
    "fiscal deficit", "rupee", "budget", "gst", "income tax", "rbi",
    "repo rate", "exports", "imports", "trade deficit", "industrial output",
    "manufacturing", "agriculture", "farm", "bank", "npa", "investment",
    "stock market", "sensex", "nifty", "recession", "slowdown", "growth rate",
]

# Distress: conditions people experience, as distinct from macro commentary.
HARDSHIP = [
    "unemployment", "unemployed", "jobless", "job losses", "job loss",
    "layoffs", "laid off", "retrenchment", "price rise", "prices rose",
    "costlier", "inflation", "food inflation", "fuel price", "petrol price",
    "diesel price", "farm distress", "agrarian distress", "farmer suicide",
    "farmer suicides", "crop failure", "debt trap", "indebtedness",
    "poverty", "malnutrition", "hunger", "starvation", "wage cut",
    "bad loans", "npa", "non-performing assets", "bank fraud", "default",
    "slowdown", "recession", "contraction", "gdp slowdown", "rural distress",
    "migrant workers", "informal sector", "shutdown", "factory closure",
]

# Promotional register: the vocabulary of official economic communication.
PROMOTIONAL = [
    "fastest-growing", "fastest growing", "record high", "all-time high",
    "historic", "landmark", "transformative", "atmanirbhar", "make in india",
    "new india", "amrit kaal", "vishwaguru", "world-beating", "unprecedented growth",
    "growth story", "bright spot", "reform push", "ease of doing business",
    "self-reliant", "milestone", "surge in investment", "robust growth",
]

# Scrutiny register: the vocabulary of holding power to account.
SCRUTINY = [
    "opposition slammed", "opposition slams", "criticised the government",
    "criticized the government", "questioned the government", "cag report",
    "comptroller and auditor general", "parliamentary panel",
    "standing committee", "right to information", "rti", "data withheld",
    "no data", "government did not respond", "declined to comment",
    "jobless growth", "misleading claim", "fact-check", "contradicts",
    "accountability", "transparency", "audit found", "irregularities",
]


def rx(terms):
    return re.compile(
        r"(?<![A-Za-z])(?:" + "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
        + r")(?![A-Za-z])", re.I)


ECON_RE, HARD_RE = rx(ECON_SUBJECT), rx(HARDSHIP)
PROMO_RE, SCRUT_RE = rx(PROMOTIONAL), rx(SCRUTINY)


WORKER = {}


def _init_worker():
    """Compile the four lexicons once per process rather than once per row."""
    WORKER["econ"] = rx(ECON_SUBJECT)
    WORKER["hard"] = rx(HARDSHIP)
    WORKER["promo"] = rx(PROMOTIONAL)
    WORKER["scrut"] = rx(SCRUTINY)


def _scan_chunk(bounds):
    """Count lexicon hits per (outlet, year) for one slice of article ids.

    Scanning 2.2 GB of body text through four alternations is the only slow step
    in this module, and it parallelises cleanly because the cells are disjoint
    counters that the parent merges by addition.
    """
    lo, hi = bounds
    conn = sqlite3.connect(DB, timeout=600)
    rows = conn.execute(f"""
        SELECT o.slug, a.published_date, a.title, a.body_text
        FROM articles a JOIN outlets o USING(outlet_id)
        WHERE a.article_id >= ? AND a.article_id < ?
          AND {STORY} AND a.published_date GLOB '[12][0-9][0-9][0-9]*'""",
        (lo, hi)).fetchall()
    conn.close()

    econ_re, hard_re = WORKER["econ"], WORKER["hard"]
    promo_re, scrut_re = WORKER["promo"], WORKER["scrut"]
    out = collections.defaultdict(lambda: [0, 0, 0, 0, 0, 0])
    for slug, date, title, body in rows:
        yr = int(date[:4])
        if yr < 1995 or yr > 2026:
            continue
        text = f"{title or ''} {body or ''}"
        c = out[(slug, yr)]
        c[0] += 1
        is_econ = bool(econ_re.search(text))
        is_hard = bool(hard_re.search(text))
        if is_econ:
            c[1] += 1
        if is_hard:
            c[2] += 1
        if is_econ and is_hard:
            c[5] += 1
        if promo_re.search(text):
            c[3] += 1
        if scrut_re.search(text):
            c[4] += 1
    return dict(out)


def read_ref(name):
    rows = []
    with open(os.path.join(REF, name)) as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            rows.append(line)
    return list(csv.DictReader(rows))


def within_outlet_trend(cells, key, first_year=FIRST_YEAR):
    by_outlet = collections.defaultdict(list)
    for (slug, yr), d in cells.items():
        if d["n"] >= MIN_CELL and yr >= first_year:
            by_outlet[slug].append((yr, 100.0 * d[key] / d["n"]))
    up = down = flat = 0
    slopes, per_outlet = [], {}
    for slug, pts in by_outlet.items():
        if len(pts) < MIN_YEARS:
            continue
        r = stats.linregress(np.array([p[0] for p in pts], float),
                             np.array([p[1] for p in pts], float))
        slopes.append(r.slope)
        per_outlet[slug] = {"years": len(pts), "slope_pp_per_year": round(float(r.slope), 4),
                            "p": float(r.pvalue)}
        if r.pvalue < 0.05 and r.slope > 0:
            up += 1
        elif r.pvalue < 0.05 and r.slope < 0:
            down += 1
        else:
            flat += 1
    return {"outlets_tested": len(per_outlet), "rising": up, "falling": down,
            "no_significant_trend": flat,
            "median_slope_pp_per_year": round(float(np.median(slopes)), 4) if slopes else None,
            "per_outlet": per_outlet}


def main():
    import sqlite3
    conn = sqlite3.connect(DB)
    res = {"parameters": {"min_cell": MIN_CELL, "min_years": MIN_YEARS,
                          "first_year": FIRST_YEAR}}

    lo, hi = conn.execute("SELECT MIN(article_id), MAX(article_id) FROM articles").fetchone()
    step = 20000
    chunks = [(i, min(i + step, hi + 1)) for i in range(lo, hi + 1, step)]
    workers = int(os.environ.get("WORKERS", min(mp.cpu_count(), 24)))
    print(f"scanning {len(chunks)} id ranges on {workers} workers", flush=True)

    merged = collections.defaultdict(lambda: [0, 0, 0, 0, 0, 0])
    with mp.Pool(workers, initializer=_init_worker) as pool:
        for part in pool.imap_unordered(_scan_chunk, chunks):
            for key, v in part.items():
                m = merged[key]
                for i in range(6):
                    m[i] += v[i]
    FIELDS = ("n", "econ", "hardship", "promo", "scrutiny", "econ_hardship")
    cells = {k: dict(zip(FIELDS, v)) for k, v in merged.items()}

    # governing-party share of the two national parties' mentions, per cell
    party = collections.defaultdict(lambda: collections.Counter())
    for slug, yr, name, n in conn.execute(f"""
            SELECT o.slug, CAST(substr(a.published_date,1,4) AS INTEGER), e.name,
                   SUM(ae.mention_count)
            FROM article_entities ae JOIN entities e USING(entity_id)
            JOIN articles a USING(article_id) JOIN outlets o USING(outlet_id)
            WHERE {STORY} AND e.entity_type='party' AND e.name IN ('BJP','INC')
              AND a.published_date GLOB '[12][0-9][0-9][0-9]*'
            GROUP BY 1,2,3"""):
        if yr and 1995 <= yr <= 2026:
            party[(slug, yr)][name] = n or 0

    # ---- within-outlet trends -------------------------------------------
    for label, key in (("econ_subject", "econ"), ("hardship", "hardship"),
                       ("promotional", "promo"), ("scrutiny", "scrutiny")):
        res[f"trend_{label}"] = within_outlet_trend(cells, key)

    # ---- annual series, equal-weighted across outlets present ------------
    annual = {}
    for yr in range(FIRST_YEAR, 2027):
        vals = collections.defaultdict(list)
        bjp = inc = 0
        for (slug, y), d in cells.items():
            if y != yr or d["n"] < MIN_CELL:
                continue
            vals["econ"].append(100.0 * d["econ"] / d["n"])
            vals["hardship"].append(100.0 * d["hardship"] / d["n"])
            vals["promo"].append(100.0 * d["promo"] / d["n"])
            vals["scrutiny"].append(100.0 * d["scrutiny"] / d["n"])
            p = party.get((slug, y), {})
            bjp += p.get("BJP", 0)
            inc += p.get("INC", 0)
        if not vals["econ"]:
            continue
        annual[yr] = {k: round(statistics.fmean(v), 3) for k, v in vals.items()}
        annual[yr]["outlets"] = len(vals["econ"])
        annual[yr]["stories"] = sum(d["n"] for (s, y), d in cells.items()
                                    if y == yr and d["n"] >= MIN_CELL)
        annual[yr]["bjp_share_of_two"] = round(bjp / (bjp + inc), 4) if (bjp + inc) else None
    res["annual"] = {str(k): v for k, v in annual.items()}

    # ---- the elasticity test ---------------------------------------------
    macro = {int(r["year"]): r for r in read_ref("india_macro.csv")}
    rows = []
    for (slug, yr), d in cells.items():
        if d["n"] < MIN_CELL or yr < FIRST_YEAR or yr not in macro:
            continue
        rows.append({
            "outlet": slug, "year": yr, "n": d["n"],
            "hardship": 100.0 * d["hardship"] / d["n"],
            "econ": 100.0 * d["econ"] / d["n"],
            "promo": 100.0 * d["promo"] / d["n"],
            "scrutiny": 100.0 * d["scrutiny"] / d["n"],
            "cpi": float(macro[yr]["cpi_inflation_pct"]),
            "gdp": float(macro[yr]["gdp_growth_pct"]),
            "unemp": float(macro[yr]["unemployment_pct"]),
            "post2014": 1 if yr >= 2015 else 0,
        })
    df = pd.DataFrame(rows)
    res["elasticity_n_cells"] = int(len(df))
    res["elasticity_n_outlets"] = int(df["outlet"].nunique())

    if len(df) > 60:
        # Outlet fixed effects: the question is whether a given newsroom's
        # responsiveness to inflation changed, not whether newsrooms differ.
        big = df["outlet"].value_counts()
        keep = big[big >= MIN_YEARS].index
        d2 = df[df["outlet"].isin(keep)].copy()
        for o in list(keep)[1:]:
            d2[f"fe_{o}"] = (d2["outlet"] == o).astype(int)
        fe = [c for c in d2.columns if c.startswith("fe_")]
        d2["cpi_x_post"] = d2["cpi"] * d2["post2014"]
        X = sm.add_constant(d2[["cpi", "post2014", "cpi_x_post"] + fe].astype(float))
        fit = sm.OLS(d2["hardship"], X).fit(cov_type="cluster",
                                            cov_kwds={"groups": d2["outlet"]})
        res["elasticity_model"] = {
            "n": int(fit.nobs), "outlets": int(d2["outlet"].nunique()),
            "r2": round(float(fit.rsquared), 3),
            "note": "outlet fixed effects included; SEs clustered by outlet",
            "terms": {k: {"coef": round(float(fit.params[k]), 4),
                          "se": round(float(fit.bse[k]), 4),
                          "p": float(fit.pvalues[k])}
                      for k in ("const", "cpi", "post2014", "cpi_x_post")},
        }
        # Same model with the other registers as outcomes, plus a placebo. If
        # hardship coverage really decoupled from inflation, an outcome with no
        # reason to respond to inflation should show no such break; the econ
        # subject rate is the placebo, since it tracks whether the economy is
        # being written about at all rather than whether distress is.
        for name, col in (("promotional", "promo"), ("scrutiny", "scrutiny"),
                          ("placebo_econ_subject", "econ")):
            f2 = sm.OLS(d2[col], X).fit(cov_type="cluster",
                                        cov_kwds={"groups": d2["outlet"]})
            res[f"elasticity_model_{name}"] = {
                "n": int(f2.nobs), "r2": round(float(f2.rsquared), 3),
                "terms": {k: {"coef": round(float(f2.params[k]), 4),
                              "se": round(float(f2.bse[k]), 4),
                              "p": float(f2.pvalues[k])}
                          for k in ("const", "cpi", "post2014", "cpi_x_post")},
            }

        # Is 2015 a cherry-picked break? Refit at every plausible break year and
        # report the interaction, so a reader can see whether the result depends
        # on the cut or is a feature of the decade.
        sens = {}
        for cut in range(2010, 2021):
            dd = d2.copy()
            dd["post"] = (dd["year"] >= cut).astype(int)
            dd["cpi_x_post"] = dd["cpi"] * dd["post"]
            Xs = sm.add_constant(dd[["cpi", "post", "cpi_x_post"] + fe].astype(float))
            try:
                fs = sm.OLS(dd["hardship"], Xs).fit(cov_type="cluster",
                                                    cov_kwds={"groups": dd["outlet"]})
                sens[str(cut)] = {"interaction": round(float(fs.params["cpi_x_post"]), 4),
                                  "p": round(float(fs.pvalues["cpi_x_post"]), 4)}
            except Exception:
                sens[str(cut)] = None
        res["break_year_sensitivity"] = sens

        # The interaction is negative at every break year and largest at the
        # earliest one, which is what a gradual decline looks like rather than a
        # structural break at any particular election. A second explanation has
        # to be ruled in or out before any of it is read politically: inflation
        # was high and variable up to 2013 and low and flat afterwards, so the
        # regressor simply carries less information in the later period and the
        # later slope is less identifiable.
        pre = d2[d2["year"] < 2015]["cpi"]
        post = d2[d2["year"] >= 2015]["cpi"]
        res["inflation_variance"] = {
            "pre2015": {"mean": round(float(pre.mean()), 2),
                        "sd": round(float(pre.std()), 2),
                        "range": [round(float(pre.min()), 2), round(float(pre.max()), 2)]},
            "post2014": {"mean": round(float(post.mean()), 2),
                         "sd": round(float(post.std()), 2),
                         "range": [round(float(post.min()), 2), round(float(post.max()), 2)]},
            "sd_ratio": round(float(post.std() / pre.std()), 2),
        }

        # Which newsrooms drive the promotional rise, and by how much.
        promo_by_outlet = []
        for slug, g in d2.groupby("outlet"):
            if len(g) < MIN_YEARS:
                continue
            r = stats.linregress(g["year"].astype(float), g["promo"].astype(float))
            early = g[g["year"] <= 2014]["promo"].mean()
            late = g[g["year"] >= 2020]["promo"].mean()
            promo_by_outlet.append({
                "outlet": slug, "years": int(len(g)),
                "slope_pp_per_year": round(float(r.slope), 3), "p": round(float(r.pvalue), 4),
                "mean_to_2014": None if pd.isna(early) else round(float(early), 2),
                "mean_from_2020": None if pd.isna(late) else round(float(late), 2)})
        promo_by_outlet.sort(key=lambda d: -d["slope_pp_per_year"])
        res["promotional_by_outlet"] = promo_by_outlet

        # The outlets at the top of that list are business papers, where "record
        # high" and "robust growth" are ordinary market vocabulary rather than
        # political register. If the rise is confined to them, the promotional
        # result says something about financial journalism and nothing about
        # capture, so the trend is refitted on general-news outlets alone.
        BUSINESS = {"livemint", "moneycontrol", "economic_times", "business_standard",
                    "financial_express", "the_ken", "ndtv_profit", "firstpost"}
        gen = [d for d in promo_by_outlet if d["outlet"] not in BUSINESS]
        bus = [d for d in promo_by_outlet if d["outlet"] in BUSINESS]

        def summarise(rows):
            if not rows:
                return None
            sl = [r["slope_pp_per_year"] for r in rows]
            return {"outlets": len(rows),
                    "rising_p05": sum(1 for r in rows if r["p"] < 0.05 and r["slope_pp_per_year"] > 0),
                    "falling_p05": sum(1 for r in rows if r["p"] < 0.05 and r["slope_pp_per_year"] < 0),
                    "median_slope": round(float(np.median(sl)), 3)}

        res["promotional_split"] = {"general_news": summarise(gen), "business": summarise(bus)}

        # Unemployment as an alternative measure of distress. The ILO modelled
        # series is close to flat before 2019, so this is a weak check rather
        # than a second test.
        dd = d2.copy()
        dd["unemp_x_post"] = dd["unemp"] * dd["post2014"]
        Xu = sm.add_constant(dd[["unemp", "post2014", "unemp_x_post"] + fe].astype(float))
        fu = sm.OLS(dd["hardship"], Xu).fit(cov_type="cluster",
                                            cov_kwds={"groups": dd["outlet"]})
        res["elasticity_model_unemployment"] = {
            "n": int(fu.nobs), "r2": round(float(fu.rsquared), 3),
            "terms": {k: {"coef": round(float(fu.params[k]), 4),
                          "se": round(float(fu.bse[k]), 4),
                          "p": float(fu.pvalues[k])}
                      for k in ("unemp", "post2014", "unemp_x_post")},
        }

    # ---- RSF overlay, reported per methodology era ------------------------
    rsf = {int(r["year"]): r for r in read_ref("rsf_india.csv")}
    res["rsf"] = {str(y): {"rank": int(r["rank"]), "era": r["methodology_era"]}
                  for y, r in rsf.items()}
    corr = {}
    for era in ("pre2022", "post2022", "all"):
        yrs = [y for y in annual
               if y in rsf and (era == "all" or rsf[y]["methodology_era"] == era)]
        if len(yrs) < 4:
            corr[era] = {"n_years": len(yrs), "note": "too few years to report"}
            continue
        ranks = [int(rsf[y]["rank"]) for y in yrs]
        out = {"n_years": len(yrs), "years": sorted(yrs)}
        for key in ("hardship", "promo", "scrutiny", "econ"):
            vals = [annual[y][key] for y in yrs]
            r = stats.spearmanr(ranks, vals)
            out[key] = {"spearman_rho_vs_rank": round(float(r.statistic), 3),
                        "p": round(float(r.pvalue), 4)}
        bs = [annual[y]["bjp_share_of_two"] for y in yrs if annual[y]["bjp_share_of_two"]]
        if len(bs) == len(yrs):
            r = stats.spearmanr(ranks, bs)
            out["bjp_share_of_two"] = {"spearman_rho_vs_rank": round(float(r.statistic), 3),
                                       "p": round(float(r.pvalue), 4)}
        corr[era] = out
    res["rsf_correlations"] = corr

    # The BJP share of the two national parties' mentions is reported beside the
    # party in office, because a share above one half under a Congress
    # government is a fact about the measure rather than about attention: the
    # acronym BJP is a single token whereas the INC is named in several ways,
    # and an opposition is named often in conflict framing.
    RULING = {y: ("INC" if 2004 <= y < 2014 else "BJP") for y in range(1995, 2027)}
    RULING.update({y: "BJP" for y in range(1998, 2004)})
    res["governing_party_by_year"] = {str(y): RULING[y] for y in sorted(annual)}
    era = collections.defaultdict(list)
    for y, a in annual.items():
        if a.get("bjp_share_of_two") and y >= FIRST_YEAR:
            era[RULING[y]].append(a["bjp_share_of_two"])
    res["bjp_share_by_era"] = {
        k: {"years": len(v), "mean": round(statistics.fmean(v), 3),
            "min": round(min(v), 3), "max": round(max(v), 3)}
        for k, v in era.items()}
    res["rsf_caveat"] = (
        "RSF replaced its seven-category questionnaire with a five-indicator "
        "framework for the 2022 edition and states that ranks either side of that "
        "break are not comparable, so the eras are reported separately. With at "
        "most eight annual observations per era, and with both series trending, "
        "these coefficients are descriptive and cannot support a causal reading.")

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "capture.json"), "w") as f:
        json.dump(res, f, indent=2)

    print(f"panel cells used: {res['elasticity_n_cells']:,} "
          f"across {res['elasticity_n_outlets']} outlets, {FIRST_YEAR}-2026\n")
    print("WITHIN-OUTLET TRENDS (rate as % of an outlet-year's stories)")
    for label in ("econ_subject", "hardship", "promotional", "scrutiny"):
        t = res[f"trend_{label}"]
        print(f"  {label:14s} tested {t['outlets_tested']:2d}  rising {t['rising']:2d}  "
              f"falling {t['falling']:2d}  flat {t['no_significant_trend']:2d}  "
              f"median {t['median_slope_pp_per_year']:+.3f} pp/yr")
    if "elasticity_model" in res:
        m = res["elasticity_model"]
        print(f"\nHARDSHIP COVERAGE vs INFLATION  (n={m['n']} cells, "
              f"{m['outlets']} outlets, R2={m['r2']})")
        for k in ("cpi", "post2014", "cpi_x_post"):
            t = m["terms"][k]
            print(f"  {k:12s} {t['coef']:+8.4f}  (se {t['se']:.4f}, p={t['p']:.3g})")
        for name in ("promotional", "scrutiny"):
            mm = res.get(f"elasticity_model_{name}")
            if mm:
                t = mm["terms"]["cpi_x_post"]
                print(f"  [{name}] cpi_x_post {t['coef']:+.4f} (p={t['p']:.3g})")
    print("\nANNUAL SERIES")
    print(f"  {'yr':>4s} {'outl':>4s} {'stories':>8s} {'econ%':>7s} {'hard%':>7s} "
          f"{'promo%':>7s} {'scrut%':>7s} {'BJPshr':>7s}")
    for y in sorted(annual):
        a = annual[y]
        bs = f"{a['bjp_share_of_two']:.3f}" if a["bjp_share_of_two"] else "   -  "
        print(f"  {y:4d} {a['outlets']:4d} {a['stories']:8,} {a['econ']:7.2f} "
              f"{a['hardship']:7.2f} {a['promo']:7.2f} {a['scrutiny']:7.2f} {bs:>7s}")
    if "break_year_sensitivity" in res:
        print("\nBREAK-YEAR SENSITIVITY (interaction of inflation with post-break)")
        for cut, v in res["break_year_sensitivity"].items():
            if v:
                print(f"    {cut}: {v['interaction']:+7.3f}  p={v['p']:.3f}")
    if "inflation_variance" in res:
        v = res["inflation_variance"]
        print(f"\nINFLATION AS A REGRESSOR: sd {v['pre2015']['sd']} before 2015 "
              f"against {v['post2014']['sd']} after, ratio {v['sd_ratio']}")
    if "promotional_by_outlet" in res:
        print("\nPROMOTIONAL VOCABULARY BY OUTLET (pp per year, to 2014 vs from 2020)")
        for d in res["promotional_by_outlet"][:8]:
            e = d["mean_to_2014"] if d["mean_to_2014"] is not None else float("nan")
            l = d["mean_from_2020"] if d["mean_from_2020"] is not None else float("nan")
            print(f"    {d['outlet']:18s} {d['slope_pp_per_year']:+6.3f} "
                  f"(p={d['p']:.3f})   {e:5.1f}% -> {l:5.1f}%")
    if res.get("promotional_split"):
        print("\n  excluding business and markets outlets:")
        for k, v in res["promotional_split"].items():
            if v:
                print(f"    {k:14s} {v['outlets']:2d} outlets, rising {v['rising_p05']}, "
                      f"falling {v['falling_p05']}, median {v['median_slope']:+.3f} pp/yr")
    if "bjp_share_by_era" in res:
        print("\nGOVERNING-PARTY ATTENTION (BJP share of BJP+INC mentions)")
        for k, v in res["bjp_share_by_era"].items():
            print(f"    under {k:3s} government: mean {v['mean']:.3f} "
                  f"(range {v['min']:.3f}-{v['max']:.3f}, {v['years']} years)")
    print("\nRSF OVERLAY (Spearman against rank; a positive rho means the rate")
    print("rises as the rank number rises, i.e. as assessed press freedom falls)")
    for era, c in res["rsf_correlations"].items():
        if "note" in c:
            print(f"  {era:9s} {c['note']} (n={c['n_years']})")
            continue
        print(f"  {era:9s} n={c['n_years']:2d}  " + "  ".join(
            f"{k}={c[k]['spearman_rho_vs_rank']:+.2f}(p={c[k]['p']:.3f})"
            for k in ("hardship", "promo", "scrutiny") if k in c))


if __name__ == "__main__":
    main()
