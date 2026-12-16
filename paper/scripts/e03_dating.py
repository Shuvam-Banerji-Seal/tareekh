"""Document-dating task: build the splits from the database and run baselines.

Task. Given the text of a story, predict its year of publication.

Labels come only from evidence independent of the text: the date encoded in the
story's URL (kept only where it agrees with the stored date to within two days,
which every story has after fix_dates_from_url.py), or the publication date in
the publisher's own sitemap (collect_live.py). A date read from the page's
dateline or metadata is never a label, since the text would then contain its
own answer.

Splits. Per year, up to TEST stories for test, DEV for dev and TRAIN for
training, sampled with a fixed seed; years with fewer than MIN_YEAR labelled
stories are left out of the task. The test set is therefore balanced across
years, and accuracy is not inflated by the dense recent years.

Two text conditions. "raw" is the stored body. "masked" removes explicit date
expressions (month-day forms, numeric dates, four-digit years, IST time
stamps, Posted/Updated cues), since a dateline would otherwise give the year
away and the task would test pattern matching rather than temporal language.

Baselines.
  median      the median training year, for every story
  outlet      the commonest training year of the story's outlet: uses no text,
              and shows how much an outlet's span of coverage alone reveals
  nllr        temporal language model, normalised log-likelihood ratio of the
              story under each year's unigram model against the collection's
              (de Jong et al.; Kanhabua and Norvag), Jelinek-Mercer smoothing
  tfidf_lr    word uni- and bigram TF-IDF with multinomial logistic regression

Metrics: exact-year accuracy, accuracy within one year, mean absolute error in
years, with a 95% bootstrap interval for accuracy.

Controls added on 29 October 2026, after a reviewer's reading:
  * no story in test or dev shares a normalised headline, or most of its
    sampled 8-word shingles, with a training story (syndicated copies);
  * lines that recur in 20 or more training stories of one outlet (page
    templates, mastheads) are removed from every text before training;
  * C is chosen on the development set;
  * within-outlet test sets: for each outlet with labelled stories in at least
    15 years, up to 30 stories a year that are in no other split, so that the
    outlet cannot tell the year; the outlet prior there is a single year;
  * a learning curve of the masked classifier with 250, 1,000 and 4,000
    training stories a year;
  * accuracy without the years in which one outlet supplies more than half of
    the test stories (outlet_controls; --controls recomputes it from the saved
    predictions without retraining).
Writes data/ecir_dating.json and the split files under
../data/ecir/tasks/dating/.
"""

import collections
import json
import os
import random
import re
import sqlite3
import sys
import time
import zlib

import numpy as np
from scipy import sparse
from sklearn.feature_extraction.text import CountVectorizer, TfidfVectorizer
from sklearn.linear_model import LogisticRegression

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
from collect_era import date_from_url  # noqa: E402

DB = os.environ.get("NEWS_DB", os.path.join(ROOT, "data", "news.db"))
OUT = os.path.join(HERE, "..", "data", "ecir_dating.json")
TASK_DIR = os.path.join(ROOT, "data", "ecir", "tasks", "dating")
SEED, TRAIN, DEV, TEST, MIN_YEAR = 13, 1000, 100, 200, 400
FIRST, LAST = 1997, 2026
WITHIN_YEARS, WITHIN_PER_YEAR, WITHIN_MIN = 15, 30, 50
CURVE = (250, 1000, 4000)
DOMINANT = 0.5      # an outlet supplying more than this share of a test year
TEMPLATE_DOCS = 20
BOOT = 1000

MON = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
       r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
MASKS = [
    re.compile(r"\b(?:posted|updated|published|last updated|first published)(?:\s+on)?\s*:?", re.I),
    re.compile(rf"\b(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*,?\s+)?{MON}\s+\d{{1,2}}(?:st|nd|rd|th)?,?(?:\s+\d{{4}})?", re.I),
    re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+{MON},?(?:\s+\d{{4}})?", re.I),
    re.compile(r"\b\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4}\b"),
    re.compile(r"\b\d{1,2}[:.]\d{2}\s*(?:hrs?|am|pm|a\.m\.|p\.m\.)?\s*(?:IST)?\b", re.I),
    re.compile(r"\b(?:19|20)\d{2}s?\b"),
    re.compile(r"\bIST\b"),
]


def mask(text):
    for pat in MASKS:
        text = pat.sub(" ", text)
    return text


def labelled_stories(conn):
    """[(article_id, year, outlet, title, body)] with a text-independent date."""
    # the publisher's sitemap, either as the collector's date source or as the
    # check that verified or corrected a stored date (verify_dates_sitemap.py)
    sitemap = {aid for (aid,) in conn.execute(
        """SELECT article_id FROM provenance WHERE (parser_version LIKE 'collect_live/%'
           AND json_valid(notes) AND json_extract(notes, '$.date_source') IN ('sitemap', 'sitemap+page'))
           OR parser_version LIKE 'verify_dates_sitemap/%'""")}
    out, how = [], collections.Counter()
    for aid, url, d, slug, title, body in conn.execute(
            """SELECT a.article_id, a.canonical_url, a.published_date, o.slug, a.title, a.body_text
               FROM articles a JOIN outlets o USING(outlet_id)
               WHERE a.is_complete = 1 AND a.duplicate_of IS NULL
                 AND (a.language IS NULL OR a.language LIKE 'en%')
                 AND a.published_date GLOB '[12][0-9][0-9][0-9]-*'"""):
        u = date_from_url(url or "")
        if u and u[:4] == d[:4]:
            how["url"] += 1
        elif aid in sitemap:
            how["sitemap"] += 1
        else:
            continue
        y = int(d[:4])
        if FIRST <= y <= LAST:
            out.append((aid, y, slug, title or "", body or ""))
    return out, how


def norm_title(t):
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def shingles(body, k=8, keep=8):
    """A sample of the body's k-word shingles (those whose hash is 0 mod keep),
    enough to recognise a syndicated copy of the same story."""
    w = re.findall(r"[a-z0-9]+", (body or "").lower())
    out = set()
    for i in range(max(len(w) - k + 1, 0)):
        h = zlib.crc32(" ".join(w[i:i + k]).encode())     # stable across runs, unlike hash()
        if h % keep == 0:
            out.add(h)
    return out


class NearDup:
    """Stories already placed in a split, by headline and shingle sample."""
    def __init__(self):
        self.titles, self.index, self.size = set(), collections.defaultdict(set), {}

    def seen(self, aid, title, sh):
        if norm_title(title) and norm_title(title) in self.titles:
            return True
        if len(sh) < 3:
            return False
        hits = collections.Counter(d for h in sh for d in self.index.get(h, ()))
        return any(c >= 0.5 * min(len(sh), self.size[d]) for d, c in hits.items())

    def add(self, aid, title, sh):
        if norm_title(title):
            self.titles.add(norm_title(title))
        self.size[aid] = max(len(sh), 1)
        for h in sh:
            self.index[h].add(aid)


def split(rows, train_per_year=TRAIN):
    """Per year: test, then dev, then training stories, each kept out if it is
    a near-copy of a story already placed; then the within-outlet test sets
    from what is left. Shingle samples are computed once per candidate."""
    rng = random.Random(SEED)
    by_year = collections.defaultdict(list)
    for r in rows:
        by_year[r[1]].append(r)
    years = sorted(y for y, v in by_year.items() if len(v) >= MIN_YEAR)
    sets = {"train": [], "dev": [], "test": []}
    placed, rest = NearDup(), collections.defaultdict(list)
    order = {}
    for y in years:
        v = by_year[y]
        rng.shuffle(v)
        order[y] = v
    for name, n in (("test", TEST), ("dev", DEV), ("train", train_per_year)):
        for y in years:
            got, keep = 0, []
            for r in order[y]:
                if got >= n:
                    keep.append(r)
                    continue
                sh = shingles(r[4][:6000])
                if placed.seen(r[0], r[3], sh):
                    continue          # a copy of a story in an earlier split: dropped
                placed.add(r[0], r[3], sh)
                sets[name].append(r)
                got += 1
            order[y] = keep
    for y in years:
        rest[y] = order[y]
    return sets, years, {y: len(by_year[y]) for y in sorted(by_year)}, rest, placed


def within_outlet_sets(rest, placed, years):
    """For each outlet labelled in WITHIN_YEARS or more years (at least
    WITHIN_MIN stories each), up to WITHIN_PER_YEAR unplaced stories a year."""
    by_outlet = collections.defaultdict(lambda: collections.defaultdict(list))
    for y in years:
        for r in rest[y]:
            by_outlet[r[2]][y].append(r)
    out = {}
    for o, ys in by_outlet.items():
        good = [y for y, v in ys.items() if len(v) >= WITHIN_MIN]
        if len(good) < WITHIN_YEARS:
            continue
        chosen = []
        for y in sorted(good):
            got = 0
            for r in ys[y]:
                if got >= WITHIN_PER_YEAR:
                    break
                sh = shingles(r[4][:6000])
                if placed.seen(r[0], r[3], sh):
                    continue
                placed.add(r[0], r[3], sh)
                chosen.append(r)
                got += 1
        out[o] = chosen
    return out


def template_lines(train):
    """Lines that recur in TEMPLATE_DOCS or more training stories of one outlet."""
    count = collections.defaultdict(collections.Counter)
    for _, _, slug, t, b in train:
        for line in {x.strip() for x in b.split("\n") if x.strip()}:
            count[slug][line] += 1
    return {slug: {l for l, c in cnt.items() if c >= TEMPLATE_DOCS} for slug, cnt in count.items()}


def strip_template(slug, body, templates):
    tl = templates.get(slug)
    if not tl:
        return body
    return "\n".join(x for x in body.split("\n") if x.strip() not in tl)


def boot_acc(pred, gold, seed=SEED):
    rng = np.random.default_rng(seed)
    ok = (np.asarray(pred) == np.asarray(gold)).astype(float)
    means = np.sort([ok[rng.integers(0, len(ok), len(ok))].mean() for _ in range(BOOT)])
    return [round(100 * means[int(0.025 * BOOT)], 1), round(100 * means[int(0.975 * BOOT) - 1], 1)]


def metrics(pred, gold):
    pred, gold = np.asarray(pred), np.asarray(gold)
    err = np.abs(pred - gold)
    return {"acc": round(float((err == 0).mean()) * 100, 1),
            "acc1": round(float((err <= 1).mean()) * 100, 1),
            "mae": round(float(err.mean()), 2)}


def nllr(train_txt, train_y, test_txt, years, lam=0.9):
    vec = CountVectorizer(lowercase=True, min_df=3, max_features=200000, token_pattern=r"(?u)\b[a-z][a-z]+\b")
    Xtr = vec.fit_transform(train_txt)
    Xte = vec.transform(test_txt)
    coll = np.asarray(Xtr.sum(axis=0)).ravel() + 1.0
    p_c = coll / coll.sum()
    ys = np.asarray(train_y)
    logratio = []
    for y in years:
        cnt = np.asarray(Xtr[ys == y].sum(axis=0)).ravel()
        p_y = lam * cnt / max(cnt.sum(), 1) + (1 - lam) * p_c
        logratio.append(np.log(p_y / p_c))
    L = np.vstack(logratio).T                                  # vocab x years
    doc = sparse.diags(1.0 / np.maximum(np.asarray(Xte.sum(axis=1)).ravel(), 1)) @ Xte
    scores = doc @ L                                           # docs x years
    return [years[i] for i in np.asarray(scores).argmax(axis=1)]


def tfidf_lr(train_txt, train_y, test_txts, dev_txt=None, dev_y=None, grid=(1.0, 4.0, 16.0, 64.0)):
    """Predictions for each text list in test_txts, with C chosen on dev."""
    vec = TfidfVectorizer(lowercase=True, ngram_range=(1, 2), min_df=3, max_features=300000, sublinear_tf=True)
    Xtr = vec.fit_transform(train_txt)
    best = None
    for c in (grid if dev_txt is not None else grid[:1]):
        clf = LogisticRegression(max_iter=300, C=c, n_jobs=-1)
        clf.fit(Xtr, train_y)
        acc = float((clf.predict(vec.transform(dev_txt)) == np.asarray(dev_y)).mean()) if dev_txt is not None else 0.0
        if best is None or acc > best[0]:
            best = (acc, c, clf)
    _, c, clf = best
    return [[int(y) for y in clf.predict(vec.transform(t))] for t in test_txts], c


def outlet_controls(res, prior, med):
    """Accuracy without the years in which one outlet supplies more than half of
    the test stories (Rediff in 1998-99, The Tribune in 2000-05, ...): there the
    outlet nearly gives the year away, so the rest shows what the text adds."""
    gold, outlet = res["predictions"]["gold"], res["predictions"]["outlet"]
    by_year = collections.defaultdict(collections.Counter)
    for y, o in zip(gold, outlet):
        by_year[y][o] += 1
    dominated = {}
    for y, c in sorted(by_year.items()):
        o, n = c.most_common(1)[0]
        if n > DOMINANT * sum(c.values()):
            dominated[str(y)] = [o, round(100 * n / sum(c.values()))]
    keep = [i for i, y in enumerate(gold) if str(y) not in dominated]
    g = [gold[i] for i in keep]
    out = {"years_left_out": dominated, "n": len(keep), "years": len(set(g)),
           "chance": round(100 / len(set(g)), 1),
           "outlet": metrics([prior.get(outlet[i], med) for i in keep], g)}
    for name, preds in res["predictions"].items():
        if name in ("gold", "outlet") or len(preds) != len(gold):
            continue
        p = [preds[i] for i in keep]
        out[name] = dict(metrics(p, g), acc_ci=boot_acc(p, g))
    res["results"]["mixed_years"] = out
    res["results"].pop("tfidf_lr_masked_without_single", None)


def controls_only():
    """Recompute outlet_controls from the saved predictions and the training split."""
    res = json.load(open(OUT))
    by_outlet = collections.defaultdict(collections.Counter)
    ytr = []
    for line in open(os.path.join(TASK_DIR, "train.jsonl")):
        r = json.loads(line)
        by_outlet[r["outlet"]][r["year"]] += 1
        ytr.append(r["year"])
    prior = {o: c.most_common(1)[0][0] for o, c in by_outlet.items()}
    outlet_controls(res, prior, int(np.median(ytr)))
    with open(OUT, "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res["results"]["mixed_years"], indent=1))


def main():
    if "--controls" in sys.argv:
        return controls_only()
    t0 = time.time()
    conn = sqlite3.connect(f"file:{os.path.abspath(DB)}?mode=ro", uri=True)
    rows, how = labelled_stories(conn)
    sets, years, per_year, rest, placed = split(rows)
    within = within_outlet_sets(rest, placed, years)
    os.makedirs(TASK_DIR, exist_ok=True)
    for name, v in list(sets.items()) + [(f"within_{o}", v) for o, v in within.items()]:
        with open(os.path.join(TASK_DIR, f"{name}.jsonl"), "w") as f:
            for aid, y, slug, _, _ in v:
                f.write(json.dumps({"article_id": aid, "year": y, "outlet": slug}) + "\n")
    templates = template_lines(sets["train"])

    def text(v, cond):
        return [(t + "\n" + strip_template(o, b, templates)) if cond == "raw"
                else mask(t + "\n" + strip_template(o, b, templates)) for _, _, o, t, b in v]

    tr, dv, te = sets["train"], sets["dev"], sets["test"]
    ytr, ydv, yte = [r[1] for r in tr], [r[1] for r in dv], [r[1] for r in te]
    res = {"labels": dict(how), "labelled_per_year": per_year, "years": years,
           "n_train": len(tr), "n_dev": len(dv), "n_test": len(te),
           "n_outlets_test": len({r[2] for r in te}), "n_template_lines": sum(map(len, templates.values())),
           "within_outlets": {o: {"n": len(v), "years": len({r[1] for r in v})} for o, v in within.items()},
           "results": {}}
    med = int(np.median(ytr))
    res["results"]["median"] = metrics([med] * len(te), yte)
    by_outlet = collections.defaultdict(collections.Counter)
    for r in tr:
        by_outlet[r[2]][r[1]] += 1
    prior = {o: c.most_common(1)[0][0] for o, c in by_outlet.items()}
    res["results"]["outlet"] = metrics([prior.get(r[2], med) for r in te], yte)
    res["predictions"] = {"gold": yte, "outlet": [r[2] for r in te]}
    res["results"]["outlet"]["acc_ci"] = boot_acc([prior.get(r[2], med) for r in te], yte)
    within_names = sorted(within)
    # the masked texts, exactly as the classifiers read them, for e13_transformer.py
    for name, v in (("train", tr), ("dev", dv), ("test", te)):
        with open(os.path.join(TASK_DIR, f"{name}_masked.jsonl"), "w") as f:
            for r, t in zip(v, text(v, "masked")):
                f.write(json.dumps({"article_id": r[0], "year": r[1], "text": t}, ensure_ascii=False) + "\n")
    for cond in ("raw", "masked"):
        Ttr, Tdv, Tte = text(tr, cond), text(dv, cond), text(te, cond)
        p_nllr = nllr(Ttr, ytr, Tte, years)
        preds, c = tfidf_lr(Ttr, ytr, [Tte] + [text(within[o], cond) for o in within_names], Tdv, ydv)
        p_lr = preds[0]
        res["results"][f"nllr_{cond}"] = metrics(p_nllr, yte)
        res["results"][f"tfidf_lr_{cond}"] = dict(metrics(p_lr, yte), C=c, acc_ci=boot_acc(p_lr, yte))
        for o, p in zip(within_names, preds[1:]):
            g = [r[1] for r in within[o]]
            w = res.setdefault("within", {}).setdefault(o, {})
            w[f"tfidf_lr_{cond}"] = metrics(p, g)
            w["outlet"] = metrics([prior.get(o, med)] * len(g), g)
            w["n"], w["years"] = len(g), len(set(g))
        # kept for the confusion figure (e07_figures.py)
        res["predictions"][f"tfidf_lr_{cond}"] = p_lr
        print(cond, res["results"][f"nllr_{cond}"], res["results"][f"tfidf_lr_{cond}"], flush=True)
    outlet_controls(res, prior, med)
    # learning curve, masked text, C as chosen above
    c = res["results"]["tfidf_lr_masked"]["C"]
    res["curve"] = {}
    for n in CURVE:
        if n == TRAIN:
            res["curve"][str(n)] = dict(res["results"]["tfidf_lr_masked"], n_train=len(tr))
            continue
        s2, _, _, _, _ = split(rows, train_per_year=n)
        tr2 = s2["train"]
        (p2,), _ = tfidf_lr(text(tr2, "masked"), [r[1] for r in tr2], [text(s2["test"], "masked")], grid=(c,))
        res["curve"][str(n)] = dict(metrics(p2, [r[1] for r in s2["test"]]), n_train=len(tr2))
        print("curve", n, res["curve"][str(n)], flush=True)
    res["seconds"] = round(time.time() - t0)
    with open(OUT, "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps({k: v for k, v in res.items() if k != "labelled_per_year"}, indent=1))


if __name__ == "__main__":
    main()
