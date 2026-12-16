"""Relevance assessment of the retrieval pool by Claude Haiku 5.5 assessors.

Each topic's pooled stories go to one assessor (a Claude Haiku 5.5 subagent)
as one batch: the judging guidelines, the topic, and the stories in random
order, each with its outlet, title and opening text. The story's publication
date is withheld, so that a grade rests on what the story says and cannot
favour the runs that use dates; a date printed in the text stays visible. The
assessor writes one line per story: grade 0, 1 or 2, an unsure flag, and a
reason of a few words.

A second, independent assessor grades a fixed stratified sample again (up to
REPEAT_PER_SIDE stories inside and outside each topic's event window), in
batches that hold several topics, so that the stability of the grades can be
measured.

  batches   write the first round's batches and assess/manifest.json (refuses
            once the manifest exists)
  extend    after the pool is rebuilt (e05 --pool): batches for the pooled
            pairs not yet graded, and whole-topic batches for the REGRADE
            topics, under guidelines v2; appended to the manifest
  dated     the repeat sample again, with each story's publication date shown,
            to measure what withholding the date changes
  merge     check every batch's output against the manifest and write
            judgments/claude-haiku-5-5.jsonl (the current pool's pairs; a
            later batch's grade replaces an earlier one), .repeat.jsonl and
            .dated.jsonl, in the format of e09_llm_judge.py, which e11 evaluates

Each batch is handed to one Claude Haiku 5.5 subagent, started directly with
the prompt that prompt() writes to assess/prompts/<batch>.txt, at most five at
a time; files live under data/ecir/tasks/retrieval/assess/.

The first round (30 October 2026) had two irregularities, both recorded in the
manifest. The prompts of topics T01-T41 told the assessor that a story naming
the event is 0, while every one of those topics' narratives grades a passing
mention as partly relevant; from T42 on, the prompt said that the narrative
decides. T37 was graded again under that prompt (23 of its 63 grades changed;
the first pass is in out_superseded/), 17 more (REGRADE) were graded again
whole in the second round, and the first-round grades still standing for the
other 23 (FIRST_ROUND_LEFT) in a third round (1 November 2026, `third`). The first round's prompts are kept in prompts/first_round/. And four stories that their topics' assessors skipped were
graded by a fill-in batch, C01. Guidelines v1 listed the publication date among
what the assessor sees, above the note that it is withheld; v2 corrects that
line and states that the narrative overrides the general rules.

In the second round (31 October 2026) one assessor skipped three of its
stories, and excluding The Hindu's slideshow pages moved others into the pool
after its batches were written; fill writes one batch (F1) for every pool pair
without a second-round grade, and DF1 likewise for the dated sample.
Usage: python3 e18_assess.py batches | extend | third | dated | blind | predate | fill | merge
"""

import collections
import datetime
import json
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
TASK = os.path.join(ROOT, "data", "ecir", "tasks", "retrieval")
ASSESS = os.path.join(TASK, "assess")
TOPICS = os.path.join(HERE, "..", "data", "ecir_topics.json")
GUIDE = os.path.join(ROOT, "docs", "ecir", "judging_guidelines.md")
MODEL = "claude-haiku-5-5"
PART_ITEMS, SEED, REPEAT_PER_SIDE, REPEAT_TOPICS_PER_BATCH = 30, 41, 5, 6
# the topics graded again whole in the second round: their first-round prompt
# said a story naming the event is 0 against a narrative that grades a passing
# mention 1 (T37 was redone in the first round; the rest in the third)
REGRADE = ["T02", "T05", "T10", "T12", "T13", "T20", "T24", "T25", "T26", "T27", "T28", "T32", "T33", "T34",
           "T39", "T40", "T41"]
# every topic graded again because its first prompt contradicted its narrative
PROMPT_CONFLICT = sorted(REGRADE + ["T37"])
# the first round's other topics (T01-T41): their prompts too graded a story
# that only names the event 0 ("or a story that only names the event", or "a
# film or court case that only names the event"), as did guidelines v1, while
# every one of their narratives grades a passing mention 1; the grades of the
# first round that still stood for them were graded again in a third round
# (1 November 2026), under guidelines v2
FIRST_ROUND_LEFT = [f"T{i:02d}" for i in range(1, 42) if f"T{i:02d}" not in PROMPT_CONFLICT]

NOTE = ("In this assessment the story's publication date is withheld: judge from what the story "
        "says, using any date printed in its text as evidence.")


def in_window(p, t):
    try:
        d = datetime.date.fromisoformat((p.get("date") or "")[:10])
    except ValueError:
        return False
    ev = datetime.date.fromisoformat(t["event_date"])
    end = datetime.date.fromisoformat(t.get("end_date") or t["event_date"])
    return ev - datetime.timedelta(days=3) <= d <= end + datetime.timedelta(days=30)


def topic_block(t):
    return (f"TOPIC {t['id']}\nTitle: {t['title']}\nDescription: {t['description']}\n"
            f"Narrative: {t['narrative']}\nEvent dates: {t['event_date']} to {t.get('end_date') or t['event_date']}\n")


def item_block(p, dated=False):
    text = re.sub(r"\n{2,}", "\n", p.get("text") or "").strip()
    when = f"Published: {(p.get('date') or 'unknown')[:10]}\n" if dated else ""
    return (f"### Item {p['article_id']}\nOutlet: {p['outlet']}\nTitle: {p.get('title') or ''}\n"
            f"{when}Text: {text}\n")


def write_parts(name, blocks):
    """blocks: [(header, [item text])]; parts of at most PART_ITEMS stories, each
    repeating the topic header of the stories in it."""
    os.makedirs(os.path.join(ASSESS, "batches", name), exist_ok=True)
    parts, cur, n = [], [], 0
    for header, items in blocks:
        for it in items:
            if n == PART_ITEMS:
                parts.append(cur)
                cur, n = [], 0
            if not cur or cur[-1][0] != header:
                cur.append((header, []))
            cur[-1][1].append(it)
            n += 1
    if cur:
        parts.append(cur)
    paths = []
    for i, part in enumerate(parts, 1):
        path = os.path.join(ASSESS, "batches", name, f"part{i}.md")
        with open(path, "w") as f:
            f.write(f"# Batch {name}, part {i} of {len(parts)}\n\n")
            for header, items in part:
                f.write(header + "\n## Stories\n\n" + "\n".join(items) + "\n")
        paths.append(os.path.relpath(path, ROOT))
    return paths


def guidelines_v2():
    """Section 1 of the judging guidelines as given to the second round's
    assessors (guidelines.v2.md); the first round's text stays in guidelines.md."""
    guide = re.search(r"^## 1\..*?(?=^## 2\.)", open(GUIDE).read(), re.S | re.M).group(0).strip()
    path = os.path.join(ASSESS, "guidelines.v2.md")
    with open(path, "w") as f:
        f.write(guide + "\n\n" + NOTE_V2 + "\n")
    return os.path.relpath(path, ROOT)


NOTE_V2 = ("The topic's narrative overrides the general rules above where it says how to grade a "
           "case. Unless the batch shows a publication date, it is withheld on purpose: judge from "
           "what the story says, using any date printed in its text as evidence.")


def prompt(b):
    """The subagent prompt for a batch of the second round."""
    parts = "\n".join(f"   - {p}" for p in b["parts"])
    several = len(b["topics"]) > 1
    when = ("Each story's publication date is shown. Use it as evidence, not as a rule: a story published "
            "outside the event's dates can still be relevant, and one inside them can be irrelevant."
            if b.get("dated") else
            "The story's publication date is withheld on purpose. Judge from what the story says, using any "
            "date printed in its text as evidence.")
    return f"""You are a relevance assessor for INDB, a test collection of Indian news. Use only the Read and Write tools. All paths are under {ROOT}.

1. Read the judging guidelines: {b["guidelines"]}
2. Read every part of your batch, in order:
{parts}

   {"This batch holds several topics. Each topic is printed" if several else "Each part states the topic"} (title, description, narrative, event dates), {"followed by its stories" if several else "then lists stories"} as "### Item <id>", each with its outlet, title{", publication date" if b.get("dated") else ""} and opening text.{" Grade each story against the topic printed above it." if several else ""} The text shown is each story's opening, by design.
3. Grade every story against {"its" if several else "the"} topic's narrative, exactly as the guidelines say: 2 relevant, 1 partly relevant, 0 not relevant. {when}

Rules:
- Read and judge every story yourself. Do not write or run code, scripts or keyword rules, and do not grade from the title alone.
- The narrative decides. Where it says how to grade a passing mention, a story given as background, or a later follow-up, follow it.
- Same words, different event is 0, unless the narrative says otherwise: another year's floods, another election, a film or court case that only names the event.
- An anniversary piece or retrospective that carries facts about the event is 1.
- Set "unsure" to true only if the text shown cannot decide between two grades.

Write all grades with one Write call to {b["out"]} as JSON Lines, one line per story and nothing else, like:
{{"article_id": 196457, "grade": 1, "unsure": false, "why": "anniversary essay with facts about the event"}}
"why" is at most 12 words. The file must have exactly {len(b["ids"])} lines, one for every "### Item" id in the batch. Count them and include every one.

Finish by replying with the batch name ({b["batch"]}), the number of lines you wrote, and the output path.
"""


def save_prompt(b):
    os.makedirs(os.path.join(ASSESS, "prompts"), exist_ok=True)
    path = os.path.join(ASSESS, "prompts", f"{b['batch']}.txt")
    with open(path, "w") as f:
        f.write(prompt(b))
    b["prompt"] = os.path.relpath(path, ROOT)


def read_pool():
    pool = collections.defaultdict(list)
    for line in open(os.path.join(TASK, "pool.jsonl")):
        p = json.loads(line)
        pool[p["topic"]].append(p)
    return pool


def wanted(b):
    """The (topic, article_id) pairs a batch was asked to grade."""
    if b["ids"] and isinstance(b["ids"][0], list):
        return {(t, i) for t, i in b["ids"]}
    return {(b["topics"][0], i) for i in b["ids"]}


def batch_grades(b):
    """(topic, article_id) -> (grade, unsure, why) from a batch's output file."""
    want = wanted(b)
    ids_topic = collections.defaultdict(list)
    for t, i in want:
        ids_topic[i].append(t)
    got = {}
    for r in read_out(os.path.join(ROOT, b["out"])):
        try:
            aid, g = int(r["article_id"]), int(r["grade"])
        except (KeyError, TypeError, ValueError):
            continue
        if g not in (0, 1, 2) or aid not in ids_topic:
            continue
        for t in ids_topic[aid]:
            got.setdefault((t, aid), (g, bool(r.get("unsure")), str(r.get("why", ""))[:200]))
    return got


def graded_pairs(m):
    """(topic, article_id) pairs that a primary, fill-in or extension batch graded."""
    out = set()
    for b in m["primary"] + m.get("fill", []) + m.get("extension", []):
        out.update(batch_grades(b))
    return out


def extend():
    m = json.load(open(os.path.join(ASSESS, "manifest.json")))
    topics = {t["id"]: t for t in json.load(open(TOPICS))}
    pool = read_pool()
    guide = guidelines_v2()
    graded = graded_pairs(m)
    done = {b["batch"] for b in m.get("extension", [])}
    rng = random.Random(SEED + 2)
    m.setdefault("extension", [])
    for tid in sorted(pool):
        regrade = tid in REGRADE
        name = f"{tid}-2" if regrade else f"X{tid[1:]}"
        if name in done:
            continue
        items = sorted(pool[tid] if regrade else [p for p in pool[tid] if (tid, p["article_id"]) not in graded],
                       key=lambda p: p["article_id"])
        if not items:
            continue
        rng.shuffle(items)
        parts = write_parts(name, [(topic_block(topics[tid]), [item_block(p) for p in items])])
        b = {"batch": name, "kind": "regrade" if regrade else "deeper", "topics": [tid], "parts": parts,
             "ids": [p["article_id"] for p in items], "guidelines": guide,
             "out": os.path.relpath(os.path.join(ASSESS, "out", f"{name}.jsonl"), ROOT)}
        save_prompt(b)
        m["extension"].append(b)
    json.dump(m, open(os.path.join(ASSESS, "manifest.json"), "w"), indent=1)
    new = [b for b in m["extension"] if b["batch"] not in done]
    print(f"{len(new)} batches ({sum(len(b['ids']) for b in new)} pairs): "
          f"{sum(b['kind'] == 'regrade' for b in new)} whole-topic re-grades, "
          f"{sum(b['kind'] == 'deeper' for b in new)} for the deeper pool")


def third():
    """Batches (<topic>-3) for the FIRST_ROUND_LEFT topics' pool pairs whose
    standing grade is still the first round's, under the guidelines v2 file the
    second round used (not rewritten), appended to the manifest's extension
    batches so that merge lets them replace the first round's grades."""
    m = json.load(open(os.path.join(ASSESS, "manifest.json")))
    topics = {t["id"]: t for t in json.load(open(TOPICS))}
    pool = read_pool()
    guide = os.path.relpath(os.path.join(ASSESS, "guidelines.v2.md"), ROOT)
    later = {k for b in m.get("extension", []) for k in batch_grades(b)}
    done = {b["batch"] for b in m.get("extension", [])}
    rng = random.Random(SEED + 7)
    new = []
    for tid in FIRST_ROUND_LEFT:
        name = f"{tid}-3"
        if name in done:
            continue
        items = sorted([p for p in pool[tid] if (tid, p["article_id"]) not in later], key=lambda p: p["article_id"])
        if not items:
            continue
        rng.shuffle(items)
        parts = write_parts(name, [(topic_block(topics[tid]), [item_block(p) for p in items])])
        b = {"batch": name, "kind": "regrade", "round": 3, "topics": [tid], "parts": parts,
             "ids": [p["article_id"] for p in items], "guidelines": guide,
             "out": os.path.relpath(os.path.join(ASSESS, "out", f"{name}.jsonl"), ROOT)}
        save_prompt(b)
        m["extension"].append(b)
        new.append(b)
    json.dump(m, open(os.path.join(ASSESS, "manifest.json"), "w"), indent=1)
    print(f"{len(new)} third-round batches ({sum(len(b['ids']) for b in new)} pairs): "
          + ", ".join(f"{b['batch']} {len(b['ids'])}" for b in new))


def dated():
    """The repeat sample's pairs again, each story with its publication date as
    the database now gives it."""
    import sqlite3
    m = json.load(open(os.path.join(ASSESS, "manifest.json")))
    topics = {t["id"]: t for t in json.load(open(TOPICS))}
    db = os.environ.get("NEWS_DB", os.path.join(ROOT, "data", "news.db"))
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    ids = sorted({a for r in m["repeat"] for _, a in r["ids"]})
    meta = {}
    for i in range(0, len(ids), 900):
        chunk = ",".join(map(str, ids[i:i + 900]))
        for aid, title, d, o, body in conn.execute(
                f"""SELECT a.article_id, a.title, a.published_date, o.name, substr(a.body_text, 1, 1500)
                    FROM articles a JOIN outlets o USING(outlet_id) WHERE a.article_id IN ({chunk})"""):
            meta[aid] = {"article_id": aid, "title": title, "date": d, "outlet": o, "text": body}
    guide = guidelines_v2()
    rng = random.Random(SEED + 3)
    m["dated"] = []
    for r in m["repeat"]:
        name = "D" + r["batch"][1:]
        blocks = []
        for t in r["topics"]:
            items = [meta[a] for tt, a in r["ids"] if tt == t and a in meta]
            rng.shuffle(items)
            blocks.append((topic_block(topics[t]), [item_block(p, dated=True) for p in items]))
        parts = write_parts(name, blocks)
        b = {"batch": name, "kind": "dated", "dated": True, "topics": r["topics"], "parts": parts,
             "ids": [x for x in r["ids"] if x[1] in meta], "guidelines": guide,
             "out": os.path.relpath(os.path.join(ASSESS, "out_dated", f"{name}.jsonl"), ROOT)}
        save_prompt(b)
        m["dated"].append(b)
    os.makedirs(os.path.join(ASSESS, "out_dated"), exist_ok=True)
    json.dump(m, open(os.path.join(ASSESS, "manifest.json"), "w"), indent=1)
    print(f"{len(m['dated'])} dated batches ({sum(len(b['ids']) for b in m['dated'])} pairs)")


def predate():
    """Every pooled pair graded 1 or 2 whose story was published more than a
    year before its event, graded again with the story's date shown (P<nn>):
    the stratum where grading without the date errs most (a 2019 story taken
    for 2024 coverage). Measured, not merged: the primary grades stay blind."""
    m = json.load(open(os.path.join(ASSESS, "manifest.json")))
    topics = {t["id"]: t for t in json.load(open(TOPICS))}
    pool = {(p["topic"], p["article_id"]): p for ps in read_pool().values() for p in ps}
    grades = {}
    for line in open(os.path.join(TASK, "judgments", f"{MODEL}.jsonl")):
        r = json.loads(line)
        grades[(r["topic"], r["article_id"])] = r["grade"]
    pairs = []
    for (t, a), g in sorted(grades.items()):
        p = pool.get((t, a))
        if g >= 1 and p and p.get("date"):
            if (datetime.date.fromisoformat(topics[t]["event_date"]) - datetime.date.fromisoformat(p["date"][:10])).days > 365:
                pairs.append((t, a))
    # pairs already graded with the date stay as they are; a pair that meets the
    # definition only after a later round (a grade raised to 1) gets a new batch
    done = {tuple(x) for b in m.get("predate", []) for x in b["ids"]}
    pairs = [p for p in pairs if p not in done]
    if not pairs:
        print("no new pre-event pairs")
        return
    first = len(m.get("predate", [])) + 1
    m.setdefault("predate", [])
    by_topic = collections.defaultdict(list)
    for t, a in pairs:
        by_topic[t].append(pool[(t, a)])
    rng = random.Random(SEED + 5 + first)
    cur, n = [], 0
    chunks = []
    for t in sorted(by_topic):
        if cur and n + len(by_topic[t]) > 40:
            chunks.append(cur)
            cur, n = [], 0
        cur.append(t)
        n += len(by_topic[t])
    if cur:
        chunks.append(cur)
    os.makedirs(os.path.join(ASSESS, "out_predate"), exist_ok=True)
    for i, ts in enumerate(chunks, first):
        name = f"P{i:02d}"
        blocks = []
        for t in ts:
            items = by_topic[t][:]
            rng.shuffle(items)
            blocks.append((topic_block(topics[t]), [item_block(p, dated=True) for p in items]))
        b = {"batch": name, "kind": "predate", "dated": True, "topics": ts, "parts": write_parts(name, blocks),
             "ids": [[t, p["article_id"]] for t in ts for p in by_topic[t]], "guidelines": guidelines_v2(),
             "out": os.path.relpath(os.path.join(ASSESS, "out_predate", f"{name}.jsonl"), ROOT)}
        save_prompt(b)
        m["predate"].append(b)
    json.dump(m, open(os.path.join(ASSESS, "manifest.json"), "w"), indent=1)
    print(f"{len(pairs)} pairs in {len(chunks)} batches")


def blind():
    """The dated batches again with the publication-date lines removed, for two
    independent assessors (B<nn> and BR<nn>): the same stories, text, order,
    guidelines and prompt as the dated assessor saw, so that dated against
    blind measures the date alone and blind against blind the noise."""
    m = json.load(open(os.path.join(ASSESS, "manifest.json")))
    for key, prefix, out_dir in (("blind", "B", "out_blind"), ("blind_repeat", "BR", "out_blind_repeat")):
        m[key] = []
        os.makedirs(os.path.join(ASSESS, out_dir), exist_ok=True)
        for d in m["dated"]:
            if d["kind"] != "dated":
                continue
            name = prefix + d["batch"][1:]
            os.makedirs(os.path.join(ASSESS, "batches", name), exist_ok=True)
            parts = []
            for i, src in enumerate(d["parts"], 1):
                text = open(os.path.join(ROOT, src)).read()
                text = re.sub(r"^# Batch \S+,", f"# Batch {name},", text, count=1)
                text = re.sub(r"^Published: .*\n", "", text, flags=re.M)
                path = os.path.join(ASSESS, "batches", name, f"part{i}.md")
                open(path, "w").write(text)
                parts.append(os.path.relpath(path, ROOT))
            b = {"batch": name, "kind": key, "dated": False, "topics": d["topics"], "parts": parts,
                 "ids": d["ids"], "guidelines": d["guidelines"],
                 "out": os.path.relpath(os.path.join(ASSESS, out_dir, f"{name}.jsonl"), ROOT)}
            save_prompt(b)
            m[key].append(b)
    json.dump(m, open(os.path.join(ASSESS, "manifest.json"), "w"), indent=1)
    print(f"{len(m['blind'])} + {len(m['blind_repeat'])} blind batches "
          f"({sum(len(b['ids']) for b in m['blind'])} pairs each)")


def fill():
    """One more batch for the pool pairs no batch has graded, whether a
    second-round assessor skipped them or the pool gained them later (F<n>,
    without the date, after the batches it completes), and one for those the
    dated assessors skipped (DF<n>, with the date)."""
    m = json.load(open(os.path.join(ASSESS, "manifest.json")))
    topics = {t["id"]: t for t in json.load(open(TOPICS))}
    pool = {(p["topic"], p["article_id"]): p for ps in read_pool().values() for p in ps}
    guide = guidelines_v2()
    for key, prefix, dated_ in (("extension", "F", False), ("dated", "DF", True)):
        bs = m.get(key, [])
        missing = ({k for b in bs for k in wanted(b) - set(batch_grades(b))}
                   - {k for b in bs if b["kind"] == "fill" for k in batch_grades(b)})
        if not dated_:
            # and pairs the pool gained after its batches were written (stories
            # that moved up when others were excluded)
            # that moved up when others were excluded); a REGRADE topic's pair
            # counts only once the second round has graded it
            done = {k for k in graded_pairs(m) if k[0] not in REGRADE} | {
                k for b in bs for k in batch_grades(b)}
            missing |= set(pool) - done
        missing = sorted(missing & set(pool) if not dated_ else missing)
        if not missing:
            continue
        name = f"{prefix}{sum(b['kind'] == 'fill' for b in bs) + 1}"
        if dated_:
            import sqlite3
            db = os.environ.get("NEWS_DB", os.path.join(ROOT, "data", "news.db"))
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            meta = {}
            for t, a in missing:
                row = conn.execute("""SELECT a.title, a.published_date, o.name, substr(a.body_text, 1, 1500)
                                      FROM articles a JOIN outlets o USING(outlet_id) WHERE a.article_id = ?""", (a,)).fetchone()
                meta[a] = {"article_id": a, "title": row[0], "date": row[1], "outlet": row[2], "text": row[3]}
        by_topic = collections.defaultdict(list)
        for t, a in missing:
            by_topic[t].append(meta[a] if dated_ else pool[(t, a)])
        blocks = [(topic_block(topics[t]), [item_block(p, dated=dated_) for p in ps]) for t, ps in sorted(by_topic.items())]
        b = {"batch": name, "kind": "fill", "dated": dated_, "topics": sorted(by_topic), "parts": write_parts(name, blocks),
             "ids": [list(k) for k in missing], "guidelines": guide,
             "out": os.path.relpath(os.path.join(ASSESS, "out_dated" if dated_ else "out", f"{name}.jsonl"), ROOT)}
        save_prompt(b)
        m[key].append(b)
        print(f"{name}: {len(missing)} skipped pairs over {len(by_topic)} topics")
    json.dump(m, open(os.path.join(ASSESS, "manifest.json"), "w"), indent=1)


def batches():
    if os.path.exists(os.path.join(ASSESS, "manifest.json")):
        raise SystemExit("assess/manifest.json exists: the first round is graded; use extend")
    topics = {t["id"]: t for t in json.load(open(TOPICS))}
    pool = collections.defaultdict(list)
    for line in open(os.path.join(TASK, "pool.jsonl")):
        p = json.loads(line)
        pool[p["topic"]].append(p)
    guide = re.search(r"^## 1\..*?(?=^## 2\.)", open(GUIDE).read(), re.S | re.M).group(0).strip()
    os.makedirs(ASSESS, exist_ok=True)
    with open(os.path.join(ASSESS, "guidelines.md"), "w") as f:
        f.write(guide + "\n\n" + NOTE + "\n")
    rng = random.Random(SEED)
    manifest = {"model": MODEL, "guidelines": os.path.relpath(os.path.join(ASSESS, "guidelines.md"), ROOT),
                "primary": [], "repeat": []}
    for tid in sorted(pool):
        items = sorted(pool[tid], key=lambda p: p["article_id"])
        rng.shuffle(items)
        parts = write_parts(tid, [(topic_block(topics[tid]), [item_block(p) for p in items])])
        manifest["primary"].append({"batch": tid, "topics": [tid], "parts": parts,
                                    "ids": [p["article_id"] for p in items],
                                    "out": os.path.relpath(os.path.join(ASSESS, "out", f"{tid}.jsonl"), ROOT)})
    # the repeat sample: up to REPEAT_PER_SIDE per side of each topic's window
    rrng = random.Random(SEED + 1)
    picked = {}
    for tid in sorted(pool):
        sides = [[p for p in pool[tid] if in_window(p, topics[tid])],
                 [p for p in pool[tid] if not in_window(p, topics[tid])]]
        sel = []
        for side in sides:
            side = sorted(side, key=lambda p: p["article_id"])
            sel += rrng.sample(side, min(REPEAT_PER_SIDE, len(side)))
        rrng.shuffle(sel)
        picked[tid] = sel
    tids = sorted(picked)
    for b in range(0, len(tids), REPEAT_TOPICS_PER_BATCH):
        group = tids[b:b + REPEAT_TOPICS_PER_BATCH]
        name = f"R{b // REPEAT_TOPICS_PER_BATCH + 1:02d}"
        parts = write_parts(name, [(topic_block(topics[t]), [item_block(p) for p in picked[t]]) for t in group])
        manifest["repeat"].append({"batch": name, "topics": group, "parts": parts,
                                   "ids": [[t, p["article_id"]] for t in group for p in picked[t]],
                                   "out": os.path.relpath(os.path.join(ASSESS, "out_repeat", f"{name}.jsonl"), ROOT)})
    os.makedirs(os.path.join(ASSESS, "out"), exist_ok=True)
    os.makedirs(os.path.join(ASSESS, "out_repeat"), exist_ok=True)
    json.dump(manifest, open(os.path.join(ASSESS, "manifest.json"), "w"), indent=1)
    n1 = sum(len(b["ids"]) for b in manifest["primary"])
    n2 = sum(len(b["ids"]) for b in manifest["repeat"])
    print(f"{len(manifest['primary'])} topic batches ({n1} pairs), {len(manifest['repeat'])} repeat batches ({n2} pairs)")


def read_out(path):
    rows = []
    if not os.path.exists(path):
        return rows
    for line in open(path):
        line = line.strip().rstrip(",")
        if not line.startswith("{"):
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def merge():
    m = json.load(open(os.path.join(ASSESS, "manifest.json")))
    at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    pool = {(p["topic"], p["article_id"]) for ps in read_pool().values() for p in ps}
    report = {}
    # primary grades: a later batch's grade replaces an earlier one (fill-ins,
    # then the second round's deeper and whole-topic batches)
    order = m["primary"] + m.get("fill", []) + m.get("extension", [])
    grades, source, problems = {}, {}, {}
    for b in order:
        got = batch_grades(b)
        missing = wanted(b) - set(got)
        if missing:
            problems[b["batch"]] = len(missing)
        for k, v in got.items():
            grades[k], source[k] = v, b["batch"]
    sets = {"": ({k: grades[k] for k in pool if k in grades}, False),
            ".repeat": ({k: v for b in m["repeat"] for k, v in batch_grades(b).items()}, False),
            ".dated": ({k: v for b in m.get("dated", []) for k, v in batch_grades(b).items()}, True),
            ".blind": ({k: v for b in m.get("blind", []) for k, v in batch_grades(b).items()}, False),
            ".blind_repeat": ({k: v for b in m.get("blind_repeat", []) for k, v in batch_grades(b).items()}, False),
            ".predate": ({k: v for b in m.get("predate", []) for k, v in batch_grades(b).items()}, True)}
    for b in m["repeat"] + m.get("dated", []) + m.get("blind", []) + m.get("blind_repeat", []) + m.get("predate", []):
        missing = wanted(b) - set(batch_grades(b))
        if missing:
            problems[b["batch"]] = len(missing)
    for suffix, (gs, shown) in sets.items():
        path = os.path.join(TASK, "judgments", f"{MODEL}{suffix}.jsonl")
        with open(path, "w") as f:
            for (t, aid), (g, unsure, why) in sorted(gs.items()):
                r = {"topic": t, "article_id": aid, "model": MODEL, "grade": g, "unsure": unsure, "raw": why,
                     "date_shown": shown, "at": at}
                if not suffix:
                    r["batch"] = source[(t, aid)]
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        report[suffix or "primary"] = {"graded": len(gs),
                                       "grades": dict(sorted(collections.Counter(v[0] for v in gs.values()).items()))}
    report["primary"]["pool_pairs"] = len(pool)
    report["primary"]["pool_ungraded"] = len(pool - set(grades))
    report["batches_incomplete"] = problems
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    {"batches": batches, "extend": extend, "third": third, "dated": dated, "blind": blind, "predate": predate, "fill": fill, "merge": merge}[sys.argv[1]]()
