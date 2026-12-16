"""Dense re-ranking runs for the temporal retrieval task.

Run with the dense environment (.venv-dense: torch and sentence-transformers),
after e05_retrieval.py has written the BM25 runs. For each topic, the all-dates
BM25 top 1,000 is re-ranked by a bi-encoder's cosine similarity between the
topic (title and description) and the story (title and opening text), and,
as for BM25, again with the same temporal prior. The question these runs put
is whether semantic matching, without a notion of time, separates an event
from other years' events that share its words.

Models (cached locally): intfloat/multilingual-e5-large, with its "query: " and
"passage: " prefixes, and sentence-transformers/all-MiniLM-L6-v2 as a small
reference. CPU by default, so as not to compete with other jobs for the GPU;
DENSE_DEVICE=cuda runs the first-stage encoder (in full precision) and the
re-rankers (in half precision) on the GPU.

Two more runs, so that the pool does not rest on BM25's title matches alone:

  bm25_td_ce    the title-and-description BM25 run's top 100 re-ranked by a
                cross-encoder trained for passage ranking
                (cross-encoder/ms-marco-MiniLM-L-6-v2), the rest left in order
  dense_minilm  a first-stage dense run: every usable English story (title and
                opening 200 words) encoded with all-MiniLM-L6-v2 and ranked by
                cosine similarity to the topic's title and description, so its
                candidates need not share a word with the title

And, after e16_pyserini.py, the runs of the two topic forms it defines (td:
title and description as written; nd: with the dates removed):

  td_qwen, nd_qwen   the RM3 run's top 100 for that form re-ranked by a recent
                     instruction-following re-ranker (Qwen/Qwen3-Reranker-0.6B;
                     the probability it gives "yes" to whether the story
                     reports on the event), on the GPU when DENSE_DEVICE=cuda
  nd_dense           dense_minilm with the dates removed from the topic

The runs over e05's FTS5 BM25 (bm25_e5, bm25_minilm, their priors, bm25_td_ce)
are written to runs/extra, released but not pooled; dense_minilm, nd_dense,
td_qwen and nd_qwen to runs/, which e05_retrieval.py --pool pools.

Usage: python3 e06_dense.py [e5] [minilm] [ce] [dense] [qwen] [densend]
       (default: e5 minilm ce dense)
"""

import datetime
import hashlib
import json
import math
import os
import sqlite3
import sys

import numpy as np
import torch
from sentence_transformers import SentenceTransformer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e05_retrieval import strip_dates  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
DB = os.environ.get("NEWS_DB", os.path.join(ROOT, "data", "news.db"))
TOPICS = os.environ.get("ECIR_TOPICS", os.path.join(HERE, "..", "data", "ecir_topics.json"))
TASK = os.environ.get("ECIR_TASK_DIR", os.path.join(ROOT, "data", "ecir", "tasks", "retrieval"))
MODELS = {"e5": ("intfloat/multilingual-e5-large", "query: ", "passage: "),
          "minilm": ("sentence-transformers/all-MiniLM-L6-v2", "", "")}
PASSAGE_WORDS = 300
DEVICE = os.environ.get("DENSE_DEVICE", "cpu")
CE_MODEL, CE_DEPTH = "cross-encoder/ms-marco-MiniLM-L-6-v2", 100
FIRST_STAGE_WORDS, DEPTH = 200, 1000
QWEN_MODEL, QWEN_DEPTH = "Qwen/Qwen3-Reranker-0.6B", 100
QWEN_TASK = "Given the description of a news event, judge whether the news story reports on that event"
USABLE = "is_complete = 1 AND duplicate_of IS NULL AND (language IS NULL OR language LIKE 'en%')"


def write_run(name, res, sub=""):
    with open(os.path.join(TASK, "runs", sub, f"{name}.run"), "w") as f:
        for tid, run in res.items():
            for rank, (a, s) in enumerate(run, 1):
                f.write(f"{tid} Q0 {a} {rank} {s:.6f} {name}\n")


def cross_encoder_run(conn, topics):
    from sentence_transformers import CrossEncoder
    base = read_run(os.path.join(TASK, "runs", "extra", "bm25_td.run"))
    model = CrossEncoder(CE_MODEL, device="cpu", max_length=512)
    res = {}
    for tid, cand in base.items():
        t = topics[tid]
        head = cand[:CE_DEPTH]
        chunk = ",".join(map(str, head))
        text = {a: ((ti or "") + ". " + " ".join((b or "").split()[:PASSAGE_WORDS])) for a, ti, b in conn.execute(
            f"SELECT article_id, title, body_text FROM articles WHERE article_id IN ({chunk})")}
        q = t["title"] + ". " + t["description"]
        scores = model.predict([(q, text.get(a, "")) for a in head], batch_size=32, show_progress_bar=False)
        ranked = sorted(zip(head, map(float, scores)), key=lambda x: -x[1])
        low = min(s for _, s in ranked) if ranked else 0.0
        res[tid] = ranked + [(a, low - 1 - i) for i, a in enumerate(cand[CE_DEPTH:])]
    write_run("bm25_td_ce", res, "extra")
    print(f"wrote bm25_td_ce ({CE_MODEL})", flush=True)


def passages(conn, ids):
    out = {}
    for i in range(0, len(ids), 900):
        chunk = ",".join(map(str, ids[i:i + 900]))
        for a, ti, b in conn.execute(f"SELECT article_id, title, body_text FROM articles WHERE article_id IN ({chunk})"):
            out[a] = (ti or "") + ". " + " ".join((b or "").split()[:PASSAGE_WORDS])
    return out


def qwen_runs(conn, topics):
    """Qwen3-Reranker over each topic form's RM3 top 100 (the model card's prompt)."""
    from transformers import AutoModelForCausalLM, AutoTokenizer
    tok = AutoTokenizer.from_pretrained(QWEN_MODEL, padding_side="left")
    dtype = torch.bfloat16 if DEVICE.startswith("cuda") else torch.float32
    model = AutoModelForCausalLM.from_pretrained(QWEN_MODEL, torch_dtype=dtype).to(DEVICE).eval()
    yes, no = tok.convert_tokens_to_ids("yes"), tok.convert_tokens_to_ids("no")
    prefix = tok.encode("<|im_start|>system\nJudge whether the Document meets the requirements based on the Query "
                        "and the Instruct provided. Note that the answer can only be \"yes\" or \"no\".<|im_end|>\n"
                        "<|im_start|>user\n", add_special_tokens=False)
    suffix = tok.encode("<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n", add_special_tokens=False)
    max_len = 768

    @torch.no_grad()
    def score(pairs):
        out = []
        for i in range(0, len(pairs), 8):
            enc = tok([f"<Instruct>: {QWEN_TASK}\n<Query>: {q}\n<Document>: {d}" for q, d in pairs[i:i + 8]],
                      truncation="longest_first", add_special_tokens=False,
                      max_length=max_len - len(prefix) - len(suffix))
            enc["input_ids"] = [prefix + x + suffix for x in enc["input_ids"]]
            batch = tok.pad({"input_ids": enc["input_ids"]}, return_tensors="pt").to(DEVICE)
            # the next-token logits at the last position only (left padding), not the whole sequence's
            logits = model(**batch, logits_to_keep=1).logits[:, -1, [no, yes]].float()
            out.extend(torch.log_softmax(logits, dim=-1)[:, 1].exp().tolist())
        return out

    for form in ("td", "nd"):
        base = read_run(os.path.join(TASK, "runs", f"{form}_rm3.run"))
        text = passages(conn, sorted({a for c in base.values() for a in c[:QWEN_DEPTH]}))
        res = {}
        for tid, cand in base.items():
            t = topics[tid]
            q = t["title"] + ". " + t["description"] if form == "td" else \
                strip_dates(t["title"]) + ". " + strip_dates(t["description"])
            head = cand[:QWEN_DEPTH]
            ranked = sorted(zip(head, score([(q, text.get(a, "")) for a in head])), key=lambda x: -x[1])
            res[tid] = ranked + [(a, -1.0 - i) for i, a in enumerate(cand[QWEN_DEPTH:])]
        write_run(f"{form}_qwen", res)
        print(f"wrote {form}_qwen ({QWEN_MODEL}, {DEVICE})", flush=True)


def first_stage_run(conn, topics, form="td"):
    name = MODELS["minilm"][0]
    model = SentenceTransformer(name, device=DEVICE)
    model.max_seq_length = 256
    ids = [a for (a,) in conn.execute(f"SELECT article_id FROM articles WHERE {USABLE} ORDER BY article_id")]
    cache = os.path.join(TASK, "emb_minilm.npz")
    # a story's embedding depends on its text alone, so one cached for the same
    # text (by hash) is reused; new stories and repaired texts are encoded
    texts = {}
    for i in range(0, len(ids), 20000):
        chunk = ",".join(map(str, ids[i:i + 20000]))
        for a, ti, b in conn.execute(f"SELECT article_id, title, body_text FROM articles WHERE article_id IN ({chunk})"):
            texts[a] = (ti or "") + ". " + " ".join((b or "").split()[:FIRST_STAGE_WORDS])
    digest = [hashlib.sha1(texts[a].encode()).hexdigest()[:16] for a in ids]
    emb = np.zeros((len(ids), model.get_sentence_embedding_dimension()), dtype=np.float32)
    todo = list(range(len(ids)))
    if os.path.exists(cache):
        cached = np.load(cache)
        if "digest" in cached:
            row = {(a, h): i for i, (a, h) in enumerate(zip(cached["ids"].tolist(), cached["digest"].tolist()))}
            have = [k for k, a in enumerate(ids) if (a, digest[k]) in row]
            emb[have] = cached["emb"][[row[(ids[k], digest[k])] for k in have]]
            todo = [k for k, a in enumerate(ids) if (a, digest[k]) not in row]
        print(f"  {len(ids) - len(todo):,} embeddings from the cache, {len(todo):,} to encode", flush=True)
    for i in range(0, len(todo), 20000):
        ks = todo[i:i + 20000]
        emb[ks] = model.encode([texts[ids[k]] for k in ks], batch_size=128,
                               normalize_embeddings=True, show_progress_bar=False)
        print(f"  encoded {i + len(ks):,}/{len(todo):,}", flush=True)
    if todo:
        np.savez(cache, ids=np.array(ids), emb=emb, digest=np.array(digest))
    res = {}
    for tid, t in topics.items():
        text_q = t["title"] + ". " + t["description"] if form == "td" else \
            strip_dates(t["title"]) + ". " + strip_dates(t["description"])
        q = model.encode([text_q], normalize_embeddings=True)[0]
        sims = emb @ q
        top = np.argpartition(-sims, DEPTH)[:DEPTH]
        top = top[np.argsort(-sims[top])]
        res[tid] = [(ids[j], float(sims[j])) for j in top]
    rname = "dense_minilm" if form == "td" else "nd_dense"
    write_run(rname, res)
    print(f"wrote {rname} ({name}, {len(ids):,} stories)", flush=True)


def read_run(path):
    run = {}
    for line in open(path):
        t, _, a, rank, s, _ = line.split()
        run.setdefault(t, []).append(int(a))
    return run


def main():
    which = sys.argv[1:] or list(MODELS) + ["ce", "dense"]
    torch.set_num_threads(os.cpu_count() or 8)
    topics = {t["id"]: t for t in json.load(open(TOPICS))}
    conn = sqlite3.connect(f"file:{os.path.abspath(DB)}?mode=ro", uri=True)
    if "ce" in which:
        cross_encoder_run(conn, topics)
    if "dense" in which:
        first_stage_run(conn, topics)
    if "densend" in which:
        first_stage_run(conn, topics, form="nd")
    if "qwen" in which:
        qwen_runs(conn, topics)
    which = [k for k in which if k in MODELS]
    if not which:
        return
    base = read_run(os.path.join(TASK, "runs", "extra", "bm25.run"))
    ids = sorted({a for run in base.values() for a in run})
    text, dates = {}, {}
    for i in range(0, len(ids), 900):
        chunk = ",".join(map(str, ids[i:i + 900]))
        for aid, title, body, d in conn.execute(
                f"SELECT article_id, title, body_text, published_date FROM articles WHERE article_id IN ({chunk})"):
            text[aid] = ((title or "") + ". " + " ".join((body or "").split()[:PASSAGE_WORDS])).strip()
            dates[aid] = d
    for key in which:
        name, qp, pp = MODELS[key]
        model = SentenceTransformer(name, device=DEVICE)
        if DEVICE != "cpu":
            model.half()
        model.max_seq_length = 384
        doc_vec = dict(zip(ids, model.encode([pp + text.get(a, "") for a in ids], batch_size=64,
                                             normalize_embeddings=True, show_progress_bar=False)))
        runs = {f"bm25_{key}": {}, f"bm25_{key}_prior": {}}
        for tid, cand in base.items():
            t = topics[tid]
            q = model.encode([qp + t["title"] + ". " + t["description"]], normalize_embeddings=True)[0]
            scored = sorted(((a, float(np.dot(q, doc_vec[a]))) for a in cand), key=lambda x: -x[1])
            runs[f"bm25_{key}"][tid] = scored
            start = datetime.date.fromisoformat(t["event_date"]) - datetime.timedelta(days=3)
            end = datetime.date.fromisoformat(t["end_date"]) + datetime.timedelta(days=30)
            lo, hi = min(s for _, s in scored), max(s for _, s in scored)
            prior = []
            for a, s in scored:
                try:
                    d = datetime.date.fromisoformat((dates.get(a) or "")[:10])
                    gap = 0 if start <= d <= end else min(abs((d - start).days), abs((d - end).days))
                    p = math.exp(-gap / 30.0)
                except ValueError:
                    p = 0.0
                prior.append((a, (s - lo) / (hi - lo) + p if hi > lo else p))
            runs[f"bm25_{key}_prior"][tid] = sorted(prior, key=lambda x: -x[1])
        for rname, res in runs.items():
            with open(os.path.join(TASK, "runs", "extra", f"{rname}.run"), "w") as f:
                for tid, run in res.items():
                    for rank, (a, s) in enumerate(run, 1):
                        f.write(f"{tid} Q0 {a} {rank} {s:.6f} {rname}\n")
        print(f"wrote dense runs for {key} ({name})", flush=True)


if __name__ == "__main__":
    main()
