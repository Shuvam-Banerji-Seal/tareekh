"""Evaluate the temporal-retrieval runs against the pooled judgments.

Judgments are the primary assessor's grades (e18_assess.py: Claude Haiku 5.5,
one assessor per topic, the story's date withheld), 0, 1 or 2 per pooled
(topic, story) pair; a second assessor's grades of a stratified sample measure
how stable the grades are. Measures, averaged over topics:

  nDCG@10  graded gain (the grade itself), log2 discount, ideal ranking from
           all of the topic's judged stories
  P@10     share of the top ten graded 1 or 2
  MAP      average precision over the full run, a story graded 1 or 2 being
           relevant; unjudged stories count as not relevant
  judged@10  share of the top ten that was judged (1.0 for every pooled run)

Agreement between the two judges on the pairs both graded: exact agreement,
Cohen's kappa, linearly weighted kappa, and kappa on relevant/not relevant,
overall and separately for stories published inside and outside the event's
window; and Kendall's tau between the orderings of the runs by nDCG@10 under
each judge's grades, which is what an evaluation needs to hold.

Uncertainty and reuse: a 95% bootstrap interval over topics for each run's
nDCG@10 and P@10 (10,000 resamples), a paired randomization test of each run
against BM25 on nDCG@10, the condensed nDCG@10 that skips unjudged stories,
and two reuse tests: each run, and each family of runs (the runs of one ranking
model in both topic forms, and all runs with a time prior together), scored
against the pool built without its own contributions, which tells whether a new
system can be evaluated fairly on these judgments; and for each run the
smallest difference from BM25 that a paired test over these topics would detect
(2.8 standard errors of the per-topic differences: 5% two-sided, 80% power).
Topics with no story graded relevant are counted and left out of the means.

Withholding the date: the repeat sample's pairs graded a third time with each
story's publication date shown (e18_assess.py dated); the share of grades that
change, inside and outside the event's window, against the share that changes
between two assessors who both lack the date.

Nothing is written until the primary judge has graded MIN_COVERAGE of the
current pool, so that a build never reports scores of part of it.

Usage: python3 e11_eval_retrieval.py [--primary claude-haiku-5-5] [--second claude-haiku-5-5.repeat]
Writes data/ecir_judged.json.
"""

import argparse
import collections
import datetime
import glob
import json
import math
import os
import random
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from e05_retrieval import POOL_DEPTH  # noqa: E402
from e18_assess import FIRST_ROUND_LEFT, PROMPT_CONFLICT, REGRADE, read_out  # noqa: E402

ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
TASK = os.path.join(ROOT, "data", "ecir", "tasks", "retrieval")
TOPICS = os.path.join(HERE, "..", "data", "ecir_topics.json")
OUT = os.path.join(HERE, "..", "data", "ecir_judged.json")
BEFORE, AFTER = 3, 30       # the event window used by the runs
BOOT, PERM, SEED = 10000, 10000, 7
# runs that share a ranking model, whichever form of the topic they read
FAMILIES = {"bm25": ["nd_bm25", "td_bm25"], "rm3": ["nd_rm3", "td_rm3"], "dense": ["nd_dense", "dense_minilm"],
            "reranker": ["nd_qwen", "td_qwen"],
            "prior": ["nd_rm3_tfb", "nd_rm3_llm", "td_rm3_text", "nd_rm3_prior", "td_rm3_prior"]}
MIN_COVERAGE = 0.95         # share of the pool the primary judge must have graded


def load_judgments(slug):
    path = os.path.join(TASK, "judgments", f"{slug}.jsonl")
    grades = {}
    if os.path.exists(path):
        for line in open(path):
            try:
                r = json.loads(line)
            except ValueError:      # a line cut short when a run was stopped
                continue
            if r.get("grade") is not None:
                grades[(r["topic"], int(r["article_id"]))] = int(r["grade"])
    return grades


def load_runs():
    runs = {}
    for path in sorted(glob.glob(os.path.join(TASK, "runs", "*.run"))):
        name = os.path.basename(path)[:-4]
        ranked = collections.defaultdict(list)
        for line in open(path):
            t, _, doc, rank, score, _ = line.split()
            ranked[t].append((int(rank), int(doc)))
        runs[name] = {t: [d for _, d in sorted(v)] for t, v in ranked.items()}
    return runs


def ndcg10(ranked, qrel):
    dcg = sum(qrel.get(d, 0) / math.log2(i + 2) for i, d in enumerate(ranked[:10]))
    ideal = sorted(qrel.values(), reverse=True)[:10]
    idcg = sum(g / math.log2(i + 2) for i, g in enumerate(ideal))
    return dcg / idcg if idcg else 0.0


def p10(ranked, qrel):
    return sum(1 for d in ranked[:10] if qrel.get(d, 0) >= 1) / 10


def ap(ranked, qrel):
    rel = sum(1 for g in qrel.values() if g >= 1)
    if not rel:
        return 0.0
    hits, total = 0, 0.0
    for i, d in enumerate(ranked):
        if qrel.get(d, 0) >= 1:
            hits += 1
            total += hits / (i + 1)
    return total / rel


def judged10(ranked, qrel):
    return sum(1 for d in ranked[:10] if d in qrel) / 10


def condensed_ndcg10(ranked, qrel):
    """nDCG@10 over the run with unjudged stories removed (Sakai 2007)."""
    return ndcg10([d for d in ranked if d in qrel], qrel)


def bootstrap(xs, rng):
    n = len(xs)
    means = sorted(sum(xs[rng.randrange(n)] for _ in range(n)) / n for _ in range(BOOT))
    return round(means[int(0.025 * BOOT)], 4), round(means[int(0.975 * BOOT) - 1], 4)


def randomization(xs, ys, rng):
    """Two-sided paired randomization test on the mean difference."""
    d = [a - b for a, b in zip(xs, ys)]
    obs = abs(sum(d))
    hits = sum(1 for _ in range(PERM) if abs(sum(x if rng.random() < 0.5 else -x for x in d)) >= obs - 1e-12)
    return round((hits + 1) / (PERM + 1), 4)


def qrels_of(grades):
    qrels = collections.defaultdict(dict)
    for (t, d), g in grades.items():
        qrels[t][d] = g
    return qrels


def evaluate(runs, grades, topics=None):
    """Means over the topics with at least one story graded 1 or 2."""
    qrels = qrels_of(grades)
    keep = sorted(t for t in (topics or qrels) if any(g >= 1 for g in qrels.get(t, {}).values()))
    out = {}
    for name, by_topic in runs.items():
        scores = collections.defaultdict(list)
        for t in keep:
            ranked, q = by_topic.get(t, []), qrels.get(t, {})
            scores["ndcg10"].append(ndcg10(ranked, q))
            scores["p10"].append(p10(ranked, q))
            scores["map"].append(ap(ranked, q))
            scores["judged10"].append(judged10(ranked, q))
            scores["cndcg10"].append(condensed_ndcg10(ranked, q))
        out[name] = {k: round(sum(v) / len(v), 6) for k, v in scores.items()}   # 6: printed to 3 without double rounding
        out[name]["per_topic_ndcg10"] = [round(x, 6) for x in scores["ndcg10"]]   # 6: means of these print to 3 exactly
        out[name]["per_topic_p10"] = [round(x, 6) for x in scores["p10"]]
    return out, keep


def leave_one_run_out(runs, grades):
    """Each run's nDCG@10 and MAP against the judgments of the pool the other
    runs would have built, unjudged stories counting as not relevant."""
    out = {}
    for name in runs:
        pool = collections.defaultdict(set)
        for other, by_topic in runs.items():
            if other != name:
                for t, ranked in by_topic.items():
                    pool[t].update(ranked[:POOL_DEPTH])
        reduced = {k: g for k, g in grades.items() if k[1] in pool[k[0]]}
        full, _ = evaluate({name: runs[name]}, grades)
        less, _ = evaluate({name: runs[name]}, reduced)
        out[name] = {"ndcg10": less[name]["ndcg10"], "map": less[name]["map"],
                     "ndcg10_drop": round(full[name]["ndcg10"] - less[name]["ndcg10"], 4),
                     "map_drop": round(full[name]["map"] - less[name]["map"], 4)}
    return out


def leave_family_out(runs, grades):
    """Each run against the pool the runs outside its family would have built."""
    out = {}
    for fam, members in FAMILIES.items():
        members = [m for m in members if m in runs]
        if not members:
            continue
        pool = collections.defaultdict(set)
        for other, by_topic in runs.items():
            if other not in members:
                for t, ranked in by_topic.items():
                    pool[t].update(ranked[:POOL_DEPTH])
        reduced = {k: g for k, g in grades.items() if k[1] in pool[k[0]]}
        full, _ = evaluate({m: runs[m] for m in members}, grades)
        less, _ = evaluate({m: runs[m] for m in members}, reduced)
        out[fam] = {m: {"ndcg10": less[m]["ndcg10"], "ndcg10_drop": round(full[m]["ndcg10"] - less[m]["ndcg10"], 4),
                        "judged10": less[m]["judged10"], "cndcg10": less[m]["cndcg10"],
                        "cndcg10_drop": round(full[m]["ndcg10"] - less[m]["cndcg10"], 4)} for m in members}
    return out


def kappa(pairs, weights=None, k=3):
    n = len(pairs)
    if not n:
        return None
    obs = collections.Counter(pairs)
    pa = collections.Counter(a for a, _ in pairs)
    pb = collections.Counter(b for _, b in pairs)
    w = weights or (lambda i, j: 0.0 if i == j else 1.0)
    do = sum(w(i, j) * obs[(i, j)] for i in range(k) for j in range(k)) / n
    de = sum(w(i, j) * pa[i] * pb[j] for i in range(k) for j in range(k)) / (n * n)
    return round(1 - do / de, 3) if de else None


def author_grades(key):
    """(topic, article_id) -> (grade, stratum) from the authors' filled sheet."""
    import csv
    path = os.path.join(TASK, "author_sample.csv")
    out = {}
    if not os.path.exists(path):
        return out
    for row in csv.DictReader(open(path, newline="")):
        g = (row.get("grade_0_1_2") or "").strip()
        k = key.get(str(row["item"]))
        if g in ("0", "1", "2") and k:
            out[(k[0], int(k[1]))] = (int(g), k[2] if len(k) > 2 else "unstratified")
    return out


def kendall_tau(xs, ys):
    n, s = len(xs), 0
    for i in range(n):
        for j in range(i + 1, n):
            a, b = xs[i] - xs[j], ys[i] - ys[j]
            s += ((a > 0) - (a < 0)) * ((b > 0) - (b < 0))
    return round(s / (n * (n - 1) / 2), 3) if n > 1 else None


def main():
    ap_ = argparse.ArgumentParser()
    # the assessors of e18_assess.py: one Claude Haiku 5.5 assessor per topic,
    # and a second that grades a stratified sample again
    ap_.add_argument("--primary", default="claude-haiku-5-5")
    ap_.add_argument("--second", default="claude-haiku-5-5.repeat")
    args = ap_.parse_args()
    topics = {t["id"]: t for t in json.load(open(TOPICS))}
    pool = {}
    for line in open(os.path.join(TASK, "pool.jsonl")):
        p = json.loads(line)
        pool[(p["topic"], int(p["article_id"]))] = p
    runs = load_runs()
    # grades of the current pool only (a pair from an earlier pool is not part of it)
    g1 = {k: v for k, v in load_judgments(args.primary).items() if k in pool}
    g2 = {k: v for k, v in load_judgments(args.second).items() if k in pool}
    if len(g1) < MIN_COVERAGE * len(pool):
        # partial grades would put scores of a part of the pool into the paper
        if os.path.exists(OUT):
            os.remove(OUT)
        print(f"{args.primary} has graded {len(g1):,} of {len(pool):,} pooled pairs "
              f"(under {MIN_COVERAGE:.0%}); no judged results written")
        return
    rng = random.Random(SEED)
    scored, keep = evaluate(runs, g1, topics)
    result = {"primary": args.primary, "second": args.second, "pool_pairs": len(pool),
              "pool_stories": len({d for _, d in pool}), "pool_depth": POOL_DEPTH, "n_runs": len(runs),
              "judged_primary": len(g1), "judged_second": len(g2),
              "grades_primary": dict(sorted(collections.Counter(g1.values()).items())),
              "topics_evaluated": len(keep), "topics_without_relevant": len(topics) - len(keep),
              "runs": scored}
    qrels = qrels_of(g1)
    rel = sorted(sum(1 for g in qrels.get(t, {}).values() if g >= 1) for t in keep)
    result["relevant_per_topic"] = {"min": rel[0], "median": rel[len(rel) // 2], "max": rel[-1]} if rel else {}
    for name, v in scored.items():
        v["ndcg10_ci"] = bootstrap(v["per_topic_ndcg10"], rng)
        v["p10_ci"] = bootstrap(v["per_topic_p10"], rng)
        # against BM25 with the same form of the topic (dates removed or stated)
        base = "nd_bm25" if name.startswith("nd_") else "td_bm25"
        if name != base and base in scored:
            v["p_vs_bm25"] = randomization(v["per_topic_ndcg10"], scored[base]["per_topic_ndcg10"], rng)
            d = [a - b for a, b in zip(v["per_topic_ndcg10"], scored[base]["per_topic_ndcg10"])]
            v["mdd_vs_bm25"] = round(2.8 * statistics.stdev(d) / math.sqrt(len(d)), 4)
    result["leave_one_run_out"] = leave_one_run_out(runs, g1)
    result["leave_family_out"] = leave_family_out(runs, g1)
    # topics whose event an earlier phase collected on purpose, inside its window
    marked = {t for t in keep if topics[t].get("collected_for_event")}
    if marked:
        result["event_collected"] = {"n": len(marked), "runs": {}}
        for name, v in scored.items():
            per = dict(zip(keep, v["per_topic_ndcg10"]))
            ins = [per[t] for t in keep if t in marked]
            out = [per[t] for t in keep if t not in marked]
            result["event_collected"]["runs"][name] = {"collected": round(sum(ins) / len(ins), 6),
                                                       "other": round(sum(out) / len(out), 6) if out else None}

    # where the relevant stories were published, relative to the event window
    inside = collections.Counter()
    for (t, d), g in g1.items():
        date = (pool.get((t, d)) or {}).get("date")
        top = topics[t]
        if not date or g < 1:
            continue
        ev = datetime.date.fromisoformat(top["event_date"])
        end = datetime.date.fromisoformat(top.get("end_date") or top["event_date"])
        day = datetime.date.fromisoformat(date[:10])
        win = ev - datetime.timedelta(days=BEFORE) <= day <= end + datetime.timedelta(days=AFTER)
        inside[(g, win)] += 1
    # graded relevant though published more than a year outside the window
    far = collections.Counter()
    for (t, d), g in g1.items():
        date = (pool.get((t, d)) or {}).get("date")
        if not date or g < 1:
            continue
        top = topics[t]
        ev = datetime.date.fromisoformat(top["event_date"])
        end = datetime.date.fromisoformat(top.get("end_date") or top["event_date"])
        day = datetime.date.fromisoformat(date[:10])
        lo, hi = ev - datetime.timedelta(days=BEFORE), end + datetime.timedelta(days=AFTER)
        if day < lo - datetime.timedelta(days=365) or day > hi + datetime.timedelta(days=365):
            far[g] += 1
    result["graded_far_outside"] = {str(g): far[g] for g in (1, 2)}
    for g in (1, 2):
        n = inside[(g, True)] + inside[(g, False)]
        result[f"grade{g}_in_window_pct"] = round(100 * inside[(g, True)] / n, 1) if n else None
    result["topics_with_relevant"] = sum(1 for t in topics if any(v >= 2 for (tt, _), v in g1.items() if tt == t))

    def agree(pairs):
        return {"pairs": len(pairs),
                "exact_pct": round(100 * sum(a == b for a, b in pairs) / len(pairs), 1),
                "kappa": kappa(pairs),
                "kappa_linear": kappa(pairs, lambda i, j: abs(i - j) / 2),
                "kappa_binary": kappa([(int(a >= 1), int(b >= 1)) for a, b in pairs], k=2)}

    def in_window(k):
        date, top = (pool.get(k) or {}).get("date"), topics[k[0]]
        if not date:
            return False
        ev = datetime.date.fromisoformat(top["event_date"])
        end = datetime.date.fromisoformat(top.get("end_date") or top["event_date"])
        day = datetime.date.fromisoformat(date[:10])
        return ev - datetime.timedelta(days=BEFORE) <= day <= end + datetime.timedelta(days=AFTER)

    both = [k for k in g1 if k in g2]
    if both:
        result["agreement"] = agree([(g1[k], g2[k]) for k in both])
        for side, ks in (("inside", [k for k in both if in_window(k)]), ("outside", [k for k in both if not in_window(k)])):
            if ks:
                result["agreement"][side] = agree([(g1[k], g2[k]) for k in ks])
        if len(g2) >= 0.95 * len(pool):
            second, _ = evaluate(runs, g2, topics)
            names = sorted(runs)
            result["runs_second"] = {n: {k: v for k, v in second[n].items() if not k.startswith("per_topic")}
                                     for n in names}
            result["agreement"]["tau_ndcg10"] = kendall_tau([result["runs"][n]["ndcg10"] for n in names],
                                                            [second[n]["ndcg10"] for n in names])
    # the repeat sample graded again with each story's publication date shown
    # (e18_assess.py dated): how much withholding the date changes the grades,
    # set against how much two assessors without it differ
    g3 = load_judgments(f"{args.primary}.dated")
    ks = [k for k in g3 if k in g1 and k in g2 and k in pool]
    if ks:
        def changed(a, b, sel):
            return round(100 * sum(a[k] != b[k] for k in sel) / len(sel), 1) if sel else None
        sides = {"all": ks, "inside": [k for k in ks if in_window(k)], "outside": [k for k in ks if not in_window(k)]}
        result["date_shown"] = {"pairs": len(ks)}
        for side, sel in sides.items():
            result["date_shown"][side] = {
                "pairs": len(sel),
                "changed_vs_primary_pct": changed(g3, g1, sel),
                "changed_vs_repeat_pct": changed(g3, g2, sel),
                "changed_blind_pairs_pct": changed(g1, g2, sel),
                "lowered_vs_primary_pct": round(100 * sum(g3[k] < g1[k] for k in sel) / len(sel), 1) if sel else None,
                "raised_vs_primary_pct": round(100 * sum(g3[k] > g1[k] for k in sel) / len(sel), 1) if sel else None,
                "kappa_vs_primary": kappa([(g1[k], g3[k]) for k in sel])}
    # every first-round topic whose prompt said a story that only names the
    # event is 0 was graded again: T37 at once, 17 in the second round, the other 23 in the
    # third (1 November 2026), against their first-round grades
    result["regraded_topics"] = len(PROMPT_CONFLICT) + len(FIRST_ROUND_LEFT)
    # graded again whole in the second round (T37 was redone in the first)
    result["second_round_topics"] = len(REGRADE)
    out_dir = os.path.join(TASK, "assess", "out")
    third = {}
    for t in FIRST_ROUND_LEFT:
        p1, p3 = os.path.join(out_dir, f"{t}.jsonl"), os.path.join(out_dir, f"{t}-3.jsonl")
        if not (os.path.exists(p1) and os.path.exists(p3)):
            continue
        first = {}
        for r in read_out(p1):
            try:
                first.setdefault(int(r["article_id"]), int(r["grade"]))
            except (KeyError, TypeError, ValueError):
                continue
        for r in read_out(p3):
            try:
                k = (t, int(r["article_id"]))
            except (KeyError, TypeError, ValueError):
                continue
            if k in g1 and k[1] in first and k in pool:
                third[k] = (first[k[1]], g1[k])
    if third:
        result["third_round"] = {
            "topics": len({k[0] for k in third}), "pairs": len(third),
            "changed_pct": round(100 * sum(a != b for a, b in third.values()) / len(third), 1),
            "raised": sum(b > a for a, b in third.values()), "lowered": sum(b < a for a, b in third.values())}
    # the first-round prompts of other topics carried the same line ("a story
    # that only names the event is 0") without being graded again: their
    # standing first-round grades against the two second-round blind runs on
    # the same pairs, beside how often those two runs differ from each other
    fr_dir = os.path.join(TASK, "assess", "prompts", "first_round")
    man_path = os.path.join(TASK, "assess", "manifest.json")
    if os.path.isdir(fr_dir) and os.path.exists(man_path):
        same_line = {f[:-4] for f in os.listdir(fr_dir) if f.startswith("T") and f.endswith(".txt")
                     and "only names" in open(os.path.join(fr_dir, f)).read()}
        left = same_line - set(PROMPT_CONFLICT) - set(FIRST_ROUND_LEFT)   # none since the third round
        man = json.load(open(man_path))
        first = {(b["topics"][0], int(i)) for b in man["primary"] if b["topics"][0] in left for i in b["ids"]}
        gb_, gbr_ = load_judgments(f"{args.primary}.blind"), load_judgments(f"{args.primary}.blind_repeat")
        ks = [k for k in first if k in g1 and k in gb_ and k in gbr_ and k in pool]
        if ks:
            result["first_round_left"] = {
                "topics_same_line": len(same_line), "topics_left": len(left), "pairs": len(ks),
                "first_round_grades": len(first & set(g1)),
                "agree_blind_pct": round(100 * sum(g1[k] == gb_[k] for k in ks) / len(ks), 1),
                "agree_blind_repeat_pct": round(100 * sum(g1[k] == gbr_[k] for k in ks) / len(ks), 1),
                "blind_runs_agree_pct": round(100 * sum(gb_[k] == gbr_[k] for k in ks) / len(ks), 1),
                "lower_than_blind": sum(g1[k] < gb_[k] for k in ks), "higher_than_blind": sum(g1[k] > gb_[k] for k in ks)}
    # the date's own effect: the dated batches graded again by two assessors
    # without the date line, the batches otherwise identical (e18_assess.py
    # blind); dated against blind is the date, blind against blind the noise
    gb, gbr = load_judgments(f"{args.primary}.blind"), load_judgments(f"{args.primary}.blind_repeat")
    # only pairs still in the pool: a story excluded or found a duplicate since
    # it was graded has no pool date, and would be counted outside the window
    ks = [k for k in g3 if k in gb and k in gbr and k in pool]
    if ks:
        def rate(a, b, sel):
            return 100 * sum(a[k] != b[k] for k in sel) / len(sel) if sel else 0.0
        result["date_effect"] = {"pairs": len(ks)}
        for side, sel in {"all": ks, "inside": [k for k in ks if in_window(k)],
                          "outside": [k for k in ks if not in_window(k)]}.items():
            by_t = collections.defaultdict(list)
            for k in sel:
                by_t[k[0]].append(k)
            ts, diffs = sorted(by_t), []
            for _ in range(BOOT):
                draw = [k for t in (rng.choice(ts) for _ in ts) for k in by_t[t]]
                diffs.append(rate(g3, gb, draw) - rate(gb, gbr, draw))
            diffs.sort()
            result["date_effect"][side] = {
                "pairs": len(sel), "dated_vs_blind_pct": round(rate(g3, gb, sel), 1),
                "blind_vs_blind_pct": round(rate(gb, gbr, sel), 1),
                "dated_lowered_pct": round(100 * sum(g3[k] < gb[k] for k in sel) / len(sel), 1),
                "dated_raised_pct": round(100 * sum(g3[k] > gb[k] for k in sel) / len(sel), 1),
                "difference_ci": [round(diffs[int(0.025 * BOOT)], 1), round(diffs[int(0.975 * BOOT)], 1)]}
    # pairs graded 1 or 2 whose story ran more than a year before its event,
    # graded again with the date shown (e18_assess.py predate): how often the
    # blind grade falls, and how much correcting it would move the scores
    # the pairs that meet the definition now (a later round can raise or lower a
    # grade), and of them those graded again with the date
    def predates(k):
        d = (pool[k].get("date") or "")[:10]
        return g1.get(k, 0) >= 1 and d and (
            datetime.date.fromisoformat(topics[k[0]]["event_date"]) - datetime.date.fromisoformat(d)).days > 365
    eligible = [k for k in g1 if predates(k)]
    gp = {k: v for k, v in load_judgments(f"{args.primary}.predate").items() if k in g1 and predates(k)}
    if gp:
        fixed, _ = evaluate(runs, {**g1, **gp}, keep)
        # one topic can dominate (a narrative that counts preparation before the
        # event); report it apart from the rest
        top = collections.Counter(k[0] for k in eligible).most_common(1)[0][0]
        rest = {k: v for k, v in gp.items() if k[0] != top}
        result["predate_split"] = {
            "top_topic": top, "top_eligible": sum(1 for k in eligible if k[0] == top),
            "top_lowered": sum(1 for k, v in gp.items() if k[0] == top and v < g1[k]),
            "rest_eligible": sum(1 for k in eligible if k[0] != top), "rest_regraded": len(rest),
            "rest_lowered_pct": round(100 * sum(v < g1[k] for k, v in rest.items()) / len(rest), 1) if rest else None}
        result["predate"] = {"pairs": len(gp), "eligible": len(eligible),
                             "lowered_pct": round(100 * sum(gp[k] < g1[k] for k in gp) / len(gp), 1),
                             "to_zero_pct": round(100 * sum(gp[k] == 0 for k in gp) / len(gp), 1),
                             "max_ndcg10_change": round(max(abs(fixed[n]["ndcg10"] - scored[n]["ndcg10"]) for n in scored), 4)}
    # how many graded openings print a full date themselves: the assessor was
    # not given the date field, but a dateline in the text stays
    MONTH = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
    FULL_DATE = re.compile(rf"\b\d{{1,2}}(st|nd|rd|th)?\s+{MONTH},?\s+(19|20)\d\d\b|\b{MONTH}\s+\d{{1,2}}(st|nd|rd|th)?,?\s+(19|20)\d\d\b|\b(19|20)\d\d-[01]\d-[0-3]\d\b")
    shown = [k for k in g1 if FULL_DATE.search(((pool[k].get("title") or "") + " " + (pool[k].get("text") or ""))[:1700])]
    result["openings_with_date"] = {"pairs": len(g1), "with_full_date": len(shown),
                                    "pct": round(100 * len(shown) / len(g1), 1) if g1 else None}
    # grades the assessor marked unsure, and how much they move the scores
    unsure = set()
    for line in open(os.path.join(TASK, "judgments", f"{args.primary}.jsonl")):
        r = json.loads(line)
        if r.get("unsure") and (r["topic"], int(r["article_id"])) in pool:
            unsure.add((r["topic"], int(r["article_id"])))
    without, _ = evaluate(runs, {k: v for k, v in g1.items() if k not in unsure}, keep)
    result["unsure"] = {"pairs": len(unsure), "max_ndcg10_change": round(max(
        abs(without[n]["ndcg10"] - scored[n]["ndcg10"]) for n in scored), 4)}
    # the language model's window: the topics it dates right and those it misses
    lw = os.path.join(TASK, "llm_windows.json")
    if os.path.exists(lw) and "nd_rm3_llm" in scored:
        per_topic = json.load(open(lw))["per_topic"]
        hit = {t for t, r in per_topic.items() if r["meets_event_window"]}
        # a topic the model gave no date for has no window and no prior: its
        # run is plain RM3 there, counted among the misses but apart
        result["llm_split"] = {"no_window": sum(1 for t in keep if t not in hit and per_topic.get(t, {}).get("window") is None)}
        for side, sel in (("hit", [t for t in keep if t in hit]), ("miss", [t for t in keep if t not in hit])):
            result["llm_split"][side] = {"topics": len(sel)}
            for name in ("nd_rm3_llm", "nd_bm25", "nd_rm3_prior"):
                per = dict(zip(keep, scored[name]["per_topic_ndcg10"]))
                result["llm_split"][side][name] = round(sum(per[t] for t in sel) / len(sel), 4) if sel else None
    key = os.path.join(TASK, "author_sample_key.json")
    if os.path.exists(key):
        key = json.load(open(key))
        result["author_sample"] = len(key)
        authors = author_grades(key)
        if authors and len(authors) >= 0.95 * len(key):
            result["author_agreement"] = {"graded": len(authors)}

            def stratum_now(k):
                # the sheet's stratum, re-derived from the current grades and window
                if in_window(k):
                    return "inside"
                return "outside_relevant" if g1.get(k, 0) >= 1 else "outside_not_relevant"
            strata = collections.defaultdict(list)
            relabelled = 0
            for k, (g, stratum) in authors.items():
                if k in g1:
                    strata["all"].append((g, g1[k]))
                    strata[stratum_now(k)].append((g, g1[k]))
                    relabelled += stratum_now(k) != stratum
            result["author_agreement"]["relabelled"] = relabelled
            # the sample over-weights some strata on purpose; weighted by each
            # stratum's share of the graded pool, exact agreement describes the pool
            share = collections.Counter(stratum_now(k) for k in g1)
            tot = sum(share[s] for s in share if strata.get(s))
            if tot:
                result["author_agreement"]["pool_weighted_exact_pct"] = round(sum(
                    share[s] / tot * sum(a == b for a, b in strata[s]) / len(strata[s])
                    for s in share if strata.get(s)) * 100, 1)
            for name, pairs in strata.items():
                result["author_agreement"][name] = {
                    **agree(pairs),
                    # the model grades relevant what the authors grade not relevant
                    "model_relevant_author_not_pct": round(100 * sum(m >= 1 and a == 0 for a, m in pairs) /
                                                           max(1, sum(m >= 1 for _, m in pairs)), 1),
                    "model_not_author_relevant_pct": round(100 * sum(m == 0 and a >= 1 for a, m in pairs) /
                                                           max(1, sum(m == 0 for _, m in pairs)), 1)}
    json.dump(result, open(OUT, "w"), indent=1)
    for n, v in result["runs"].items():
        print(f"  {n:20s} nDCG@10 {v['ndcg10']:.3f}  P@10 {v['p10']:.3f}  MAP {v['map']:.3f}  judged@10 {v['judged10']:.2f}")
    print({k: v for k, v in result.items() if k not in ("runs", "runs_second")})


if __name__ == "__main__":
    main()
