"""The sample of pooled pairs that the authors grade, blind to the model's
grades (not to the date), to validate the
model's judgments (docs/ecir/judging_guidelines.md, section 3).

Six pairs per topic in three strata, two each where the pool has them:
published inside the event window; outside it and graded relevant or partly
relevant by the model; outside it and graded not relevant. The middle stratum
is over-sampled because the model grades without the publication date, and a
story of another year's event that shares the topic's words is where a grade
made without the date is most likely wrong; a short stratum is filled from the
others. 336 pairs in all, in random order, with the story's date shown as the
guidelines allow, and no model grade, system or rank. The authors fill in the
grade column (0, 1 or 2) and may mark a pair unsure; the key records each
pair's stratum, so that agreement can be reported per stratum. Run after
e18_assess.py merge, since the strata need the model's grades.

Usage: python3 e12_author_sample.py
Writes data/ecir/tasks/retrieval/author_sample.csv and author_sample_key.json.
"""

import csv
import datetime
import json
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
TASK = os.path.join(ROOT, "data", "ecir", "tasks", "retrieval")
TOPICS = os.path.join(HERE, "..", "data", "ecir_topics.json")
PER_STRATUM, SEED = 2, 29
MODEL_GRADES = os.path.join(TASK, "judgments", "claude-haiku-5-5.jsonl")


def main():
    rng = random.Random(SEED)
    topics = {t["id"]: t for t in json.load(open(TOPICS))}
    model = {}
    for line in open(MODEL_GRADES):
        r = json.loads(line)
        model[(r["topic"], r["article_id"])] = r["grade"]
    by_topic, seen = {}, set()
    for line in open(os.path.join(TASK, "pool.jsonl")):
        p = json.loads(line)
        k = (p["topic"], p["article_id"])
        if k in seen or k not in model:
            continue
        seen.add(k)
        t = topics[p["topic"]]
        ev = datetime.date.fromisoformat(t["event_date"])
        end = datetime.date.fromisoformat(t.get("end_date") or t["event_date"])
        inside = False
        if p.get("date"):
            day = datetime.date.fromisoformat(p["date"][:10])
            inside = ev - datetime.timedelta(days=3) <= day <= end + datetime.timedelta(days=30)
        stratum = "inside" if inside else ("outside_relevant" if model[k] >= 1 else "outside_not_relevant")
        p["stratum"] = stratum
        by_topic.setdefault(p["topic"], {"inside": [], "outside_relevant": [], "outside_not_relevant": []})[stratum].append(p)
    picked = []
    for tid in sorted(by_topic):
        strata = by_topic[tid]
        take = []
        for name in ("inside", "outside_relevant", "outside_not_relevant"):
            take += rng.sample(strata[name], min(PER_STRATUM, len(strata[name])))
        rest = [p for name in ("outside_relevant", "inside", "outside_not_relevant") for p in strata[name] if p not in take]
        take += rest[:max(0, 3 * PER_STRATUM - len(take))]
        picked += take
    rng.shuffle(picked)
    key = {}
    path = os.path.join(TASK, "author_sample.csv")
    # never overwrite a sheet in which someone has started grading
    if os.path.exists(path) and any(r.get("grade_0_1_2", "").strip() for r in csv.DictReader(open(path, newline=""))):
        raise SystemExit(f"{os.path.relpath(path, ROOT)} already has grades; move it aside to draw a new sample")
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item", "topic_title", "description", "narrative", "event_dates",
                    "story_outlet", "story_date", "story_title", "story_text", "grade_0_1_2", "unsure", "notes"])
        for i, p in enumerate(picked, 1):
            t = topics[p["topic"]]
            key[i] = [p["topic"], p["article_id"], p["stratum"]]
            w.writerow([i, t["title"], t["description"], t["narrative"],
                        f'{t["event_date"]} to {t.get("end_date") or t["event_date"]}',
                        p["outlet"], p.get("date") or "", p.get("title") or "", p["text"], "", "", ""])
    json.dump(key, open(os.path.join(TASK, "author_sample_key.json"), "w"))
    print(f"wrote {len(picked)} items to {os.path.relpath(path, ROOT)}")


if __name__ == "__main__":
    main()
