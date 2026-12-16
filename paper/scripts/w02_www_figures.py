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
    fig.savefig(out, bbox_inches="tight", pad_inches=0.02)
    fig.savefig(out.replace(".pdf", ".png"), bbox_inches="tight", pad_inches=0.02, dpi=200)
    print("wrote", out)


if __name__ == "__main__":
    main()
