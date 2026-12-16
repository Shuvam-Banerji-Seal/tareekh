"""What the 43 dated events are for: comparing outlets on the same story.

The rest of the corpus cannot be used to compare newsrooms, because four
mastheads supply 64% of it and each one's volume swings by an order of magnitude
between years. The topic layer can: every tracked event was collected
round-robin across outlets inside the window in which it was actually in the
news, so an outlet's share of an event's coverage is meaningful even though its
share of the corpus is not.

Two measures per (outlet, topic):

  lift  =  (outlet's share of this event's stories) / (outlet's share of all
           stories published in the same window). Above 1 means the outlet gave
           the event more of its attention than its size predicts.

  depth =  median words per story on the event, against the outlet's own median.
           Framing shows up as much in how much room a story gets as in whether
           it is covered at all.

Concentration per event is reported as the Herfindahl index over outlet shares,
so an event carried by one newsroom is visibly different from one carried by
twenty.

Writes data/events.json.
"""

import collections
import json
import math
import os
import sqlite3
import statistics

DB = os.environ.get("NEWS_DB", "../../data/news.db")
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "data")
STORY = "a.is_complete = 1 AND a.duplicate_of IS NULL"
MIN_TOPIC_STORIES = 80
MIN_OUTLET_ON_TOPIC = 10


def main():
    conn = sqlite3.connect(DB)
    res = {}

    topics = {}
    for tid, name, cat, start, end in conn.execute(
            "SELECT topic_id, name, category, start_date, end_date FROM topics"):
        topics[tid] = {"topic_id": tid, "name": name, "category": cat,
                       "start": start, "end": end}

    # stories on each topic, by outlet, with lengths
    rows = conn.execute(f"""
        SELECT at.topic_id, o.slug, a.word_count, a.published_date
        FROM article_topics at JOIN articles a USING(article_id)
        JOIN outlets o USING(outlet_id)
        WHERE {STORY}""").fetchall()

    per_topic = collections.defaultdict(lambda: collections.Counter())
    lens = collections.defaultdict(list)
    for tid, slug, wc, _ in rows:
        per_topic[tid][slug] += 1
        if wc:
            lens[(tid, slug)].append(wc)

    # each outlet's share of everything published inside each topic's window
    window_totals = {}
    for tid, t in topics.items():
        if not t["start"] or not t["end"]:
            continue
        c = collections.Counter(dict(conn.execute(f"""
            SELECT o.slug, COUNT(*) FROM articles a JOIN outlets o USING(outlet_id)
            WHERE {STORY} AND a.published_date >= ? AND a.published_date <= ?
            GROUP BY o.slug""", (t["start"], t["end"] + "z"))))
        window_totals[tid] = c

    outlet_median_len = {}
    for slug, med in conn.execute(f"""
            SELECT o.slug, a.word_count FROM articles a JOIN outlets o USING(outlet_id)
            WHERE {STORY} AND a.word_count > 0"""):
        outlet_median_len.setdefault(slug, []).append(med)
    outlet_median_len = {k: statistics.median(v) for k, v in outlet_median_len.items() if len(v) >= 50}

    out_topics = []
    for tid, t in topics.items():
        counts = per_topic.get(tid, collections.Counter())
        total = sum(counts.values())
        if total == 0:
            continue
        shares = [n / total for n in counts.values()]
        hhi = round(sum(s * s for s in shares), 3)
        wc_all = [w for (ti, _), v in lens.items() if ti == tid for w in v]
        rec = dict(t)
        rec.update({
            "stories": total,
            "outlets": len(counts),
            "hhi": hhi,
            "effective_outlets": round(1 / hhi, 1) if hhi else None,
            "median_words": int(statistics.median(wc_all)) if wc_all else None,
            "top_outlets": counts.most_common(5),
        })
        # lift per outlet
        wt = window_totals.get(tid, collections.Counter())
        wt_total = sum(wt.values())
        lifts = []
        if wt_total:
            for slug, n in counts.items():
                if n < MIN_OUTLET_ON_TOPIC or not wt.get(slug):
                    continue
                lift = (n / total) / (wt[slug] / wt_total)
                d = None
                if (tid, slug) in lens and outlet_median_len.get(slug):
                    d = round(statistics.median(lens[(tid, slug)]) / outlet_median_len[slug], 2)
                lifts.append({"outlet": slug, "stories": n, "lift": round(lift, 2), "depth": d})
            lifts.sort(key=lambda d: -d["lift"])
        rec["outlet_lift"] = lifts
        out_topics.append(rec)

    out_topics.sort(key=lambda d: -d["stories"])
    res["topics"] = out_topics

    big = [t for t in out_topics if t["stories"] >= MIN_TOPIC_STORIES]
    res["summary"] = {
        "topics_total": len(out_topics),
        "topics_with_min_stories": len(big),
        "min_topic_stories": MIN_TOPIC_STORIES,
        "median_outlets_per_topic": statistics.median([t["outlets"] for t in big]),
        "median_effective_outlets": round(statistics.median([t["effective_outlets"] for t in big]), 1),
    }

    # category-level: is an event type carried broadly or by a handful of outlets?
    by_cat = collections.defaultdict(list)
    for t in big:
        by_cat[t["category"]].append(t)
    res["by_category"] = {
        c: {"topics": len(v), "stories": sum(t["stories"] for t in v),
            "median_outlets": statistics.median([t["outlets"] for t in v]),
            "median_effective_outlets": round(statistics.median([t["effective_outlets"] for t in v]), 1),
            "median_words": int(statistics.median([t["median_words"] for t in v if t["median_words"]]))}
        for c, v in sorted(by_cat.items())
    }

    # Which outlets systematically over-cover which kind of event?
    cat_lift = collections.defaultdict(lambda: collections.defaultdict(list))
    for t in big:
        for d in t["outlet_lift"]:
            cat_lift[d["outlet"]][t["category"]].append(d["lift"])
    spec = []
    for slug, cats in cat_lift.items():
        row = {"outlet": slug}
        for c, v in cats.items():
            if len(v) >= 3:
                row[c] = round(statistics.median(v), 2)
        if len(row) > 2:
            spec.append(row)
    spec.sort(key=lambda r: -(r.get("communal", 0)))
    res["outlet_category_lift"] = spec

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "events.json"), "w") as f:
        json.dump(res, f, indent=2)

    s = res["summary"]
    print(f"{s['topics_total']} events carry stories; {s['topics_with_min_stories']} have "
          f">={s['min_topic_stories']}")
    print(f"median outlets per event {s['median_outlets_per_topic']}, "
          f"effective (1/HHI) {s['median_effective_outlets']}")
    print("\nBY EVENT CATEGORY")
    for c, v in res["by_category"].items():
        print(f"  {c:18s} {v['topics']:2d} events {v['stories']:6,} stories  "
              f"{v['median_outlets']:4.0f} outlets ({v['median_effective_outlets']:4.1f} effective)  "
              f"median {v['median_words']:4d} words")
    print("\nLARGEST EVENTS")
    for t in out_topics[:10]:
        print(f"  {t['name'][:38]:38s} {t['stories']:5,}  {t['outlets']:2d} outlets "
              f"(eff {t['effective_outlets']:4.1f})  {t['median_words'] or 0:4d} words")
    print("\nOUTLET TILT BY EVENT CATEGORY (median lift; >1 = over-covers for its size)")
    cats = ["communal", "india_image", "politics", "national_security"]
    print(f"  {'outlet':20s}" + "".join(f"{c[:12]:>13s}" for c in cats))
    for r in spec[:16]:
        print(f"  {r['outlet']:20s}" + "".join(
            f"{(f'{r[c]:.2f}' if c in r else '-'):>13s}" for c in cats))


if __name__ == "__main__":
    main()
