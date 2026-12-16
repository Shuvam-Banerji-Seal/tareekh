"""Date the query from a language model's knowledge: the obvious baseline for
the dates-removed topics.

A reviewer asked whether a system that simply knows when famous events
happened closes the gap between RM3 and the oracle prior. The dates-removed
topics keep names that imply a date (Rio Olympics, Chandrayaan-3, COVID-19
lockdown), and an instruction-tuned model may know them.

For each topic in its dates-removed form (title and description through
e05_retrieval.strip_dates, exactly the query of the nd_* runs), an open model
is asked when the event took place and answers with a start and an end date;
it sees nothing else, neither the narrative nor any story. Greedy decoding,
one answer per topic. The answer's window, from three days before its start to
thirty after its end as for every prior, re-ranks nd_rm3 with e05's prior,
giving the run nd_rm3_llm.

Model: Qwen2.5-14B-Instruct (released September 2024, so the two 2025 topics
lie past what it can know), in bf16 on the GPU, read from the local cache
(HF_HUB_CACHE; no download, no paid API).

Writes runs/nd_rm3_llm.run and llm_windows.json (each answer, the window, and
whether it meets the event's window and names its year), and keeps the answers
in llm_answers.json. Needs runs/nd_rm3.run from e16_pyserini.py. Runs in
.venv-dense.
Usage: python3 e19_query_dating.py [--answers-only]
"""

import datetime
import json
import os
import re
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from e05_retrieval import DB, TASK, TOPICS, day, prior_rerank, strip_dates, write_run  # noqa: E402

MODEL = os.environ.get("QUERY_DATING_MODEL", "Qwen/Qwen2.5-14B-Instruct")
DEVICE = os.environ.get("QUERY_DATING_DEVICE", "cuda")
PROMPT = ("The following describes a news event in India; any dates have been removed.\n\n"
          "{query}\n\n"
          "When did this event take place? Reply with JSON only, in the form "
          '{{"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}}. If you know only the month '
          "or the year, give its first and last day.")


def ask(queries):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    tok = AutoTokenizer.from_pretrained(MODEL, padding_side="left")
    model = AutoModelForCausalLM.from_pretrained(MODEL, dtype=torch.bfloat16).to(DEVICE).eval()
    out = {}
    for tid, q in queries.items():
        text = tok.apply_chat_template([{"role": "user", "content": PROMPT.format(query=q)}],
                                       tokenize=False, add_generation_prompt=True)
        enc = tok(text, return_tensors="pt").to(DEVICE)
        with torch.no_grad():
            gen = model.generate(**enc, max_new_tokens=48, do_sample=False)
        out[tid] = tok.decode(gen[0, enc["input_ids"].shape[1]:], skip_special_tokens=True).strip()
        print(tid, out[tid], flush=True)
    return out


def parse(answer):
    dates = re.findall(r"((?:19|20)\d{2})-(\d{2})-(\d{2})", answer)
    parsed = []
    for y, m, d in dates:
        try:
            parsed.append(datetime.date(int(y), int(m), int(d)))
        except ValueError:
            continue
    if not parsed:
        return None
    return min(parsed[:2]), max(parsed[:2])


def read_run(path):
    run = {}
    for line in open(path):
        tid, _, aid, _, score, _ = line.split()
        run.setdefault(tid, []).append((int(aid), float(score)))
    return run


def main():
    topics = json.load(open(TOPICS))
    queries = {t["id"]: strip_dates(t["title"]) + " " + strip_dates(t["description"]) for t in topics}
    # the answers depend only on the model, the prompt and the queries, so they
    # are kept and reused when the runs are rebuilt
    cache = os.path.join(TASK, "llm_answers.json")
    key = {"model": MODEL, "prompt": PROMPT, "queries": queries}
    if os.path.exists(cache) and json.load(open(cache)).get("key") == key:
        answers = json.load(open(cache))["answers"]
    else:
        answers = ask(queries)
        json.dump({"key": key, "answers": answers}, open(cache, "w"), indent=1)
    if "--answers-only" in sys.argv:
        return
    base = read_run(os.path.join(TASK, "runs", "nd_rm3.run"))
    conn = sqlite3.connect(f"file:{os.path.abspath(DB)}?mode=ro", uri=True)
    ids = sorted({a for r in base.values() for a, _ in r})
    dates = {}
    for i in range(0, len(ids), 900):
        chunk = ",".join(map(str, ids[i:i + 900]))
        for aid, d in conn.execute(f"SELECT article_id, published_date FROM articles WHERE article_id IN ({chunk})"):
            dates[aid] = day(d)
    results, report = {}, {}
    for t in topics:
        tid = t["id"]
        run = [(a, s, dates.get(a)) for a, s in base.get(tid, [])]
        w = parse(answers[tid])
        ev_start = day(t["event_date"]) - datetime.timedelta(days=3)
        ev_end = day(t.get("end_date") or t["event_date"]) + datetime.timedelta(days=30)
        if w:
            start, end = w[0] - datetime.timedelta(days=3), w[1] + datetime.timedelta(days=30)
            results[tid] = prior_rerank(run, start, end)
        else:
            start = end = None
            results[tid] = run
        report[tid] = {"answer": answers[tid], "window": [str(start), str(end)] if w else None,
                       "meets_event_window": bool(w and start <= ev_end and end >= ev_start),
                       "year_right": bool(w and w[0].year == day(t["event_date"]).year)}
    write_run(os.path.join(TASK, "runs", "nd_rm3_llm.run"), "nd_rm3_llm", results)
    summary = {"model": MODEL, "topics": len(topics),
               "meets_event_window": sum(r["meets_event_window"] for r in report.values()),
               "year_right": sum(r["year_right"] for r in report.values()),
               "unparsed": sum(r["window"] is None for r in report.values()), "per_topic": report}
    json.dump(summary, open(os.path.join(TASK, "llm_windows.json"), "w"), indent=1)
    print({k: v for k, v in summary.items() if k != "per_topic"})


if __name__ == "__main__":
    main()
