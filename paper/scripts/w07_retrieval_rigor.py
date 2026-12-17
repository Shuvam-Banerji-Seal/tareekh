"""Retrieval results stated with their uncertainty, under two independent assessors.

Reads only the public ground_truth/ files (qrels, runs, every judgment round),
so anyone can rerun it from the Hugging Face download. For each of two qrels:

  haiku     the released qrels (Claude Haiku 5.5, the primary grades)
  deepseek  the plurality vote of the DeepSeek V4.1 Flash rounds (e24_assess_open.py)

and for each of the paper's 13 runs it computes nDCG@10 (grade as gain, log2
discount, ideal ranking from the topic's qrels; topics with at least one grade
>= 1), a 95% percentile bootstrap interval over topics, the share of the top ten
that is judged, and a two-sided paired randomization test against BM25 on the
same topic form, Holm-corrected over the 11 such comparisons, as e11 does.

Assessor agreement: Haiku against the DeepSeek majority (exact, Cohen's kappa,
linearly weighted, relevant/not), each DeepSeek round against Haiku, and the
DeepSeek rounds among themselves (Fleiss' kappa, unanimous share). Rank
stability: Kendall's tau between the run orders under the two qrels, and under
each single DeepSeek round.

Writes paper/data/www_rigor.json.

  python3 w07_retrieval_rigor.py [GROUND_TRUTH_DIR]
"""

import collections
import glob
import gzip
import itertools
import json
import math
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
GT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "data/release/www/ground_truth")
OUT = os.path.join(HERE, "..", "data", "www_rigor.json")
BOOT, PERM, SEED = 10_000, 10_000, 20261217


def jl(path):
    return [json.loads(x) for x in open(path)]


def runs():
    out = {}
    for f in sorted(glob.glob(os.path.join(GT, "retrieval/runs/*.run.gz"))):
        r = collections.defaultdict(list)
        for line in gzip.open(f, "rt"):
            t, _, d, rank, *_ = line.split()
            r[t].append((int(rank), int(d)))
        out[os.path.basename(f)[:-7]] = {t: [d for _, d in sorted(v)] for t, v in r.items()}
    return out


def ndcg10(ranked, q):
    dcg = sum(q.get(d, 0) / math.log2(i + 2) for i, d in enumerate(ranked[:10]))
    ideal = sorted(q.values(), reverse=True)[:10]
    idcg = sum(g / math.log2(i + 2) for i, g in enumerate(ideal))
    return dcg / idcg if idcg else 0.0


def boot(xs, rng):
    n = len(xs)
    m = sorted(sum(xs[rng.randrange(n)] for _ in range(n)) / n for _ in range(BOOT))
    return m[int(0.025 * BOOT)], m[int(0.975 * BOOT) - 1]


def randomization(xs, ys, rng):
    d = [a - b for a, b in zip(xs, ys)]
    obs = abs(sum(d))
    hits = sum(1 for _ in range(PERM) if abs(sum(x if rng.random() < 0.5 else -x for x in d)) >= obs - 1e-12)
    return (hits + 1) / (PERM + 1)


def holm(ps):
    order = sorted(ps, key=ps.get)
    out, run = {}, 0.0
    for i, k in enumerate(order):
        run = max(run, min(1.0, (len(order) - i) * ps[k]))
        out[k] = run
    return out


def kappa(pairs, k=3, weights=None):
    n = len(pairs)
    w = weights or (lambda i, j: 0.0 if i == j else 1.0)
    obs = sum(w(a, b) for a, b in pairs) / n
    pa = collections.Counter(a for a, _ in pairs)
    pb = collections.Counter(b for _, b in pairs)
    exp = sum(w(i, j) * pa[i] * pb[j] for i in range(k) for j in range(k)) / n / n
    return 1 - obs / exp if exp else 1.0


def fleiss(rows, k=3):
    """rows: lists of category votes, each of the same length m."""
    m = len(rows[0])
    p_j = [0.0] * k
    pbar = 0.0
    for r in rows:
        c = collections.Counter(r)
        pbar += (sum(v * v for v in c.values()) - m) / (m * (m - 1))
        for j in range(k):
            p_j[j] += c.get(j, 0)
    pbar /= len(rows)
    tot = len(rows) * m
    pe = sum((x / tot) ** 2 for x in p_j)
    return (pbar - pe) / (1 - pe)


def tau(a, b):
    """Kendall's tau-b between two score dicts over the same keys."""
    ks = sorted(a)
    con = dis = ta = tb = 0
    for x, y in itertools.combinations(ks, 2):
        da, db = a[x] - a[y], b[x] - b[y]
        if da == 0 and db == 0:
            continue
        if da == 0:
            ta += 1
        elif db == 0:
            tb += 1
        elif da * db > 0:
            con += 1
        else:
            dis += 1
    den = math.sqrt((con + dis + ta) * (con + dis + tb))
    return (con - dis) / den if den else 1.0


def score(R, Q, rng):
    keep = sorted(t for t, q in Q.items() if any(g >= 1 for g in q.values()))
    res = {}
    for name, by_t in R.items():
        per = [ndcg10(by_t.get(t, []), Q[t]) for t in keep]
        judged = [sum(d in Q[t] for d in by_t.get(t, [])[:10]) / 10 for t in keep]
        lo, hi = boot(per, rng)
        res[name] = {"ndcg10": sum(per) / len(per), "ci": [lo, hi], "judged10": sum(judged) / len(judged),
                     "per_topic": per}
    ps = {}
    for name in res:
        base = "nd_bm25" if name.startswith("nd_") else "td_bm25"
        if name != base:
            ps[name] = randomization(res[name]["per_topic"], res[base]["per_topic"], rng)
    hp = holm(ps)
    for name in res:
        if name in ps:
            res[name]["p_vs_bm25"], res[name]["holm_p"] = ps[name], hp[name]
    return res, keep


def qrels_from(rows, key="grade"):
    Q = collections.defaultdict(dict)
    for r in rows:
        Q[r["topic_id"]][r["article_id"]] = r[key]
    return Q


def main():
    rng = random.Random(SEED)
    R = runs()
    haiku = qrels_from(jl(os.path.join(GT, "retrieval/qrels.jsonl")))
    dsdir = os.path.join(GT, "retrieval/judgments/deepseek-v4.1-flash")
    maj_rows = jl(os.path.join(dsdir, "majority.jsonl"))
    rounds = {os.path.basename(f)[:-6]: jl(f) for f in sorted(glob.glob(os.path.join(dsdir, "round*.jsonl")))}
    maj = qrels_from(maj_rows)
    # pairs DeepSeek left ungraded in every round keep no grade: score them as the
    # pool's unjudged stories are scored (gain 0), and count them
    pairs = [(t, d) for t in haiku for d in haiku[t]]
    missing = [(t, d) for t, d in pairs if d not in maj.get(t, {})]
    for t, d in missing:
        maj[t][d] = 0

    out = {"runs": {}, "topics": {}}
    for qname, Q in (("haiku", haiku), ("deepseek", maj)):
        res, keep = score(R, Q, rng)
        out["runs"][qname] = {k: {kk: (round(vv, 6) if isinstance(vv, float) else
                                       [round(x, 6) for x in vv] if kk == "ci" else vv)
                                  for kk, vv in v.items() if kk != "per_topic"} for k, v in res.items()}
        out["topics"][qname] = len(keep)
    sig = {q: sorted(k for k, v in out["runs"][q].items() if v.get("holm_p", 1) < 0.05) for q in out["runs"]}
    out["significant_vs_bm25"] = {**sig, "same": sig["haiku"] == sig["deepseek"]}
    nd = {k: v["ndcg10"] for k, v in out["runs"]["haiku"].items()}
    out["tau_haiku_deepseek"] = round(tau(nd, {k: v["ndcg10"] for k, v in out["runs"]["deepseek"].items()}), 3)
    out["tau_by_form"] = {f: round(tau({k: v for k, v in nd.items() if k.startswith(f) or (f == "td_" and k == "dense_minilm")},
                                       {k: out["runs"]["deepseek"][k]["ndcg10"] for k in nd
                                        if k.startswith(f) or (f == "td_" and k == "dense_minilm")}), 3)
                          for f in ("nd_", "td_")}
    # single rounds as qrels: how much one sampled round moves the ranking
    taus = []
    for r, rows in rounds.items():
        Q = qrels_from(rows)
        for t, d in pairs:
            Q[t].setdefault(d, 0)
        sc = {name: sum(ndcg10(by_t.get(t, []), Q[t]) for t in Q if any(g >= 1 for g in Q[t].values()))
                    / sum(1 for t in Q if any(g >= 1 for g in Q[t].values())) for name, by_t in R.items()}
        taus.append(tau(nd, sc))
    out["tau_single_rounds"] = {"min": round(min(taus), 3), "max": round(max(taus), 3)} if taus else None

    # tie sensitivity: the majority breaks ties to the lower grade; break them upward instead
    def plural_hi(r):
        v = {0: r.get("votes_0", 0), 1: r.get("votes_1", 0), 2: r.get("votes_2", 0)}
        top = max(v.values())
        return max(g for g, n in v.items() if n == top)
    maj_hi = collections.defaultdict(dict)
    for r in maj_rows:
        maj_hi[r["topic_id"]][r["article_id"]] = plural_hi(r)
    for t, d in pairs:
        maj_hi[t].setdefault(d, 0)
    res_hi, _ = score(R, maj_hi, random.Random(SEED))
    sig_hi = sorted(k for k, v in res_hi.items() if v.get("holm_p", 1) < 0.05)
    hh = {(t, d): g for t in maj_hi for d, g in maj_hi[t].items()}
    both_hi = [(haiku[t][d], hh[(t, d)]) for t, d in pairs]
    out["ties_upward"] = {"ties": sum(1 for r in maj_rows if r.get("tie")),
                          "kappa": round(kappa(both_hi), 3),
                          "tau": round(tau({k: v["ndcg10"] for k, v in out["runs"]["haiku"].items()},
                                           {k: v["ndcg10"] for k, v in res_hi.items()}), 3),
                          "significant": sig_hi, "same_as_haiku": sig_hi == out["significant_vs_bm25"]["haiku"],
                          "llm_vs_bm25": [round(res_hi["nd_rm3_llm"]["ndcg10"], 4), round(res_hi["nd_bm25"]["ndcg10"], 4),
                                          res_hi["nd_rm3_llm"].get("holm_p")]}

    # pool bias: the prior family against BM25 under the pool the other runs build
    # (e11's leave_family_out, with the significance test it leaves out)
    prior = ["nd_rm3_tfb", "nd_rm3_llm", "nd_rm3_prior", "td_rm3_text", "td_rm3_prior"]   # e11 FAMILIES["prior"]
    pool = collections.defaultdict(set)
    for name, by_t in R.items():
        if name not in prior:
            for t, ranked in by_t.items():
                pool[t].update(ranked[:30])
    lfo = {}
    for qname, Q in (("haiku", haiku), ("deepseek", maj)):
        red = {t: {d: g for d, g in q.items() if d in pool[t]} for t, q in Q.items()}
        res, keep = score({k: R[k] for k in ("nd_bm25", "nd_rm3_llm", "td_bm25", "td_rm3_text")}, red, rng)
        cond = {}
        for name in ("nd_rm3_llm", "td_rm3_text"):
            cs = []
            for t in keep:
                judged = [d for d in R[name].get(t, []) if d in red[t]]
                cs.append(ndcg10(judged, red[t]))
            cond[name] = round(sum(cs) / len(cs), 4)
        lfo[qname] = {k: {"ndcg10": round(v["ndcg10"], 6), "judged10": round(v["judged10"], 6),
                          "p_vs_bm25": v.get("p_vs_bm25")} for k, v in res.items()}
        lfo[qname]["condensed"] = cond
    out["prior_family_held_out"] = lfo
    # the pool itself, rebuilt from the runs, must be the qrels' pairs
    full = collections.defaultdict(set)
    for name, by_t in R.items():
        for t, ranked in by_t.items():
            full[t].update(ranked[:30])
    out["pool_rebuilt_equals_qrels"] = sum(len(v) for v in full.values()) == len(pairs) and all(
        d in full[t] for t, d in pairs)

    # agreement
    h = {(t, d): g for t in haiku for d, g in haiku[t].items()}
    m = {(r["topic_id"], r["article_id"]): r["grade"] for r in maj_rows}
    both = [(h[k], m[k]) for k in h if k in m]
    out["agreement_haiku_majority"] = {
        "pairs": len(both), "exact_pct": round(100 * sum(a == b for a, b in both) / len(both), 1),
        "kappa": round(kappa(both), 3), "kappa_linear": round(kappa(both, weights=lambda i, j: abs(i - j) / 2), 3),
        "kappa_binary": round(kappa([(int(a >= 1), int(b >= 1)) for a, b in both], k=2), 3),
        "majority_higher_pct": round(100 * sum(b > a for a, b in both) / len(both), 1),
        "majority_lower_pct": round(100 * sum(b < a for a, b in both) / len(both), 1)}
    per_round = []
    votes = collections.defaultdict(dict)
    for r, rows in rounds.items():
        g = {(x["topic_id"], x["article_id"]): x["grade"] for x in rows}
        pr = [(h[k], g[k]) for k in h if k in g]
        per_round.append(kappa(pr))
        for k, v in g.items():
            votes[k][r] = v
    out["kappa_round_vs_haiku"] = {"min": round(min(per_round), 3), "max": round(max(per_round), 3)} if per_round else None
    full = [list(v.values()) for v in votes.values() if len(v) == len(rounds)]
    if full and len(rounds) > 1:
        out["deepseek_rounds"] = {"rounds": len(rounds), "pairs_all_rounds": len(full),
                                  "fleiss_kappa": round(fleiss(full), 3),
                                  "unanimous_pct": round(100 * sum(len(set(r)) == 1 for r in full) / len(full), 1),
                                  "ties": sum(1 for r in maj_rows if r.get("tie")),
                                  "missing_from_majority": len(missing)}
    # the repeat sample: second Haiku assessor, for comparison on the same pairs
    rep = {(r["topic_id"], r["article_id"]): r["grade"]
           for r in jl(os.path.join(GT, "retrieval/judgments/claude-haiku-5-5/repeat.jsonl")) if (r["topic_id"], r["article_id"]) in h}
    s = [(h[k], m[k]) for k in rep if k in m]
    if s:
        out["agreement_on_repeat_sample"] = {"pairs": len(s), "kappa_haiku_majority": round(kappa(s), 3),
                                             "kappa_haiku_haiku": round(kappa([(h[k], rep[k]) for k in rep]), 3)}
    json.dump(out, open(OUT, "w"), indent=1)
    print(json.dumps({k: v for k, v in out.items() if k != "runs"}, indent=1))
    for name in sorted(nd, key=nd.get, reverse=True):
        a, b = out["runs"]["haiku"][name], out["runs"]["deepseek"][name]
        print(f"{name:14s} haiku {a['ndcg10']:.3f} [{a['ci'][0]:.2f},{a['ci'][1]:.2f}] p={a.get('holm_p','-')}"
              f"  deepseek {b['ndcg10']:.3f} [{b['ci'][0]:.2f},{b['ci'][1]:.2f}] p={b.get('holm_p','-')}  judged {a['judged10']:.2f}")


if __name__ == "__main__":
    main()
