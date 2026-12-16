"""Every number the ECIR manuscript quotes, as a LaTeX macro.

Reads data/ecir_profile.json (e01_ecir_profile.py) and writes
latex/ecir/numbers.tex. The manuscript quotes no literal derived number, so
re-running `make ecir` against the growing database moves the paper with it.
"""

import collections
import datetime
import json
import os
import sys
import re

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "data", "ecir_profile.json")
OUT = os.path.join(HERE, "..", "latex", "ecir", "numbers.tex")


def num(x):
    """1234567 -> 1{,}234{,}567, which keeps its spacing in math mode too."""
    if isinstance(x, float):
        return f"{x:,.1f}".replace(",", "{,}")
    return f"{x:,}".replace(",", "{,}")


DIGITS = dict(zip("0123456789", ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"]))


def wilson(k, n, z=1.96):
    """95% Wilson interval for k successes in n trials."""
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / (1 + z * z / n)
    return max(0.0, c - h), min(1.0, c + h)


def camel(k):
    # LaTeX command names are letters only: "jan1" -> "JanOne"
    # any non-alphanumeric separates words ("sitemap+page" -> "SitemapPage")
    name = "".join(w.capitalize() for w in re.split(r"[^A-Za-z0-9]+", k) if w)
    return "".join(DIGITS.get(ch, ch) for ch in name)


def main():
    p = json.load(open(SRC))
    m = {}
    for k in ("rows_total", "captures_usable", "stories", "rows_excluded", "duplicate_captures",
              "duplicate_groups", "stories_english", "stories_other_language", "words_median",
              "outlets_with_stories",
              "min_year_count", "url_date_corrections",
              "impossible_dates_cleared", "dates_recovered_network", "text_repaired_rows",
              "sections_inferred", "languages_detected", "titles_recovered", "era_stories",
              "live_stories", "jan1_checkable", "dated_exact", "dated_day", "stories_before_first_year",
              "tribune_reparsed", "tribune_inserted", "dates_verified_sitemap", "dates_redated_from_page",
              "sitemap_checked", "sitemap_corrected", "sitemap_lastmod_edits"):
        m["N" + camel(k)] = num(p[k])
    if "undated_by_article_number" in p:
        m["NUndatedByNumber"] = num(p["undated_by_article_number"])
    cd = p.get("crawl_dates") or {}
    if cd.get("total"):
        m["NCrawlDates"] = num(cd["total"])
        m["NCrawlDatesToi"] = num(cd.get("toi_bracket", 0))
        m["NCrawlDatesFrontline"] = num(cd.get("frontline_volume", 0))
        m["NCrawlDatesPlaceholder"] = num(cd.get("placeholder_day", 0))
        m["NCrawlDatesCleared"] = num(cd.get("cleared", 0))
        m["NCrawlPlaceholderDays"] = num(cd.get("placeholder_days", 0))
        if cd.get("largest_day"):
            d = datetime.date.fromisoformat(cd["largest_day"])
            m["CrawlPlaceholderLargestDay"] = f"{d.day} {d:%B} {d.year}"
            m["NCrawlPlaceholderLargestRows"] = num(cd["largest_day_rows"])
    if (p.get("stamp_dates") or {}).get("total"):
        m["NStampDates"] = num(p["stamp_dates"]["total"])
        m["NStampDated"] = num(p["stamp_dates"].get("dated", 0))
        m["NStampRedated"] = num(p["stamp_dates"].get("redated", 0))
    if p.get("residue_rows"):
        m["NResidueRows"] = num(p["residue_rows"])
    if "residue_left" in p:
        left = p["residue_left"]
        m["NLeftBareA"] = num(left.get("bare_a", 0))
        m["NLeftBareAToiPct"] = f"{100 * left.get('bare_a_toi', 0) / max(1, left.get('bare_a', 0)):.0f}"
        m["NLeftFffdBodies"] = num(left.get("fffd_bodies", 0))
        m["NLeftFffdTitles"] = num(left.get("fffd_titles", 0))
        m["NLeftFffdChars"] = num(left.get("fffd_body_chars", left.get("fffd_chars", 0)))
    tpl = p.get("task_profiles_left") or {}
    for task, name in (("wire", "Wire"), ("dating", "Dating")):
        t = tpl.get(task) or {}
        if "test" in t:
            m[f"N{name}TestProfiles"] = num(t["test"]["with_profile"])
    if "wire_masked" in tpl:
        wm = tpl["wire_masked"]
        m["NWireMaskedProfiles"] = num(sum(wm.values()) if isinstance(wm, dict) else wm)
        if isinstance(wm, dict):
            m["NWireMaskedTestProfiles"] = num(wm.get("test", 0))
    uo = p.get("url_off_left") or {}
    if uo.get("stories") is not None:
        m["NUrlOffLeft"] = num(uo["stories"])
        top = dict(uo.get("top") or [])
        m["NUrlOffFrontline"] = num(top.get("frontline", 0))
    if p.get("collect_era_live") is not None:
        m["NCollectEraLive"] = num(p["collect_era_live"])
    if (p.get("reparse_live") or {}).get("repaired_live"):
        m["NReparseRepairedLive"] = num(p["reparse_live"]["repaired_live"])
        m["NReparseLiveArchiveRoute"] = num(p["reparse_live"]["repaired_live_archive_route"])
        if p.get("reparse_live_stories"):
            m["NReparseLiveAll"] = num(p["reparse_live"]["repaired_live"] + p["reparse_live_stories"])
    if tpl:
        m["NTrainDevProfiles"] = num(sum(tpl[task][s]["with_profile"] for task in ("wire", "dating") if task in tpl
                                         for s in ("train", "dev") if s in tpl[task]))
    if p.get("toi_ifsc_pages") is not None:
        m["NToiIfscPages"] = num(p["toi_ifsc_pages"])
    if p.get("index_title_left") is not None:
        m["NIndexTitleLeft"] = num(p["index_title_left"])
    if p.get("capture_day_left") is not None:
        m["NCaptureDayLeft"] = num(p["capture_day_left"])
        m["NCaptureDayCheckable"] = num(p["capture_day_checkable"])
        rc = p.get("refetch_earlier_archived_capture") or {}
        if rc.get("dated"):
            m["NRefetchEarlierCapture"] = num(rc["with_capture"])
            m["NRefetchEarlierDated"] = num(rc["dated"])
        ub = p.get("capture_day_url_base") or {}
        if ub.get("checkable"):
            m["PctCaptureDayUrlBase"] = f"{100 * ub['same'] / ub['checkable']:.0f}"
    if (p.get("boilerplate_lost") or {}).get("stories"):
        m["NBoilerplateLostStories"] = num(p["boilerplate_lost"]["stories"])
        m["NBoilerplateLostRows"] = num(p["boilerplate_lost"]["rows"])
    if p.get("author_profile_rows"):
        m["NAuthorProfileRows"] = num(p["author_profile_rows"])
    ec = p.get("earlier_crawl_url_check") or {}
    if ec.get("stories"):
        m["NEarlierCrawlUrlChecked"] = num(ec["stories"])
        m["NEarlierCrawlUrlContradicted"] = num(ec["contradicted"])
        m["NEarlierCrawlArchived"] = num(p["earlier_crawl_archived"])
    bc = p.get("by_collector") or {}
    if bc:
        total = sum(bc.values())
        rel = bc.get("release_archive", 0) + bc.get("release_publisher", 0)
        m["PctCollectorRelease"] = f"{100 * rel / total:.0f}"
        m["PctCollectorEarlier"] = f"{100 * (total - rel) / total:.0f}"
        m["PctReadDayRecorded"] = f'{100 * p.get("read_day_recorded", 0) / p["stories"]:.0f}'
        m["NReleaseUnderNinety"] = num(p.get("release_under_90", 0))
        m["NReparseLive"] = num(p.get("reparse_live_stories", 0))
        m["NStoriesNoOutlet"] = num(p.get("stories_unknown_outlet", 0))
        if p.get("pct_byline_person_or_wire") is not None:
            m["PctBylinePersonWire"] = f'{p["pct_byline_person_or_wire"]:.1f}'
        m["NMonthlyLastmod"] = num(p.get("monthly_lastmod_dated", 0))
        m["NCollectorReleaseArchive"] = num(bc.get("release_archive", 0))
        m["NCollectorEarlierArchive"] = num(bc.get("earlier_archive", 0))
        m["PctCollectorEarlierOfArchive"] = f'{100 * bc.get("earlier_archive", 0) / max(1, bc.get("earlier_archive", 0) + bc.get("release_archive", 0)):.0f}'
        m["PctEarlierCrawlUrlWrong"] = f'{100 * ec["contradicted"] / ec["stories"]:.0f}'
        m["PctEarlierCrawlUrlWrongYear"] = f'{100 * ec["wrong_year"] / ec["stories"]:.0f}'
    m["WordsMillions"] = num(round(p["words_total"] / 1e6))
    m["PctSitemapConsistent"] = f'{p["sitemap_consistent_pct"]}' if p.get("sitemap_consistent_pct") is not None else "--"
    m["NCellsThirty"], m["NCellsHundred"] = num(p["cells_ge30"]), num(p["cells_ge100"])
    # the long panel: outlets with many years of at least 30 stories
    dense = [sum(1 for n in ys.values() if n >= 30) for ys in (p.get("panel_cells") or {}).values()]
    m["NOutletsFifteenYears"] = num(sum(1 for k in dense if k >= 15))
    m["NOutletsTwentyYears"] = num(sum(1 for k in dense if k >= 20))
    m["NOutletsHundred"], m["NOutletsThousand"] = num(p["outlets_ge100"]), num(p["outlets_ge1000"])
    dc = p.get("earlier_deletions_claimed") or {}
    if dc:
        m["NDeletedKaggle"], m["NDeletedNonEnglish"] = num(dc["kaggle"]), num(dc["non_english"])
    if p.get("outlets_english_ge1000") is not None:
        m["NOutletsEnglishThousand"] = num(p["outlets_english_ge1000"])
    m["NYearsTenOutlets"] = num(p["years_with_10_outlets"])
    o30 = {int(k): v for k, v in p["outlets_ge30_by_year"].items()}
    m["NOutletsEarlyMax"] = num(max(o30.get(y, 0) for y in range(1997, 2000)))
    m["ThinnestYear"] = str(p["thinnest_year"])        # a year takes no thousands separator
    m["NOutletsIndianLanguage"], m["NOutletsEnglish"] = num(p["outlets_indian_language"]), num(p["outlets_english"])
    ob = p.get("other_language_by_outlet_kind") or {}
    if ob:
        m["NOtherLangInLangOutlets"] = num(ob.get("in_language_outlets", 0))
        m["NOtherLangInEnglishOutlets"] = num(ob.get("in_english_outlets", 0))
    j = p["jan1"]
    m["NJanOneTotal"] = num(j.get("set_null", 0) + j.get("dateline_other_year", 0) + j.get("dateline_same_year", 0))
    m["NJanOneReplaced"] = num(j.get("dateline_other_year", 0) + j.get("dateline_same_year", 0))
    # the publishers whose sitemaps collect_live.py reads, as a word
    sys.path.insert(0, os.path.join(HERE, "..", "..", "pipeline"))
    from collect_live import SOURCES
    words = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
    m["NOutletsSitemap"] = words[len(SOURCES)] if len(SOURCES) < len(words) else num(len(SOURCES))
    for k in ("pct_dated", "pct_authored", "pct_sectioned", "pct_titled", "jan1_wrong_year_pct"):
        m["Pct" + camel(k.replace("pct_", "").replace("_pct", ""))] = f"{p[k]}"
    for k, v in p["stories_by_source"].items():
        m["Src" + camel(k)] = num(v)
        m["SrcPct" + camel(k)] = f"{100 * v / p['stories']:.1f}"
    # reasons the manuscript names exist as macros even before a pass has
    # flagged its first row, so the paper always compiles
    for k in ("legacy_font", "comment_page", "fabricated", "site_page", "no_body"):
        m["Excl" + camel(k)] = num(0)
    for k, v in p["exclusion_reasons"].items():
        m["Excl" + camel(k)] = num(v)
    for k, v in p["jan1"].items():
        m["JanOne" + camel(k)] = num(v)
    for k, v in p["text_repairs"].items():
        m["Repair" + camel(k)] = num(v)
    for name in ("era", "live"):
        for k, v in p[f"{name}_date_sources"].items():
            m[camel(name) + "Date" + camel(k)] = num(v)
    m["StoriesInFirstYear"] = num(p["stories_by_year"]["1997"])
    # what dates rest on, capture records, length and concentration
    for k, v in (p.get("date_evidence") or {}).items():
        m["DateEv" + camel(k)] = num(v)
        m["DateEvPct" + camel(k)] = f"{100 * v / p['stories']:.1f}"
    if p.get("date_evidence"):
        ev = p["date_evidence"]
        m["DateEvPctTextFree"] = f"{100 * (ev.get('url', 0) + ev.get('sitemap', 0)) / p['stories']:.1f}"
        rec = sum(ev.get(k, 0) for k in ("url", "sitemap", "printed_dateline", "metadata"))
        m["PctDateEvidenceRecorded"] = f"{100 * rec / p['stories']:.0f}"
    if p.get("sitemap_page_dated"):
        m["NSitemapPageDated"] = num(p["sitemap_page_dated"])
    if p.get("archive_stories"):
        m["NArchiveStories"], m["NArchiveWithTimestamp"] = num(p["archive_stories"]), num(p["archive_with_timestamp"])
        m["PctArchiveWithTimestamp"] = f"{100 * p['archive_with_timestamp'] / p['archive_stories']:.0f}"
    akey = os.path.join(HERE, "..", "..", "data", "ecir", "audit", "audit_sample_key.json")
    if os.path.exists(akey):
        m["NAuditSample"] = num(len(json.load(open(akey))["items"]))
    else:
        from e14_audit_sample import ERAS, N, ROUTES
        m["NAuditSample"] = num(N // (len(ERAS) * len(ROUTES)) * len(ERAS) * len(ROUTES))
    # the hand audit's error rates (e22_audit_score.py), only once the sheet is
    # at least 95% checked: until then the paper keeps its red pending line
    # the hand check of the wire task's labels (e23_byline_score.py), once complete
    bpath = os.path.join(HERE, "..", "data", "ecir_byline.json")
    bl = json.load(open(bpath)) if os.path.exists(bpath) else {}
    if bl.get("complete"):
        m["BylineNChecked"], m["BylineOkPct"] = num(bl["checked"]), f'{bl["correct_pct"]:.1f}'
        m["BylineOkLo"], m["BylineOkHi"] = (f"{x:.1f}" for x in bl["correct_ci"])
    apath = os.path.join(HERE, "..", "data", "ecir_audit.json")
    au = json.load(open(apath)) if os.path.exists(apath) else {}
    if au.get("complete"):
        m["AuditNChecked"] = num(au["checked"])
        for name, mac in (("not_story", "NotStory"), ("title", "Title"), ("body", "Body"), ("date", "Date")):
            v = au["overall"].get(name)
            if v:
                m[f"Audit{mac}ErrPct"] = f'{v["pct"]:.1f}'
                m[f"Audit{mac}ErrLo"], m[f"Audit{mac}ErrHi"] = f'{v["lo"]:.1f}', f'{v["hi"]:.1f}'
    if "stories_common_crawl" in p:
        m["NStoriesCommonCrawl"] = num(p["stories_common_crawl"])
    if "stories_under_90_words" in p:
        m["NStoriesUnderNinety"] = num(p["stories_under_90_words"])
        m["PctTopThreeOutlets"], m["PctRecentTwoYears"] = f'{p["pct_top3_outlets"]:.0f}', f'{p["pct_2025_2026"]:.0f}'
    # exclusions not named in Table 1, so that its rows add up to the total
    TABLE1 = ("cloudflare_labyrinth", "section_or_index", "shared_boilerplate", "archive_crawl_notice",
              "fabricated", "sponsored_or_press_release")
    m["ExclOther"] = num(p["rows_excluded"] - sum(p["exclusion_reasons"].get(k, 0) for k in TABLE1))
    # document-dating task (e03_dating.py), when it has been run
    dpath = os.path.join(HERE, "..", "data", "ecir_dating.json")
    if os.path.exists(dpath):
        d = json.load(open(dpath))
        m["DatNTrain"], m["DatNDev"], m["DatNTest"] = num(d["n_train"]), num(d["n_dev"]), num(d["n_test"])
        m["DatNYears"], m["DatNOutlets"] = num(len(d["years"])), num(d["n_outlets_test"])
        m["DatFirstYear"], m["DatLastYear"] = str(d["years"][0]), str(d["years"][-1])
        m["DatLabelsUrl"], m["DatLabelsSitemap"] = num(d["labels"].get("url", 0)), num(d["labels"].get("sitemap", 0))
        for k, v in d["results"].items():
            if "acc" not in v:
                continue
            base = "Dat" + camel(k)
            m[base + "Acc"], m[base + "AccOne"], m[base + "Mae"] = f'{v["acc"]:.1f}', f'{v["acc1"]:.1f}', f'{v["mae"]:.2f}'
            if v.get("acc_ci"):
                m[base + "AccLo"], m[base + "AccHi"] = (f"{x:.1f}" for x in v["acc_ci"])
            if "n" in v:
                m[base + "N"] = num(v["n"])
        # without the years one outlet dominates (e03_dating.outlet_controls)
        mx = d["results"].get("mixed_years")
        if mx:
            m["DatMixedN"], m["DatMixedYears"] = num(mx["n"]), num(mx["years"])
            m["DatMixedLeftOut"], m["DatMixedChance"] = num(len(mx["years_left_out"])), f'{mx["chance"]:.1f}'
            # "Rediff in 1998--99, The Tribune in 2000--05, ...": the outlet that
            # supplies more than half of each left-out year's test stories
            names = p.get("outlet_names") or {}
            by_outlet = collections.defaultdict(list)
            for y, (slug, _) in sorted(mx["years_left_out"].items()):
                by_outlet[slug].append(int(y))
            parts = []
            for slug, ys in sorted(by_outlet.items(), key=lambda kv: kv[1][0]):
                runs, cur = [], [ys[0]]
                for y in ys[1:]:
                    if y == cur[-1] + 1:
                        cur.append(y)
                    else:
                        runs.append(cur)
                        cur = [y]
                runs.append(cur)
                spans = [f"{r[0]}" if len(r) == 1 else f"{r[0]}--{str(r[-1])[2:]}" for r in runs]
                parts.append(f"{names.get(slug, slug)} in " + (" and ".join(spans) if len(spans) <= 2
                                                                else ", ".join(spans[:-1]) + " and " + spans[-1]))
            m["DatMixedLeftOutList"] = ", ".join(parts)
            m["DatMixedPrior"] = f'{mx["outlet"]["acc"]:.1f}'
            # the mixed years in which the outlet prior is still right for most
            # test stories: no outlet supplies over half of them, but those that
            # do supply them have most of their training stories in that year
            # (the prior as e07_figures.py draws it in Fig. 3a)
            train = os.path.join(HERE, "..", "..", "data", "ecir", "tasks", "dating", "train.jsonl")
            pr = d.get("predictions") or {}
            if os.path.exists(train) and pr.get("gold") and pr.get("outlet"):
                tally = collections.defaultdict(collections.Counter)
                for line in open(train):
                    r = json.loads(line)
                    tally[r["outlet"]][r["year"]] += 1
                med = sorted(y for c in tally.values() for y in c.elements())
                med = med[len(med) // 2]
                hit = collections.defaultdict(lambda: [0, 0])
                for g, o in zip(pr["gold"], pr["outlet"]):
                    guess = tally[o].most_common(1)[0][0] if tally.get(o) else med
                    hit[str(g)][0] += guess == g
                    hit[str(g)][1] += 1
                strong = sorted(y for y, (k, n) in hit.items()
                                if y not in mx["years_left_out"] and k / n > 0.5)
                m["DatMixedPriorStrongYears"] = (", ".join(strong[:-1]) + " and " + strong[-1]
                                                 if len(strong) > 1 else (strong[0] if strong else "none"))
                m["DatMixedPriorStrongN"] = num(len(strong))
                # how often the masked TF-IDF classifier predicts the outlet's
                # commonest training year, in the dominated and the mixed years
                pl = pr.get("tfidf_lr_masked")
                if pl:
                    guess = [tally[o].most_common(1)[0][0] if tally.get(o) else med for o in pr["outlet"]]
                    # among stories whose outlet's commonest year is wrong, so that
                    # predicting it is following the outlet, not being right
                    for side, want in (("Dominated", True), ("Mixed", False)):
                        idx = [i for i, g in enumerate(pr["gold"]) if (str(g) in mx["years_left_out"]) == want
                               and guess[i] != g]
                        m[f"DatFollowOutlet{side}Pct"] = f'{100 * sum(pl[i] == guess[i] for i in idx) / len(idx):.0f}'
        # how many task years can supply the learning curve's largest point
        # (TEST + DEV + 4,000 labelled stories)
        lp = d.get("labelled_per_year") or {}
        curve = sorted(int(k) for k in (d.get("curve") or {}))
        if lp and curve:
            m["DatCurveFullYears"] = num(sum(1 for y, n in lp.items() if y in {str(x) for x in d.get("years", [])}
                                             and n >= curve[-1] + 300))
            for k, key in (("tfidf_lr_masked", "Masked"), ("tfidf_lr_raw", "Raw")):
                m[f"DatMixed{key}Acc"] = f'{mx[k]["acc"]:.1f}'
                m[f"DatMixed{key}AccLo"], m[f"DatMixed{key}AccHi"] = (f"{x:.1f}" for x in mx[k]["acc_ci"])
        names = {"economic_times": "Et", "hindustan_times": "Ht", "toi": "Toi", "indian_express": "Ie",
                 "the_tribune": "Tribune"}
        within = d.get("within") or {}
        for o, v in within.items():
            base = "DatWithin" + names.get(o, camel(o))
            m[base + "Acc"] = f'{v["tfidf_lr_masked"]["acc"]:.1f}'
            m[base + "AccOne"] = f'{v["tfidf_lr_masked"]["acc1"]:.1f}'
            m[base + "Prior"] = f'{v["outlet"]["acc"]:.1f}'
            m[base + "Years"] = num(v["years"])
        if within:
            accs = [v["tfidf_lr_masked"]["acc"] for v in within.values()]
            m["DatWithinN"] = num(len(within))
            m["DatWithinMin"], m["DatWithinMax"] = f"{min(accs):.1f}", f"{max(accs):.1f}"
            m["DatWithinMinYears"] = num(min(v["years"] for v in within.values()))
            m["DatWithinMaxYears"] = num(max(v["years"] for v in within.values()))
            priors = [v["outlet"]["acc"] for v in within.values()]
            m["DatWithinPriorMin"], m["DatWithinPriorMax"] = f"{min(priors):.1f}", f"{max(priors):.1f}"
        for n, v in (d.get("curve") or {}).items():
            m["DatCurve" + camel(str(n)) + "Acc"] = f'{v["acc"]:.1f}'
        if d["results"].get("tfidf_lr_masked", {}).get("C"):
            m["DatC"] = f'{d["results"]["tfidf_lr_masked"]["C"]:g}'
    # wire-attribution task (e10_wire.py), when it has been run
    wpath = os.path.join(HERE, "..", "data", "ecir_wire.json")
    if os.path.exists(wpath):
        w = json.load(open(wpath))
        m["WireNTrain"], m["WireNDev"], m["WireNTest"] = (num(w["sizes"][k]) for k in ("train", "dev", "test"))
        m["WireNClasses"], m["WireNOutlets"] = num(len(w["classes"])), num(w["outlets_test"])
        m["WireFirstYear"], m["WireLastYear"] = str(w["years"][0]), str(w["years"][1])
        m["WireNWire"] = num(sum(v for k, v in w["available"].items() if k != "staff"))
        m["WireNStaff"] = num(w["available"]["staff"])
        m["WireNPerClass"] = num(max(w["test_by_class"].values()))
        for k, v in w["methods"].items():
            base = "Wire" + camel(k)
            m[base + "Acc"], m[base + "Fone"] = f'{v["acc"]:.1f}', f'{v["macro_f1"]:.1f}'
            for c, f1 in v.get("per_class_f1", {}).items():
                m[base + "Fone" + camel(c)] = f"{f1:.1f}"
            if v.get("acc_ci"):
                m[base + "AccLo"], m[base + "AccHi"] = (f"{x:.1f}" for x in v["acc_ci"])
            if v.get("acc_ht") is not None:
                m[base + "AccHt"] = f'{v["acc_ht"]:.1f}'
        if w.get("within_ht"):
            m["WireHtN"] = num(w["within_ht"]["n"])
        pr = w.get("predictions") or {}
        if pr.get("tfidf_lr_masked"):
            dom = {"staff", "PTI", "ANI", "IANS"}
            errs = [(g, q) for g, q in zip(pr["gold"], pr["tfidf_lr_masked"]) if g != q]
            m["WireErrWithinPct"] = f"{100 * sum((g in dom) == (q in dom) for g, q in errs) / len(errs):.0f}"
        if w.get("agency_named_pct"):
            vals = w["agency_named_pct"].values()
            m["WireNamedMin"], m["WireNamedMax"] = f"{min(vals):.0f}", f"{max(vals):.0f}"
        if w.get("masked_still_named") is not None:
            m["WireMaskedStillNamed"] = num(sum(w["masked_still_named"].values()))
            m["WireAgencyTest"] = num(sum(v for k, v in w["test_by_class"].items() if k != "staff"))
    # robots.txt as it stands today (pipeline/check_robots.py)
    rbpath = os.path.join(HERE, "..", "data", "ecir_robots.json")
    if os.path.exists(rbpath):
        rb = json.load(open(rbpath))
        m["NRobotsChecked"], m["NRobotsDisallowed"] = num(rb["checked"]), num(rb["disallowed"])
        m["NRobotsHosts"] = num(rb["hosts"])
        m["NRobotsDisallowedSitemap"] = num(rb["by_route"].get("sitemap", {}).get("disallowed", 0))
        # hosts whose robots.txt was not read are reported apart: a 403 to a crawler
        # that names itself may be a refusal, so their stories are not counted as
        # checked against a file (RFC 9309 would let a crawler read a 4xx as no file)
        unread_n = rb.get("unread_stories", 0)
        n403 = sum(1 for v in (rb.get("unread_by_host") or {}).values() if "403" in v["status"])
        m["NRobotsCheckedFile"] = num(rb["checked"] - unread_n)
        m["NRobotsUnread"], m["NRobotsUnreadHosts"] = num(unread_n), num(rb.get("unread_hosts", 0))
        unread = (f"; for {num(unread_n)} more, on {num(rb['unread_hosts'])} hosts ({num(n403)} answering 403, "
                  f"perhaps refusing the crawler), it could not be read" if unread_n else "")
        m["RobotsFinding"] = (f"none of the {num(rb['checked'] - unread_n)} stories from publishers' sites whose "
                              f"\\idt{{robots.txt}} could be read is on a path disallowed to all (\\texttt{{*}}){unread}"
                              if not rb["disallowed"] else
                              f"{num(rb['disallowed'])} of the {num(rb['checked'])} stories fetched from publishers' "
                              f"own sites fall on disallowed paths, and the release withholds their text")
    # stories fetched again and compared (e17_refetch.py)
    rfpath = os.path.join(HERE, "..", "data", "ecir_refetch.json")
    if os.path.exists(rfpath):
        rf = json.load(open(rfpath))
        for key, v in (("", rf["all"]), ("Archived", rf["archived"]), ("Live", rf["live"]),
                       ("EarlierCrawl", rf["by_evidence"]["earlier_crawl"]),
                       # archived earlier-crawl stories: the main sample's and the
                       # stratum drawn apart, pooled, as the weighted estimate uses them
                       ("EarlierArchived", (rf.get("stratified") or {}).get("strata", {}).get("earlier_crawl_archived")
                        or rf["earlier_crawl_archived"])):
            base = "Refetch" + key
            m[base + "Sampled"], m[base + "Fetched"] = num(v["sampled"]), num(v["fetched"])
            if v["fetched"]:
                m[base + "TextMatchPct"] = f'{100 * v["text_match"] / v["fetched"]:.0f}'
                lo, hi = wilson(v["text_match"], v["fetched"])
                m[base + "TextMatchLo"], m[base + "TextMatchHi"] = f"{100 * lo:.0f}", f"{100 * hi:.0f}"
            if v["page_dated"]:
                m[base + "PageDated"] = num(v["page_dated"])
                m[base + "SameDayPct"] = f'{100 * v["same_day"] / v["page_dated"]:.0f}'
                m[base + "SameYearPct"] = f'{100 * v["same_year"] / v["page_dated"]:.0f}'
                lo, hi = wilson(v["same_day"], v["page_dated"])
                m[base + "SameDayLo"], m[base + "SameDayHi"] = f"{100 * lo:.0f}", f"{100 * hi:.0f}"
                m[base + "YearDisagree"] = num(v["page_dated"] - v["same_year"])
        # the strata whose dates the page's markup does not itself supply: a date
        # from the URL, the sitemap or the printed dateline, checked by markup
        ind = [rf["by_evidence"][k] for k in ("url", "sitemap", "printed_dateline") if k in rf["by_evidence"]]
        dated, day = sum(v["page_dated"] for v in ind), sum(v["same_day"] for v in ind)
        # agreement for the collection as a whole: one stratum per kind of
        # evidence weighted by its share, earlier-crawl stories split into live
        # and archived, markup-dated ones left out (e17 "stratified")
        st = rf.get("stratified") or {}
        if st.get("same_day") is not None:
            m["RefetchStratifiedSameDayPct"] = f'{100 * st["same_day"]:.0f}'
            # the same estimate counting every capture-day date (e01 capture_day_left)
            # as wrong: a bound on what the late-found defect could cost (round-37 review)
            used = {k: v for k, v in st["strata"].items() if v.get("page_dated")}
            tot = sum(v["weight"] for v in used.values())
            ea = used.get("earlier_crawl_archived")
            if ea and p.get("capture_day_left") is not None and tot:
                adj = st["same_day"] - p["capture_day_left"] * ea["same_day"] / ea["page_dated"] / tot
                m["RefetchStratifiedSameDayAdjPct"] = f"{100 * adj:.1f}"
                m["RefetchStratifiedSameDayOnePct"] = f"{100 * st['same_day']:.1f}"
            m["RefetchStratifiedSameYearPct"] = f'{100 * st["same_year"]:.0f}'
            # the share of dated stories whose evidence the estimate covers
            cov = sum(v["weight"] for v in st["strata"].values() if v.get("page_dated"))
            m["RefetchStratifiedCoverPct"] = f'{100 * cov / (cov + sum(st["left_out"].values())):.0f}'
            if st.get("same_day_ci"):
                m["RefetchStratifiedSameDayLo"], m["RefetchStratifiedSameDayHi"] = (f"{100 * x:.0f}" for x in st["same_day_ci"])
            # each weighted kind's own agreement, so the reader can redo the weighting
            for key, name in (("url", "Url"), ("sitemap", "Sitemap"), ("printed_dateline", "Dateline")):
                k = st["strata"].get(key) or {}
                if k.get("page_dated"):
                    m[f"Refetch{name}SameDay"], m[f"Refetch{name}Dated"] = num(k["same_day"]), num(k["page_dated"])
            # the earlier crawls' live pages, measured rather than assumed
            lv = st.get("earlier_crawl_live") or st["strata"].get("earlier_crawl_live")
            if lv and lv.get("page_dated"):
                m["RefetchEarlierLiveDated"] = num(lv["page_dated"])
                m["RefetchEarlierLiveSameDay"] = num(lv["same_day"])
        # where the stored date came from the URL, a sitemap filing or a dateline,
        # sitemap dates that the collector confirmed with the page left out (e17)
        ii = rf.get("independent")
        if ii and ii.get("page_dated"):
            dated, day = ii["page_dated"], ii["same_day"]
        if dated:
            m["RefetchIndependentPageDated"] = num(dated)
            m["RefetchIndependentSameDayPct"] = f"{100 * day / dated:.0f}"
            m["RefetchIndependentSameYearPct"] = f'{100 * (ii["same_year"] if ii else sum(v["same_year"] for v in ind)) / dated:.0f}'
        rc = rf.get("recorded_capture") or {}
        if rc.get("archived_sampled"):
            m["RefetchArchivedSampledAll"] = num(rc["archived_sampled"])
            m["RefetchRecordedCapturePct"] = f'{100 * rc["with_capture"] / rc["archived_sampled"]:.0f}'
        # the independent strata's day-level misses, by kind: a day off (time
        # zones), a page giving the day it was fetched, or a stamp years away
        detail = [json.loads(x) for x in open(os.path.join(HERE, "..", "..", "data", "ecir", "refetch_sample.jsonl"))]
        kinds = collections.Counter()
        for r in detail:
            if r.get("stratum") in ("url", "sitemap", "printed_dateline") and r.get("outcome") == "fetched" \
                    and r["article_id"] not in set((rf.get("independent") or {}).get("page_confirmed_ids", [])) \
                    and r.get("page_date") and r.get("stored_date") and r["page_date"] != r["stored_date"][:10]:
                gap = abs((datetime.date.fromisoformat(r["page_date"]) - datetime.date.fromisoformat(r["stored_date"][:10])).days)
                kinds["today" if r["page_date"] >= rf["run_on"] else "dayoff" if gap <= 1 else "stamp"] += 1
        m["RefetchIndepMisses"] = num(sum(kinds.values()))
        parts = [f"{num(kinds['dayoff'])} {'is' if kinds['dayoff'] == 1 else 'are'} a day off"] if kinds["dayoff"] else []
        if kinds["stamp"]:
            parts.append(f"{num(kinds['stamp'])} an update stamp, which led to the article-number and stamp passes")
        if kinds["today"]:
            parts.append(f"{num(kinds['today'])} a page giving today's date")
        m["RefetchIndepMissPhrase"] = (f"of the {num(sum(kinds.values()))} misses, "
                                       + (", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else "".join(parts)))
        m["RefetchIndepDayOff"], m["RefetchIndepToday"], m["RefetchIndepStamp"] = (num(kinds[k]) for k in ("dayoff", "today", "stamp"))
        mism = [r for r in detail
                if r.get("outcome") == "fetched" and r.get("stratum") != "earlier_crawl_archived"
                and r.get("text_share") is not None and r["text_share"] < rf.get("match_threshold", 0.8)]
        m["RefetchTextMismatches"] = num(len(mism))
        m["RefetchPerClass"] = num(rf["per_class"])
        gone = sum(n for k, n in rf["all"]["outcomes"].items() if k != "fetched")
        m["RefetchNotFetched"] = num(gone)
    # the release export (pipeline/export_ecir_release.py)
    rlpath = os.path.join(HERE, "..", "data", "ecir_release.json")
    if os.path.exists(rlpath):
        rl = json.load(open(rlpath))["counts"]
        m["NReleaseSensitive"] = num(rl["sensitive_topic_stories"])
        m["NReleaseWithheld"] = num(rl["text_withheld_robots"])
    # fine-tuned transformer (e13_transformer.py), when it has been run
    tpath = os.path.join(HERE, "..", "data", "ecir_transformer.json")
    if os.path.exists(tpath):
        t = json.load(open(tpath))
        for task, v in t.items():
            base = "Tr" + camel(task)
            m[base + "Acc"] = f'{v["acc"]:.1f}'
            m[base + "AccLo"], m[base + "AccHi"] = (f"{x:.1f}" for x in v["acc_ci"])
            if "acc1" in v:
                m[base + "AccOne"], m[base + "Mae"] = f'{v["acc1"]:.1f}', f'{v["mae"]:.2f}'
            if "macro_f1" in v:
                m[base + "Fone"] = f'{v["macro_f1"]:.1f}'
            if "mixed_years_acc" in v:
                m[base + "MixedAcc"] = f'{v["mixed_years_acc"]:.1f}'
        # ModernBERT on the wire test set: its errors within the two blocks of
        # Fig. 3b, and the Hindustan Times alone (beside the word classifier)
        wtest = os.path.join(HERE, "..", "..", "data", "ecir", "tasks", "wire", "test.jsonl")
        if "wire_modernbert_base" in t and os.path.exists(wtest):
            rows = [json.loads(line) for line in open(wtest)]
            gold, outlet = [r["label"] for r in rows], [r["outlet"] for r in rows]
            dom = {"staff", "PTI", "ANI", "IANS"}

            def macro_f1(g, q):
                f1 = []
                for c in sorted(set(g)):
                    tp = sum(a == c and b == c for a, b in zip(g, q))
                    pp, gp = sum(b == c for b in q), sum(a == c for a in g)
                    f1.append(2 * tp / (pp + gp) if pp + gp else 0.0)
                return 100 * sum(f1) / len(f1)
            for name, preds in (("TrWireModernbertBase", t["wire_modernbert_base"]["predictions"]),
                                ("WireTfidfLrMasked", (json.load(open(os.path.join(HERE, "..", "data", "ecir_wire.json")))
                                                       .get("predictions") or {}).get("tfidf_lr_masked"))):
                if not preds or len(preds) != len(gold):
                    continue
                errs = [(g, q) for g, q in zip(gold, preds) if g != q]
                m[name + "ErrWithinPct"] = f"{100 * sum((g in dom) == (q in dom) for g, q in errs) / len(errs):.0f}"
                ht = [k for k, o in enumerate(outlet) if o == "hindustan_times"]
                m[name + "AccHtCalc"] = f"{100 * sum(gold[k] == preds[k] for k in ht) / len(ht):.1f}"
                m[name + "FoneHt"] = f"{macro_f1([gold[k] for k in ht], [preds[k] for k in ht]):.1f}"
    # judged retrieval results (e11_eval_retrieval.py), when judgments exist
    jpath = os.path.join(HERE, "..", "data", "ecir_judged.json")
    if os.path.exists(jpath):
        j = json.load(open(jpath))
        m["JudNJudged"] = num(j["judged_primary"])
        if "regraded_topics" in j:
            m["JudRegradedTopics"] = num(j["regraded_topics"])
        for g, n in j["grades_primary"].items():
            m["Jud" + camel(f"grade_{g}")] = num(n)
        for g in (1, 2):
            if j.get(f"grade{g}_in_window_pct") is not None:
                m["Jud" + camel(f"grade_{g}") + "InWindowPct"] = f'{j[f"grade{g}_in_window_pct"]:.0f}'
        m["JudTopicsWithRelevant"] = num(j.get("topics_with_relevant", 0))
        if j.get("author_sample"):
            m["JudAuthorSample"] = num(j["author_sample"])
        m["JudPoolPairs"], m["JudPoolStories"] = num(j["pool_pairs"]), num(j.get("pool_stories", 0))
        m["JudNRuns"] = num(j.get("n_runs", len(j["runs"])))
        m["JudTopicsEvaluated"] = num(j.get("topics_evaluated", 0))
        m["JudTopicsWithoutRelevant"] = num(j.get("topics_without_relevant", 0))
        if j.get("relevant_per_topic"):
            rp = j["relevant_per_topic"]
            m["JudRelMin"], m["JudRelMedian"], m["JudRelMax"] = num(rp["min"]), num(rp["median"]), num(rp["max"])
        for name, v in j["runs"].items():
            base = "Jud" + camel(name)
            m[base + "Ndcg"], m[base + "Prec"], m[base + "Map"] = (
                f'{v["ndcg10"]:.3f}', f'{v["p10"]:.3f}', f'{v["map"]:.3f}')
            if v.get("ndcg10_ci"):
                m[base + "NdcgLo"], m[base + "NdcgHi"] = (f"{x:.3f}" for x in v["ndcg10_ci"])
            if v.get("cndcg10") is not None:
                m[base + "Cndcg"] = f'{v["cndcg10"]:.3f}'
            if v.get("p_vs_bm25") is not None:
                m[base + "Pval"] = f'{v["p_vs_bm25"]:.3f}'
                # the test's statement, for the text: "$p=0.041$", or "$p<0.001$"
                m[base + "P"] = "$p<0.001$" if v["p_vs_bm25"] < 0.001 else f'$p={v["p_vs_bm25"]:.3f}$'
        far = j.get("graded_far_outside") or {}
        if far:
            m["JudFarOutsideTwo"], m["JudFarOutsideOne"] = num(far.get("2", 0)), num(far.get("1", 0))
        tr = j.get("third_round") or {}
        if tr:
            m["JudThirdTopics"], m["JudThirdPairs"] = num(tr["topics"]), num(tr["pairs"])
            m["JudThirdChangedPct"] = f'{tr["changed_pct"]:.0f}'
        fr = j.get("first_round_left") or {}
        if fr:
            m["JudFirstRoundTopics"] = num(fr["topics_left"])
            m["JudFirstRoundGrades"] = num(fr["first_round_grades"])
            m["JudFirstRoundPairs"] = num(fr["pairs"])
            m["JudFirstRoundAgreePct"] = f'{(fr["agree_blind_pct"] + fr["agree_blind_repeat_pct"]) / 2:.0f}'
            m["JudFirstRoundNoisePct"] = f'{fr["blind_runs_agree_pct"]:.0f}'
        # Holm's correction over every run tested against BM25
        tested = sorted(((v["p_vs_bm25"], n) for n, v in j["runs"].items() if v.get("p_vs_bm25") is not None))
        if tested:
            m["JudNTests"] = num(len(tested))
            adj, run_max = {}, 0.0
            for i, (pv, n) in enumerate(tested):
                run_max = max(run_max, min(1.0, (len(tested) - i) * pv))
                adj[n] = run_max
            for n, a in adj.items():
                m["Jud" + camel(n) + "HolmP"] = "$p<0.001$" if a < 0.001 else f"$p={a:.3f}$"
        ec = j.get("event_collected") or {}
        if ec:
            m["JudNEventCollected"] = num(ec["n"])
            for name, v in ec["runs"].items():
                base = "Jud" + camel(name)
                m[base + "NdcgCollected"] = f'{v["collected"]:.3f}'
                if v["other"] is not None:
                    m[base + "NdcgOther"] = f'{v["other"]:.3f}'
        de = j.get("date_effect") or {}
        for side in ("all", "inside", "outside"):
            v = de.get(side) or {}
            if v.get("pairs"):
                base = "JudDateEffect" + camel(side)
                m[base + "Pairs"] = num(v["pairs"])
                m[base + "Changed"] = f'{v["dated_vs_blind_pct"]:.0f}'
                m[base + "Noise"] = f'{v["blind_vs_blind_pct"]:.0f}'
                m[base + "Lowered"], m[base + "Raised"] = f'{v["dated_lowered_pct"]:.0f}', f'{v["dated_raised_pct"]:.0f}'
                m[base + "DiffLo"], m[base + "DiffHi"] = (f"{x:.0f}" for x in v["difference_ci"])
        if de.get("pairs"):
            m["JudDateEffectPairs"] = num(de["pairs"])
        if j.get("predate"):
            m["JudPredatePairs"] = num(j["predate"]["pairs"])
            m["JudPredateEligible"] = num(j["predate"].get("eligible", j["predate"]["pairs"]))
        ps = j.get("predate_split") or {}
        if ps:
            tpath_ = os.path.join(HERE, "..", "data", "ecir_topics.json")
            tt = {t["id"]: t["title"] for t in json.load(open(tpath_))} if os.path.exists(tpath_) else {}
            m["JudPredateTopTitle"] = tt.get(ps["top_topic"], ps["top_topic"])
            m["JudPredateTopN"], m["JudPredateTopLowered"] = num(ps["top_eligible"]), num(ps["top_lowered"])
            m["JudPredateRestN"], m["JudPredateRestRegraded"] = num(ps["rest_eligible"]), num(ps["rest_regraded"])
            if ps.get("rest_lowered_pct") is not None:
                m["JudPredateRestLoweredPct"] = f'{ps["rest_lowered_pct"]:.0f}'
            m["JudPredateLoweredPct"] = f'{j["predate"]["lowered_pct"]:.0f}'
            m["JudPredateMaxChange"] = f'{j["predate"]["max_ndcg10_change"]:.3f}'
        if (j.get("openings_with_date") or {}).get("pct") is not None:
            m["JudOpeningsDatePct"] = f'{j["openings_with_date"]["pct"]:.0f}'
        if j.get("unsure"):
            m["JudUnsurePairs"] = num(j["unsure"]["pairs"])
            m["JudUnsureMaxChange"] = f'{j["unsure"]["max_ndcg10_change"]:.3f}'
        ls = j.get("llm_split") or {}
        for side in ("hit", "miss"):
            v = ls.get(side) or {}
            if v.get("topics"):
                base = "JudLlm" + camel(side)
                m[base + "Topics"] = num(v["topics"])
                m[base + "Ndcg"] = f'{v["nd_rm3_llm"]:.3f}'
                m[base + "BmNdcg"] = f'{v["nd_bm25"]:.3f}'
                m[base + "OracleNdcg"] = f'{v["nd_rm3_prior"]:.3f}'
        if (ls.get("miss") or {}).get("topics"):
            # misses split: a window off the event, or no date given at all
            m["JudLlmNoWindow"] = num(ls.get("no_window", 0))
            m["JudLlmMissWrong"] = num(ls["miss"]["topics"] - ls.get("no_window", 0))
        ds = j.get("date_shown") or {}
        if ds:
            m["JudDatedPairs"] = num(ds["pairs"])
            for side in ("all", "inside", "outside"):
                v = ds.get(side) or {}
                if v.get("pairs"):
                    base = "JudDated" + camel(side)
                    m[base + "Changed"] = f'{v["changed_vs_primary_pct"]:.0f}'
                    m[base + "BlindChanged"] = f'{v["changed_blind_pairs_pct"]:.0f}'
                    m[base + "Lowered"] = f'{v["lowered_vs_primary_pct"]:.0f}'
                    m[base + "Raised"] = f'{v["raised_vs_primary_pct"]:.0f}'
        lfo = j.get("leave_family_out") or {}
        for fam, members in lfo.items():
            m["JudLfo" + camel(fam) + "MaxDrop"] = f'{max(v["ndcg10_drop"] for v in members.values()):.3f}'
            m["JudLfo" + camel(fam) + "MinJudged"] = f'{100 * min(v["judged10"] for v in members.values()):.0f}'
            m["JudLfo" + camel(fam) + "MaxCondensedDrop"] = f'{max(v["cndcg10_drop"] for v in members.values()):.3f}'
        if lfo:
            m["JudLfoMaxDrop"] = f'{max(v["ndcg10_drop"] for ms in lfo.values() for v in ms.values()):.3f}'
            m["JudLfoMaxCondensedDrop"] = f'{max(abs(v["cndcg10_drop"]) for ms in lfo.values() for v in ms.values()):.3f}'
        mdd = [v["mdd_vs_bm25"] for k, v in j["runs"].items() if k.startswith("nd_") and v.get("mdd_vs_bm25")]
        if mdd:
            m["JudMddMin"], m["JudMddMax"] = f"{min(mdd):.2f}", f"{max(mdd):.2f}"
        aa = j.get("author_agreement") or {}
        if aa.get("all"):
            m["JudAuthorExactPct"], m["JudAuthorKappa"] = f'{aa["all"]["exact_pct"]:.0f}', f'{aa["all"]["kappa"]:.2f}'
            if aa.get("pool_weighted_exact_pct") is not None:
                m["JudAuthorPoolExactPct"] = f'{aa["pool_weighted_exact_pct"]:.0f}'
            for st in ("inside", "outside_relevant", "outside_not_relevant"):
                if aa.get(st):
                    m["JudAuthor" + camel(st) + "Kappa"] = f'{aa[st]["kappa"]:.2f}'
                    m["JudAuthor" + camel(st) + "ExactPct"] = f'{aa[st]["exact_pct"]:.0f}'
            if aa.get("outside_relevant"):
                m["JudAuthorOutsideFalseRelPct"] = f'{aa["outside_relevant"]["model_relevant_author_not_pct"]:.0f}'
        loro = j.get("leave_one_run_out") or {}
        if loro:
            m["JudLoroMaxNdcgDrop"] = f'{max(v["ndcg10_drop"] for v in loro.values()):.3f}'
            m["JudLoroMaxMapDrop"] = f'{max(v["map_drop"] for v in loro.values()):.3f}'
        a = j.get("agreement") or {}
        if a:
            m["JudAgreePairs"], m["JudExactPct"] = num(a["pairs"]), f'{a["exact_pct"]:.0f}'
            m["JudKappa"], m["JudKappaLinear"], m["JudKappaBinary"] = (
                f'{a["kappa"]:.2f}', f'{a["kappa_linear"]:.2f}', f'{a["kappa_binary"]:.2f}')
            if a.get("tau_ndcg10") is not None:
                m["JudTau"] = f'{a["tau_ndcg10"]:.2f}'
            for side in ("inside", "outside"):
                if a.get(side):
                    m["JudKappa" + camel(side)] = f'{a[side]["kappa"]:.2f}'
                    m["JudExactPct" + camel(side)] = f'{a[side]["exact_pct"]:.0f}'
    # temporal retrieval task (e05_retrieval.py), when it has been run
    rpath = os.path.join(HERE, "..", "data", "ecir_retrieval.json")
    if os.path.exists(rpath):
        r = json.load(open(rpath))
        m["RetNTopics"], m["RetPoolDepth"] = num(r["topics"]), num(r["pool_depth"])
        m["RetNPooled"], m["RetNPooledUnique"] = num(r["pooled"]), num(r["pooled_unique"])
        ex = r.get("example")
        if ex and ex["outside_years"]:
            ys = [str(y) for y in ex["outside_years"]]
            m["RetExampleOutside"], m["RetExampleTop"] = num(ex["outside"]), num(ex["top"])
            m["RetExampleOutsideYears"] = ys[0] if len(ys) == 1 else ", ".join(ys[:-1]) + " and " + ys[-1]
            m["RetExampleOutsideNYears"] = num(len(ys))
            share = "all" if ex["outside"] == ex["top"] else num(ex["outside"])
            # how the assessor graded those stories (primary judgments)
            jpath = os.path.join(HERE, "..", "..", "data", "ecir", "tasks", "retrieval", "judgments", "claude-haiku-5-5.jsonl")
            rpath_run = os.path.join(HERE, "..", "..", "data", "ecir", "tasks", "retrieval", "runs", f"{ex['run']}.run")
            zero = None
            if os.path.exists(jpath) and os.path.exists(rpath_run):
                gr = {int(x["article_id"]): x["grade"] for x in (json.loads(l) for l in open(jpath)) if x["topic"] == ex["topic"]}
                top = [int(l.split()[2]) for l in open(rpath_run) if l.split()[0] == ex["topic"] and int(l.split()[3]) <= ex["top"]]
                zero = sum(1 for d in top if gr.get(d) == 0)
                one = sum(1 for d in top if gr.get(d) == 1)
            graded = ""
            if zero is not None:
                graded = f": {num(zero)} are graded not relevant"
                if one:
                    graded += f" and {num(one)} partly, recalling it"
            m["RetExamplePhrase"] = f"{share} of BM25's top {ex['top']} come from {num(len(ys))} other years" + graded
        m["RetMeanWindowHits"] = f'{r["mean_window_hits"]:.0f}'
        m["RetNRuns"] = num(len(r["runs"]))
        if r.get("feedback_windows"):
            m["RetFeedbackOverlaps"] = num(r["feedback_windows"]["overlaps_event"])
        if r.get("llm_windows"):
            m["RetLlmOverlaps"] = num(r["llm_windows"]["meets_event_window"])
            m["RetLlmYearRight"] = num(r["llm_windows"]["year_right"])
        if r.get("text_dates"):
            m["RetTextWindowContains"] = num(r["text_dates"]["text_window_contains_event"])
            m["RetTextWindowExact"] = num(r["text_dates"]["text_window_exact"])
        for run, v in (r.get("evaluation") or {}).items():
            base = "Ret" + camel(run)
            m[base + "Ndcg"], m[base + "Pten"], m[base + "Map"] = f'{v["ndcg10"]:.1f}', f'{v["p10"]:.1f}', f'{v["map"]:.1f}'
    else:
        m["RetNTopics"], m["RetPoolDepth"], m["RetNPooled"] = "56", "20", "--"
        m["RetNPooledUnique"], m["RetMeanWindowHits"] = "--", "--"
    # the events a study of political coverage tracked, inside whose windows the
    # earlier crawls collected on purpose (events.json, from the earlier pipeline)
    epath = os.path.join(HERE, "..", "data", "events.json")
    if os.path.exists(epath):
        m["NTrackedEvents"] = num(json.load(open(epath))["summary"]["topics_total"])
    tpath = os.path.join(HERE, "..", "data", "ecir_topics.json")
    if os.path.exists(tpath):
        _t = json.load(open(tpath))
        m["RetNEventCollected"] = num(sum(1 for t in _t if t.get("collected_for_event")))
        m["RetNEventOther"] = num(sum(1 for t in _t if not t.get("collected_for_event")))
        # where the topics' dates were checked: the source each topic cites
        m["RetNSourceWikipedia"] = num(sum(1 for t in _t if "wikipedia.org" in (t.get("source") or "")))
        m["RetNSubjectAreas"] = num(len({t["category"] for t in _t}))
    # events across two decades (e21_events.py): memory, analogy, response
    epath = os.path.join(HERE, "..", "data", "ecir_events.json")
    if os.path.exists(epath):
        ev = json.load(open(epath))
        mem = ev["memory"]
        m["EvNEvents"] = num(len(mem))

        def later(k):
            """median stories per 10,000 in the years after the event's, to 2025 (2026 is partial)"""
            y0 = int(mem[k]["start"][:4])
            v = sorted(x for y, x in mem[k]["per10k"].items() if y0 < int(y) <= 2025)
            return v[len(v) // 2] if v else None
        names_story = {"mumbai2611": "TwoSixEleven", "cyclone99": "CycloneNinetyNine"}
        names = {"mumbai2611": "TwoSixEleven", "godhra": "Godhra", "demonetisation": "Demonetisation",
                 "kargil": "Kargil", "galwan": "Galwan", "parliament": "Parliament", "pulwama": "Pulwama"}
        for k, nm in names.items():
            if k in mem and later(k) is not None:
                m["EvLater" + nm] = f"{later(k):.0f}"
        # disasters named by an event-specific pattern ("tsunami" alone also names later ones)
        dis = [later(k) for k in ("bhuj", "cyclone99", "kedarnath", "nepal", "kerala") if k in mem and later(k) is not None]
        if dis:
            m["EvLaterDisasterMin"], m["EvLaterDisasterMax"] = f"{min(dis):.0f}", f"{max(dis):.0f}"
        pw = (ev.get("analogy") or {}).get("pulwama")
        if pw:
            # the counter-example: a smaller event's first days name few earlier ones
            m["EvPulwamaCoverage"] = num(pw["coverage"])
            n = sum(e["stories"] for e in pw["earlier"].values())
            m["EvPulwamaRecall"] = "none" if n == 0 else num(n)
        others = {k: v for k, v in (ev.get("analogy") or {}).items() if k != "sindoor"}
        if others:
            # the largest of the others is reported on its own; the rest as a range
            big = max(others, key=lambda k: others[k]["coverage"])
            names = {"tsunami": "2004 tsunami"}
            m["EvBigOtherLabel"] = names.get(big, mem[big]["label"] if big in mem else big)
            m["EvBigOtherCoverage"] = num(others[big]["coverage"])
            m["EvBigOtherMaxPct"] = f'{max(x["pct"] for x in others[big]["earlier"].values()):.1f}'
            rest = [v["coverage"] for k, v in others.items() if k != big]
            m["EvOtherEvents"] = num(len(rest))
            m["EvOtherCoverageMin"], m["EvOtherCoverageMax"] = num(min(rest)), num(max(rest))
        # the event-blind story (e21 story): afterlife, anniversaries, echoes, measured
        # on the stories this release's collectors gathered by outlet and year
        st = ev.get("story") or {}
        if st.get("events"):
            m["EvBaseStories"], m["EvBaseMinCell"] = num(st["base_stories"]), num(st["min_cell"])
            m["EvBaseFirstYear"], m["EvBaseLastYear"] = str(st["base_years"][0]), str(st["base_years"][1])
            opy = list((st.get("outlets_per_year") or {}).values())
            if opy:
                m["EvBaseOutletsMin"], m["EvBaseOutletsMax"] = num(min(opy)), num(max(opy))
            for key, e in st["events"].items():
                nm = names_story.get(key, camel(key))
                if e.get("after_share_pct") is not None:
                    m["EvAfterShare" + nm] = f'{e["after_share_pct"]:.0f}'
                    m["EvPeak" + nm], m["EvAfterMedian" + nm] = f'{e["peak_rate"]:.1f}', f'{e["after_median"]:.1f}'
                if e.get("anniversary_pct") is not None and e["later_mentions"] >= 30:
                    m["EvAnniv" + nm] = f'{e["anniversary_pct"]:.0f}'
                    m["EvAnnivLo" + nm], m["EvAnnivHi" + nm] = (f"{x:.0f}" for x in e["anniversary_ci"])
                    m["EvAnnivN" + nm] = num(e["later_mentions"])
                    if e.get("anniversary_null_pct") is not None:
                        m["EvAnnivNull" + nm] = f'{e["anniversary_null_pct"]:.0f}'
                if e.get("after_years"):
                    m["EvAfterYears" + nm] = num(e["after_years"])
            # an earlier event named by a generic word (the tsunami) is left out
            ten = [e for e in st.get("echoes") or [] if e["mentions"] >= 10 and e["earlier"] != "tsunami"]
            m["EvEchoPairs"], m["EvEchoPairsTen"] = num(len(st.get("echoes") or [])), num(len(ten))
            m["EvEchoRisingTen"] = num(sum(1 for e in ten if (e.get("ratio") or 0) > 1))
            for e in st.get("echoes") or []:
                nm = names_story.get(e["earlier"], camel(e["earlier"])) + names_story.get(e["later"], camel(e["later"]))
                if e.get("ratio"):
                    m["EvEcho" + nm] = f'{e["ratio"]:.1f}'
                if e.get("naming_later_pct") is not None:
                    m["EvEchoNaming" + nm] = f'{e["naming_later_pct"]:.0f}'
                    m["EvEchoN" + nm] = num(e["mentions"])
                    m["EvEchoNamingN" + nm] = num(e["naming_later"])
                if e.get("before_later_began") is not None:
                    m["EvEchoBefore" + nm] = num(e["before_later_began"])
        sd = (ev.get("analogy") or {}).get("sindoor")
        if sd:
            m["EvSindoorCoverage"] = num(sd["coverage"])
            for k, nm in (("balakot", "Balakot"), ("mumbai2611", "TwoSixEleven"), ("pulwama", "Pulwama"), ("kargil", "Kargil")):
                e = sd["earlier"].get(k)
                if e:
                    m["EvSindoor" + nm + "Pct"] = f'{e["pct"]:.1f}'
                    if e.get("lift"):
                        m["EvSindoor" + nm + "Lift"] = f'{e["lift"]:.0f}'
        # the words most distinctive of a family's late and early coverage, leaving out
        # the events' own names (any word of the family's topic titles) and months
        tpath = os.path.join(HERE, "..", "data", "ecir_topics.json")
        titles = {t["id"]: t["title"].lower() for t in json.load(open(tpath))} if os.path.exists(tpath) else {}
        months = set("january february march april may june july august september october november december".split())
        for fam, v in (ev.get("response") or {}).items():
            own = {w for t in list(v["early"]) + list(v["late"]) for w in re.findall(r"[a-z]+", titles.get(t, ""))}
            for side in ("early", "late"):
                ws = [w for w, z in v[f"{side}_words"] if " " not in w and w not in own and w not in months][:3]
                if ws:
                    m["EvWords" + camel(fam) + camel(side)] = ", ".join(f"\\emph{{{w}}}" for w in ws[:-1]) + f" and \\emph{{{ws[-1]}}}"
                m["EvStories" + camel(fam) + camel(side)] = num(sum(n for _, n in v[side].values()))
    # analysis figures (e07_figures.py)
    fpath = os.path.join(HERE, "..", "data", "ecir_figdata.json")
    if os.path.exists(fpath):
        fd = json.load(open(fpath))
        collected = set()
        tpath = os.path.join(HERE, "..", "data", "ecir_topics.json")
        if os.path.exists(tpath):
            collected = {t["id"] for t in json.load(open(tpath)) if t.get("collected_for_event")}
        for run, shares in (fd.get("ambiguity") or {}).items():
            m["InWindow" + camel(run)] = f"{100 * sum(shares.values()) / len(shares):.1f}"
            # the topics on events the earlier crawls collected on purpose, and the rest
            ins = [v for t, v in shares.items() if t in collected]
            out = [v for t, v in shares.items() if t not in collected]
            if ins and out:
                m["InWindow" + camel(run) + "Collected"] = f"{100 * sum(ins) / len(ins):.1f}"
                m["InWindow" + camel(run) + "Other"] = f"{100 * sum(out) / len(out):.1f}"
        # renamed places (e07 drift data): the new name's share in the last three years
        recent = {}
        for pair, years in (fd.get("drift") or {}).items():
            new, old = (sum(years.get(str(y), [0, 0])[i] for y in (2024, 2025, 2026)) for i in (0, 1))
            if new + old:
                recent[pair.split(">")[1]] = 100 * new / (new + old)
        for name, v in recent.items():
            m["Drift" + camel(name) + "Recent"] = f"{v:.0f}"
        if recent:
            others = [v for k, v in recent.items() if k != "prayagraj"]
            m["DriftMinRecent"], m["DriftMaxRecent"] = f"{min(others):.0f}", f"{max(others):.0f}"
        dd = fd["dates"]
        m["JanOneBefore"], m["JanOneAfter"], m["JanOneExpected"] = (
            num(dd["jan1_before"]), num(dd["jan1_after"]), num(dd["jan1_expected"]))
        err = {int(k): v for k, v in dd["year_error"].items()}
        late = sum(v for k, v in err.items() if k > 0)
        m["JanOneLateOneTwo"] = f"{100 * (err.get(1, 0) + err.get(2, 0)) / late:.0f}" if late else "--"
    # figures from cited external sources, not from the database; kept here so
    # the manuscript still types no number (sources: orgi2011c17, prgi2026press)
    EXTERNAL = {
        "ExtEnglishSpeakersPct": "10.6",         # Census 2011 C-17: 128.5M of 1,210.9M
        "ExtEnglishSpeakersM": "128.5",
        "ExtEnglishPeriodicals": num(20204),     # PRGI, Press in India 2023-24, at 31 March 2024
        "ExtEnglishDailies": num(921),
    }
    m.update(EXTERNAL)
    lines = ["% Generated by scripts/e02_ecir_macros.py from data/ecir_profile.json -- do not edit.",
             "% Every derived number in the ECIR manuscript comes from here."]
    lines += [f"\\newcommand{{\\{k}}}{{{v}}}" for k, v in sorted(m.items())]
    with open(OUT, "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"wrote {len(m)} macros to {OUT}")
    # the outlet table, generated so that it follows the data
    rows = []
    for o in p.get("top_outlets", []):
        span = f'{o["first"]}--{o["last"]}' if o["first"] else "--"
        # display names where the outlets table still carries a slug-like one
        name = {"Deccanherald": "Deccan Herald"}.get(o["name"], o["name"]).replace("&", "\\&")
        rows.append(f'{name} & {num(o["stories"])} & {o["dense_years"]} & {span} & '
                    f'{o["pct_archive"]:.0f} & {o["pct_dated"]:.0f} \\\\')
    # the whole tabular, since \input inside one before \bottomrule is a
    # "Misplaced \noalign" error
    head = ["% Generated by scripts/e02_ecir_macros.py -- do not edit.",
            "\\setlength{\\tabcolsep}{7pt}", "\\begin{tabular}{@{}lrrcrr@{}}", "\\toprule",
            "Outlet & Stories & Years & Span & Archive \\% & Dated \\% \\\\", "\\midrule"]
    with open(os.path.join(os.path.dirname(OUT), "table_outlets.tex"), "w") as f:
        f.write("\n".join(head + rows + ["\\bottomrule", "\\end{tabular}"]) + "\n")
    retrieval_table()


# the retrieval runs the paper reports, by topic form; every run's scores are in
# data/ecir_judged.json and data/ecir_figdata.json
RETRIEVAL_TABLE = [
    ("dates removed", [("nd_bm25", "BM25"), ("nd_rm3", "BM25 + RM3"), ("nd_dense", "MiniLM, dense"),
                       ("nd_qwen", "RM3 + Qwen3"), ("nd_rm3_tfb", "RM3 + prior, feedback"),
                       ("nd_rm3_llm", "RM3 + prior, LLM"), ("nd_rm3_prior", "RM3 + prior, oracle$^\\ast$")]),
    ("dates stated", [("td_bm25", "BM25"), ("td_rm3", "BM25 + RM3"), ("dense_minilm", "MiniLM, dense"),
                      ("td_qwen", "RM3 + Qwen3"), ("td_rm3_text", "RM3 + prior, description"),
                      ("td_rm3_prior", "RM3 + prior, oracle$^\\ast$")]),
]


def retrieval_table():
    """table_retrieval.tex: each reported run's in-window share of its top ten
    and, once the pool is judged, nDCG@10 with its interval over all topics and
    over the topics whose events the earlier crawls did not collect on purpose."""
    fpath = os.path.join(HERE, "..", "data", "ecir_figdata.json")
    jpath = os.path.join(HERE, "..", "data", "ecir_judged.json")
    shares = json.load(open(fpath)).get("ambiguity", {}) if os.path.exists(fpath) else {}
    jd = json.load(open(jpath)) if os.path.exists(jpath) else {}
    judged = jd.get("runs", {})
    rest = {k: v["other"] for k, v in (jd.get("event_collected") or {}).get("runs", {}).items()}
    if not shares:
        return
    cols = "@{}llr" + ("rr" if judged else "") + "@{}"
    head = ["% Generated by scripts/e02_ecir_macros.py -- do not edit.",
            "\\setlength{\\tabcolsep}{4pt}", f"\\begin{{tabular}}{{{cols}}}", "\\toprule",
            "Topic & Run & In window" + (" & nDCG@10 (95\\% CI) & Rest" if judged else "") + " \\\\",
            "\\midrule"]
    rows = []
    for gi, (form, runs) in enumerate(RETRIEVAL_TABLE):
        present = [r for r in runs if r[0] in shares]
        for i, (run, label) in enumerate(present):
            cells = [f"\\multirow{{{len(present)}}}{{*}}{{{form}}}" if i == 0 else "", label,
                     f"{100 * sum(shares[run].values()) / len(shares[run]):.1f}"]
            if judged:
                v = judged.get(run)
                cells += ([f'{v["ndcg10"]:.3f} ({v["ndcg10_ci"][0]:.2f}--{v["ndcg10_ci"][1]:.2f})',
                           f'{rest[run]:.3f}' if rest.get(run) is not None else "--"] if v else ["--", "--"])
            rows.append(" & ".join(cells) + " \\\\")
        if gi < len(RETRIEVAL_TABLE) - 1:
            rows.append("\\midrule")
    with open(os.path.join(os.path.dirname(OUT), "table_retrieval.tex"), "w") as f:
        f.write("\n".join(head + rows + ["\\bottomrule", "\\end{tabular}"]) + "\n")


if __name__ == "__main__":
    main()
