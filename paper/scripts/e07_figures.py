"""Analysis figures for the ECIR paper, computed from the database and runs.

  fig_dates.pdf     the 1 January placeholder defect: (a) how many years the
                    stored year ran from the year the page's own dateline
                    gives, for every placeholder a dateline could correct;
                    (b) stories dated 1 January before repair, after it, and
                    as a uniform calendar would expect
  fig_drift.pdf     renamed places: the share of stories naming the new name
                    among those naming either, per year, one small panel per
                    renaming with the official year marked. Vocabulary that
                    moves with time is why a long archive needs temporal
                    retrieval
  fig_ambiguity.pdf for each retrieval run, the share of each topic's top 10
                    published inside the event window: how often a ranking
                    without time returns the right event

Colours: the validated reference palette (blue, orange, aqua, yellow; adjacent
CVD dE >= 8); single-series panels use blue only. Typeset through LaTeX to
match the LNCS body. Data behind every figure go to data/ecir_figdata.json.
"""

import collections
import datetime
import json
import os
import sqlite3

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
DB = os.environ.get("NEWS_DB", os.path.join(ROOT, "data", "news.db"))
FIG = os.path.join(HERE, "..", "latex", "ecir")
DATA = os.path.join(HERE, "..", "data", "ecir_figdata.json")
TASK = os.path.join(ROOT, "data", "ecir", "tasks", "retrieval")
TOPICS = os.path.join(HERE, "..", "data", "ecir_topics.json")
BLUE, ORANGE, AQUA, YELLOW = "#2a78d6", "#eb6834", "#1baf7a", "#eda100"
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"
STORY = "a.is_complete = 1 AND a.duplicate_of IS NULL"
RENAMES = [("calcutta", "kolkata", 2001), ("orissa", "odisha", 2011), ("bangalore", "bengaluru", 2014),
           ("gurgaon", "gurugram", 2016), ("allahabad", "prayagraj", 2018)]

plt.rcParams.update({
    "text.usetex": True, "font.family": "serif", "font.serif": ["Computer Modern Roman"], "font.size": 7.5,
    "axes.titlesize": 7.5, "axes.labelsize": 7.5, "xtick.labelsize": 6.5, "ytick.labelsize": 6.5,
    "legend.fontsize": 6.5, "axes.edgecolor": INK2, "axes.labelcolor": INK2, "xtick.color": INK2,
    "ytick.color": INK2, "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
})


def style(ax, grid="y"):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    if grid:
        ax.grid(axis=grid, color=GRID, linewidth=0.5)
    ax.set_axisbelow(True)


def placeholder_changes(conn):
    """The standing 1 January repairs, one per story. Version 1 of the pass
    cleared some URL-dated stories again every cycle after fix_dates_from_url
    restored them, and cleared some dates that a sitemap confirmed; version 2
    restored all of those, so they are left out, and each story counts once."""
    first, restored = {}, set()
    # current stories only: rows since excluded or found to be copies are left out
    for aid, notes in conn.execute("""SELECT pv.article_id, pv.notes FROM provenance pv JOIN articles a USING(article_id)
                                      WHERE pv.parser_version LIKE 'fix_placeholder_dates/%'
                                        AND a.is_complete = 1 AND a.duplicate_of IS NULL ORDER BY pv.fetched_at"""):
        n = json.loads(notes)
        if n.get("outcome") == "restored":
            restored.add(aid)
        else:
            first.setdefault(aid, n)
    return {a: n for a, n in first.items() if a not in restored}


def dates_data(conn):
    err = collections.Counter()
    changes = placeholder_changes(conn)
    changed = len(changes)
    for n in changes.values():
        if n.get("new") and n.get("old"):
            err[int(n["old"][:4]) - int(n["new"][:4])] += 1
    dated, jan1_now = conn.execute(
        f"""SELECT SUM(a.published_date IS NOT NULL AND a.published_date <> ''),
                   SUM(substr(a.published_date, 6, 5) = '01-01') FROM articles a WHERE {STORY}""").fetchone()
    return {"year_error": dict(sorted(err.items())), "placeholders_changed": changed,
            "jan1_after": jan1_now, "jan1_before": jan1_now + changed,
            "jan1_expected": round(dated / 365.25)}


def drift_data(conn):
    out = {}
    for old, new, _ in RENAMES:
        counts = {}
        for term in (old, new):
            counts[term] = collections.Counter(int(y) for (y,) in conn.execute(
                f"""SELECT substr(a.published_date, 1, 4) FROM articles_fts f JOIN articles a ON a.article_id = f.rowid
                    WHERE articles_fts MATCH ? AND {STORY} AND a.published_date >= '1997'""", (f'"{term}"',)))
        out[f"{old}>{new}"] = {y: [counts[new][y], counts[old][y]] for y in range(1997, 2027)}
    return out


def ambiguity_data():
    topics = {t["id"]: t for t in json.load(open(TOPICS))}
    conn = sqlite3.connect(f"file:{os.path.abspath(DB)}?mode=ro", uri=True)
    out = {}
    for fn in sorted(os.listdir(os.path.join(TASK, "runs"))):
        if not fn.endswith(".run"):
            continue
        top = collections.defaultdict(list)
        for line in open(os.path.join(TASK, "runs", fn)):
            t, _, a, rank, _, _ = line.split()
            if int(rank) <= 10:
                top[t].append(int(a))
        ids = sorted({a for v in top.values() for a in v})
        dates = dict(conn.execute(f"SELECT article_id, published_date FROM articles WHERE article_id IN ({','.join(map(str, ids))})"))
        shares = {}
        for tid, aids in top.items():
            t = topics[tid]
            start = datetime.date.fromisoformat(t["event_date"]) - datetime.timedelta(days=3)
            end = datetime.date.fromisoformat(t["end_date"]) + datetime.timedelta(days=30)
            inside = 0
            for a in aids:
                try:
                    inside += start <= datetime.date.fromisoformat((dates.get(a) or "")[:10]) <= end
                except ValueError:
                    pass
            shares[tid] = inside / max(len(aids), 1)
        out[fn[:-4]] = shares
    return out


def fig_dates(d):
    fig, (a, b) = plt.subplots(1, 2, figsize=(4.8, 1.38), gridspec_kw={"width_ratios": [1.9, 1], "wspace": 0.45})
    err = {int(k): v for k, v in d["year_error"].items()}
    xs = list(range(-3, 13))
    ys = [err.get(x, 0) for x in xs]
    a.bar(xs, ys, width=0.75, color=[INK2 if x == 0 else BLUE for x in xs], edgecolor="white", linewidth=0.4)
    tail = sum(v for k, v in err.items() if k > 12)
    early = sum(v for k, v in err.items() if k < -3)
    a.set_xticks([x for x in xs if x % 3 == 0])   # -3 shown: the annotation counts what lies below it
    a.set_xlabel("stored year minus the dateline's year")
    a.set_ylabel("Stories")
    a.set_title(r"(a) Placeholder years run late", loc="left", color=INK)
    a.text(12.4, max(ys) * 0.55, f"+{tail} beyond 12" + (f",\n{early} below $-3$" if early else ""),
           ha="right", va="bottom", fontsize=6, color=INK2)
    style(a)
    labels = ["before\nrepair", "after", "uniform\ncalendar"]
    vals = [d["jan1_before"], d["jan1_after"], d["jan1_expected"]]
    b.bar(range(3), vals, width=0.6, color=[BLUE, BLUE, INK2], edgecolor="white", linewidth=0.4)
    b.set_xticks(range(3))
    b.set_xticklabels(labels)
    b.set_title(r"(b) Stories dated 1 January", loc="left", color=INK)
    b.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{int(v):,}"))
    style(b)
    fig.savefig(os.path.join(FIG, "fig_dates.pdf"), bbox_inches="tight", pad_inches=0.02)


def fig_drift(d):
    fig, axes = plt.subplots(1, len(RENAMES), figsize=(4.8, 0.88), sharey=True, gridspec_kw={"wspace": 0.12})
    for ax, (old, new, year) in zip(axes, RENAMES):
        series = d[f"{old}>{new}"]
        xs = [y for y in sorted(series) if sum(series[y]) >= 20]
        ys = [100 * series[y][0] / sum(series[y]) for y in xs]
        ax.axvline(year, color=INK2, linewidth=0.6, linestyle=(0, (3, 2)))
        ax.plot(xs, ys, color=BLUE, linewidth=1.2)
        ax.set_title(f"{old.capitalize()}\n" + r"$\rightarrow$ " + f"{new.capitalize()}", fontsize=6.5,
                     color=INK, linespacing=1.1)
        ax.set_xlim(1997, 2026)
        ax.set_xticks([2000, 2020])
        ax.set_ylim(0, 100)
        style(ax)
    axes[0].set_ylabel(r"new name (\%)")
    fig.savefig(os.path.join(FIG, "fig_drift.pdf"), bbox_inches="tight", pad_inches=0.02)


def fig_ambiguity(d, judged=None):
    """(a) For each topic and run, the share of the top ten published inside
    the event's window, which needs no judgments; (b), once the pool is judged,
    each topic's nDCG@10 for the same runs, with the mean written beside its bar."""
    # without time, then with time read from the topic's text, then with the
    # topic's event dates (an oracle, starred). Dense re-rankers with the
    # oracle prior match BM25 with it, so the figure shows that prior once;
    # every run's mean is in data/ecir_figdata.json
    order = [r for r in ("bm25", "bm25_td", "bm25_e5", "dense_minilm", "bm25_td_ce", "bm25_td_text",
                         "bm25_prior", "bm25_window") if r in d]
    names = {"bm25": "BM25, title", "bm25_td": "BM25, title+desc.", "bm25_minilm": "BM25 + MiniLM",
             "bm25_e5": "BM25 + E5", "dense_minilm": "MiniLM, dense", "bm25_td_ce": "BM25 t+d + cross-enc.",
             "bm25_td_text": "BM25 t+d + text date", "bm25_prior": r"BM25 + prior$^\ast$",
             "bm25_minilm_prior": "BM25 + MiniLM + prior", "bm25_e5_prior": "BM25 + E5 + prior",
             "bm25_window": r"BM25 in window$^\ast$"}
    runs = (judged or {}).get("runs", {})
    two = all(r in runs for r in order)
    height = 0.15 * len(order) + 0.4
    if two:
        fig, (ax, bx) = plt.subplots(1, 2, figsize=(4.8, height), sharey=True,
                                     gridspec_kw={"width_ratios": [1.25, 1], "wspace": 0.12})
    else:
        fig, ax = plt.subplots(figsize=(4.8, height))
    import random
    rng = random.Random(3)

    def strip(axis, i, vals):
        # values repeat (tenths, or the same grades), so they are spread vertically
        axis.scatter(vals, [i + rng.uniform(-0.2, 0.2) for _ in vals], s=6, color=BLUE, alpha=0.55, linewidths=0)
        mean = sum(vals) / len(vals)
        axis.plot([mean, mean], [i - 0.32, i + 0.32], color=INK, linewidth=1.6)
        return mean

    for i, r in enumerate(order):
        strip(ax, i, [100 * v for v in d[r].values()])
    ax.set_yticks(range(len(order)))
    ax.set_yticklabels([names[r] for r in order])
    ax.invert_yaxis()
    ax.set_xlim(-3, 103)
    ax.set_xlabel(r"(a) top 10 inside the event window (\%)")
    style(ax, grid="x")
    if two:
        for i, r in enumerate(order):
            mean = strip(bx, i, runs[r]["per_topic_ndcg10"])
            bx.text(1.02, i, f"{mean:.2f}", va="center", ha="left", fontsize=6, color=INK,
                    transform=bx.get_yaxis_transform())
        bx.set_xlim(-0.03, 1.03)
        # short labels, so that (b)'s 0 does not run into (a)'s 100
        bx.set_xticks([0, 0.25, 0.5, 0.75, 1])
        bx.set_xticklabels(["0", "", "0.5", "", "1"])
        bx.set_xlabel("(b) nDCG@10 per topic")
        bx.tick_params(axis="y", length=0)
        style(bx, grid="x")
    fig.savefig(os.path.join(FIG, "fig_ambiguity.pdf"), bbox_inches="tight", pad_inches=0.02)


def fig_confusion(dating, wire=None, transformer=None):
    """(a) Per-year exact accuracy on masked text of fine-tuned ModernBERT (the
    strongest model, when e13_transformer.py has run) and of the TF-IDF
    classifier, against the outlet prior, which reads no text, the years in
    which one outlet supplies more than half of the test stories shaded: there
    the prior is right as often as a classifier, the confound reported apart.
    (b), with the wire-attribution results: true against predicted source for
    ModernBERT (else the TF-IDF classifier) on masked text, rows normalised,
    cells of 10% or more labelled, since seven classes leave room to read the
    numbers. The legend sits below panel (a), clear of the data."""
    import numpy as np
    from matplotlib.patches import Patch
    pred = dating["predictions"]
    gold, p, outlets = pred["gold"], pred.get("tfidf_lr_masked"), pred["outlet"]
    if not p:
        return
    tr = (transformer or {}).get("dating_modernbert_base", {}).get("predictions")
    tr = [int(y) for y in tr] if tr and len(tr) == len(gold) else None
    wtr = (transformer or {}).get("wire_modernbert_base", {}).get("predictions")
    train = os.path.join(ROOT, "data", "ecir", "tasks", "dating", "train.jsonl")
    by_outlet = collections.defaultdict(collections.Counter)
    for line in open(train):
        r = json.loads(line)
        by_outlet[r["outlet"]][r["year"]] += 1
    median = sorted(y for c in by_outlet.values() for y in c.elements())
    median = median[len(median) // 2]
    prior = [by_outlet[o].most_common(1)[0][0] if by_outlet.get(o) else median for o in outlets]
    years = sorted(set(gold))
    acc_lr = [np.mean([q == g for g, q in zip(gold, p) if g == y]) * 100 for y in years]
    acc_tr = [np.mean([q == g for g, q in zip(gold, tr) if g == y]) * 100 for y in years] if tr else None
    acc_pr = [np.mean([q == g for g, q in zip(gold, prior) if g == y]) * 100 for y in years]
    dominated = {int(y) for y in (dating["results"].get("mixed_years") or {}).get("years_left_out", {})}
    if wire and wire.get("predictions", {}).get("tfidf_lr_masked"):
        fig, (b, c) = plt.subplots(1, 2, figsize=(4.8, 1.6), gridspec_kw={"width_ratios": [1.45, 1], "wspace": 0.42})
    else:
        fig, b = plt.subplots(figsize=(3.0, 1.75))
        c = None
    for y in dominated:
        b.axvspan(y - 0.5, y + 0.5, color=GRID, linewidth=0, zorder=0)
    if acc_tr:
        b.plot(years, acc_tr, color=BLUE, linewidth=1.3, label="ModernBERT", zorder=3)
        b.plot(years, acc_lr, color=BLUE, linewidth=1.0, linestyle=(0, (2, 1.2)), label="TF-IDF", zorder=2)
    else:
        b.plot(years, acc_lr, color=BLUE, linewidth=1.3, label="TF-IDF", zorder=2)
    b.plot(years, acc_pr, color=ORANGE, linewidth=1.3, label="outlet prior", zorder=2)
    b.set_ylim(0, 100)
    b.set_xlim(years[0] - 0.5, years[-1] + 0.5)
    b.set_yticks([0, 20, 40, 60, 80, 100])
    b.set_ylabel(r"exact year (\%)")
    b.set_title("(a) Dating by true year, masked", loc="left", color=INK)
    handles = b.get_legend_handles_labels()[0] + [Patch(color=GRID, label=r"one outlet $>$ half")]
    b.legend(handles=handles, frameon=False, loc="upper center", bbox_to_anchor=(0.46, -0.17), ncol=2,
             handlelength=1.4, columnspacing=1.0, borderaxespad=0.0, labelspacing=0.25, fontsize=6.0)
    style(b)
    if c is not None:
        classes = wire["classes"]
        wg = wire["predictions"]["gold"]
        wp = wtr if wtr and len(wtr) == len(wg) else wire["predictions"]["tfidf_lr_masked"]
        ci = {k: i for i, k in enumerate(classes)}
        w = np.zeros((len(classes), len(classes)))
        for g, q in zip(wg, wp):
            w[ci[g], ci[q]] += 1
        w = w / np.maximum(w.sum(axis=1, keepdims=True), 1)
        c.imshow(w, cmap="Blues", vmin=0, vmax=1, origin="upper")
        for i in range(len(classes)):
            for j in range(len(classes)):
                if w[i, j] >= 0.1:
                    c.text(j, i, f"{100 * w[i, j]:.0f}", ha="center", va="center", fontsize=5.2,
                           color="white" if w[i, j] >= 0.45 else INK)
        names = [k if k != "staff" else "Staff" for k in classes]
        c.set_xticks(range(len(classes)))
        c.set_xticklabels(names, rotation=90, fontsize=6)
        c.set_yticks(range(len(classes)))
        c.set_yticklabels(names, fontsize=6)
        c.tick_params(length=0)
        c.set_xlabel("predicted source")
        c.set_title("(b) Wire attribution, masked", loc="left", color=INK)
        for side in ("top", "right", "left", "bottom"):
            c.spines[side].set_visible(False)
    fig.savefig(os.path.join(FIG, "fig_confusion.pdf"), bbox_inches="tight", pad_inches=0.02)


def main():
    conn = sqlite3.connect(f"file:{os.path.abspath(DB)}?mode=ro", uri=True)
    data = {"dates": dates_data(conn), "drift": drift_data(conn)}
    if os.path.isdir(os.path.join(TASK, "runs")):
        data["ambiguity"] = ambiguity_data()
    json.dump(data, open(DATA, "w"), indent=1)
    fig_dates(data["dates"])
    fig_drift(data["drift"])
    if "ambiguity" in data:
        jpath = os.path.join(HERE, "..", "data", "ecir_judged.json")
        fig_ambiguity(data["ambiguity"], json.load(open(jpath)) if os.path.exists(jpath) else None)
        for r, v in data["ambiguity"].items():
            print(f"  {r:20s} mean in-window share of top 10: {100 * sum(v.values()) / len(v):.1f}%")
    dpath = os.path.join(HERE, "..", "data", "ecir_dating.json")
    if os.path.exists(dpath):
        dating = json.load(open(dpath))
        if "predictions" in dating:
            wpath = os.path.join(HERE, "..", "data", "ecir_wire.json")
            tpath = os.path.join(HERE, "..", "data", "ecir_transformer.json")
            fig_confusion(dating, json.load(open(wpath)) if os.path.exists(wpath) else None,
                          json.load(open(tpath)) if os.path.exists(tpath) else None)
            print("wrote fig_confusion")
    print("wrote fig_dates, fig_drift" + (", fig_ambiguity" if "ambiguity" in data else ""))


if __name__ == "__main__":
    main()
