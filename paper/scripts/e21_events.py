"""Events across three decades: how the press remembers an event, which earlier
events it reaches for when a similar one happens, and how the response changes.

Read from the release itself (data/release/ecir/indb.sqlite): its stories, their
dates and its full-text index. Only current English stories with a full date
(of any recorded precision) count. Each event is named by a pattern, declared below, that the story's
title or body must match; the full-text index proposes candidates and the pattern
decides, on the text as released. A pattern counts only from its event's month
on, so an earlier sense of a place name (Kargil, Pulwama, Galwan) does not.

  memory     for each event, the stories a year that mention it, per 10,000
             stories of that year (the collection's density varies by year, so
             counts are shares), and the share of later mentions that fall in
             the event's own month (anniversaries)
  analogy    for a later event of a family, the share of its first 15 days'
             coverage that names each earlier event of the family, by the name
             alone (NAMES), with a Wilson interval
  response   log-odds with an informative Dirichlet prior (Monroe et al. 2008)
             between the judged stories of a family's early and late events,
             PER_TOPIC a topic. Written to the JSON but not reported in the
             paper: the sixteenth review showed its words follow the choice of
             topics (a late topic is itself a strike) rather than the era.

  story      the same questions asked of the stories that no event chose: those
             this release's collectors gathered by outlet and year, as the
             profile counts them (e01: collect_era, collect_live, and the pages
             reparse_tribune inserted; not the earlier crawl's Tribune rows it
             re-parsed in place), so that the earlier crawls' event windows,
             collected on purpose, cannot drive the counts. Rates are per outlet
             and year (outlet-years with at least MIN_CELL such stories),
             averaged over the outlets of a year. For each event: its curve by
             years since it; its afterlife, the median rate over the nine years
             after its peak year (its own year, or the next for an event from
             October on) against that year's rate; the share of its later
             mentions, in the same outlet-years, that fall in its own month,
             against the share of the base's stories in that month in those
             years (anniversaries); and, for an earlier event of a family, its
             rate in a later one's year against the two years before, with its
             mentions that year split by whether they come before the later
             event began and whether they name it (echo).

Writes paper/data/ecir_events.json (e02_ecir_macros.py makes macros of it) and
paper/latex/ecir/fig_events.pdf.

Usage: python3 e21_events.py
"""

import collections
import datetime
import json
import math
import os
import re
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
DB = os.path.join(ROOT, "data", "release", "ecir", "indb.sqlite")
OUT = os.path.join(HERE, "..", "data", "ecir_events.json")
FIG = os.path.join(HERE, "..", "latex", "ecir", "fig_events.pdf")
STORY = ("s.is_complete = 1 AND s.duplicate_of IS NULL AND s.language = 'en' "
         "AND s.published_date GLOB '[12][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]*' "
         "AND s.text_withheld IS NULL")
# every current English story with a full date counts, whatever its recorded
# precision: a year's rate needs only the year, and the earlier crawls' and URL
# dates, whose precision is not recorded, are full dates

# key: (label, family, first day, FTS5 query proposing candidates, pattern deciding)
EVENTS = {
    "pokhran": ("Pokhran tests", "security", "1998-05-11", '"Pokhran"', r"\bPokhran\b"),
    "kargil": ("Kargil war", "security", "1999-05-03", '"Kargil"',
               r"\bKargil (war|conflict|Vijay Diwas|victory|intrusions?|heroes?|martyrs?)\b|\bOperation Vijay\b"),
    "cyclone99": ("Odisha cyclone", "disaster", "1999-10-29", '"super cyclone"', r"\bsuper[- ]cyclone\b"),
    "bhuj": ("Gujarat earthquake", "disaster", "2001-01-26", '"earthquake" OR "quake"',
             r"\b(Bhuj|Gujarat|Kutch|Kachchh)\b[^.]{0,40}\b(earthquake|quake)\b|\b(earthquake|quake)\b[^.]{0,40}\b(Bhuj|Gujarat|Kutch|Kachchh)\b"),
    "parliament": ("Parliament attack", "attack", "2001-12-13", '"Parliament attack" OR "attack on Parliament"',
                   r"\bParliament attack\b|\battack on (the )?Parliament\b"),
    "godhra": ("Gujarat riots", "conflict", "2002-02-27", '"Godhra" OR "Gujarat riots"',
               r"\bGodhra\b|\b(2002 )?Gujarat riots\b"),
    "tsunami": ("Ocean tsunami", "disaster", "2004-12-26", '"tsunami"', r"\btsunami\b"),
    "mumbai2611": ("26/11 attacks", "attack", "2008-11-26", '"26 11" OR "Mumbai attacks" OR "Mumbai terror"',
                   r"\b26/11\b|\bMumbai (terror )?attacks\b|\bNovember 2008 (Mumbai|terror)"),
    "nirbhaya": ("Delhi gang rape", "society", "2012-12-16", '"Nirbhaya"', r"\bNirbhaya\b"),
    "kedarnath": ("Uttarakhand floods", "disaster", "2013-06-16", '"Kedarnath" OR "Uttarakhand"',
                  r"\b(Kedarnath|Uttarakhand) (floods?|tragedy|disaster|deluge|calamity)\b|\b2013 (Kedarnath|Uttarakhand)\b"),
    "nepal": ("Nepal earthquake", "disaster", "2015-04-25", '"Nepal"',
              r"\bNepal\b[^.]{0,40}\b(earthquake|quake)\b|\b(earthquake|quake)\b[^.]{0,40}\bNepal\b"),
    "demonetisation": ("Demonetisation", "economy", "2016-11-08", '"demonetisation" OR "demonetization" OR "notebandi"',
                       r"\bdemoneti[sz]ation\b|\bnotebandi\b|\bnote ?ban\b"),
    "kerala": ("Kerala floods", "disaster", "2018-08-08", '"Kerala"',
               r"\bKerala (floods?|deluge|flood disaster)\b|\b2018 (Kerala )?floods\b|\bfloods? in Kerala\b"),
    "pulwama": ("Pulwama attack", "attack", "2019-02-14", '"Pulwama"', r"\bPulwama (terror )?(attack|strike|bombing|blast)\b"),
    "balakot": ("Balakot strike", "attack", "2019-02-26", '"Balakot"', r"\bBalakot\b"),
    "galwan": ("Galwan clash", "security", "2020-06-15", '"Galwan"', r"\bGalwan\b"),
    "sindoor": ("Operation Sindoor", "attack", "2025-05-07", '"Sindoor"', r"\bOperation Sindoor\b"),
}
# how a later event's coverage names an earlier one (analogy): by the name alone,
# the same way for each, since a pattern that needs a following noun ("Pulwama
# attack") misses "after Pulwama" and makes the shares incomparable. Uri is left
# out: Operation Sindoor's coverage names Uri the town, shelled in May 2025.
# An event with no single name (the Gujarat earthquake: "Bhuj", "Kutch quake")
# keeps its full pattern from EVENTS.
NAMES = {"balakot": r"\bBalakot\b", "pulwama": r"\bPulwama\b", "mumbai2611": r"\b26/11\b",
         "kargil": r"\bKargil\b", "parliament": r"\bParliament attack\b|\battack on (the )?Parliament\b",
         "pokhran": r"\bPokhran\b", "cyclone99": r"\bsuper[- ]cyclone\b",
         "tsunami": r"\btsunami\b", "kedarnath": r"\bKedarnath\b"}
# the earlier events a later one is compared with (analogy), within a family
ANALOGY = {
    "mumbai2611": ["parliament", "kargil"],
    "pulwama": ["parliament", "mumbai2611", "kargil"],
    "sindoor": ["parliament", "mumbai2611", "pulwama", "balakot", "kargil"],
    "tsunami": ["cyclone99", "bhuj"],
    "nepal": ["bhuj", "tsunami"],
    "kerala": ["kedarnath", "tsunami"],
    "galwan": ["kargil", "pokhran"],
}
# a family's early and late events, as retrieval topics (their judged stories)
PERIODS = {
    "disaster": (["T04", "T07", "T14", "T15"], ["T31", "T35", "T41"]),
    "attack": (["T08", "T18", "T22"], ["T43", "T55"]),
}
JUDGMENTS = os.path.join(ROOT, "data", "release", "ecir", "tasks", "retrieval", "judgments", "claude-haiku-5-5.jsonl")
TOPICS = os.path.join(HERE, "..", "data", "ecir_topics.json")
PER_TOPIC, SEED = 30, 21
# stories no event chose: this release's collectors, by outlet and year
BLIND = ("collect_era/", "collect_live/", "reparse_tribune/")
MIN_CELL = 300
# the events whose afterlife the figure draws
# (the 2004 tsunami is left out of the story: "tsunami" also names later ones)
# (the 2012 Delhi gang rape is left out too: "Nirbhaya", the name its pattern
# looks for, came into use only after the first weeks of coverage)
CURVES = ("parliament", "godhra", "mumbai2611", "bhuj", "demonetisation", "galwan")
# the anniversary panel: events with at least this many later mentions, less
# the tsunami (its pattern names later tsunamis too) and the Kargil war, marked
# on 26 July (Kargil Vijay Diwas), the month it ended, not the month it began
ANNIV_MIN = 100
ANNIV_SKIP = ("tsunami", "kargil", "nirbhaya")   # Nirbhaya: also the name of later schemes
WINDOW_ANALOGY = 14
TOKEN = re.compile(r"[a-z][a-z'-]+")
STOP = set("""a about above after again against all also am an and any are as at be because been before being
below between both but by can could did do does doing down during each few for from further had has have having he
her here hers herself him himself his how i if in into is it its itself just me more most my myself no nor not now
of off on once only or other our ours ourselves out over own same she should so some such than that the their theirs
them themselves then there these they this those through to too under until up very was we were what when where
which while who whom why will with would you your yours yourself yourselves said says say one two three four five
six seven eight nine ten first last new also year years day days time like many much may might must per mr ms
told according including since however even well still back around another every made make get got us its it's
""".split())


def day(s):
    return datetime.date.fromisoformat(s[:10])


def collect(conn):
    """Every current English, day-dated story matching an event's pattern, from its
    event's month on: {event: [(article_id, date, title, body)]}; and stories a year."""
    per_year = collections.Counter(int(y) for (y,) in conn.execute(
        f"SELECT substr(s.published_date, 1, 4) FROM stories s WHERE {STORY}"))
    hits = {}
    for key, (_, _, start, fts, pat) in EVENTS.items():
        rx = re.compile(pat, re.I)
        month = start[:7] + "-01"
        rows = conn.execute(
            f"""SELECT s.article_id, substr(s.published_date, 1, 10), s.title, s.body_text
                FROM articles_fts f JOIN stories s ON s.article_id = f.rowid
                WHERE articles_fts MATCH ? AND {STORY} AND s.published_date >= ?""", (fts, month)).fetchall()
        hits[key] = [r for r in rows if rx.search(f"{r[2] or ''}\n{r[3] or ''}")]
    return per_year, hits


def memory(per_year, hits):
    out = {}
    for key, rows in hits.items():
        start = day(EVENTS[key][2])
        by_year = collections.Counter(day(d).year for _, d, _, _ in rows)
        later = [day(d) for _, d, _, _ in rows if day(d).year > start.year]
        out[key] = {
            "label": EVENTS[key][0], "family": EVENTS[key][1], "start": EVENTS[key][2], "stories": len(rows),
            "per10k": {y: round(1e4 * by_year[y] / per_year[y], 2) for y in sorted(per_year) if y >= start.year},
            "years_mentioned_after": sum(1 for y in by_year if y > start.year),
            "anniversary_month_pct": round(100 * sum(d.month == start.month for d in later) / len(later), 1) if later else None,
        }
    return out


def blind_base(conn):
    """{article_id: (outlet_id, year)} for the stories this release's collectors
    gathered, and their counts per (outlet, year)."""
    # e01's definition of this release's stories: the Tribune re-parse counts
    # only the pages it inserted, not the earlier crawl's rows it re-parsed
    ids = {r[0] for r in conn.execute("""SELECT DISTINCT article_id FROM provenance
        WHERE parser_version LIKE 'collect_era/%' OR parser_version LIKE 'collect_live/%'
           OR (parser_version LIKE 'reparse_tribune/%' AND json_extract(notes, '$.inserted'))""")}
    base = {}
    months = collections.Counter()
    for aid, oid, d in conn.execute(f"SELECT s.article_id, s.outlet_id, substr(s.published_date, 1, 10) "
                                    f"FROM stories s WHERE {STORY}"):
        if aid in ids:
            base[aid] = (oid, int(d[:4]))
            months[(oid, int(d[:4]), int(d[5:7]))] += 1
    cells = collections.Counter(base.values())
    return base, cells, months


def blind_rates(rows, base, cells, years):
    """Mean over a year's outlets (cells of at least MIN_CELL blind stories) of
    an event's mentions per 10,000 of the outlet's stories: {year: (rate, outlets, mentions)}."""
    hits = collections.Counter(base[r[0]] for r in rows if r[0] in base)
    out = {}
    for y in years:
        outs = [o for (o, yy), n in cells.items() if yy == y and n >= MIN_CELL]
        if not outs:
            continue
        rates = [1e4 * hits[(o, y)] / cells[(o, y)] for o in outs]
        out[y] = (round(sum(rates) / len(rates), 2), len(outs), sum(hits[(o, y)] for o in outs))
    return out


def story(conn, hits):
    """The event-blind afterlife, anniversaries and echoes (see the docstring)."""
    base, cells, months = blind_base(conn)
    years = sorted({y for _, y in cells})
    good = {c for c, n in cells.items() if n >= MIN_CELL}      # the outlet-years the rates use
    out = {"base_stories": len(base), "min_cell": MIN_CELL,
           "base_years": [min(y for _, y in good), max(y for _, y in good)],
           "outlets_per_year": {y: sum(1 for o, yy in good if yy == y) for y in sorted({y for _, y in good})},
           "events": {}, "echoes": []}
    rates = {}
    for key, rows in hits.items():
        start = day(EVENTS[key][2])
        r = blind_rates(rows, base, cells, [y for y in years if y >= start.year])
        rates[key] = r
        ev = {"label": EVENTS[key][0], "start": EVENTS[key][2],
              "by_years_since": {y - start.year: v[0] for y, v in r.items()},
              "mentions": sum(v[2] for v in r.values())}
        # anniversaries: later mentions in the outlet-years the rates use, against
        # the base's own share of stories in the event's month in those years
        later = [day(d) for aid, d, _, _ in rows
                 if aid in base and base[aid] in good and day(d).year > start.year]
        ev["later_mentions"] = len(later)
        if later:
            k = sum(d.month == start.month for d in later)
            ev["anniversary_pct"] = round(100 * k / len(later), 1)
            ev["anniversary_ci"] = [round(100 * x, 1) for x in wilson(k, len(later))]
            tot = sum(n for (o, y, m), n in months.items() if (o, y) in good and y > start.year)
            inm = sum(n for (o, y, m), n in months.items() if (o, y) in good and y > start.year and m == start.month)
            ev["anniversary_null_pct"] = round(100 * inm / tot, 1) if tot else None
        # afterlife: the peak year's rate against the median of the nine years after it
        peak_year = start.year + 1 if start.month >= 10 else start.year
        after = sorted(v[0] for y, v in r.items() if peak_year < y <= peak_year + 9)
        if peak_year in r and after:
            ev["peak_year"], ev["peak_rate"] = peak_year, r[peak_year][0]
            ev["after_years"], ev["after_median"] = len(after), after[len(after) // 2]
            ev["after_share_pct"] = round(100 * ev["after_median"] / r[peak_year][0], 1) if r[peak_year][0] else None
        out["events"][key] = ev
    for later_key, earlier in ANALOGY.items():
        lstart = day(EVENTS[later_key][2])
        ly = lstart.year
        lrx = re.compile(NAMES.get(later_key, EVENTS[later_key][4]), re.I)
        for e in earlier:
            r = rates.get(e, {})
            if ly not in r or not all(y in r for y in (ly - 1, ly - 2)):
                continue
            before = (r[ly - 1][0] + r[ly - 2][0]) / 2
            # the same outlet-years as the rates
            same = [h for h in hits[e] if h[0] in base and base[h[0]] in good and day(h[1]).year == ly]
            prior = [h for h in same if day(h[1]) < lstart]
            both = sum(1 for h in same if lrx.search(f"{h[2] or ''}\n{h[3] or ''}"))
            out["echoes"].append({"earlier": e, "later": later_key, "year": ly, "rate": r[ly][0],
                                  "before": round(before, 2), "ratio": round(r[ly][0] / before, 1) if before else None,
                                  "mentions": len(same), "before_later_began": len(prior), "naming_later": both,
                                  "naming_later_pct": round(100 * both / len(same), 1) if same else None})
    return out


def window(rows, start, days):
    s = day(start)
    return [r for r in rows if 0 <= (day(r[1]) - s).days <= days]


def wilson(k, n, z=1.96):
    if not n:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def analogy(conn, hits):
    """For each later event: of its first 15 days' coverage, the share naming each
    earlier event by name (NAMES), with a Wilson interval."""
    out = {}
    for later, earlier in ANALOGY.items():
        cov = window(hits[later], EVENTS[later][2], WINDOW_ANALOGY)
        out[later] = {"coverage": len(cov), "earlier": {}}
        for e in earlier:
            rx = re.compile(NAMES.get(e, EVENTS[e][4]), re.I)
            n = sum(1 for r in cov if rx.search(f"{r[2] or ''}\n{r[3] or ''}"))
            lo_ci, hi_ci = wilson(n, len(cov))
            out[later]["earlier"][e] = {"stories": n, "pct": round(100 * n / len(cov), 1) if cov else None,
                                        "pct_ci": [round(100 * lo_ci, 1), round(100 * hi_ci, 1)],
                                        "pattern": NAMES.get(e, EVENTS[e][4])}
    return out


def counts(rows):
    c = collections.Counter()
    for _, _, t, b in rows:
        toks = [w for w in TOKEN.findall(f"{t or ''} {b or ''}".lower()) if w not in STOP and len(w) > 2]
        c.update(toks)
        c.update(f"{a} {b_}" for a, b_ in zip(toks, toks[1:]))
    return c


def log_odds(c1, c2, prior, alpha0=1000.0, top=8, min_count=10):
    """Monroe, Colaresi and Quinn (2008): log-odds ratio with an informative Dirichlet
    prior from both periods' counts, z-scored; the words most distinctive of each side."""
    n1, n2, np_ = sum(c1.values()), sum(c2.values()), sum(prior.values())
    z = {}
    for w, p in prior.items():
        if c1[w] + c2[w] < min_count:
            continue
        a = alpha0 * p / np_
        d = (math.log((c1[w] + a) / (n1 + alpha0 - c1[w] - a)) - math.log((c2[w] + a) / (n2 + alpha0 - c2[w] - a)))
        z[w] = d / math.sqrt(1 / (c1[w] + a) + 1 / (c2[w] + a))
    ranked = sorted(z.items(), key=lambda kv: kv[1])
    return ([(w, round(v, 1)) for w, v in ranked[::-1][:top]], [(w, round(-v, 1)) for w, v in ranked[:top]])


def response(conn):
    """The words that set a family's late events' coverage apart from its early ones'."""
    import random
    rng = random.Random(SEED)
    rel = collections.defaultdict(list)
    for line in open(JUDGMENTS):
        r = json.loads(line)
        if r["grade"] == 2:
            rel[r["topic"]].append(int(r["article_id"]))
    years = {t["id"]: t["year"] for t in json.load(open(TOPICS))}
    out = {}
    for fam, (early, late) in PERIODS.items():
        rows = {}
        for t in early + late:
            ids = sorted(rel[t])
            ids = rng.sample(ids, PER_TOPIC) if len(ids) > PER_TOPIC else ids
            q = ",".join(map(str, ids))
            rows[t] = conn.execute(f"""SELECT s.article_id, s.published_date, s.title, s.body_text FROM stories s
                                       WHERE s.article_id IN ({q}) AND s.text_withheld IS NULL""").fetchall()
        c1 = counts([r for t in early for r in rows[t]])
        c2 = counts([r for t in late for r in rows[t]])
        late_top, early_top = log_odds(c2, c1, c1 + c2)
        out[fam] = {"early": {t: [years[t], len(rows[t])] for t in early},
                    "late": {t: [years[t], len(rows[t])] for t in late},
                    "early_words": early_top, "late_words": late_top}
    return out


def figure_story(st):
    """(a) the event-blind afterlife of a few events by years since; (b) the share
    of each event's later mentions in its own month, against 1 in 12."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 7, "font.family": "serif"})
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.0, 2.55), gridspec_kw={"width_ratios": [1.5, 1]})
    # one fixed hue per event, in CURVES order
    colors = ["#1b6ca8", "#d1495b", "#2f8f4e", "#8e5ea2", "#e08e0b", "#1f9eb3", "#6c6c6c"]
    for c, key in zip(colors, CURVES):
        ev = st["events"].get(key)
        if not ev:
            continue
        pts = sorted((int(k), v) for k, v in ev["by_years_since"].items())
        # a year with no mention is a gap on the log axis, not a point at zero
        xs = [x for x, _ in pts]
        ys = [v if v > 0 else float("nan") for _, v in pts]
        a.plot(xs, ys, color=c, lw=1.3, marker="o", ms=2.0, label=f'{ev["label"]} ({ev["start"][:4]})')
    a.set_yscale("log")
    a.set_xlabel("Years since the event")
    a.set_ylabel("Stories naming it per 10,000")
    a.set_title("(a) Afterlife, in stories no event chose", fontsize=7)
    a.grid(axis="y", color="#e2e2e2", lw=0.5)
    a.legend(fontsize=5.5, frameon=False, ncol=3, loc="upper center", bbox_to_anchor=(0.5, -0.2))
    evs = sorted((e for k, e in st["events"].items() if e.get("anniversary_pct") is not None
                  and e["later_mentions"] >= ANNIV_MIN and k not in ANNIV_SKIP), key=lambda e: e["anniversary_pct"])
    ys = range(len(evs))
    pct = [e["anniversary_pct"] for e in evs]
    lo = [e["anniversary_pct"] - e["anniversary_ci"][0] for e in evs]
    hi = [e["anniversary_ci"][1] - e["anniversary_pct"] for e in evs]
    b.barh(ys, pct, color="#1b6ca8", height=0.55, xerr=[lo, hi], error_kw={"lw": 0.7, "capsize": 1.5})
    # chance: the base's own share of stories in the event's month
    b.scatter([e["anniversary_null_pct"] for e in evs], list(ys), marker="|", s=90, color="#d1495b", zorder=3,
              label="chance (stories in that month)")
    b.set_ylim(-0.6, len(evs) + 0.6)
    b.legend(fontsize=5.5, frameon=False, loc="upper right")
    b.set_yticks(list(ys), [f'{e["label"]} (n={e["later_mentions"]})' for e in evs], fontsize=5.5)
    b.set_xlabel("% of later mentions in its month")
    b.set_title("(b) Anniversaries", fontsize=7)
    fig.tight_layout(pad=0.3)
    fig.savefig(FIG, bbox_inches="tight", pad_inches=0.02)


def figure(mem):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LogNorm
    plt.rcParams.update({"font.size": 7, "font.family": "serif"})
    keys = sorted(mem, key=lambda k: mem[k]["start"])
    years = list(range(1997, 2027))
    grid = [[mem[k]["per10k"].get(y, float("nan")) or float("nan") for y in years] for k in keys]
    fig, ax = plt.subplots(figsize=(7.0, 2.0))
    im = ax.imshow(grid, aspect="auto", cmap="Blues", norm=LogNorm(vmin=0.3, vmax=300), interpolation="nearest")
    ax.set_yticks(range(len(keys)), [f'{mem[k]["label"]} ({mem[k]["start"][:4]})' for k in keys], fontsize=6)
    ax.set_xticks(range(0, len(years), 3), [str(y) for y in years[::3]])
    for i, k in enumerate(keys):
        ax.plot(years.index(int(mem[k]["start"][:4])), i, marker="|", color="#b2182b", ms=6, mew=1.2)
    ax.tick_params(axis="x", labelsize=6)
    cb = fig.colorbar(im, ax=ax, fraction=0.02, pad=0.01)
    cb.ax.tick_params(labelsize=6)
    cb.set_label("stories per 10,000", fontsize=6)
    fig.tight_layout(pad=0.2)
    fig.savefig(FIG)


def main():
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    per_year, hits = collect(conn)
    mem = memory(per_year, hits)
    out = {"source": os.path.relpath(DB, ROOT), "windows": {"analogy": WINDOW_ANALOGY}, "per_topic": PER_TOPIC,
           "patterns": {k: v[4] for k, v in EVENTS.items()}, "memory": mem, "analogy": analogy(conn, hits),
           "response": response(conn), "story": story(conn, hits)}
    json.dump(out, open(OUT, "w"), indent=1)
    figure_story(out["story"])
    for k, v in mem.items():
        print(f"{v['label']:20s} {v['stories']:6d} stories, {v['years_mentioned_after']:2d} later years, "
              f"anniversary {v['anniversary_month_pct']}%")
    for fam, v in out["response"].items():
        print(fam, "early:", v["early_words"], "\n   late:", v["late_words"])


if __name__ == "__main__":
    main()
