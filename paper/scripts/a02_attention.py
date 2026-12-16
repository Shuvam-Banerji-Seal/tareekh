"""Who and where the corpus pays attention to, measured as rates, not counts.

The corpus is an unbalanced panel (a01), so a raw count of "BJP mentions in
2019" mostly measures how many 2019 pages the crawl happened to reach. Every
figure here is therefore a *share of that cell's stories*, computed inside an
(outlet, year) cell with at least MIN_CELL stories, and then averaged across
outlets with equal weight so that the four large dailies do not decide the
national picture on their own.

Three questions:
  1. Party attention. Does the party in power at the Centre get more of it?
     The corpus spans four spells of government, so incumbency can be tested
     within outlet and within party rather than asserted.
  2. Geographic attention. Which states get written about more, or less, than
     their population and their seats in the Lok Sabha would imply?
  3. Event attention. The 43 dated topics were collected round-robin across
     outlets, so they support a cross-outlet comparison that the rest of the
     corpus, being outlet-lopsided, does not.

Writes data/attention.json.
"""

import collections
import csv
import json
import os
import sqlite3
import statistics

DB = os.environ.get("NEWS_DB", "../../data/news.db")
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "data")
STATES_CSV = os.path.join(HERE, "..", "data", "govt", "states.csv")

STORY = "a.is_complete = 1 AND a.duplicate_of IS NULL"
MIN_CELL = 30

# Party heading the Union government, by year. Vajpayee's NDA took office in
# March 1998 and lost in May 2004; the Congress-led UPA held office to May 2014.
RULING = {y: "INC" for y in range(1995, 1998)}
RULING.update({y: "BJP" for y in range(1998, 2004)})
RULING.update({y: "INC" for y in range(2004, 2014)})
RULING.update({y: "BJP" for y in range(2014, 2027)})
# 2004 and 2014 are transition years and are dropped from the incumbency test.
TRANSITION = {1996, 1997, 1998, 2004, 2014}


# states.csv uses the constitutional names; the gazetteer uses the ones the press does.
STATE_ALIAS = {"NCT of Delhi": "Delhi", "Jammu & Kashmir": "Jammu and Kashmir"}


def load_states():
    out = {}
    with open(STATES_CSV) as f:
        for row in csv.DictReader(f):
            name = STATE_ALIAS.get(row["state_name"], row["state_name"])
            out[name] = {
                "population_2011": int(row["population_2011"] or 0),
                "loksabha_seats": int(row["loksabha_seats"] or 0),
                "assembly_seats": int(row["assembly_seats"] or 0),
                "region": row["region"],
            }
    return out


def cell_rates(conn, entity_type):
    """share of stories per (outlet, year) cell that mention each entity"""
    denom = collections.Counter()
    for slug, yr, n in conn.execute(f"""
            SELECT o.slug, CAST(substr(a.published_date,1,4) AS INTEGER), COUNT(*)
            FROM articles a JOIN outlets o USING(outlet_id)
            WHERE {STORY} AND a.published_date GLOB '[12][0-9][0-9][0-9]*'
            GROUP BY 1,2"""):
        if yr and 1995 <= yr <= 2026:
            denom[(slug, yr)] = n

    num = collections.Counter()
    for slug, yr, name, n in conn.execute(f"""
            SELECT o.slug, CAST(substr(a.published_date,1,4) AS INTEGER), e.name, COUNT(*)
            FROM article_entities ae
            JOIN entities e USING(entity_id)
            JOIN articles a USING(article_id)
            JOIN outlets o USING(outlet_id)
            WHERE {STORY} AND e.entity_type = ?
              AND a.published_date GLOB '[12][0-9][0-9][0-9]*'
            GROUP BY 1,2,3""", (entity_type,)):
        if yr and 1995 <= yr <= 2026:
            num[(slug, yr, name)] = n
    return denom, num


def main():
    conn = sqlite3.connect(DB)
    res = {}

    # ---------------------------------------------------------------- parties
    denom, num = cell_rates(conn, "party")
    dense = {k: v for k, v in denom.items() if v >= MIN_CELL}

    by_year_party = collections.defaultdict(lambda: collections.defaultdict(list))
    for (slug, yr), tot in dense.items():
        for party in ("BJP", "INC"):
            by_year_party[yr][party].append(100.0 * num.get((slug, yr, party), 0) / tot)

    res["party_rate_by_year"] = {
        str(y): {p: round(statistics.fmean(v), 2) for p, v in d.items() if v}
        for y, d in sorted(by_year_party.items())
    }
    res["party_outlets_by_year"] = {
        str(y): len({s for (s, yy) in dense if yy == y}) for y in sorted(by_year_party)
    }

    # Incumbency: pair each dense cell's BJP rate with its INC rate and ask
    # whether the governing party leads, within outlet and within year.
    inc_test = {"ruling_leads": 0, "opposition_leads": 0, "tie": 0, "cells": 0,
                "by_spell": collections.defaultdict(lambda: [0, 0])}
    diffs_ruling = []
    for (slug, yr), tot in dense.items():
        if yr in TRANSITION or yr not in RULING:
            continue
        b = 100.0 * num.get((slug, yr, "BJP"), 0) / tot
        i = 100.0 * num.get((slug, yr, "INC"), 0) / tot
        if b == 0 and i == 0:
            continue
        ruling = RULING[yr]
        r, o = (b, i) if ruling == "BJP" else (i, b)
        inc_test["cells"] += 1
        if r > o:
            inc_test["ruling_leads"] += 1
        elif o > r:
            inc_test["opposition_leads"] += 1
        else:
            inc_test["tie"] += 1
        diffs_ruling.append(r - o)
        spell = f"{ruling} {'1998-2003' if yr < 2004 else ('2005-2013' if yr < 2014 else '2015-2026')}"
        inc_test["by_spell"][spell][0 if r > o else 1] += 1
    inc_test["by_spell"] = {k: {"ruling_leads": v[0], "opposition_leads": v[1]}
                            for k, v in inc_test["by_spell"].items()}
    inc_test["mean_ruling_minus_opposition_pp"] = round(statistics.fmean(diffs_ruling), 2)
    inc_test["median_ruling_minus_opposition_pp"] = round(statistics.median(diffs_ruling), 2)
    res["incumbency"] = inc_test

    # Breadth vs depth: same story count, very different naming intensity.
    res["party_totals"] = {
        name: {"stories": n, "mentions": m, "mentions_per_story": round(m / n, 2)}
        for name, n, m in conn.execute(f"""
            SELECT e.name, COUNT(*), SUM(ae.mention_count)
            FROM article_entities ae JOIN entities e USING(entity_id)
            JOIN articles a USING(article_id)
            WHERE {STORY} AND e.entity_type='party'
            GROUP BY e.entity_id HAVING COUNT(*) >= 200 ORDER BY 2 DESC""")
    }

    # A count of cells is descriptive; a reviewer will want a test. Under the
    # null that incumbency is irrelevant, the governing party leads a cell with
    # probability one half, so the cell tally is a binomial trial. Cells are not
    # independent, since outlets recur across years, so a second test treats each
    # outlet as one observation and asks how many outlets lead for the incumbent
    # in a majority of their own years.
    from scipy import stats as _st
    lead, opp = inc_test["ruling_leads"], inc_test["opposition_leads"]
    bt = _st.binomtest(lead, lead + opp, 0.5, alternative="greater")
    inc_test["binomial_p"] = float(bt.pvalue)
    inc_test["binomial_ci95"] = [round(float(x), 3) for x in
                                 bt.proportion_ci(confidence_level=0.95)]
    per_outlet = collections.defaultdict(lambda: [0, 0])
    for (slug, yr), tot in dense.items():
        if yr in TRANSITION or yr not in RULING:
            continue
        b = 100.0 * num.get((slug, yr, "BJP"), 0) / tot
        i = 100.0 * num.get((slug, yr, "INC"), 0) / tot
        if b == 0 and i == 0:
            continue
        r, o = (b, i) if RULING[yr] == "BJP" else (i, b)
        per_outlet[slug][0 if r > o else 1] += 1
    outlets_for = sum(1 for v in per_outlet.values() if v[0] > v[1])
    outlets_against = sum(1 for v in per_outlet.values() if v[1] > v[0])
    ob = _st.binomtest(outlets_for, outlets_for + outlets_against, 0.5,
                       alternative="greater")
    inc_test["by_outlet"] = {
        "outlets": len(per_outlet), "favour_incumbent": outlets_for,
        "favour_opposition": outlets_against, "binomial_p": float(ob.pvalue)}

    # --------------------------------------------------------------- geography
    states = load_states()
    st_rows = dict(conn.execute(f"""
        SELECT e.name, COUNT(*) FROM article_entities ae JOIN entities e USING(entity_id)
        JOIN articles a USING(article_id)
        WHERE {STORY} AND e.entity_type='location' GROUP BY e.entity_id"""))
    tot_state_links = sum(st_rows.values())
    tot_pop = sum(s["population_2011"] for s in states.values())
    tot_seats = sum(s["loksabha_seats"] for s in states.values())

    geo = []
    for name, meta in states.items():
        n = st_rows.get(name, 0)
        if meta["population_2011"] == 0:
            continue
        share_cov = 100.0 * n / tot_state_links
        share_pop = 100.0 * meta["population_2011"] / tot_pop
        share_seat = 100.0 * meta["loksabha_seats"] / tot_seats if tot_seats else 0
        geo.append({
            "state": name, "region": meta["region"], "stories": n,
            "coverage_share_pct": round(share_cov, 2),
            "population_share_pct": round(share_pop, 2),
            "seat_share_pct": round(share_seat, 2),
            "coverage_per_population": round(share_cov / share_pop, 2) if share_pop else None,
            "coverage_per_seat": round(share_cov / share_seat, 2) if share_seat else None,
        })
    geo.sort(key=lambda d: -d["coverage_share_pct"])
    res["geography"] = geo

    by_region = collections.defaultdict(lambda: {"stories": 0, "pop": 0, "seats": 0})
    for d, meta in ((d, states[d["state"]]) for d in geo):
        r = by_region[d["region"]]
        r["stories"] += d["stories"]
        r["pop"] += meta["population_2011"]
        r["seats"] += meta["loksabha_seats"]
    # The raw shares above are hostage to who is in the corpus: The Tribune, a
    # Chandigarh paper, is 17% of it, so Punjab-Haryana-Chandigarh look like a
    # national obsession. Recomputing each state's share *inside* every large
    # outlet and taking the median across outlets removes that.
    big_outlets = [r[0] for r in conn.execute(f"""
        SELECT o.slug FROM articles a JOIN outlets o USING(outlet_id)
        WHERE {STORY} GROUP BY o.outlet_id HAVING COUNT(*) >= 2000""")]
    per_outlet_tot = dict(conn.execute(f"""
        SELECT o.slug, COUNT(*) FROM articles a JOIN outlets o USING(outlet_id)
        WHERE {STORY} GROUP BY o.slug"""))
    per_outlet_state = collections.defaultdict(dict)
    for slug, sname, n in conn.execute(f"""
            SELECT o.slug, e.name, COUNT(*)
            FROM article_entities ae JOIN entities e USING(entity_id)
            JOIN articles a USING(article_id) JOIN outlets o USING(outlet_id)
            WHERE {STORY} AND e.entity_type='location' GROUP BY 1,2"""):
        per_outlet_state[sname][slug] = n
    balanced = []
    for name, meta in states.items():
        shares = [100.0 * per_outlet_state.get(name, {}).get(s, 0) / per_outlet_tot[s]
                  for s in big_outlets if per_outlet_tot.get(s)]
        if not shares or meta["population_2011"] == 0:
            continue
        med = statistics.median(shares)
        pop_share = 100.0 * meta["population_2011"] / tot_pop
        balanced.append({"state": name, "region": meta["region"],
                         "median_outlet_share_pct": round(med, 3),
                         "population_share_pct": round(pop_share, 2),
                         "outlets": len(shares)})
    norm = sum(d["median_outlet_share_pct"] for d in balanced)
    for d in balanced:
        d["balanced_share_pct"] = round(100 * d["median_outlet_share_pct"] / norm, 2)
        d["balanced_per_population"] = round(d["balanced_share_pct"] / d["population_share_pct"], 2)
    balanced.sort(key=lambda d: -d["balanced_share_pct"])
    res["geography_outlet_balanced"] = balanced
    res["geography_balanced_outlets"] = big_outlets

    # Is attention proportional to population? Regressing log attention share on
    # log population share tests it directly: a slope of one is proportionality,
    # and a slope below one means large states are systematically under-attended
    # relative to small ones. Seat share is the alternative denominator, since a
    # press might reasonably track parliamentary weight rather than headcount.
    import numpy as _np
    seat_share = {name: 100.0 * meta["loksabha_seats"] / tot_seats
                  for name, meta in states.items() if tot_seats}
    pts = [(d["population_share_pct"], seat_share.get(d["state"], 0.0),
            d["balanced_share_pct"])
           for d in balanced
           if d["population_share_pct"] > 0 and d["balanced_share_pct"] > 0
           and seat_share.get(d["state"], 0.0) > 0]
    if len(pts) >= 10:
        pop = _np.log([p[0] for p in pts])
        seat = _np.log([p[1] for p in pts])
        att = _np.log([p[2] for p in pts])
        out = {}
        for name, x in (("population", pop), ("seats", seat)):
            r = _st.linregress(x, att)
            out[name] = {
                "slope": round(float(r.slope), 3),
                "stderr": round(float(r.stderr), 3),
                "r2": round(float(r.rvalue ** 2), 3),
                "p": float(r.pvalue),
                "n_states": len(pts),
                # proportionality is slope == 1, so test the distance from 1
                "t_vs_proportional": round(float((r.slope - 1) / r.stderr), 2),
                "p_vs_proportional": float(
                    2 * (1 - _st.t.cdf(abs((r.slope - 1) / r.stderr), len(pts) - 2))),
            }
        res["geography_elasticity"] = out

    res["geography_by_region"] = {
        r: {"stories": v["stories"],
            "coverage_share_pct": round(100 * v["stories"] / tot_state_links, 2),
            "population_share_pct": round(100 * v["pop"] / tot_pop, 2),
            "seat_share_pct": round(100 * v["seats"] / tot_seats, 2),
            "coverage_per_population": round((v["stories"] / tot_state_links) / (v["pop"] / tot_pop), 2)}
        for r, v in sorted(by_region.items())
    }

    # ------------------------------------------------------------------ topics
    topics = []
    for tid, name, cat, start, end, n, nout in conn.execute(f"""
            SELECT t.topic_id, t.name, t.category, t.start_date, t.end_date,
                   COUNT(*), COUNT(DISTINCT a.outlet_id)
            FROM article_topics at JOIN topics t USING(topic_id)
            JOIN articles a USING(article_id)
            WHERE {STORY} GROUP BY t.topic_id ORDER BY 6 DESC"""):
        topics.append({"topic_id": tid, "name": name, "category": cat,
                       "start": start, "end": end, "stories": n, "outlets": nout})
    res["topics"] = topics
    res["topics_by_category"] = dict(collections.Counter(
        {c: sum(t["stories"] for t in topics if t["category"] == c)
         for c in {t["category"] for t in topics}}).most_common())

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "attention.json"), "w") as f:
        json.dump(res, f, indent=2)

    print("PARTY ATTENTION (equal-weighted share of an outlet-year's stories)")
    print(f"  BJP  {res['party_totals']['BJP']['stories']:,} stories, "
          f"{res['party_totals']['BJP']['mentions_per_story']} mentions each")
    print(f"  INC  {res['party_totals']['INC']['stories']:,} stories, "
          f"{res['party_totals']['INC']['mentions_per_story']} mentions each")
    t = res["incumbency"]
    print(f"\nINCUMBENCY over {t['cells']} outlet-year cells:")
    print(f"  governing party leads in {t['ruling_leads']} ({100*t['ruling_leads']/t['cells']:.0f}%), "
          f"opposition in {t['opposition_leads']}")
    print(f"  mean gap {t['mean_ruling_minus_opposition_pp']} pp, "
          f"median {t['median_ruling_minus_opposition_pp']} pp")
    for k, v in sorted(t["by_spell"].items()):
        print(f"    {k:20s} ruling {v['ruling_leads']:3d} / opposition {v['opposition_leads']:3d}")

    t = res["incumbency"]
    print(f"  binomial vs 0.5: p={t['binomial_p']:.3g}, 95% CI {t['binomial_ci95']}")
    bo = t["by_outlet"]
    print(f"  by outlet: {bo['favour_incumbent']} of {bo['outlets']} favour the "
          f"incumbent in a majority of their years (p={bo['binomial_p']:.3g})")
    if "geography_elasticity" in res:
        print("\nATTENTION ELASTICITY (log-log; 1.0 would be proportional)")
        for k, v in res["geography_elasticity"].items():
            print(f"  vs {k:11s} slope {v['slope']:+.3f} (se {v['stderr']:.3f}), "
                  f"R2={v['r2']}, vs proportional p={v['p_vs_proportional']:.3g}")

    print("\nGEOGRAPHY, most and least covered relative to population")
    ranked = sorted((d for d in geo if d["stories"] > 200),
                    key=lambda d: -(d["coverage_per_population"] or 0))
    for d in ranked[:6]:
        print(f"  {d['state']:24s} {d['coverage_per_population']:5.2f}x  ({d['stories']:,} stories)")
    print("  ...")
    for d in ranked[-6:]:
        print(f"  {d['state']:24s} {d['coverage_per_population']:5.2f}x  ({d['stories']:,} stories)")
    print("\nOUTLET-BALANCED (median share across the %d outlets with >=2,000 stories)" % len(big_outlets))
    for d in balanced[:6]:
        print(f"  {d['state']:24s} {d['balanced_per_population']:5.2f}x  ({d['balanced_share_pct']:4.1f}% of place mentions)")
    print("  ...")
    for d in balanced[-6:]:
        print(f"  {d['state']:24s} {d['balanced_per_population']:5.2f}x  ({d['balanced_share_pct']:4.1f}%)")

    print("\nBY REGION")
    for r, v in res["geography_by_region"].items():
        print(f"  {r:10s} coverage {v['coverage_share_pct']:5.1f}%  population {v['population_share_pct']:5.1f}%  "
              f"seats {v['seat_share_pct']:5.1f}%  ratio {v['coverage_per_population']}")


if __name__ == "__main__":
    main()
