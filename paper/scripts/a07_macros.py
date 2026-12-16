"""Emit every number the paper quotes as a LaTeX macro.

The earlier draft drifted from the database: it claimed 464,289 articles and 145
outlets long after both had changed, and quoted a vocabulary rate computed by a
regular expression that had since been fixed. Hard-coded numbers in a paper
about a living dataset go stale silently.

So the paper quotes no literal derived number. Each one is \\CorpusStories,
\\BjpStories and so on, defined here from the analysis JSON, and regenerated
whenever the pipeline is re-run. If a number moves, the paper moves with it.

Writes latex/numbers.tex.
"""

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
OUT = os.path.join(HERE, "..", "latex", "numbers.tex")


def load(n):
    with open(os.path.join(DATA, n)) as f:
        return json.load(f)


def num(x):
    """1234567 -> 1{,}234{,}567, so the comma keeps its spacing in math mode."""
    if isinstance(x, float):
        return f"{x:,.2f}".replace(",", "{,}")
    return f"{x:,}".replace(",", "{,}")


def main():
    P, A, C, T, E = (load(f) for f in ("corpus_profile.json", "attention.json",
                                       "accountability.json", "trends.json", "events.json"))
    K = load("capture.json")
    m = {}

    # ---- corpus
    m["CorpusRows"] = num(P["rows_total"])
    m["CorpusExcluded"] = num(P["rows_excluded"])
    m["CorpusCaptures"] = num(P["captures_usable"])
    m["CorpusDuplicates"] = num(P["duplicate_captures"])
    m["CorpusStories"] = num(P["stories"])
    m["CorpusOutlets"] = num(P["outlets_with_stories"])
    m["CorpusOutletRows"] = num(P["outlets_total_rows"])
    m["CorpusWordsM"] = num(round(P["word_count"]["total_words"] / 1e6))
    m["CorpusMedianWords"] = num(P["word_count"]["median"])
    m["CorpusDatePct"] = f'{P["coverage"]["with_date_pct"]}'
    m["CorpusAuthorPct"] = f'{P["coverage"]["with_author_pct"]}'
    m["CorpusSectionPct"] = f'{P["coverage"]["with_section_pct"]}'
    m["CorpusDatedStories"] = num(T["corpus_rates"]["stories_dated"])
    m["ExcludedPct"] = f'{100 * P["rows_excluded"] / P["rows_total"]:.1f}'

    for k, v in P["exclusion_reasons"].items():
        m["Excl" + "".join(w.capitalize() for w in k.split("_"))] = num(v)
    for k, v in P["by_source_type"].items():
        m["Src" + "".join(w.capitalize() for w in k.split("_"))] = num(v)
        m["SrcPct" + "".join(w.capitalize() for w in k.split("_"))] = f'{100 * v / P["stories"]:.1f}'
    for k, v in P["by_outlet_type"].items():
        m["Type" + "".join(w.capitalize() for w in k.split("_"))] = num(v)

    m["LinkPolitician"] = num(P["article_politician_links"])
    m["LinkEntity"] = num(P["article_entity_links"])
    m["LinkTopic"] = num(P["article_topic_links"])
    m["NPoliticians"] = num(C["n_politicians"])
    m["NCases"] = num(C["cases_total"])
    m["NPending"] = num(C["pending_total"])
    m["NConvicted"] = num(C["convicted_total"])
    m["PendingPct"] = f'{100 * C["pending_total"] / C["cases_total"]:.1f}'
    m["NElections"] = num(P["election_results"])
    m["NTopics"] = num(P["topics"])

    # ---- panel
    pa = P["panel"]
    m["PanelMinCell"] = num(pa["min_cell"])
    m["PanelCells"] = num(pa["cells"])
    m["PanelDenseCells"] = num(pa["dense_cells"])
    m["PanelStories"] = num(pa["stories_in_dense_cells"])
    m["PanelOutlets"] = num(pa["outlets_in_dense_cells"])
    m["TopFourShare"] = f'{P["top4_outlet_share"]}'
    m["YearGini"] = f'{P["year_gini"]}'
    m["OutletGini"] = f'{P["outlet_gini"]}'
    yrs = P["stories_by_year"]
    m["MaxYear"] = str(max(yrs, key=lambda y: yrs[y]))
    m["MaxYearStories"] = num(yrs[m["MaxYear"]])
    thin = min((y for y in yrs if 2000 <= int(y) <= 2024), key=lambda y: yrs[y])
    m["MinYear"] = str(thin)
    m["MinYearStories"] = num(yrs[thin])
    # "two orders of magnitude" is a claim about the data and goes stale the
    # moment the panel is filled, so the paper quotes the ratio instead.
    ratio = yrs[m["MaxYear"]] / max(yrs[thin], 1)
    m["YearRatio"] = f"{ratio:.0f}"
    m["YearSpreadPhrase"] = ("by more than two orders of magnitude" if ratio >= 100
                             else "by more than an order of magnitude" if ratio >= 10
                             else "by a factor of {:.0f}".format(ratio))

    # ---- parties
    pt = A["party_totals"]
    m["BjpStories"] = num(pt["BJP"]["stories"])
    m["IncStories"] = num(pt["INC"]["stories"])
    m["BjpPerStory"] = f'{pt["BJP"]["mentions_per_story"]:.2f}'
    m["IncPerStory"] = f'{pt["INC"]["mentions_per_story"]:.2f}'
    m["PartyStoryGapPct"] = f'{100 * abs(pt["BJP"]["stories"] - pt["INC"]["stories"]) / max(pt["BJP"]["stories"], pt["INC"]["stories"]):.1f}'
    m["DepthRatio"] = f'{pt["BJP"]["mentions_per_story"] / pt["INC"]["mentions_per_story"]:.1f}'

    inc = A["incumbency"]
    m["IncumbCells"] = num(inc["cells"])
    m["IncumbRuling"] = num(inc["ruling_leads"])
    m["IncumbOpp"] = num(inc["opposition_leads"])
    m["IncumbRulingPct"] = f'{100 * inc["ruling_leads"] / inc["cells"]:.0f}'
    m["IncumbGap"] = f'{inc["mean_ruling_minus_opposition_pp"]}'
    for label, key in (("Upa", "INC 2005-2013"), ("NdaTwo", "BJP 2015-2026"), ("NdaOne", "BJP 1998-2003")):
        s = inc["by_spell"][key]
        tot = s["ruling_leads"] + s["opposition_leads"]
        m[label + "Ruling"] = num(s["ruling_leads"])
        m[label + "Total"] = num(tot)
        m[label + "Pct"] = f'{100 * s["ruling_leads"] / tot:.0f}'

    # ---- geography
    gb = {d["state"]: d for d in A["geography_outlet_balanced"]}
    for label, state in (("Delhi", "Delhi"), ("Up", "Uttar Pradesh"), ("Bihar", "Bihar"),
                         ("Mp", "Madhya Pradesh"), ("Jharkhand", "Jharkhand"),
                         ("Tn", "Tamil Nadu"), ("Kerala", "Kerala"),
                         ("Maharashtra", "Maharashtra"), ("Wb", "West Bengal")):
        d = gb[state]
        m["Geo" + label] = f'{d["balanced_per_population"]:.2f}'
        m["GeoShare" + label] = f'{d["balanced_share_pct"]:.1f}'
        m["GeoPop" + label] = f'{d["population_share_pct"]:.1f}'
    m["GeoBalancedOutlets"] = num(len(A["geography_balanced_outlets"]))

    # Incumbency: the cell tally as a binomial trial, and the same test with the
    # outlet rather than the cell as the unit, since cells recur within outlets.
    inc = A["incumbency"]
    m["IncumbBinomP"] = "<10^{-14}" if inc["binomial_p"] < 1e-14 else f'{inc["binomial_p"]:.2g}'
    m["IncumbCILow"] = f'{inc["binomial_ci95"][0]:.2f}'
    bo = inc["by_outlet"]
    m["IncumbOutlets"] = num(bo["outlets"])
    m["IncumbOutletsFor"] = num(bo["favour_incumbent"])
    m["IncumbOutletP"] = "<10^{-7}" if bo["binomial_p"] < 1e-7 else f'{bo["binomial_p"]:.2g}'

    # Attention elasticity: slope of log attention share on log population share.
    ge = A.get("geography_elasticity", {})
    for key, label in (("population", "Pop"), ("seats", "Seat")):
        if key in ge:
            v = ge[key]
            m[f"Elas{label}"] = f'{v["slope"]:.2f}'
            m[f"Elas{label}Se"] = f'{v["stderr"]:.2f}'
            m[f"Elas{label}Rsq"] = f'{v["r2"]:.2f}'
            m[f"Elas{label}N"] = num(v["n_states"])
            pp = v["p_vs_proportional"]
            m[f"Elas{label}P"] = "<10^{-8}" if pp < 1e-8 else f'{pp:.3f}'
            # a doubling of population buys 2^slope, i.e. this much more attention
            m[f"Elas{label}Double"] = f'{(2 ** v["slope"] - 1) * 100:.0f}' 

    # ---- trends
    m["CrimePct"] = f'{T["corpus_rates"]["crime_vocabulary_pct"]}'
    m["SensPct"] = f'{T["corpus_rates"]["sensational_vocabulary_pct"]}'
    for label, key in (("Crime", "crime_trend"), ("Sens", "sensational_trend"),
                       ("Byline", "byline_trend"), ("Length", "length_trend")):
        d = T[key]
        m[label + "Tested"] = num(d["outlets_tested"])
        m[label + "Rising"] = num(d["rising"])
        m[label + "Falling"] = num(d["falling"])
        slope = d.get("median_slope_pp_per_year", d.get("median_slope_words_per_year"))
        m[label + "Slope"] = f'{slope:+.1f}' if abs(slope) >= 1 else f'{slope:+.2f}'
        # "and none falls" reads better than "and 0 falls", but the number still
        # has to come from the data rather than from the sentence.
        for f in ("Rising", "Falling"):
            v = d["rising"] if f == "Rising" else d["falling"]
            m[label + f + "Word"] = "none" if v == 0 else num(v)

    m["NcrbRho"] = f'{T["ncrb_spearman"]["rho"]}'
    m["NcrbStates"] = num(T["ncrb_spearman"]["n_states"])
    ncrb = {d["state"]: d for d in T["ncrb_vs_coverage"]}
    for label, st in (("Mp", "Madhya Pradesh"), ("Rajasthan", "Rajasthan"),
                      ("Kerala", "Kerala"), ("Bihar", "Bihar"),
                      ("Chandigarh", "Chandigarh"), ("Manipur", "Manipur")):
        if st in ncrb:
            m["Ncrb" + label] = f'{ncrb[st]["coverage_per_recorded_crime"]:.2f}'
            m["NcrbShare" + label] = f'{ncrb[st]["ncrb_share_pct"]:.1f}'
            m["NcrbCov" + label] = f'{ncrb[st]["coverage_share_pct"]:.1f}'

    eb = T["electoral_bonds"]
    m["BondCrore"] = num(round(eb["total_crore"]))
    m["BondStories"] = num(eb["stories_mentioning_scheme"])
    m["BondCorpusPct"] = f'{eb["share_of_corpus_pct"]}'
    for d in eb["parties"]:
        if d["party"] in ("BJP", "BRS", "BJD", "INC", "AITC"):
            m["Bond" + d["party"].replace("(", "").replace(")", "")] = f'{d["bond_share_pct"]:.1f}'
            m["BondCov" + d["party"].replace("(", "").replace(")", "")] = f'{d["coverage_share_pct"]:.1f}'

    # ---- accountability
    m["PolReached"] = num(C["n_covered"])
    m["PolWithCase"] = num(C["n_with_case"])
    m["PolSerious"] = num(C["n_with_serious"])
    mm = C["model_log_stories"]
    m["ModelN"] = num(mm["n"])
    m["ModelRtwo"] = f'{mm["r2"]:.2f}'
    for label, key in (("Cases", "cases"), ("Serious", "any_serious"), ("Conv", "any_conviction"),
                       ("Ls", "ever_won_ls"), ("Contests", "contests"), ("Vote", "best_vote_share")):
        t = mm["terms"][key]
        m["Coef" + label] = f'{t["coef"]:+.3f}'
        m["Se" + label] = f'{t["se"]:.3f}'
        m["Pct" + label] = f'{100 * t["coef"]:.3g}'
    cs = C["crime_share_by_record"]
    # +eps so 0.295 prints as 0.30 rather than 0.29 under round-half-even
    m["CrimeShareNone"] = f'{cs["no_case"]["mean"] + 1e-9:.2f}'
    m["CrimeShareCase"] = f'{cs["case_not_serious"]["mean"] + 1e-9:.2f}'
    m["CrimeShareSerious"] = f'{cs["serious_case"]["mean"] + 1e-9:.2f}'
    b = C["coverage_by_case_bucket"]
    m["MedStoriesZero"] = num(int(b["0"]["median_stories"]))
    m["MedStoriesEleven"] = num(int(b["11+"]["median_stories"]))

    # ---- events
    s = E["summary"]
    m["EventsTotal"] = num(s["topics_total"])
    m["EventsBig"] = num(s["topics_with_min_stories"])
    m["EventsMinStories"] = num(s["min_topic_stories"])
    m["EventsMedianOutlets"] = num(int(s["median_outlets_per_topic"]))
    m["EventsEffective"] = f'{s["median_effective_outlets"]}'

    # ---- capture and economic under-reporting
    for label, key in (("Hardship", "hardship"), ("Promo", "promotional"),
                       ("Scrutiny", "scrutiny"), ("EconSubj", "econ_subject")):
        d = K[f"trend_{key}"]
        m[f"Cap{label}Tested"] = num(d["outlets_tested"])
        m[f"Cap{label}Rising"] = num(d["rising"])
        m[f"Cap{label}Falling"] = num(d["falling"])
        m[f"Cap{label}FallingWord"] = "none" if d["falling"] == 0 else num(d["falling"])
        # A median of -0.004 rendered to two places reads as "-0.00", which looks
        # like a broken number rather than a flat series; say so in words.
        sl = d["median_slope_pp_per_year"]
        m[f"Cap{label}Slope"] = "SMALL" if abs(sl) < 0.01 else f'{sl:+.2f}'
    em = K["elasticity_model"]
    m["CapModelN"] = num(em["n"])
    m["CapModelOutlets"] = num(em["outlets"])
    m["CapCpi"] = f'{em["terms"]["cpi"]["coef"]:+.2f}'
    m["CapCpiP"] = f'{em["terms"]["cpi"]["p"]:.3f}'
    m["CapInter"] = f'{em["terms"]["cpi_x_post"]["coef"]:+.2f}'
    m["CapInterP"] = f'{em["terms"]["cpi_x_post"]["p"]:.3f}'
    iv = K["inflation_variance"]
    m["CapSdPre"] = f'{iv["pre2015"]["sd"]:.2f}'
    m["CapSdPost"] = f'{iv["post2014"]["sd"]:.2f}'
    sens = {int(k): v for k, v in K["break_year_sensitivity"].items() if v}
    m["CapBreakMin"] = str(min(sens))          # a year, not a quantity
    m["CapBreakMax"] = str(max(sens))
    m["CapBreakSigCount"] = num(sum(1 for v in sens.values() if v["p"] < 0.05))
    m["CapBreakEarliest"] = f'{sens[min(sens)]["interaction"]:+.2f}'
    sp = K["promotional_split"]
    m["CapGenOutlets"] = num(sp["general_news"]["outlets"])
    m["CapGenRising"] = num(sp["general_news"]["rising_p05"])
    m["CapGenFallingWord"] = "none" if sp["general_news"]["falling_p05"] == 0 else num(sp["general_news"]["falling_p05"])
    m["CapGenSlope"] = f'{sp["general_news"]["median_slope"]:+.2f}'
    ann = {int(k): v for k, v in K["annual"].items()}
    m["CapPromoFirstYear"] = str(min(ann))
    m["CapPromoFirst"] = f'{ann[min(ann)]["promo"]:.1f}'
    m["CapPromoPeak"] = f'{max(v["promo"] for v in ann.values()):.1f}'
    m["CapPromoPeakYear"] = str(max(ann, key=lambda y: ann[y]["promo"]))
    be = K["bjp_share_by_era"]
    m["CapBjpUnderInc"] = f'{be["INC"]["mean"]:.2f}'
    m["CapBjpUnderBjp"] = f'{be["BJP"]["mean"]:.2f}'
    # Name ambiguity, which is the first thing a reader will ask about
    # gazetteer linking. Computed in a03; see the limitation it cannot cover.
    if "name_ambiguity" in C:
        na = C["name_ambiguity"]
        m["AmbSharedNames"] = num(na["shared_names"])
        m["AmbSharedPols"] = num(na["politicians_with_shared_name"])
        m["AmbLinkPct"] = f'{na["pct_links_to_shared_name"]:.1f}'

    rc = K["rsf_correlations"]
    m["CapRsfPreN"] = num(rc["pre2022"]["n_years"])
    m["CapRsfPostN"] = num(rc["post2022"]["n_years"])
    m["CapRsfBestP"] = f'{min(rc["all"][k]["p"] for k in ("hardship","promo","scrutiny")):.3f}'

    with open(OUT, "w") as f:
        f.write("% Generated by scripts/a07_macros.py -- do not edit by hand.\n")
        f.write("% Every derived number in the paper comes from here.\n")
        for k in sorted(m):
            f.write(f"\\newcommand{{\\{k}}}{{{m[k]}}}\n")
    print(f"wrote {len(m)} macros to {os.path.relpath(OUT)}")


if __name__ == "__main__":
    main()
