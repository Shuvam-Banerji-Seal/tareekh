"""Score a TREC run against TAREEKH's qrels, as the paper does.

nDCG@10 with the grade (0, 1, 2) as gain and log2 discount, the ideal ranking
taken from the topic's qrels; unjudged stories count as 0. Also P@10 (grade >= 1)
and the share of the top ten that is judged, which new runs should report since
the pool was built from the paper's runs. Means over the topics in the qrels.

  python pipeline/evaluate_retrieval.py ground_truth/retrieval/qrels.txt my.run
"""

import collections
import math
import statistics
import sys


def read_qrels(path):
    q = collections.defaultdict(dict)
    for line in open(path):
        t, _, d, g = line.split()
        q[t][d] = int(g)
    return q


def read_run(path):
    r = collections.defaultdict(list)
    for line in open(path):
        t, _, d, rank, score, *_ = line.split()
        r[t].append((int(rank), float(score), d))
    return {t: [d for _, _, d in sorted(v, key=lambda x: (x[0], -x[1]))] for t, v in r.items()}


def main():
    qrels, run = read_qrels(sys.argv[1]), read_run(sys.argv[2])
    nd, p10, judged = [], [], []
    for t, rel in qrels.items():
        top = run.get(t, [])[:10]
        dcg = sum(rel.get(d, 0) / math.log2(i + 2) for i, d in enumerate(top))
        ideal = sorted(rel.values(), reverse=True)[:10]
        idcg = sum(g / math.log2(i + 2) for i, g in enumerate(ideal))
        nd.append(dcg / idcg if idcg else 0.0)
        p10.append(sum(rel.get(d, 0) >= 1 for d in top) / 10)
        judged.append(sum(d in rel for d in top) / 10)
    print(f"topics {len(qrels)}  nDCG@10 {statistics.mean(nd):.3f}  P@10 {statistics.mean(p10):.3f}  "
          f"judged@10 {statistics.mean(judged):.3f}")


if __name__ == "__main__":
    main()
