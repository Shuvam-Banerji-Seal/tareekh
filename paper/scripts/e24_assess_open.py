"""More assessors for the retrieval pool: open models through TokenRouter.

The primary grades (e18_assess.py) come from one model family, Claude Haiku 5.5.
To see how far the qrels, and the paper's conclusions, depend on that assessor,
every pooled pair is graded again, independently, by each model in MODELS, under
the same conditions as the primary round:

  - the judging guidelines' grading section verbatim, with the v2 note
    (assess/guidelines.v2.md, as the Haiku assessors read it);
  - the topic's title, description, narrative and event dates (e18's topic_block);
  - each story's outlet, title and opening text (e18's item_block), its
    publication date withheld; stories in random order, at most BATCH per request.

The models answer one JSON line per story (grade 0-2, unsure, a short reason).
Every request and raw reply is stored under assess_open/<model>/ (prompt, reply,
time, key slot); a missing or malformed grade is asked again in a later request
holding only the missing stories, up to MAX_TRIES times, and is otherwise left
ungraded and counted. No grade is ever filled in by rule.

These are model grades, like the primary ones; they measure agreement between
assessors from different model families, not validity against people.

  python3 e24_assess_open.py probe MODEL          one batch, printed (no files)
  python3 e24_assess_open.py run MODEL ROUNDS     grade the whole pool ROUNDS times (resumable);
                                                  round r shuffles with SEED + r and samples at
                                                  TEMPERATURE, independently of the other rounds
  python3 e24_assess_open.py merge                judgments/<model>.round<r>.jsonl per round, and
                                                  judgments/<model>.majority.jsonl: the plurality
                                                  grade of the rounds, a tie going to the lower of
                                                  the tied grades (the stricter), with the vote
                                                  counts; w07 also tries ties broken upward

Keys: TOKENROUTER_API_KEY, TOKENROUTER_API_KEY_2 ... _11 in the environment
(never written to disk by this script); requests are spread over the keys.
"""

import collections
import concurrent.futures as cf
import datetime
import hashlib
import json
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e18_assess as e18  # noqa: E402  (topic_block, item_block, guidelines, NOTE_V2, paths)

BASE = "https://api.tokenrouter.com/v1/chat/completions"
MODELS = {"deepseek-v4.1-flash": "deepseek/deepseek-v4.1-flash-1017-free",
          "nemotron-3-nano-30b": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"}
BATCH, MAX_TRIES, SEED = 10, 4, 20261217
TEMPERATURE = 0.7        # independent rounds sample; at 0 they would repeat each other
OUT = os.path.join(e18.TASK, "assess_open")
JUDG = os.path.join(e18.TASK, "judgments")

RULES = """Rules:
- Read and judge every story yourself; do not grade from the title alone.
- The narrative decides. Where it says how to grade a passing mention, a story given as background, or a later follow-up, follow it.
- Same words, different event is 0, unless the narrative says otherwise: another year's floods, another election, a film or court case that only names the event.
- An anniversary piece or retrospective that carries facts about the event is 1.
- Set "unsure" to true only if the text shown cannot decide between two grades."""


def keys():
    ks = [os.environ.get("TOKENROUTER_API_KEY")] + [os.environ.get(f"TOKENROUTER_API_KEY_{i}") for i in range(2, 20)]
    ks = [k for k in ks if k]
    if not ks:
        sys.exit("no TOKENROUTER_API_KEY in the environment")
    return ks


def guidelines():
    return open(os.path.join(e18.ASSESS, "guidelines.v2.md")).read().strip()


def user_prompt(topic, items):
    blocks = "\n".join(e18.item_block(p) for p in items)
    return (f"{e18.topic_block(topic)}\n## Stories\n\n{blocks}\n"
            "Grade every story above against the topic's narrative, exactly as the guidelines say: "
            "2 relevant, 1 partly relevant, 0 not relevant. The story's publication date is withheld on "
            "purpose. Judge from what the story says, using any date printed in its text as evidence. "
            "The text shown is each story's opening, by design.\n\n" + RULES + "\n\n"
            f"Reply with exactly {len(items)} lines of JSON and nothing else, one per \"### Item\" id, like:\n"
            '{"article_id": 196457, "grade": 1, "unsure": false, "why": "anniversary essay with facts about the event"}\n'
            '"why" is at most 12 words.')


def system_prompt():
    return ("You are a relevance assessor for TAREEKH, a test collection of Indian news. "
            "These are the judging guidelines:\n\n" + guidelines())


def parse(text, want):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    got = {}
    for m in re.finditer(r"\{[^{}]*\}", text):
        try:
            r = json.loads(m.group(0))
            aid, g = int(r["article_id"]), int(r["grade"])
        except (KeyError, TypeError, ValueError):
            continue
        if aid in want and g in (0, 1, 2) and aid not in got:
            got[aid] = {"grade": g, "unsure": bool(r.get("unsure")), "why": str(r.get("why", ""))[:200]}
    return got


class Caller:
    def __init__(self, model):
        self.model, self.keys = model, keys()
        self.lock, self.i = threading.Lock(), 0

    def slot(self):
        with self.lock:
            self.i = (self.i + 1) % len(self.keys)
            return self.i

    def call(self, messages):
        for attempt in range(8):
            k = self.slot()
            body = json.dumps({"model": self.model, "messages": messages, "temperature": TEMPERATURE,
                               "max_tokens": 4000}).encode()
            req = urllib.request.Request(BASE, data=body, headers={
                "Authorization": f"Bearer {self.keys[k]}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    d = json.load(r)
                msg = d["choices"][0]["message"]
                return {"text": msg.get("content") or "", "key_slot": k, "usage": d.get("usage", {}),
                        "served_model": d.get("model")}
            except urllib.error.HTTPError as e:
                err = f"HTTP {e.code}: {e.read()[:200]!r}"
            except Exception as e:  # network, timeout, malformed reply
                err = f"{type(e).__name__}: {e}"
            time.sleep(min(60, 4 * 2 ** attempt) + random.random())
        return {"text": "", "error": err, "key_slot": k}


def batches(pool, topics, done, rnd=1):
    rng = random.Random(SEED + rnd)
    out = []
    for t in sorted(pool):
        items = [p for p in pool[t] if (t, p["article_id"]) not in done]
        rng.shuffle(items)
        for i in range(0, len(items), BATCH):
            out.append((topics[t], items[i:i + BATCH]))
    return out


def load_done(mdir):
    done = {}
    for f in sorted(os.listdir(mdir)) if os.path.isdir(mdir) else []:
        if f.endswith(".json") and not f.startswith("_"):
            r = json.load(open(os.path.join(mdir, f)))
            for aid, g in r["grades"].items():
                done.setdefault((r["topic"], int(aid)), g)
    return done


def run(name, rnd):
    model = MODELS[name]
    mdir = os.path.join(OUT, name, f"round{rnd:02d}")
    os.makedirs(mdir, exist_ok=True)
    pool = e18.read_pool()
    topics = {t["id"]: t for t in json.load(open(e18.TOPICS))}
    caller = Caller(model)
    sysmsg = system_prompt()
    total = sum(len(v) for v in pool.values())
    for tri in range(1, MAX_TRIES + 1):
        done = load_done(mdir)
        todo = batches(pool, topics, done, rnd)
        print(f"{name} round {rnd} pass {tri}: {len(done)}/{total} graded, {len(todo)} requests", flush=True)
        if not todo:
            break

        def work(job):
            topic, items = job
            user = user_prompt(topic, items)
            want = {p["article_id"] for p in items}
            t0 = time.time()
            r = caller.call([{"role": "system", "content": sysmsg}, {"role": "user", "content": user}])
            grades = parse(r["text"], want)
            bid = hashlib.sha1(f"{topic['id']}:{sorted(want)}:{rnd}:{tri}".encode()).hexdigest()[:12]
            rec = {"batch": bid, "round": rnd, "pass": tri, "topic": topic["id"], "model": model,
                   "temperature": TEMPERATURE, "ids": sorted(want),
                   "asked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                   "seconds": round(time.time() - t0, 1), "key_slot": r.get("key_slot"),
                   "served_model": r.get("served_model"), "usage": r.get("usage"), "error": r.get("error"),
                   "user_prompt": user, "reply": r["text"], "grades": {str(k): v for k, v in grades.items()}}
            json.dump(rec, open(os.path.join(mdir, f"{topic['id']}-{bid}.json"), "w"), ensure_ascii=False)
            return len(grades), len(want)

        got = asked = 0
        with cf.ThreadPoolExecutor(max_workers=3 * len(caller.keys)) as ex:
            for i, (g, w) in enumerate(ex.map(work, todo), 1):
                got, asked = got + g, asked + w
                if i % 50 == 0:
                    print(f"  {i}/{len(todo)} requests, {got}/{asked} graded", flush=True)
        print(f"  round {rnd} pass {tri} done: {got}/{asked} graded", flush=True)
    json.dump({"model": model, "system_prompt": sysmsg, "batch": BATCH, "seed": SEED + rnd,
               "temperature": TEMPERATURE, "max_tries": MAX_TRIES},
              open(os.path.join(mdir, "_settings.json"), "w"), indent=1)
    done = load_done(mdir)
    print(f"{name} round {rnd}: {len(done)}/{total} pairs graded", flush=True)


def majority(votes):
    """Plurality of the votes; a tie goes to the lower of the tied grades (the stricter)."""
    c = collections.Counter(votes)
    top = max(c.values())
    tied = sorted(g for g, n in c.items() if n == top)
    return tied[0], len(tied) > 1


def merge():
    for name, model in MODELS.items():
        base = os.path.join(OUT, name)
        if not os.path.isdir(base):
            continue
        per_pair = collections.defaultdict(dict)
        for rd in sorted(d for d in os.listdir(base) if d.startswith("round")):
            rnd = int(rd[5:])
            rows = {}
            for f in sorted(os.listdir(os.path.join(base, rd))):
                if not f.endswith(".json") or f.startswith("_"):
                    continue
                r = json.load(open(os.path.join(base, rd, f)))
                for aid, g in r["grades"].items():
                    rows.setdefault((r["topic"], int(aid)), {
                        "topic": r["topic"], "article_id": int(aid), "model": model, "round": rnd,
                        "grade": g["grade"], "unsure": g["unsure"], "raw": g["why"], "date_shown": False,
                        "at": r["asked_at"], "batch": r["batch"]})
            path = os.path.join(JUDG, f"{name}.round{rnd:02d}.jsonl")
            with open(path, "w") as fh:
                for k in sorted(rows):
                    fh.write(json.dumps(rows[k], ensure_ascii=False) + "\n")
                    per_pair[k][rnd] = rows[k]["grade"]
            print(f"{name} round {rnd}: {len(rows)} grades")
        ties = 0
        path = os.path.join(JUDG, f"{name}.majority.jsonl")
        with open(path, "w") as fh:
            for k in sorted(per_pair):
                votes = [per_pair[k][r] for r in sorted(per_pair[k])]
                g, tie = majority(votes)
                ties += tie
                fh.write(json.dumps({"topic": k[0], "article_id": k[1], "model": f"{model} (majority)",
                                     "grade": g, "votes": dict(collections.Counter(votes)),
                                     "rounds": len(votes), "tie": tie}) + "\n")
        print(f"{name} majority: {len(per_pair)} pairs, {ties} ties -> {os.path.relpath(path, e18.ROOT)}")


def probe(name):
    pool = e18.read_pool()
    topics = {t["id"]: t for t in json.load(open(e18.TOPICS))}
    items = pool["T01"][:BATCH]
    t0 = time.time()
    r = Caller(MODELS[name]).call([{"role": "system", "content": system_prompt()},
                                   {"role": "user", "content": user_prompt(topics["T01"], items)}])
    g = parse(r["text"], {p["article_id"] for p in items})
    print(f"{time.time() - t0:.1f}s served={r.get('served_model')} usage={r.get('usage')} err={r.get('error')}")
    print(r["text"][:1500])
    print(f"parsed {len(g)}/{len(items)}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "probe":
        probe(sys.argv[2])
    elif cmd == "run":
        for rnd in range(1, int(sys.argv[3]) + 1):
            run(sys.argv[2], rnd)
    elif cmd == "rounds":          # rounds MODEL R [R ...]: the given rounds, in that order
        for rnd in sys.argv[3:]:
            run(sys.argv[2], int(rnd))
    elif cmd == "merge":
        merge()
    else:
        sys.exit(__doc__)
