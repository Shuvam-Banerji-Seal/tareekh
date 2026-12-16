"""A fine-tuned transformer baseline for document dating and wire attribution.

The same small encoder for both tasks, all-MiniLM-L6-v2 (a six-layer BERT,
22M parameters) with a classification head, fine-tuned on the masked text of
the released training split and evaluated on the test split, the epoch chosen
on development accuracy (training stops after PATIENCE epochs without a gain).
TRANSFORMER_MODEL names another encoder, e.g. answerdotai/ModernBERT-base with
TRANSFORMER_MAX_LEN=512; its results are stored as <task>_<model>. Small, so that it trains in minutes on a share of a GPU
(TRANSFORMER_DEVICE=cuda) or in a few hours on CPU; a larger encoder would score
higher, and the splits are released for that.

Texts are exactly those the TF-IDF baselines read: for dating, the title and
body with page-template lines removed and dates masked, as e03_dating.py
writes them to <split>_masked.jsonl; for wire attribution, the "masked" field
of the split files (e10_wire.py).

Run with the dense environment (.venv-dense) after e03_dating.py and
e10_wire.py. Writes data/ecir_transformer.json.
Usage: python3 e13_transformer.py [dating] [wire]
"""

import contextlib
import json
import os
import random
import sys
import time

import numpy as np
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
TASKS = os.path.join(ROOT, "data", "ecir", "tasks")
OUT = os.path.join(HERE, "..", "data", "ecir_transformer.json")
DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
MODEL = os.environ.get("TRANSFORMER_MODEL", DEFAULT_MODEL)
MAX_LEN = int(os.environ.get("TRANSFORMER_MAX_LEN", 256))
BATCH = int(os.environ.get("TRANSFORMER_BATCH", 32))
LR, SEED, BOOT = 5e-5, 13, 1000
# training stops when development accuracy has not improved for PATIENCE epochs;
# the best epoch on development accuracy is the one tested
EPOCHS = int(os.environ.get("TRANSFORMER_EPOCHS", 20))
PATIENCE = 3
DEVICE = os.environ.get("TRANSFORMER_DEVICE", "cpu")


def read(path):
    return [json.loads(x) for x in open(path)]


def dating_data():
    """The masked texts e03_dating.py wrote for its classifiers."""
    d = os.path.join(TASKS, "dating")
    out = {}
    for n in ("train", "dev", "test"):
        rows = read(os.path.join(d, f"{n}_masked.jsonl"))
        out[n] = ([r["text"] for r in rows], [str(r["year"]) for r in rows])
    return out


def wire_data():
    d = os.path.join(TASKS, "wire")
    return {n: ([r["masked"] for r in rows], [r["label"] for r in rows])
            for n, rows in ((n, read(os.path.join(d, f"{n}.jsonl"))) for n in ("train", "dev", "test"))}


def boot(ok):
    rng = np.random.default_rng(SEED)
    ok = np.asarray(ok, dtype=float)
    m = np.sort([ok[rng.integers(0, len(ok), len(ok))].mean() for _ in range(BOOT)])
    return [round(100 * m[int(0.025 * BOOT)], 1), round(100 * m[int(0.975 * BOOT) - 1], 1)]


def run(name, data):
    torch.manual_seed(SEED)
    random.seed(SEED)
    labels = sorted(set(data["train"][1]))
    idx = {l: i for i, l in enumerate(labels)}
    tok = AutoTokenizer.from_pretrained(MODEL)
    model = AutoModelForSequenceClassification.from_pretrained(MODEL, num_labels=len(labels)).to(DEVICE)

    # token ids without padding: each batch is padded only to its own longest text
    X = {n: tok(t, truncation=True, max_length=MAX_LEN)["input_ids"] for n, (t, _) in data.items()}
    Y = {n: torch.tensor([idx[l] for l in y]) for n, (_, y) in data.items()}
    # bfloat16 on the GPU: same optimiser and schedule, about half the memory traffic
    amp = torch.autocast("cuda", dtype=torch.bfloat16) if DEVICE.startswith("cuda") else contextlib.nullcontext()

    def batch(n, rows):
        b = tok.pad({"input_ids": [X[n][i] for i in rows]}, return_tensors="pt")
        return b["input_ids"].to(DEVICE), b["attention_mask"].to(DEVICE)

    def predict(n):
        model.eval()
        out = []
        with torch.no_grad(), amp:
            for i in range(0, len(Y[n]), 256):
                ids, mask = batch(n, range(i, min(i + 256, len(Y[n]))))
                out.append(model(input_ids=ids, attention_mask=mask).logits.argmax(-1).cpu())
        return torch.cat(out)

    opt = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=0.01)
    steps = EPOCHS * ((len(Y["train"]) + BATCH - 1) // BATCH)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / (0.06 * steps)) * max(0.0, 1 - s / steps))
    best, t0 = None, time.time()
    epoch_run = 0
    for epoch in range(EPOCHS):
        epoch_run = epoch + 1
        model.train()
        order = torch.randperm(len(Y["train"]))
        for i in range(0, len(order), BATCH):
            b = order[i:i + BATCH].tolist()
            ids, mask = batch("train", b)
            with amp:
                loss = model(input_ids=ids, attention_mask=mask, labels=Y["train"][b].to(DEVICE)).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            opt.zero_grad()
        dev_acc = float((predict("dev") == Y["dev"]).float().mean())
        print(f"{name} epoch {epoch + 1}: dev acc {dev_acc:.3f} ({time.time() - t0:.0f}s)", flush=True)
        if best is None or dev_acc > best[0]:
            best = (dev_acc, epoch + 1, predict("test"))
        elif epoch + 1 - best[1] >= PATIENCE:
            break
    dev_acc, epoch, pred = best
    ok = (pred == Y["test"]).numpy()
    res = {"model": MODEL, "device": DEVICE, "precision": "bf16" if DEVICE.startswith("cuda") else "fp32", "max_len": MAX_LEN,
           "epochs_run": epoch_run, "epochs_max": EPOCHS, "best_epoch": epoch,
           "dev_acc": round(100 * dev_acc, 1), "acc": round(100 * ok.mean(), 1), "acc_ci": boot(ok),
           "n_train": len(Y["train"]), "seconds": round(time.time() - t0)}
    res["predictions"] = [labels[i] for i in pred]
    if name == "dating":
        gold = np.array([int(labels[i]) for i in Y["test"]])
        p = np.array([int(labels[i]) for i in pred])
        res["acc1"] = round(100 * float((np.abs(gold - p) <= 1).mean()), 1)
        res["mae"] = round(float(np.abs(gold - p).mean()), 2)
        # the years in which no outlet supplies more than half of the test stories,
        # as e03_dating.outlet_controls defines them
        dpath = os.path.join(HERE, "..", "data", "ecir_dating.json")
        if os.path.exists(dpath):
            left_out = {int(y) for y in json.load(open(dpath))["results"].get("mixed_years", {}).get("years_left_out", {})}
            keep = [i for i, y in enumerate(gold) if y not in left_out]
            if left_out and keep:
                res["mixed_years_acc"] = round(100 * float((gold[keep] == p[keep]).mean()), 1)
    else:
        from sklearn.metrics import f1_score
        res["macro_f1"] = round(100 * f1_score(Y["test"].numpy(), pred.numpy(), average="macro"), 1)
    return res


def main():
    which = sys.argv[1:] or ["dating", "wire"]
    torch.set_num_threads(os.cpu_count() or 8)
    out = json.load(open(OUT)) if os.path.exists(OUT) else {}
    # results of the default encoder under the task's name, of another under name_model
    suffix = "" if MODEL == DEFAULT_MODEL else "_" + MODEL.split("/")[-1].lower().replace("-", "_")
    for name in which:
        out[name + suffix] = run(name, dating_data() if name == "dating" else wire_data())
        json.dump(out, open(OUT, "w"), indent=1)
        print(name + suffix, out[name + suffix], flush=True)


if __name__ == "__main__":
    main()
