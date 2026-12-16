"""Figures for the paper. Reads the JSON the analysis modules wrote."""

import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
FIGS = os.path.join(HERE, "..", "figs")
os.makedirs(FIGS, exist_ok=True)

plt.rcParams.update({
    "font.size": 8, "axes.titlesize": 8.5, "axes.labelsize": 8,
    "xtick.labelsize": 7, "ytick.labelsize": 7, "legend.fontsize": 7,
    "axes.spines.top": False, "axes.spines.right": False,
    "figure.dpi": 200, "savefig.bbox": "tight", "savefig.pad_inches": 0.02,
    "axes.grid": True, "grid.alpha": 0.25, "grid.linewidth": 0.5,
})
INK = "#1c1c1c"
ACCENT = "#c1440e"
COOL = "#00658a"
MUTED = "#8a8a8a"

COL = 3.3      # one column of the AAAI two-column layout, inches
WIDE = 7.0     # both columns of the AAAI layout


def load(name):
    with open(os.path.join(DATA, name)) as f:
        return json.load(f)


def fig_panel(profile):
    """The corpus is an unbalanced panel: say so in the first figure."""
    years = sorted(int(y) for y in profile["stories_by_year"])
    counts = [profile["stories_by_year"][str(y)] for y in years]
    cells = profile["panel"]["cell_counts"]
    dense_per_year = {}
    for k, v in cells.items():
        slug, yr = k.rsplit("|", 1)
        if v >= profile["panel"]["min_cell"]:
            dense_per_year[int(yr)] = dense_per_year.get(int(yr), 0) + 1

    fig, ax = plt.subplots(figsize=(WIDE, 2.1))
    ax.bar(years, counts, color=COOL, width=0.72, label="stories")
    ax.set_yscale("log")
    ax.set_ylabel("stories (log)")
    ax.set_xlabel("year of publication")
    ax.set_xticks(range(1996, 2027, 3))
    ax2 = ax.twinx()
    ax2.plot(years, [dense_per_year.get(y, 0) for y in years], color=ACCENT,
             marker="o", ms=2.4, lw=1.2, label="outlets with $\\geq$30 stories")
    ax2.set_ylabel("outlets in panel", color=ACCENT)
    ax2.tick_params(axis="y", colors=ACCENT)
    ax2.grid(False)
    ax2.spines["top"].set_visible(False)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper left", frameon=False)
    ax.set_title("Story volume swings by two orders of magnitude between years; "
                 "the number of outlets observed does not", loc="left")
    fig.savefig(os.path.join(FIGS, "panel_structure.pdf"))
    plt.close(fig)


def fig_party(att):
    rates = att["party_rate_by_year"]
    years = sorted(int(y) for y in rates)
    bjp = [rates[str(y)].get("BJP", np.nan) for y in years]
    inc = [rates[str(y)].get("INC", np.nan) for y in years]

    fig, ax = plt.subplots(figsize=(COL, 2.0))
    # shade the spells of government
    for a, b, who, c in ((1998, 2004, "NDA", "#f6a600"), (2004, 2014, "UPA", "#2a7f3f"),
                         (2014, 2027, "NDA", "#f6a600")):
        ax.axvspan(a, b, color=c, alpha=0.08, lw=0)
    ax.plot(years, bjp, color=ACCENT, lw=1.3, marker="o", ms=2, label="BJP")
    ax.plot(years, inc, color=COOL, lw=1.3, marker="s", ms=2, label="INC")
    ax.set_xlabel("year")
    ax.set_ylabel("% of an outlet-year's stories")
    ax.legend(frameon=False, loc="upper left")
    ax.set_title("Party attention, equal-weighted\nacross outlets", loc="left")
    ax.text(2008.5, ax.get_ylim()[1] * 0.04, "UPA", ha="center", fontsize=6.5, color=MUTED)
    ax.text(2020, ax.get_ylim()[1] * 0.04, "NDA", ha="center", fontsize=6.5, color=MUTED)
    fig.savefig(os.path.join(FIGS, "party_attention.pdf"))
    plt.close(fig)


def fig_breadth_depth(att):
    t = att["party_totals"]
    parties = [p for p in t if t[p]["stories"] >= 1500][:12]
    parties.sort(key=lambda p: -t[p]["stories"])
    x = np.arange(len(parties))
    fig, ax = plt.subplots(figsize=(COL, 2.0))
    ax.bar(x - 0.2, [t[p]["stories"] / 1000 for p in parties], 0.4,
           color=COOL, label="stories (thousands)")
    ax2 = ax.twinx()
    ax2.bar(x + 0.2, [t[p]["mentions_per_story"] for p in parties], 0.4,
            color=ACCENT, label="mentions per story")
    ax2.set_ylabel("mentions per story", color=ACCENT)
    ax2.tick_params(axis="y", colors=ACCENT)
    ax2.grid(False)
    ax2.spines["top"].set_visible(False)
    ax.set_xticks(x)
    ax.set_xticklabels(parties, rotation=60, ha="right")
    ax.set_ylabel("stories (thousands)")
    ax.set_title("Breadth and depth of party attention", loc="left")
    fig.savefig(os.path.join(FIGS, "party_breadth_depth.pdf"))
    plt.close(fig)


def fig_geography(att):
    g = [d for d in att["geography_outlet_balanced"] if d["population_share_pct"] >= 1.0]
    g.sort(key=lambda d: d["balanced_per_population"])
    names = [d["state"] for d in g]
    vals = [d["balanced_per_population"] for d in g]
    colors = [ACCENT if v < 1 else COOL for v in vals]

    fig, ax = plt.subplots(figsize=(COL, 3.4))
    ax.barh(names, vals, color=colors, height=0.68)
    ax.axvline(1.0, color=INK, lw=0.9, ls="--")
    ax.set_xlabel("attention per unit of population\n(1.0 = proportional)")
    ax.set_xscale("log")
    ax.set_xticks([0.25, 0.5, 1, 2, 4])
    ax.set_xticklabels(["0.25", "0.5", "1", "2", "4"])
    ax.set_title("States with $\\geq$1% of India's population", loc="left")
    fig.savefig(os.path.join(FIGS, "geographic_attention.pdf"))
    plt.close(fig)


def fig_accountability(acc):
    b = acc["coverage_by_case_bucket"]
    keys = [k for k in ["0", "1", "2", "3-5", "6-10", "11+"] if k in b]
    med = [b[k]["median_stories"] for k in keys]
    share = [b[k]["mean_crime_share"] * 100 for k in keys]
    x = np.arange(len(keys))

    fig, (a1, a2) = plt.subplots(1, 2, figsize=(WIDE, 1.9))
    a1.bar(x, med, color=COOL, width=0.6)
    a1.set_xticks(x); a1.set_xticklabels(keys)
    a1.set_xlabel("criminal cases on record")
    a1.set_ylabel("median stories")
    a1.set_title("More charges, more coverage", loc="left")

    a2.bar(x, share, color=ACCENT, width=0.6)
    a2.set_xticks(x); a2.set_xticklabels(keys)
    a2.set_xlabel("criminal cases on record")
    a2.set_ylabel("% of their stories using\ncrime vocabulary")
    a2.set_title("and more of it framed as crime", loc="left")
    fig.savefig(os.path.join(FIGS, "accountability.pdf"))
    plt.close(fig)


def fig_trends(tr):
    """What survives a within-outlet test, and what does not."""
    labels = ["crime\nvocabulary", "sensational\nvocabulary", "sensational\nheadline",
              "byline\npresent", "article\nlength"]
    keys = ["crime_trend", "sensational_trend", "sensational_headline_trend",
            "byline_trend", "length_trend"]
    rising = [tr[k]["rising"] for k in keys]
    falling = [tr[k]["falling"] for k in keys]
    flat = [tr[k]["no_significant_trend"] for k in keys]
    x = np.arange(len(labels))

    fig, ax = plt.subplots(figsize=(COL, 2.1))
    ax.bar(x, rising, 0.62, color=COOL, label="rising")
    ax.bar(x, flat, 0.62, bottom=rising, color="#d8d8d8", label="no trend")
    ax.bar(x, falling, 0.62, bottom=np.array(rising) + np.array(flat), color=ACCENT, label="falling")
    ax.set_xticks(x); ax.set_xticklabels(labels, fontsize=6.4)
    ax.set_ylabel("outlets (of 25)")
    ax.legend(frameon=False, ncol=3, loc="lower center", bbox_to_anchor=(0.5, -0.46))
    ax.set_title("Within-outlet trends, 1996--2026", loc="left")
    fig.savefig(os.path.join(FIGS, "within_outlet_trends.pdf"))
    plt.close(fig)


def fig_ncrb(tr):
    rows = [d for d in tr["ncrb_vs_coverage"]]
    x = np.array([d["ncrb_share_pct"] for d in rows])
    y = np.array([d["coverage_share_pct"] for d in rows])
    fig, ax = plt.subplots(figsize=(COL, 2.2))
    ax.scatter(x, y, s=14, color=COOL, zorder=3)
    lim = max(x.max(), y.max()) * 1.12
    ax.plot([0, lim], [0, lim], color=INK, lw=0.9, ls="--", zorder=2)
    for d in rows:
        if abs(d["coverage_share_pct"] - d["ncrb_share_pct"]) > 2.2 or d["coverage_per_recorded_crime"] > 4:
            ax.annotate(d["state"][:12], (d["ncrb_share_pct"], d["coverage_share_pct"]),
                        fontsize=5.8, xytext=(2.5, 1.5), textcoords="offset points", color=INK)
    ax.set_xlabel("share of India's recorded IPC crime (NCRB 2014), %")
    ax.set_ylabel("share of crime-framed stories, %")
    r = tr.get("ncrb_spearman", {})
    ax.set_title(f"Crime coverage tracks recorded crime\n"
                 f"(Spearman $\\rho$={r.get('rho')}, n={r.get('n_states')} states)", loc="left")
    fig.savefig(os.path.join(FIGS, "ncrb_vs_coverage.pdf"))
    plt.close(fig)


def fig_events(ev):
    rows = []
    for r in ev["outlet_category_lift"]:
        pass
    # depth, which is conditional on covering the event and so not a function of
    # the collector's per-topic outlet list
    import collections, statistics
    depth = collections.defaultdict(lambda: collections.defaultdict(list))
    for t in ev["topics"]:
        if t["stories"] < 80:
            continue
        for o in t["outlet_lift"]:
            if o.get("depth"):
                depth[o["outlet"]][t["category"]].append(o["depth"])
    cats = ["communal", "india_image"]
    pts = []
    for o, cs in depth.items():
        if all(len(cs.get(c, [])) >= 3 for c in cats):
            pts.append((o, statistics.median(cs["communal"]), statistics.median(cs["india_image"])))
    if not pts:
        return
    pts.sort(key=lambda p: -p[1])
    names = [p[0] for p in pts]
    y = np.arange(len(names))
    fig, ax = plt.subplots(figsize=(COL, 2.3))
    ax.barh(y - 0.19, [p[1] for p in pts], 0.38, color=ACCENT, label="communal events")
    ax.barh(y + 0.19, [p[2] for p in pts], 0.38, color=COOL, label="India's-image events")
    ax.axvline(1.0, color=INK, lw=0.9, ls="--")
    ax.set_yticks(y); ax.set_yticklabels(names)
    ax.invert_yaxis()
    ax.set_xlabel("median words, relative to the\noutlet's own median story")
    ax.legend(frameon=False, loc="lower right")
    ax.set_title("How much room an event gets", loc="left")
    fig.savefig(os.path.join(FIGS, "event_depth.pdf"))
    plt.close(fig)


def fig_layers(profile, acc):
    """The six layers and how they join, with the counts on the edges.

    The generated pipeline diagram (figs/pipeline.png) shows the *process*; this
    shows the *shape of the data*, and it is drawn rather than generated because
    an image model cannot be trusted to render fourteen exact numbers.
    """
    from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

    P, C = profile, acc
    fig, ax = plt.subplots(figsize=(WIDE, 2.3))
    ax.set_xlim(0, 100); ax.set_ylim(-1, 43)
    ax.axis("off"); ax.grid(False)

    def box(x, y, w, h, title, sub, fill, edge, bold=False):
        ax.add_patch(FancyBboxPatch(
            (x, y), w, h, boxstyle="round,pad=0.6,rounding_size=1.2",
            linewidth=1.0, edgecolor=edge, facecolor=fill, zorder=2))
        ax.text(x + w / 2, y + h * 0.62, title, ha="center", va="center",
                fontsize=8 if bold else 7.4, fontweight="bold", color=INK, zorder=3)
        ax.text(x + w / 2, y + h * 0.24, sub, ha="center", va="center",
                fontsize=6.5, color="#4a4a4a", zorder=3)

    def arrow(x1, y1, x2, y2, label):
        ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>",
                                     mutation_scale=8, linewidth=0.9,
                                     color="#6a6a6a", zorder=1,
                                     shrinkA=2, shrinkB=2))
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 1.1, label, ha="center", va="bottom",
                fontsize=6.1, color="#4a4a4a", zorder=3)

    TEAL, TEALE = "#dcecf1", COOL
    GREY, GREYE = "#f2f2f2", "#9a9a9a"

    box(36, 18, 28, 9, "STORIES", f"{P['stories']:,} · 1996–2026", TEAL, TEALE, bold=True)
    box(2, 33, 24, 8, "OUTLETS", f"{P['outlets_with_stories']} with text", GREY, GREYE)
    box(74, 33, 24, 8, "EVENTS", f"{P['topics']} dated windows", GREY, GREYE)
    box(2, 3, 24, 8, "POLITICIANS", f"{C['n_politicians']:,} · {C['cases_total']:,} cases", GREY, GREYE)
    box(74, 3, 24, 8, "PLACES & PARTIES", "35 states · 35 parties", GREY, GREYE)
    box(38, 1, 24, 7, "ELECTION RESULTS", f"{P['election_results']:,} candidates", GREY, GREYE)

    arrow(26, 35, 38, 27.5, "published by")
    arrow(74, 35, 62, 27.5, f"{P['article_topic_links']:,} links")
    arrow(39, 18, 26, 11.5, f"{P['article_politician_links']:,} links")
    arrow(61, 18, 74, 11.5, f"{P['article_entity_links']:,} links")
    ax.add_patch(FancyArrowPatch((38, 4.5), (26.5, 6.0), arrowstyle="-|>",
                                 mutation_scale=8, linewidth=0.9, color="#6a6a6a",
                                 zorder=1, shrinkA=2, shrinkB=2))
    ax.text(32, 1.4, "name + context", ha="center", va="center",
            fontsize=6.1, color="#4a4a4a", zorder=3)
    fig.savefig(os.path.join(FIGS, "dataset_layers.pdf"))
    plt.close(fig)


def fig_capture(cap):
    """Attention registers against economic conditions and press-freedom rank.

    Three panels, because the answer is not a single number: what the rates do,
    whether the apparent break is a break, and whether the press-freedom series
    explains anything. The middle panel is the one that matters, since it is the
    check that stops the first panel being read as a political finding.
    """
    ann = {int(k): v for k, v in cap["annual"].items()}
    yrs = sorted(ann)
    fig, (a1, a2, a3) = plt.subplots(1, 3, figsize=(WIDE, 2.15))

    a1.plot(yrs, [ann[y]["hardship"] for y in yrs], color=COOL, lw=1.3,
            marker="o", ms=2.2, label="hardship")
    a1.plot(yrs, [ann[y]["promo"] for y in yrs], color=ACCENT, lw=1.3,
            marker="s", ms=2.2, label="promotional")
    a1.plot(yrs, [ann[y]["scrutiny"] for y in yrs], color="#6a6a6a", lw=1.1,
            marker="^", ms=2.0, ls="--", label="scrutiny")
    a1.axvline(2014, color=INK, lw=0.8, ls=":")
    a1.set_xlabel("year"); a1.set_ylabel("% of an outlet-year's stories")
    a1.legend(frameon=False, fontsize=6.2, loc="upper left")
    a1.set_title("Registers over time", loc="left")

    sens = cap.get("break_year_sensitivity", {})
    cuts = sorted(int(k) for k, v in sens.items() if v)
    coefs = [sens[str(c)]["interaction"] for c in cuts]
    ps = [sens[str(c)]["p"] for c in cuts]
    a2.bar(cuts, coefs, color=[ACCENT if p < 0.05 else "#c8c8c8" for p in ps], width=0.72)
    a2.axhline(0, color=INK, lw=0.8)
    a2.set_xticks(cuts[::2])
    a2.set_xticklabels([str(c) for c in cuts[::2]], rotation=45, ha="right", fontsize=6)
    a2.set_xlabel("assumed break year"); a2.set_ylabel("inflation interaction")
    a2.set_title("No single break year", loc="left")
    a2.text(0.98, 0.06, "filled = $p<0.05$", transform=a2.transAxes, ha="right",
            fontsize=6, color=MUTED)

    rsf = {int(k): v["rank"] for k, v in cap["rsf"].items()}
    common = [y for y in yrs if y in rsf]
    a3.scatter([rsf[y] for y in common], [ann[y]["hardship"] for y in common],
               s=16, color=COOL, label="hardship", zorder=3)
    a3.scatter([rsf[y] for y in common], [ann[y]["promo"] for y in common],
               s=16, color=ACCENT, marker="s", label="promotional", zorder=3)
    a3.set_xlabel("RSF rank (higher = worse)")
    a3.set_ylabel("% of stories")
    a3.legend(frameon=False, fontsize=6.2, loc="upper left")
    a3.set_title("No relationship with rank", loc="left")

    fig.savefig(os.path.join(FIGS, "capture.pdf"))
    plt.close(fig)


def main():
    profile = load("corpus_profile.json")
    att = load("attention.json")
    acc = load("accountability.json")
    tr = load("trends.json")
    ev = load("events.json")
    cap = load("capture.json")

    fig_layers(profile, acc)
    fig_panel(profile)
    fig_party(att)
    fig_breadth_depth(att)
    fig_geography(att)
    fig_accountability(acc)
    fig_trends(tr)
    fig_ncrb(tr)
    fig_events(ev)
    fig_capture(cap)
    print("figures written to", os.path.abspath(FIGS))
    for f in sorted(os.listdir(FIGS)):
        print("  ", f)


if __name__ == "__main__":
    main()
