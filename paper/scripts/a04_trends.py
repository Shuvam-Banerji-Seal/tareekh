"""Longitudinal claims, re-measured so that collection cannot fake them.

Three claims are routinely made about Indian English journalism and are easy to
"find" in a corpus like this one by accident: that crime coverage is rising,
that sensationalism took off after 2014, and that articles are getting shorter.
All three were in the earlier draft of this paper, and all three were computed
from raw yearly counts over a corpus whose 2026 slice is 127 times the size of
its 2018 slice.

Here each is computed as a rate inside an (outlet, year) cell of at least
MIN_CELL stories, and a trend is only reported as a trend if it survives a
within-outlet test: for every outlet observed in at least MIN_YEARS such years,
regress the rate on the year, and report how many outlets move up versus down.
A corpus-wide artefact does not survive that; a real change does.

Also here: the two external validations. State crime coverage against NCRB's
recorded crime, and party coverage against the electoral-bond money the parties
actually received.

Writes data/trends.json.
"""

import collections
import csv
import json
import os
import re
import sqlite3
import statistics

import numpy as np
from scipy import stats

DB = os.environ.get("NEWS_DB", "../../data/news.db")
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "data")
GOVT = os.path.join(HERE, "..", "data", "govt")
STORY = "a.is_complete = 1 AND a.duplicate_of IS NULL"
MIN_CELL = 30
MIN_YEARS = 6

CRIME_TERMS = [
    "murder", "rape", "assault", "robbery", "kidnap", "abduct", "fraud", "forgery",
    "corruption", "bribery", "bribe", "embezzle", "extortion", "smuggling",
    "homicide", "arson", "perjury", "conspiracy", "molest", "dacoity",
    "chargesheet", "charge sheet", "acquitted", "acquittal", "convicted", "conviction",
    "arrested", "arrest", "remand", "bail", "custody", "fir", "indicted",
    "prosecution", "prosecuted", "cbi", "enforcement directorate", "vigilance",
    "scam", "scandal", "probe", "graft", "money laundering", "disproportionate assets",
]
# Words a headline uses to sell a story rather than describe it.
SENSATIONAL_TERMS = [
    "shocking", "shocker", "outrage", "outrageous", "explosive", "stunning",
    "bombshell", "devastating", "horrific", "terrifying", "unbelievable",
    "jaw-dropping", "slams", "blasts", "lashes out", "sensational", "startling",
    "scathing", "furious", "fury", "storm erupts", "viral",
]

CRIME_RE = re.compile(r"(?<![A-Za-z])(?:" + "|".join(map(re.escape, CRIME_TERMS)) + r")(?![A-Za-z])", re.I)
SENS_RE = re.compile(r"(?<![A-Za-z])(?:" + "|".join(map(re.escape, SENSATIONAL_TERMS)) + r")(?![A-Za-z])", re.I)


def within_outlet_trend(cells, key):
    """For each outlet with MIN_YEARS observations, OLS slope of rate on year."""
    by_outlet = collections.defaultdict(list)
    for (slug, yr), d in cells.items():
        if d["n"] >= MIN_CELL:
            by_outlet[slug].append((yr, d[key] / d["n"]))
    up = down = flat = 0
    slopes = []
    per_outlet = {}
    for slug, pts in by_outlet.items():
        if len(pts) < MIN_YEARS:
            continue
        xs = np.array([p[0] for p in pts], float)
        ys = np.array([p[1] for p in pts], float) * 100
        r = stats.linregress(xs, ys)
        slopes.append(r.slope)
        per_outlet[slug] = {"years": len(pts), "slope_pp_per_year": round(float(r.slope), 4),
                            "p": float(r.pvalue)}
        if r.pvalue < 0.05 and r.slope > 0:
            up += 1
        elif r.pvalue < 0.05 and r.slope < 0:
            down += 1
        else:
            flat += 1
    return {
        "outlets_tested": len(per_outlet),
        "rising": up, "falling": down, "no_significant_trend": flat,
        "median_slope_pp_per_year": round(float(np.median(slopes)), 4) if slopes else None,
        "per_outlet": per_outlet,
    }


def main():
    conn = sqlite3.connect(DB)
    res = {}

    cells = collections.defaultdict(lambda: {"n": 0, "crime": 0, "sens": 0, "sens_title": 0,
                                             "byline": 0, "words": 0, "wordrows": 0})
    corpus = {"n": 0, "crime": 0, "sens": 0}
    is_crime = set()          # reused by the per-state pass below
    for aid, slug, date, title, body, author, wc in conn.execute(f"""
            SELECT a.article_id, o.slug, a.published_date, a.title, a.body_text,
                   a.author, a.word_count
            FROM articles a JOIN outlets o USING(outlet_id)
            WHERE {STORY} AND a.published_date GLOB '[12][0-9][0-9][0-9]*'"""):
        yr = int(date[:4])
        if yr < 1995 or yr > 2026:
            continue
        text = f"{title or ''} {body or ''}"
        c = cells[(slug, yr)]
        c["n"] += 1
        corpus["n"] += 1
        if CRIME_RE.search(text):
            c["crime"] += 1
            corpus["crime"] += 1
            is_crime.add(aid)
        if SENS_RE.search(text):
            c["sens"] += 1
            corpus["sens"] += 1
        if title and SENS_RE.search(title):
            c["sens_title"] += 1
        if author and author.strip():
            c["byline"] += 1
        if wc and wc > 0:
            c["words"] += wc
            c["wordrows"] += 1

    res["corpus_rates"] = {
        "stories_dated": corpus["n"],
        "crime_vocabulary_pct": round(100 * corpus["crime"] / corpus["n"], 1),
        "sensational_vocabulary_pct": round(100 * corpus["sens"] / corpus["n"], 1),
    }

    res["crime_trend"] = within_outlet_trend(cells, "crime")
    res["sensational_trend"] = within_outlet_trend(cells, "sens")
    res["sensational_headline_trend"] = within_outlet_trend(cells, "sens_title")
    res["byline_trend"] = within_outlet_trend(cells, "byline")

    # article length: mean words per story inside each cell
    length_cells = {k: {"n": v["wordrows"], "words": v["words"]}
                    for k, v in cells.items() if v["wordrows"] >= MIN_CELL}
    by_outlet = collections.defaultdict(list)
    for (slug, yr), v in length_cells.items():
        by_outlet[slug].append((yr, v["words"] / v["n"]))
    up = down = flat = 0
    slopes, per_outlet = [], {}
    for slug, pts in by_outlet.items():
        if len(pts) < MIN_YEARS:
            continue
        r = stats.linregress(np.array([p[0] for p in pts], float),
                             np.array([p[1] for p in pts], float))
        slopes.append(r.slope)
        per_outlet[slug] = {"years": len(pts), "slope_words_per_year": round(float(r.slope), 2),
                            "p": float(r.pvalue)}
        if r.pvalue < 0.05 and r.slope > 0:
            up += 1
        elif r.pvalue < 0.05 and r.slope < 0:
            down += 1
        else:
            flat += 1
    res["length_trend"] = {"outlets_tested": len(per_outlet), "rising": up, "falling": down,
                           "no_significant_trend": flat,
                           "median_slope_words_per_year": round(float(np.median(slopes)), 2) if slopes else None,
                           "per_outlet": per_outlet}

    # yearly aggregate rates, equal-weighted across outlets present that year
    yearly = collections.defaultdict(lambda: collections.defaultdict(list))
    for (slug, yr), v in cells.items():
        if v["n"] < MIN_CELL:
            continue
        yearly[yr]["crime"].append(100 * v["crime"] / v["n"])
        yearly[yr]["sens"].append(100 * v["sens"] / v["n"])
        yearly[yr]["byline"].append(100 * v["byline"] / v["n"])
        if v["wordrows"]:
            yearly[yr]["words"].append(v["words"] / v["wordrows"])
    res["yearly_rates"] = {
        str(y): {k: round(statistics.fmean(v), 2) for k, v in d.items() if v}
        | {"outlets": len({s for (s, yy) in cells if yy == y and cells[(s, yy)]["n"] >= MIN_CELL})}
        for y, d in sorted(yearly.items())
    }

    # ---- NCRB: recorded crime against crime coverage, by state --------------
    ncrb = collections.Counter()
    with open(os.path.join(GOVT, "crime_ncrb.csv")) as f:
        for row in csv.DictReader(f):
            st = (row.get("States/UTs") or "").strip()
            tot = row.get("Total Cognizable IPC crimes")
            if st and tot and tot.strip().isdigit():
                ncrb[st] += int(tot)
    alias = {"Delhi UT": "Delhi", "A&N Islands": "Andaman and Nicobar Islands",
             "D&N Haveli": "Dadra and Nagar Haveli and Daman and Diu",
             "Daman & Diu": "Dadra and Nagar Haveli and Daman and Diu",
             "Jammu & Kashmir": "Jammu and Kashmir", "Puducherry": "Puducherry",
             "Odisha": "Odisha"}
    ncrb = collections.Counter({alias.get(k, k): v for k, v in ncrb.items()})

    # is_crime was filled by the pass above, so the bodies are read once for the
    # whole module. Scanning per (story, state) link instead re-reads each body
    # up to a dozen times and turns a two-minute pass into half an hour. It also
    # means this comparison covers dated stories only, which is the same
    # restriction the rest of the module works under.
    crime_by_state = collections.Counter()
    for sname, aid in conn.execute(f"""
            SELECT e.name, a.article_id
            FROM article_entities ae JOIN entities e USING(entity_id)
            JOIN articles a USING(article_id)
            WHERE {STORY} AND e.entity_type='location'"""):
        if aid in is_crime:
            crime_by_state[sname] += 1

    tot_ncrb = sum(ncrb.values())
    tot_crime_cov = sum(crime_by_state.values())
    rows = []
    for st, recorded in ncrb.most_common():
        cov = crime_by_state.get(st, 0)
        if recorded < 5000 or cov < 50:
            continue
        rows.append({
            "state": st, "ncrb_ipc_crimes_2014": recorded,
            "crime_framed_stories": cov,
            "ncrb_share_pct": round(100 * recorded / tot_ncrb, 2),
            "coverage_share_pct": round(100 * cov / tot_crime_cov, 2),
            "coverage_per_recorded_crime": round((cov / tot_crime_cov) / (recorded / tot_ncrb), 2),
        })
    rows.sort(key=lambda d: -d["coverage_per_recorded_crime"])
    res["ncrb_vs_coverage"] = rows
    if len(rows) > 3:
        r = stats.spearmanr([d["ncrb_share_pct"] for d in rows],
                            [d["coverage_share_pct"] for d in rows])
        res["ncrb_spearman"] = {"rho": round(float(r.statistic), 3), "p": float(r.pvalue),
                                "n_states": len(rows)}

    # ---- electoral bonds against party coverage ----------------------------
    bonds = collections.Counter()
    with open(os.path.join(GOVT, "eb_parties.csv")) as f:
        for row in csv.DictReader(f):
            name = (row.get("Name of the Political Party") or "").strip().upper()
            den = (row.get("Denomination") or "").replace(",", "").strip()
            if name and den.isdigit():
                bonds[name] += int(den)
    # SBI's disclosure spells the parties as they registered, not as the press
    # writes them: "BHARTIYA JANTA PARTY", "PRESIDENT, ALL INDIA CONGRESS
    # COMMITTEE", "DMK PARTY IN PARLIAMENT". Matched on a prefix so the
    # trailing "(POLITICAL PARTY)" and truncated names still land.
    EB_PREFIX = [
        ("BHARTIYA JANTA", "BJP"),
        ("PRESIDENT, ALL INDIA CONGRESS", "INC"),
        ("ALL INDIA TRINAMOOL CONGRESS", "AITC"),
        ("BHARAT RASHTRA SAMITHI", "BRS"),
        ("TELANGANA RASHTRA SAMITHI", "BRS"),
        ("BIJU JANATA DAL", "BJD"),
        ("DMK PARTY", "DMK"),
        ("YSR CONGRESS PARTY", "YSRCP"),
        ("TELUGU DESAM PARTY", "TDP"),
        ("SHIVSENA", "SHS"),
        ("RASTRIYA JANTA DAL", "RJD"),
        ("RASHTRIYA JANTA DAL", "RJD"),
        ("AAM AADMI PARTY", "AAP"),
        ("JANATA DAL ( SECULAR )", "JD(S)"),
        ("SIKKIM KRANTIKARI MORCHA", "SKM"),
        ("NATIONALIST CONGRESS PARTY", "NCP"),
        ("ADYAKSHA SAMAJVADI PARTY", "SP"),
        ("BIHAR PRADESH JANTA DAL(UNITED)", "JD(U)"),
        ("JHARKHAND MUKTI MORCHA", "JMM"),
        ("SHIROMANI AKALI DAL", "SAD"),
        ("ALL INDIA ANNA DRAVIDA MUNNETRA KAZHAGAM", "AIADMK"),
        ("JAMMU AND KASHMIR NATIONAL CONFERENCE", "JKNC"),
    ]

    def eb_abbr(name):
        for pref, abbr in EB_PREFIX:
            if name.startswith(pref):
                return abbr
        return None

    by_abbr = collections.Counter()
    for name, v in bonds.items():
        a = eb_abbr(name)
        if a:
            by_abbr[a] += v
    party_stories = dict(conn.execute(f"""
        SELECT e.name, COUNT(*) FROM article_entities ae JOIN entities e USING(entity_id)
        JOIN articles a USING(article_id)
        WHERE {STORY} AND e.entity_type='party'
          AND a.published_date >= '2019-04-01' AND a.published_date < '2024-02-01'
        GROUP BY e.entity_id"""))
    tot_bonds = sum(by_abbr.values())
    tot_ps = sum(party_stories.get(a, 0) for a in by_abbr)
    eb = []
    for a, v in by_abbr.most_common():
        s = party_stories.get(a, 0)
        eb.append({"party": a, "bond_rupees": v, "bond_crore": round(v / 1e7, 1),
                   "bond_share_pct": round(100 * v / tot_bonds, 2),
                   "stories_2019_2024": s,
                   "coverage_share_pct": round(100 * s / tot_ps, 2) if tot_ps else 0})
    res["electoral_bonds"] = {"total_rupees": tot_bonds, "total_crore": round(tot_bonds / 1e7, 1),
                              "parties": eb}
    eb_cov = conn.execute(f"""
        SELECT COUNT(*) FROM articles a WHERE {STORY} AND (
          lower(a.title) LIKE '%electoral bond%' OR lower(a.body_text) LIKE '%electoral bond%')""").fetchone()[0]
    res["electoral_bonds"]["stories_mentioning_scheme"] = eb_cov
    res["electoral_bonds"]["share_of_corpus_pct"] = round(100 * eb_cov / res["corpus_rates"]["stories_dated"], 3)

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "trends.json"), "w") as f:
        json.dump(res, f, indent=2)

    print(f"corpus-wide, {res['corpus_rates']['stories_dated']:,} dated stories:")
    print(f"  crime vocabulary        {res['corpus_rates']['crime_vocabulary_pct']}%")
    print(f"  sensational vocabulary  {res['corpus_rates']['sensational_vocabulary_pct']}%")
    for label, key in (("crime", "crime_trend"), ("sensational", "sensational_trend"),
                       ("sensational headline", "sensational_headline_trend"),
                       ("byline", "byline_trend")):
        t = res[key]
        print(f"\n{label} rate, within-outlet trend over {t['outlets_tested']} outlets:")
        print(f"  rising {t['rising']}, falling {t['falling']}, no trend {t['no_significant_trend']}, "
              f"median slope {t['median_slope_pp_per_year']} pp/yr")
    t = res["length_trend"]
    print(f"\narticle length, within-outlet trend over {t['outlets_tested']} outlets:")
    print(f"  rising {t['rising']}, falling {t['falling']}, no trend {t['no_significant_trend']}, "
          f"median slope {t['median_slope_words_per_year']} words/yr")
    print(f"\nNCRB vs coverage, Spearman {res.get('ncrb_spearman')}")
    for d in res["ncrb_vs_coverage"][:5]:
        print(f"  {d['state']:22s} {d['coverage_per_recorded_crime']:5.2f}x")
    print("  ...")
    for d in res["ncrb_vs_coverage"][-5:]:
        print(f"  {d['state']:22s} {d['coverage_per_recorded_crime']:5.2f}x")
    e = res["electoral_bonds"]
    print(f"\nelectoral bonds: Rs {e['total_crore']:,} crore; the scheme is named in "
          f"{e['stories_mentioning_scheme']:,} stories ({e['share_of_corpus_pct']}% of the corpus)")
    for d in e["parties"][:6]:
        print(f"  {d['party']:7s} Rs {d['bond_crore']:>8,.1f} cr ({d['bond_share_pct']:5.2f}%)  "
              f"coverage share {d['coverage_share_pct']:5.2f}%")


if __name__ == "__main__":
    main()
