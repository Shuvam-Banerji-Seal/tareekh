"""Figures for the WWW '27 resource paper, drawn from the public release file's
profile (paper/data/www_release.json, written by w01_release_profile.py), so a
reader can redraw them from what they download.

fig_timeline.pdf (one column): for each year 1997-2026,
  (a) stories, log scale;
  (b) the share of the year's stories reached by each collection route;
  (c) what the dated stories' dates rest on, strongest evidence at the bottom.
Evidence is ordinal, so (c) uses one blue ramp, dark = independent of the text;
dates no evidence confirms (an earlier crawl's) are grey, the absence of a claim.
"""

import json
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data", "www_release.json")
OUT = os.path.join(HERE, "..", "latex", "www", "figures")

INK, INK2, GRID, SURFACE = "#191919", "#5c5b57", "#e6e5e1", "#ffffff"
# categorical slots 1-3 of the validated reference palette (blue, orange, aqua)
ROUTE = [("archive", "Web archive", "#6a4ce2"),
         ("sitemap", "Publisher sitemap", "#00b894"),
         ("publisher", "Publisher page", "#f47230")]
# ordinal: strongest, text-independent evidence darkest
EVIDENCE = [("url", "URL", "#0d3f7a"),
            ("sitemap", "Sitemap", "#2f78d0"),
            ("printed_dateline", "Dateline", "#7fb0ea"),
            ("metadata", "Metadata", "#c4dbf5"),
            ("earlier_crawl", "No evidence named", "#8f8e89")]
HATCH = {"earlier_crawl": "//////"}

plt.rcParams.update({
    "hatch.color": "#ffffff", "hatch.linewidth": 0.6,
    "font.family": "sans-serif",
    "font.sans-serif": ["Linux Biolinum O", "DejaVu Sans"],
    "font.size": 7, "axes.titlesize": 7, "axes.labelsize": 7,
    "xtick.labelsize": 6.3, "ytick.labelsize": 6.3, "legend.fontsize": 6.2,
    "axes.edgecolor": INK2, "axes.labelcolor": INK2, "xtick.color": INK2,
    "ytick.color": INK2, "axes.linewidth": 0.5, "xtick.major.width": 0.5,
    "ytick.major.width": 0.5, "xtick.major.size": 2, "ytick.major.size": 2,
    "pdf.fonttype": 42, "savefig.dpi": 300,
})


def style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.spines["left"].set_color(GRID)
    ax.spines["bottom"].set_color(INK2)
    ax.tick_params(axis="y", length=0)
    ax.set_axisbelow(True)


def title(ax, text, y=1.04):
    ax.text(0.0, y, text, transform=ax.transAxes, ha="left", va="bottom",
            fontsize=7, color=INK, fontweight="bold")


def stacked(ax, years, shares, spec):
    bottom = [0.0] * len(years)
    for key, label, color in spec:
        vals = [s.get(key, 0.0) for s in shares]
        ax.bar(years, vals, bottom=bottom, width=0.82, color=color, label=label,
               edgecolor=SURFACE, linewidth=0.35, hatch=HATCH.get(key))
        bottom = [b + v for b, v in zip(bottom, vals)]
    ax.set_ylim(0, 100)
    ax.yaxis.set_major_locator(FixedLocator([0, 50, 100]))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.grid(axis="y", color=GRID, linewidth=0.5)


def main():
    p = json.load(open(DATA))
    years = [int(y) for y in p["by_year"]]
    totals = [p["by_year"][str(y)] for y in years]

    fig, axes = plt.subplots(3, 1, figsize=(3.86, 2.72), sharex=True,
                             gridspec_kw={"height_ratios": [1.0, 1.0, 1.0], "hspace": 0.98})
    a, b, c = axes
    for ax in axes:
        style(ax)

    a.bar(years, totals, width=0.82, color="#5c5b57", edgecolor=SURFACE, linewidth=0.35)
    a.set_yscale("log")
    a.set_ylim(1500, 200000)
    a.yaxis.set_major_locator(FixedLocator([1e3, 1e4, 1e5]))
    a.yaxis.set_minor_locator(NullLocator())
    a.yaxis.set_major_formatter(FuncFormatter(lambda v, _: {1e3: "1k", 1e4: "10k", 1e5: "100k"}.get(v, "")))
    a.grid(axis="y", color=GRID, linewidth=0.5)
    title(a, "(a) Stories per year")
    # direct labels on the three extremes the text discusses
    for y in (1999, 2009, 2026):
        n = p["by_year"][str(y)]
        a.annotate(f"{n/1000:.0f}k" if n >= 10000 else f"{n/1000:.1f}k", (y, n),
                   xytext=(0, 1.5), textcoords="offset points", ha="center", va="bottom",
                   fontsize=5.8, color=INK2)

    route_sh = [{k: 100 * v / max(sum(p["by_year_route"][str(y)].values()), 1)
                 for k, v in p["by_year_route"][str(y)].items()} for y in years]
    stacked(b, years, route_sh, ROUTE)
    title(b, "(b) How each year\u2019s stories were reached", y=1.30)
    b.legend(loc="lower left", bbox_to_anchor=(0.0, 1.03), ncol=3, frameon=False,
             handlelength=0.9, handleheight=0.9, columnspacing=0.9, borderaxespad=0,
             handletextpad=0.35)

    ev_sh = []
    for y in years:
        e = {k: v for k, v in p["by_year_evidence"][str(y)].items() if k != "undated"}
        n = max(sum(e.values()), 1)
        ev_sh.append({k: 100 * v / n for k, v in e.items()})
    stacked(c, years, ev_sh, EVIDENCE)
    title(c, "(c) What each dated story\u2019s date rests on", y=1.30)
    c.legend(loc="lower left", bbox_to_anchor=(0.0, 1.03), ncol=5, frameon=False,
             handlelength=0.9, handleheight=0.9, columnspacing=0.6, borderaxespad=0,
             handletextpad=0.3)

    c.set_xlim(years[0] - 0.7, years[-1] + 0.7)
    c.xaxis.set_major_locator(FixedLocator([1997, 2002, 2007, 2012, 2017, 2022, 2026]))
    c.tick_params(axis="x", length=2)

    os.makedirs(OUT, exist_ok=True)
    out = os.path.join(OUT, "fig_timeline.pdf")
    fig.savefig(out, bbox_inches="tight", pad_inches=0.02, metadata={"CreationDate": None})   # reproducible bytes
    fig.savefig(out.replace(".pdf", ".png"), bbox_inches="tight", pad_inches=0.02, dpi=200)
    print("wrote", out)


# ---------------------------------------------------------------------------
# fig_overview.pdf (full width): the collection and two studies it enables.
#   (a) stories per year (log);  (b) what dated stories' dates rest on;
#   (c) renamed places: the new name's share of stories naming either name
#       (e07 drift data, the same counts as the Drift* macros), dotted at the
#       official change;  (d) anniversaries: share of an event's later mentions
#       in its own month, with 95% Wilson intervals, against chance (e21's
#       selection: at least 100 later mentions, as in the anniversary macros).
FIGDATA = os.path.join(HERE, "..", "data", "ecir_figdata.json")
EVENTS = os.path.join(HERE, "..", "data", "ecir_events.json")
RENAMES = [("calcutta", "kolkata", 2001), ("orissa", "odisha", 2011), ("bangalore", "bengaluru", 2014),
           ("gurgaon", "gurugram", 2016), ("allahabad", "prayagraj", 2018)]   # as in e07_figures.py
PLACE_COLOURS = ["#257de0", "#f47230", "#00b894", "#6a4ce2", "#ec4647"]
ANNIV_MIN, ANNIV_SKIP = 100, ("tsunami", "kargil", "nirbhaya")               # as in e21_events.py


def fig_overview(p):
    fd = json.load(open(FIGDATA))["drift"]
    st = json.load(open(EVENTS))["story"]
    years = [int(y) for y in p["by_year"]]
    plt.rcParams.update({"xtick.labelsize": 6.5, "ytick.labelsize": 6.5})
    fig, axes = plt.subplots(1, 4, figsize=(7.0, 1.04),
                             gridspec_kw={"width_ratios": [1.0, 1.15, 1.25, 1.1], "wspace": 0.36})
    a, b, c, d = axes
    for ax in axes:
        style(ax)

    a.bar(years, [p["by_year"][str(y)] for y in years], width=0.8, color="#5c5b57",
          edgecolor=SURFACE, linewidth=0.3)
    a.set_yscale("log")
    a.set_ylim(1500, 200000)
    a.yaxis.set_major_locator(FixedLocator([1e3, 1e4, 1e5]))
    a.yaxis.set_minor_locator(NullLocator())
    a.yaxis.set_major_formatter(FuncFormatter(lambda v, _: {1e3: "1k", 1e4: "10k", 1e5: "100k"}.get(v, "")))
    a.grid(axis="y", color=GRID, linewidth=0.5)
    a.set_xticks([1997, 2010, 2026])
    title(a, "(a) Stories per year")

    ev_sh = []
    for y in years:
        e = {k: v for k, v in p["by_year_evidence"][str(y)].items() if k != "undated"}
        n = max(sum(e.values()), 1)
        ev_sh.append({k: 100 * v / n for k, v in e.items()})
    stacked(b, years, ev_sh, EVIDENCE)
    b.set_xticks([1997, 2010, 2026])
    title(b, "(b) What dates rest on", y=1.04)
    h, l = b.get_legend_handles_labels()
    # matplotlib fills legend columns first: this order reads strongest-first along each row
    idx = [l.index(x) for x in l]
    order = [0, 3, 1, 4, 2] if len(h) == 5 else idx
    b.legend([h[i] for i in order], [l[i] for i in order], loc="upper left", bbox_to_anchor=(0.0, -0.16),
             ncol=3, frameon=False, handlelength=0.8, handleheight=0.8, columnspacing=0.6, borderaxespad=0,
             handletextpad=0.3, fontsize=6.3)

    ends = []
    drift = json.load(open(os.path.join(HERE, "..", "data", "www_drift.json")))["pairs"]   # w06: per-outlet means
    dashes = ["-", (0, (4, 1.5)), (0, (1, 1.2)), (0, (4, 1.2, 1, 1.2)), (0, (7, 1.5))]   # identity not by colour alone
    for (old, new, change), col, ls in zip(RENAMES, PLACE_COLOURS, dashes):
        series = drift[f"{old}>{new}"]["yearly"]
        xs = [int(y) for y in sorted(series, key=int)]
        ys = [series[str(y)]["share"] for y in xs]
        c.plot(xs, ys, color=col, linewidth=1.3, linestyle=ls, solid_capstyle="round", dash_capstyle="round")
        cy = next((yy for xx, yy in zip(xs, ys) if xx >= change), None)
        if cy is not None:
            c.plot([change], [cy], marker="o", markersize=4.2, color=col, markeredgecolor=SURFACE,
                   markeredgewidth=0.5, zorder=3)
        ends.append((ys[-1], xs[-1], new.capitalize(), col))
    # direct labels at the line ends, spread so that none overlap (min 9 points apart)
    placed = []
    for yv, xv, name, col in sorted(ends, reverse=True):
        yl = min([yv] + [q - 11 for q in placed]) if placed else yv
        placed.append(yl)
        moved = abs(yl - yv) > 2
        c.annotate(name, (xv, yv), xytext=(xv + 1.2, yl), textcoords="data", va="center",
                   fontsize=6.5, color=INK,
                   arrowprops=dict(arrowstyle="-", color=col, lw=0.6, shrinkA=0, shrinkB=1) if moved else None)
    c.set_xlim(1997, 2033)
    c.set_xticks([2000, 2010, 2020])
    c.set_ylim(0, 100)
    c.yaxis.set_major_locator(FixedLocator([0, 50, 100]))
    c.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    c.grid(axis="y", color=GRID, linewidth=0.5)
    title(c, "(c) Renamed places: new name")

    evs = sorted((e for k, e in st["events"].items() if e.get("anniversary_pct") is not None
                  and int(e["later_mentions"]) >= ANNIV_MIN and k not in ANNIV_SKIP),
                 key=lambda e: float(e["anniversary_pct"]))
    for i, e in enumerate(evs):
        pct, (lo, hi), null = float(e["anniversary_pct"]), e["anniversary_ci"], float(e["anniversary_null_pct"])
        d.plot([lo, hi], [i, i], color="#257de0", linewidth=1.3, solid_capstyle="round")
        d.plot([pct], [i], marker="o", markersize=3.4, color="#257de0", markeredgecolor=SURFACE,
               markeredgewidth=0.5, zorder=3)
        d.plot([null], [i], marker="|", markersize=4.2, color="#5c5b57", markeredgewidth=1.1, zorder=2)
        name = {"26/11 attacks": "Mumbai attacks"}.get(e["label"], e["label"])
        d.text(0.4, i + 0.3, f'{name} ({e["start"][:4]})', fontsize=6.5, color=INK, va="bottom")
    d.set_yticks([])
    d.set_ylim(-0.5, len(evs) + 0.02)
    d.set_xlim(0, 20)
    d.xaxis.set_major_locator(FixedLocator([0, 10, 20]))
    d.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    d.grid(axis="x", color=GRID, linewidth=0.5)
    d.tick_params(axis="y", length=0)
    title(d, "(d) Anniversary returns")
    d.set_xlabel("in its own month ($|$ = base rate)", fontsize=6.5, labelpad=2)

    out = os.path.join(OUT, "fig_overview.pdf")
    fig.savefig(out, bbox_inches="tight", pad_inches=0.02, metadata={"CreationDate": None})   # reproducible bytes
    fig.savefig(out.replace(".pdf", ".png"), bbox_inches="tight", pad_inches=0.02, dpi=200)
    print("wrote", out)


if __name__ == "__main__":
    main()
    fig_overview(json.load(open(DATA)))
