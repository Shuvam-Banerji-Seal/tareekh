"""Agreement of the annotators' answers, from the public ground_truth/human/ files.

Five annotators (ann1-ann5) answered three samples (pipeline/export_ground_truth.py
writes their answers to ground_truth/human/): grades of 336 qrels pairs, a hand
audit of 396 stories, and a check of 200 wire labels. Every third item has a blind
second answer. They reported using an AI assistant to understand the stories, so
the numbers here describe AI-assisted human checks.

Reported:
  relevance  the first answers against the qrels and against the DeepSeek plurality
             (Cohen's kappa, unweighted, and exact agreement), and the two answers of
             each twice-graded pair against each other
  audit      per question, the two answers of each twice-checked story
  byline     the two answers of each twice-checked label
  notes      how many notes recur word for word across annotators

The collection-level audit rates (weighted by stratum) and the byline accuracy are
e22_audit_score.py's and e23_byline_score.py's; the qrels agreement is also e11's
(JudAuthor*), which w05 compares with this one.

Usage: python3 w09_human_agreement.py [GROUND_TRUTH_DIR]
Writes paper/data/www_human.json.
"""

import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
GT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "data/release/www/ground_truth")
OUT = os.path.join(HERE, "..", "data", "www_human.json")


def load(rel):
    return [json.loads(x) for x in open(os.path.join(GT, rel), encoding="utf-8")]


def kappa(pairs):
    """Cohen's kappa, unweighted, over (a, b) pairs of any labels."""
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = collections.Counter(a for a, _ in pairs), collections.Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / n / n
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def agreement(pairs):
    return {"pairs": len(pairs), "same": sum(a == b for a, b in pairs),
            "exact_pct": round(100 * sum(a == b for a, b in pairs) / len(pairs), 4),
            "kappa": round(kappa(pairs), 6)}


def twice(rows, field):
    """(first, second) answers of the items answered twice."""
    by = collections.defaultdict(dict)
    for r in rows:
        by[r["item"]][r["role"]] = r[field]
    return [(v["first"], v["second"]) for v in by.values() if "first" in v and "second" in v]


def main():
    rel, aud, byl = load("human/relevance.jsonl"), load("human/audit.jsonl"), load("human/byline.jsonl")
    qrels = {(r["topic_id"], r["article_id"]): r["grade"] for r in load("retrieval/qrels.jsonl")}
    ds = {(r["topic_id"], r["article_id"]): r["grade"]
          for r in load("retrieval/judgments/deepseek-v4.1-flash/majority.jsonl")}
    first = [r for r in rel if r["role"] == "first"]
    out = {"annotators": sorted({r["annotator"] for r in rel + aud + byl}),
           "relevance": {"answers": len(rel), "pairs": len(first),
                         "vs_qrels": agreement([(r["grade"], qrels[(r["topic_id"], r["article_id"])]) for r in first]),
                         "vs_deepseek": agreement([(r["grade"], ds[(r["topic_id"], r["article_id"])])
                                                   for r in first if (r["topic_id"], r["article_id"]) in ds]),
                         "twice": agreement(twice(rel, "grade")),
                         "unsure": sum(r["unsure"] for r in rel)},
           "audit": {"answers": len(aud), "stories": len({r["item"] for r in aud}),
                     "twice": {q: agreement(twice(aud, q)) for q in ("is_story", "title_ok", "body_ok", "date_ok")}},
           "byline": {"answers": len(byl), "stories": len({r["item"] for r in byl}),
                      "twice": agreement(twice(byl, "label_correct"))}}
    who = collections.defaultdict(set)
    for r in rel + aud + byl:
        if r["notes"]:
            who[r["notes"]].add(r["annotator"])
    out["notes"] = {"answers_with_notes": sum(1 for r in rel + aud + byl if r["notes"]),
                    "answers": len(rel + aud + byl),
                    "shared_across_annotators": sum(1 for u in who.values() if len(u) > 1)}
    json.dump(out, open(OUT, "w"), indent=1)
    r = out["relevance"]
    print(f"relevance: {r['pairs']} pairs; vs qrels kappa {r['vs_qrels']['kappa']:.3f} "
          f"({r['vs_qrels']['exact_pct']:.1f}% exact); vs DeepSeek kappa {r['vs_deepseek']['kappa']:.3f}; "
          f"twice {r['twice']['same']}/{r['twice']['pairs']}")
    print("audit twice:", {q: f"{v['same']}/{v['pairs']}" for q, v in out["audit"]["twice"].items()})
    print("byline twice:", f"{out['byline']['twice']['same']}/{out['byline']['twice']['pairs']}")
    print("notes shared across annotators:", out["notes"]["shared_across_annotators"])


if __name__ == "__main__":
    main()
