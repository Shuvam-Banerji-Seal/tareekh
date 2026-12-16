"""How often the wire task's source labels are right, from a hand check.

The wire task labels each story from its typed byline: staff, or one of six
agencies (e10_wire.py). e10 also writes data/ecir/tasks/wire/byline_audit.csv,
200 test stories spread over the seven classes, for checking by hand (by
hand or through annotate/app.py): byline_correct_y_n, and where the label is
wrong, true_source_if_wrong (staff, an agency, or "other").

Reported once 95% of the rows are checked: the share of labels that are
right, overall (the sample is spread evenly over the classes, as the test set
is, so the unweighted share describes the test set) and per labelled class,
each with a Wilson 95% interval, and what the wrong ones really were.

Usage: python3 e23_byline_score.py
Writes paper/data/ecir_byline.json.
"""

import collections
import csv
import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
SHEET = os.environ.get("BYLINE_SHEET", os.path.join(ROOT, "data", "ecir", "tasks", "wire", "byline_audit.csv"))
OUT = os.environ.get("BYLINE_OUT", os.path.join(HERE, "..", "data", "ecir_byline.json"))


def wilson(x, n, z=1.96):
    if not n:
        return None
    p = x / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(100 * max(0.0, c - h), 1), round(100 * min(1.0, c + h), 1)]


def main():
    if not os.path.exists(SHEET):
        json.dump({"items": 0, "checked": 0, "complete": False}, open(OUT, "w"), indent=1)
        print("no byline sheet: nothing scored")
        return
    with open(SHEET, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    checked = [r for r in rows if (r.get("byline_correct_y_n") or "").strip().lower() in ("y", "n")]
    out = {"items": len(rows), "checked": len(checked), "complete": len(checked) >= 0.95 * len(rows)}
    if out["complete"]:
        ok = [r for r in checked if r["byline_correct_y_n"].strip().lower() == "y"]
        out["correct"] = len(ok)
        out["correct_pct"] = round(100 * len(ok) / len(checked), 1)
        out["correct_ci"] = wilson(len(ok), len(checked))
        out["by_label"] = {}
        for lab in sorted({r["label"] for r in checked}):
            sel = [r for r in checked if r["label"] == lab]
            x = sum(1 for r in sel if r["byline_correct_y_n"].strip().lower() == "y")
            out["by_label"][lab] = {"n": len(sel), "correct_pct": round(100 * x / len(sel), 1), "ci": wilson(x, len(sel))}
        wrong = collections.Counter((r["label"], (r.get("true_source_if_wrong") or "").strip() or "unspecified")
                                    for r in checked if r["byline_correct_y_n"].strip().lower() == "n")
        out["wrong"] = [{"label": a, "true": b, "n": n} for (a, b), n in wrong.most_common()]
    json.dump(out, open(OUT, "w"), indent=1)
    print(f"{out['checked']} of {out['items']} bylines checked; complete: {out['complete']}")
    if out["complete"]:
        print(f"  labels right: {out['correct_pct']}% {out['correct_ci']}")


if __name__ == "__main__":
    main()
