"""Figure for the ECIR paper: the collection as a panel of (outlet, year) cells.

Three panels share the year axis:
  (a) distinct stories per year, on a log scale, since the densest year holds
      tens of times as many stories as the thinnest;
  (b) the panel itself: one row per outlet with at least 15 years of 30
      stories, ordered by its first such year so that the rows step down
      through the eras each outlet covers, each cell shaded by its count in
      five sequential bins of one hue (a magnitude, so one hue light to dark),
      with the outlet's total at the right;
  (c) the share of each year's stories by collection route, as 100% stacks,
      since stacking on a log axis would misstate the parts.

This replaces a table of the largest outlets: the matrix shows which years each
outlet covers and how densely, which is what a user of the panel needs.
Route colours are the first three categorical slots of the validated reference
palette (blue, orange, aqua; adjacent CVD dE >= 9.2); aqua falls below 3:1 on
white, so panel (c) carries a legend and the caption names the routes.

Reads data/ecir_profile.json; writes latex/ecir/fig_collection.pdf.
"""

import json
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import BoundaryNorm, ListedColormap  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "data", "ecir_profile.json")
OUT = os.path.join(HERE, "..", "latex", "ecir", "fig_collection.pdf")

INK, INK2, GRID, EMPTY = "#0b0b0b", "#52514e", "#e4e3df", "#f4f3f0"
ROUTES = [("archive", "Archive capture", "#2a78d6"),
          ("sitemap", "Publisher sitemap", "#eb6834"),
          ("live", "Publisher site, or its Common Crawl copy", "#1baf7a")]
# one hue, light to dark, for cell counts
# the archive fills a cell to about 400 stories, so no boundary falls there
BINS = [1, 30, 100, 300, 1000, 10 ** 7]
BIN_LABELS = ["1--29", "30--99", "100--299", "300--999", r"$\geq$1,000"]
MIN_DENSE_YEARS = 15
ROW = 0.108
RAMP = ["#d9e6f7", "#a6c6ee", "#6aa0e1", "#2a78d6", "#18498a"]
DISPLAY = {"Deccanherald": "Deccan Herald", "Opindia": "OpIndia", "The Print": "ThePrint"}

plt.rcParams.update({
    "text.usetex": True, "font.family": "serif", "font.serif": ["Computer Modern Roman"],
    "font.size": 7.5, "axes.titlesize": 7.5, "axes.labelsize": 7.5,
    "xtick.labelsize": 6.5, "ytick.labelsize": 6.5, "legend.fontsize": 6.5,
    "axes.edgecolor": INK2, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
    "pdf.fonttype": 42,
})


def style(ax):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.grid(axis="y", color=GRID, linewidth=0.5)
    ax.set_axisbelow(True)


def tex(s):
    return s.replace("&", r"\&")


def main():
    p = json.load(open(SRC))
    years = sorted(int(y) for y in p["stories_by_year"])
    total = [p["stories_by_year"][str(y)] for y in years]
    shares = {r: [] for r, _, _ in ROUTES}
    for y in years:
        cell = p["stories_by_year_source"][str(y)]
        n = max(sum(cell.values()), 1)
        for r, _, _ in ROUTES:
            shares[r].append(100 * cell.get(r, 0) / n)

    panel = p["panel_cells"]

    def first_dense(name):
        dense = [int(y) for y, n in panel[name].items() if n >= 30]
        return min(dense) if dense else 9999

    keep = [o for o in panel if sum(1 for v in panel[o].values() if v >= 30) >= MIN_DENSE_YEARS]
    rows = sorted(keep, key=lambda o: (first_dense(o), -sum(panel[o].values())))
    grid = [[panel[o].get(str(y), 0) for y in years] for o in rows]

    n = len(rows)
    fig = plt.figure(figsize=(4.8, 0.38 + ROW * n + 1.25))
    gs = fig.add_gridspec(3, 1, height_ratios=[0.38, ROW * n, 0.34], hspace=0.62)
    a = fig.add_subplot(gs[0])
    b = fig.add_subplot(gs[1], sharex=a)
    c = fig.add_subplot(gs[2], sharex=a)

    a.bar(years, total, width=0.74, color=RAMP[3], edgecolor="white", linewidth=0.4)
    a.set_yscale("log")
    a.set_ylim(100, max(total) * 1.8)
    a.set_yticks([t for t in (100, 1000, 10000, 100000) if t <= max(total) * 1.8])
    a.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{int(v):,}"))
    a.set_ylabel("Stories")
    a.set_title("(a) Stories per year (log scale)", loc="left", color=INK)
    style(a)
    plt.setp(a.get_xticklabels(), visible=False)

    cmap = ListedColormap([EMPTY] + RAMP)
    norm = BoundaryNorm([0] + BINS, cmap.N)
    xs = [y - 0.5 for y in years] + [years[-1] + 0.5]
    ys = [i - 0.5 for i in range(n + 1)]
    b.pcolormesh(xs, ys, grid, cmap=cmap, norm=norm, edgecolors="white", linewidth=0.5)
    b.set_ylim(n - 0.5, -0.5)
    b.set_yticks(range(n))
    b.set_yticklabels([tex(DISPLAY.get(o, o)) for o in rows], fontsize=6.3)
    b.tick_params(axis="y", length=0, pad=2)
    for side in ("top", "right", "left", "bottom"):
        b.spines[side].set_visible(False)
    b.set_title("(b) Per outlet and year", loc="left", color=INK, pad=8)
    # the panel's own year labels, so a row can be read without panel (c)
    b.tick_params(axis="x", length=0, labelbottom=True, labelsize=6, pad=1.5)
    handles = [Patch(facecolor=EMPTY, edgecolor="none", label="none")] + \
              [Patch(facecolor=col, edgecolor="none", label=lab) for col, lab in zip(RAMP, BIN_LABELS)]
    b.legend(handles=handles, ncol=6, frameon=False, loc="lower right", bbox_to_anchor=(1.0, 1.0),
             handlelength=0.8, handleheight=0.8, columnspacing=0.6, handletextpad=0.3, fontsize=6,
             borderaxespad=0.1)

    bottom = [0.0] * len(years)
    for r, label, colour in ROUTES:
        c.bar(years, shares[r], width=0.74, bottom=bottom, color=colour, edgecolor="white",
              linewidth=0.4, label=label)
        bottom = [x + s for x, s in zip(bottom, shares[r])]
    c.set_ylim(0, 100)
    c.set_yticks([0, 50, 100])
    c.set_ylabel(r"Share (\%)")
    c.set_title("(c) Each year\\textquoteright s stories by collection route", loc="left", color=INK)
    c.legend(ncol=3, frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.45),
             handlelength=1.0, columnspacing=1.2)
    style(c)
    c.set_xticks([y for y in years if y % 3 == 1])
    c.set_xlim(years[0] - 0.6, years[-1] + 0.6)

    fig.savefig(OUT, bbox_inches="tight", pad_inches=0.02)
    print(f"wrote {OUT}: {n} outlets in the panel")


if __name__ == "__main__":
    main()
