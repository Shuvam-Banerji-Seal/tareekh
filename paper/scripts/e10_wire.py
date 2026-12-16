"""Wire attribution: from a story's text, predict who wrote it, a named
journalist of the outlet or one of six news agencies.

Labels come from the typed byline (normalize_bylines.py), never from the text a
system reads, as for document dating: `person` bylines are the class `staff`,
and `wire` bylines naming PTI, ANI, IANS, Reuters, AP or AFP are that agency.
A `person` byline that also names an agency ("...; PTI") is left out: a
reviewer found agency copy, and headline fragments parsed as names, among them.
Generic credits ("Agencies"), syndicated newspapers and house credits are left
out. Stories from 2002 to 2026, the years in which agency bylines occur.

Some wire stories say who sent them, so every method is also run on masked
text, in which agency names, "with inputs from" credits and byline lines are
deleted outright: a placeholder token would itself mark the wire classes. "AP"
is deleted wherever it stands as a word, in every class alike, since credits
such as "(Photos: AP)" or "told the AP" take many forms; the abbreviation of
Andhra Pradesh goes with it. Tokens, not punctuation, reach the classifier, so the
empty "()" a deletion leaves behind is invisible to it.

Each class contributes up to 500 test, 250 development and 4,000 training
stories, drawn round-robin over its years so that no one year carries a class,
and a headline seen in one split is kept out of the others, since one agency
story printed by two outlets would otherwise be learned and then tested.

Baselines: the majority class; an outlet prior that predicts the commonest
training class of the story's outlet and reads no text; multinomial logistic
regression over word unigram and bigram TF-IDF, with C chosen on development
accuracy; and the same over character 3-5-grams, the standard
authorship-attribution features. Reported: accuracy (with a 95% bootstrap
interval) and macro-F1 on the balanced test set, and accuracy within the
Hindustan Times alone, which prints all seven classes, so that the outlet
cannot tell the class.

Controls added on 29 October 2026, after a reviewer's reading:
  * outlets that are themselves agencies (ANI's own site) are left out, since
    there the outlet is the label;
  * each year contributes at most twice its fair share of a class's training
    stories, as the test set is spread over years;
  * no story in dev or test is a near-copy (shared headline, or half of its
    sampled 8-word shingles) of one placed earlier, which catches syndicated
    copy whose headline was rewritten;
  * the masked text also loses its first and last body lines, where datelines
    ("New Delhi, Jan 5") and sign-offs ("--IANS ab/sd") sit, and desk codes;
  * a sample of 200 test bylines is written out for checking by hand.

Usage: NEWS_DB=... python3 e10_wire.py
Writes data/ecir/tasks/wire/{train,dev,test}.jsonl and data/ecir_wire.json.
"""

import collections
import csv
import json
import math
import os
import random
import re
import sqlite3
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e03_dating import NearDup, shingles  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
DB = os.environ.get("NEWS_DB", os.path.join(ROOT, "data", "news.db"))
TASK = os.path.join(ROOT, "data", "ecir", "tasks", "wire")
OUT = os.path.join(HERE, "..", "data", "ecir_wire.json")

AGENCIES = ("PTI", "ANI", "IANS", "Reuters", "AP", "AFP")
# agency names in a byline typed `person`: such stories are not `staff`
MIXED_BYLINE = re.compile(r"\b(?:PTI|ANI|IANS|Reuters|AP|AFP|UNI|Agencies|Agency|Press Trust|"
                          r"Associated Press|Agence France|Indo-Asian)\b")
CLASSES = ("staff",) + AGENCIES
FIRST_YEAR, LAST_YEAR = 2002, 2026
N_TEST, N_DEV, N_TRAIN = 500, 250, 4000
MAX_WORDS = 1500
SEED = 13
YEAR_CAP = 2.0          # a year's training share, relative to an even spread
CHAR_CHARS = 3000
AUDIT = 200
BOOT = 1000
# desk codes after a sign-off: "ab/sd" (IANS), "PTI XYZ ABC RT" (PTI)
DESK_CODES = re.compile(r"\b[a-z]{2,4}/[a-z]{2,4}(?:/[a-z]{2,4})?\b|(?:\b[A-Z]{2,4}\b\s*){2,}$")

# agency names, spelled out or abbreviated; "AP" alone is also Andhra Pradesh,
# so only its wire forms are deleted
AGENCY_RE = re.compile(
    r"\b(?:PTI|Press Trust of India|ANI|Asian News International|IANS|Indo-Asian News Service|"
    r"(?:Thomson )?Reuters|AFP|Agence France[- ]Presse|Associated Press|UNI|United News of India|"
    r"Agencies|AP)\b")
# a story naming the agency it came from, in the raw text (reported, not masked by)
OWN_NAME = {"PTI": r"\bPTI\b|Press Trust of India", "ANI": r"\bANI\b|Asian News International",
            "IANS": r"\bIANS\b|Indo-Asian News Service", "Reuters": r"\bReuters\b",
            "AP": r"\(AP\)|\bAP Photo\b|Associated Press|\bAP\s*(?=[—–-]{1,2}\s)",
            "AFP": r"\bAFP\b|Agence France[- ]Presse"}
INPUTS_RE = re.compile(r"\(?\s*with (?:additional )?(?:inputs|agency inputs|reporting) (?:from|by) [^)\n]{0,80}\)?", re.I)
BYLINE_LINE = re.compile(r"^\s*(?:by|written by|edited by|reported by|posted by|published by)\b[^\n]{0,60}$",
                         re.I | re.M)


def norm_title(t):
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def mask(text, author):
    """Title plus the body without its first and last lines, with agency
    names, credits, byline lines and desk codes deleted."""
    title, _, body = text.partition("\n")
    lines = [x for x in body.split("\n") if x.strip()]
    text = title + "\n" + "\n".join(lines[1:-1] if len(lines) > 2 else lines)
    text = DESK_CODES.sub(" ", text)
    text = BYLINE_LINE.sub(" ", text)
    for name in [a.strip() for a in (author or "").split(";") if len(a.strip()) >= 3]:
        text = text.replace(name, " ")
    text = INPUTS_RE.sub(" ", text)
    return AGENCY_RE.sub(" ", text)


def load(conn):
    by_class = collections.defaultdict(lambda: collections.defaultdict(list))
    for aid, slug, bt, author, year, title, body, url in conn.execute(
            f"""SELECT a.article_id, o.slug, a.byline_type, a.author, CAST(substr(a.published_date, 1, 4) AS INT),
                       a.title, a.body_text, a.canonical_url
                FROM articles a JOIN outlets o USING(outlet_id)
                WHERE a.is_complete = 1 AND a.duplicate_of IS NULL AND a.language = 'en'
                  AND a.byline_type IN ('person', 'wire') AND o.type IS NOT 'wire_service'
                  AND substr(a.published_date, 1, 4) BETWEEN '{FIRST_YEAR}' AND '{LAST_YEAR}'"""):
        if bt == "person" and MIXED_BYLINE.search(author or ""):
            # a person byline that also names an agency ("...; PTI"): agency copy
            # credited to a reporter, or a headline fragment parsed as a name
            by_class["_mixed"][0].append(aid)
            continue
        label = "staff" if bt == "person" else (author if author in AGENCIES else None)
        if not label or not body:
            continue
        by_class[label][year].append((aid, slug, author, year, title or "", body, url))
    return by_class


def build(by_class, rng):
    """Per class, test then dev then training stories, each drawn round-robin
    over the years (so each year gives alike until it runs out; for training, at
    most YEAR_CAP times an even share), skipping near-copies of any story
    already placed."""
    splits, placed = {"test": [], "dev": [], "train": []}, NearDup()
    for label in CLASSES:
        pools = {y: rng.sample(v, len(v)) for y, v in by_class[label].items()}
        for split, n in (("test", N_TEST), ("dev", N_DEV), ("train", N_TRAIN)):
            cap = math.ceil(YEAR_CAP * n / max(len(pools), 1)) if split == "train" else n
            taken = collections.Counter()
            got = 0
            while got < n and any(pools[y] and taken[y] < cap for y in pools):
                for y in sorted(pools):
                    if got >= n or not pools[y] or taken[y] >= cap:
                        continue
                    aid, slug, author, year, title, body, url = pools[y].pop()
                    words = body.split()[:MAX_WORDS]
                    sh = shingles(" ".join(words[:1000]))
                    if placed.seen(aid, title, sh):
                        continue
                    placed.add(aid, title, sh)
                    raw = title + "\n" + body
                    text = title + "\n" + " ".join(words)
                    splits[split].append({"id": aid, "outlet": slug, "year": year, "label": label, "url": url,
                                          "author": author, "text": text,
                                          "masked": " ".join(mask("\n".join(raw.split("\n")[:400]), author).split()[:MAX_WORDS])})
                    taken[y] += 1
                    got += 1
    return splits


def boot_acc(gold, pred):
    rng = np.random.default_rng(SEED)
    ok = (np.asarray(gold) == np.asarray(pred)).astype(float)
    m = np.sort([ok[rng.integers(0, len(ok), len(ok))].mean() for _ in range(BOOT)])
    return [round(100 * m[int(0.025 * BOOT)], 1), round(100 * m[int(0.975 * BOOT) - 1], 1)]


def evaluate(gold, pred):
    from sklearn.metrics import accuracy_score, f1_score
    return {"acc": round(100 * accuracy_score(gold, pred), 1),
            "macro_f1": round(100 * f1_score(gold, pred, labels=list(CLASSES), average="macro", zero_division=0), 1)}


def main():
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import f1_score

    rng = random.Random(SEED)
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    by_class = load(conn)
    available = {c: sum(len(v) for v in by_class[c].values()) for c in CLASSES}
    splits = build(by_class, rng)
    os.makedirs(TASK, exist_ok=True)
    for name, rows in splits.items():
        with open(os.path.join(TASK, f"{name}.jsonl"), "w") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    # bylines to check by hand: AUDIT test stories, evenly over the classes
    arng = random.Random(SEED + 1)
    audit = []
    for c in CLASSES:
        rows_c = [r for r in splits["test"] if r["label"] == c]
        audit += arng.sample(rows_c, min(len(rows_c), math.ceil(AUDIT / len(CLASSES))))
    arng.shuffle(audit)
    audit_path = os.path.join(TASK, "byline_audit.csv")
    # never overwrite a sheet in which someone has started answering
    if os.path.exists(audit_path) and any(r.get("byline_correct_y_n", "").strip()
                                          for r in csv.DictReader(open(audit_path, newline=""))):
        audit_path += ".new"
    with open(audit_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item", "article_id", "outlet", "year", "url", "stored_byline", "label", "title", "opening",
                    "byline_correct_y_n", "true_source_if_wrong", "notes"])
        for i, r in enumerate(audit[:AUDIT], 1):
            title, _, body = r["text"].partition("\n")
            w.writerow([i, r["id"], r["outlet"], r["year"], r["url"], r["author"], r["label"], title,
                        " ".join(body.split()[:80]), "", "", ""])
    train, dev, test = splits["train"], splits["dev"], splits["test"]
    gold = [r["label"] for r in test]
    result = {"classes": list(CLASSES), "years": [FIRST_YEAR, LAST_YEAR], "available": available,
              "staff_mixed_left_out": len(by_class["_mixed"][0]),
              "sizes": {k: len(v) for k, v in splits.items()},
              "test_by_class": dict(collections.Counter(gold)),
              "outlets_test": len({r["outlet"] for r in test}), "methods": {}, "predictions": {"gold": gold}}

    ht = [i for i, r in enumerate(test) if r["outlet"] == "hindustan_times"]
    result["within_ht"] = {"n": len(ht), "by_class": dict(collections.Counter(gold[i] for i in ht))}
    result["methods"]["majority"] = evaluate(gold, ["staff"] * len(test))
    by_outlet = collections.defaultdict(collections.Counter)
    for r in train:
        by_outlet[r["outlet"]][r["label"]] += 1
    prior = [by_outlet[r["outlet"]].most_common(1)[0][0] if by_outlet.get(r["outlet"]) else "staff" for r in test]
    result["methods"]["outlet_prior"] = evaluate(gold, prior)
    result["predictions"]["outlet_prior"] = prior

    result["methods"]["outlet_prior"]["acc_ci"] = boot_acc(gold, prior)
    result["methods"]["outlet_prior"]["acc_ht"] = round(100 * sum(gold[i] == prior[i] for i in ht) / len(ht), 1) if ht else None
    configs = [("text", "word", "tfidf_lr_raw"), ("masked", "word", "tfidf_lr_masked"),
               ("masked", "char", "char_lr_masked")]
    for field, kind, name in configs:
        if kind == "word":
            vec = TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_features=300000, sublinear_tf=True)
            get = lambda r: r[field]  # noqa: E731
        else:
            vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=3, max_features=500000,
                                  sublinear_tf=True, lowercase=False)
            get = lambda r: r[field][:CHAR_CHARS]  # noqa: E731
        xtr = vec.fit_transform([get(r) for r in train])
        xdv = vec.transform([get(r) for r in dev])
        xte = vec.transform([get(r) for r in test])
        ytr = [r["label"] for r in train]
        best = None
        for c in (1.0, 4.0, 16.0, 64.0):
            clf = LogisticRegression(C=c, max_iter=2000)
            clf.fit(xtr, ytr)
            acc = (clf.predict(xdv) == [r["label"] for r in dev]).mean()
            if best is None or acc > best[0]:
                best = (acc, c, clf)
        pred = list(best[2].predict(xte))
        result["methods"][name] = dict(evaluate(gold, pred), C=best[1], acc_ci=boot_acc(gold, pred),
                                       acc_ht=round(100 * sum(gold[i] == pred[i] for i in ht) / len(ht), 1) if ht else None)
        result["predictions"][name] = pred
        per = f1_score(gold, pred, labels=list(CLASSES), average=None, zero_division=0)
        result["methods"][name]["per_class_f1"] = {c: round(100 * v, 1) for c, v in zip(CLASSES, per)}
        print(f"{name}: {result['methods'][name]}", flush=True)
    # how often the raw text names the agency it came from
    named = collections.Counter()
    for r in test:
        if r["label"] != "staff" and re.search(OWN_NAME[r["label"]], r["text"]):
            named[r["label"]] += 1
    # what masking leaves: masked test stories still containing an agency's name
    result["masked_still_named"] = {c: sum(1 for r in test if r["label"] == c and re.search(OWN_NAME[c], r["masked"]))
                                    for c in AGENCIES}
    result["agency_named_pct"] = {c: round(100 * named[c] / result["test_by_class"].get(c, 1), 1) for c in AGENCIES}
    print("majority", result["methods"]["majority"], "outlet prior", result["methods"]["outlet_prior"])
    json.dump(result, open(OUT, "w"), indent=1)
    print("wrote", os.path.relpath(OUT, ROOT), result["sizes"], result["test_by_class"])


if __name__ == "__main__":
    main()
