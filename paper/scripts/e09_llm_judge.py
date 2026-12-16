"""Pre-grade the temporal-retrieval pool with an LLM, under the released
judging guidelines.

Each pooled (topic, story) pair is graded 0, 1 or 2 by a model that is given
section 1 of docs/ecir/judging_guidelines.md verbatim, the topic (title,
description, narrative and the event's dates) and the story as an assessor
sees it (title, outlet, publication date and opening text), so that a model
grade and an author grade answer the same question. Grades are model labels
until validated: the authors grade a stratified sample, blind to the model's grades,
(e12_author_sample.py), and the paper reports their agreement with the model.

The endpoint is any OpenAI-compatible chat API; the key and base URL are read
from the repository's gitignored .env (SYNTHETIC_API_KEY, SYNTHETIC_BASE_URL).
Every judgment is cached, so an interrupted run resumes where it stopped.

With --hide-date the story's publication date is withheld from the model,
for a stratified sample (--sample N per side of the event window, seeded) of
the pairs it has already graded, so that the change in grades measures how far
the model leans on the date rather than the text.

With --agreement-sample N a second judge grades only a fixed sample of N
pooled pairs on each side of the event window, enough to measure agreement.

Usage: python3 e09_llm_judge.py [--model hf:zai-org/GLM-5.3-Flash] [--workers 6]
                                [--limit N] [--dry-run] [--hide-date --sample 150]
                                [--agreement-sample 500]
Writes data/ecir/tasks/retrieval/judgments/<model>.jsonl (with --hide-date,
<model>.nodate.jsonl).
"""

import argparse
import datetime
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
TASK = os.path.join(ROOT, "data", "ecir", "tasks", "retrieval")
POOL = os.path.join(TASK, "pool.jsonl")
TOPICS = os.path.join(HERE, "..", "data", "ecir_topics.json")
GUIDE = os.path.join(ROOT, "docs", "ecir", "judging_guidelines.md")

SYSTEM = """You are a relevance assessor for a news test collection. Grade one story
against one topic, following these guidelines exactly.

{guidelines}

Answer with a single JSON object and nothing else:
{{"grade": 0, 1 or 2, "unsure": true or false}}"""

USER = """TOPIC {id}
Title: {title}
Description: {description}
Narrative: {narrative}
Event dates: {event_date} to {end_date}

STORY
Outlet: {outlet}
{published}Title: {s_title}
Text: {text}"""


def guidelines():
    text = open(GUIDE).read()
    m = re.search(r"^## 1\..*?(?=^## 2\.)", text, re.S | re.M)
    return m.group(0).strip()


def env():
    vals = {}
    path = os.path.join(ROOT, ".env")
    if os.path.exists(path):
        for line in open(path):
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.strip().split("=", 1)
                vals[k] = v
    key = os.environ.get("JUDGE_API_KEY") or vals.get("SYNTHETIC_API_KEY")
    base = os.environ.get("JUDGE_BASE_URL") or vals.get("SYNTHETIC_BASE_URL")
    if not key or not base:
        sys.exit("no SYNTHETIC_API_KEY / SYNTHETIC_BASE_URL in .env")
    return key, base.rstrip("/")


def parse(content):
    """The grade from the model's last JSON object, or None. Reasoning models
    may think aloud first, so only the final object counts."""
    content = re.sub(r"<think>.*?</think>", "", content or "", flags=re.S)
    for m in reversed(list(re.finditer(r"\{[^{}]*\"grade\"[^{}]*\}", content))):
        try:
            obj = json.loads(m.group(0))
        except ValueError:
            continue
        if obj.get("grade") in (0, 1, 2, "0", "1", "2"):
            return int(obj["grade"]), bool(obj.get("unsure", False))
    return None


def ask(key, base, model, system, user, tries=6):
    # no max_tokens: a reasoning model cut off mid-thought returns no answer
    body = json.dumps({"model": model, "temperature": 0,
                       "messages": [{"role": "system", "content": system},
                                    {"role": "user", "content": user}]}).encode()
    for attempt in range(tries):
        req = urllib.request.Request(base + "/chat/completions", data=body,
                                     headers={"Authorization": "Bearer " + key,
                                              "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                data = json.load(r)
            return data["choices"][0]["message"].get("content") or ""
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == tries - 1:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == tries - 1:
                raise
        time.sleep(min(60, 5 * 2 ** attempt))
    return ""


def in_window(p, topics):
    """Whether the story was published from three days before the event to
    thirty days after its end."""
    t = topics[p["topic"]]
    if not p.get("date"):
        return False
    try:
        d = datetime.date.fromisoformat(p["date"][:10])
    except ValueError:
        return False
    ev = datetime.date.fromisoformat(t["event_date"])
    end = datetime.date.fromisoformat(t.get("end_date") or t["event_date"])
    return ev - datetime.timedelta(days=3) <= d <= end + datetime.timedelta(days=30)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="hf:zai-org/GLM-5.3-Flash")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--hide-date", action="store_true")
    ap.add_argument("--sample", type=int, default=150, help="with --hide-date: pairs per side of the window")
    ap.add_argument("--agreement-sample", type=int, default=0,
                    help="grade only this many pooled pairs per side of the window (a second judge)")
    args = ap.parse_args()

    topics = {t["id"]: t for t in json.load(open(TOPICS))}
    system = SYSTEM.format(guidelines=guidelines())
    slug = re.sub(r"[^A-Za-z0-9.-]+", "_", args.model.split(":")[-1].split("/")[-1])
    out_dir = os.path.join(TASK, "judgments")
    os.makedirs(out_dir, exist_ok=True)
    graded_path = os.path.join(out_dir, f"{slug}.jsonl")
    out = os.path.join(out_dir, f"{slug}.nodate.jsonl" if args.hide_date else f"{slug}.jsonl")
    done = set()
    if os.path.exists(out):
        for line in open(out):
            try:
                r = json.loads(line)
            except ValueError:      # a line cut short when a run was stopped
                continue
            if r.get("grade") is not None:
                done.add((r["topic"], r["article_id"]))

    todo, seen = [], set()
    for line in open(POOL):
        p = json.loads(line)
        k = (p["topic"], p["article_id"])
        if k in done or k in seen:
            continue
        seen.add(k)
        todo.append(p)
    if args.agreement_sample and not args.hide_date:
        # a fixed stratified sample of the whole pool, so that a second judge's
        # agreement is measured inside and outside the window alike
        import random
        rng = random.Random(17)
        pool_all = sorted({(p["topic"], p["article_id"]): p for p in map(json.loads, open(POOL))}.values(),
                          key=lambda p: (p["topic"], p["article_id"]))
        sides = [[p for p in pool_all if in_window(p, topics)], [p for p in pool_all if not in_window(p, topics)]]
        picked = {(p["topic"], p["article_id"]) for side in sides
                  for p in rng.sample(side, min(args.agreement_sample, len(side)))}
        todo = [p for p in todo if (p["topic"], p["article_id"]) in picked]
    if args.hide_date:
        graded = set()
        for line in open(graded_path):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("grade") is not None:
                graded.add((r["topic"], r["article_id"]))
        import random

        def inside(p):
            t = topics[p["topic"]]
            if not p.get("date"):
                return False
            ev = datetime.date.fromisoformat(t["event_date"])
            end = datetime.date.fromisoformat(t.get("end_date") or t["event_date"])
            d = datetime.date.fromisoformat(p["date"][:10])
            return ev - datetime.timedelta(days=3) <= d <= end + datetime.timedelta(days=30)
        rng = random.Random(11)
        pool_graded = sorted((p for p in todo + [json.loads(x) for x in open(POOL)]
                              if (p["topic"], p["article_id"]) in graded), key=lambda p: (p["topic"], p["article_id"]))
        uniq = list({(p["topic"], p["article_id"]): p for p in pool_graded}.values())
        sides = [[p for p in uniq if inside(p)], [p for p in uniq if not inside(p)]]
        todo = [p for side in sides for p in rng.sample(side, min(args.sample, len(side)))
                if (p["topic"], p["article_id"]) not in done]
    if args.limit:
        todo = todo[: args.limit]
    print(f"{args.model}: {len(done)} judged, {len(todo)} to judge -> {os.path.relpath(out, ROOT)}")

    def user_msg(p):
        t = topics[p["topic"]]
        return USER.format(id=t["id"], title=t["title"], description=t["description"], narrative=t["narrative"],
                           event_date=t["event_date"], end_date=t.get("end_date") or t["event_date"],
                           outlet=p["outlet"], s_title=p["title"] or "", text=p["text"],
                           published="" if args.hide_date else f"Published: {p['date'] or 'unknown'}\n")

    if args.dry_run:
        if todo:
            print("--- system ---\n" + system + "\n--- user ---\n" + user_msg(todo[0]))
        return

    key, base = env()
    lock = threading.Lock()
    stats = {"ok": 0, "unparsed": 0, "failed": 0}

    def work(p):
        try:
            content = ask(key, base, args.model, system, user_msg(p))
            got = parse(content)
        except Exception as e:      # recorded, retried on the next run
            got, content = None, f"error: {e}"
        rec = {"topic": p["topic"], "article_id": p["article_id"], "model": args.model,
               "grade": got[0] if got else None, "unsure": got[1] if got else None,
               "raw": content[-300:], "at": datetime.datetime.now().isoformat(timespec="seconds")}
        with lock:
            with open(out, "a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            stats["ok" if got else ("failed" if content.startswith("error:") else "unparsed")] += 1
            n = sum(stats.values())
            if n % 100 == 0:
                print(f"  {n}/{len(todo)} {stats}", flush=True)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(work, todo))
    print("done", stats)


if __name__ == "__main__":
    main()
