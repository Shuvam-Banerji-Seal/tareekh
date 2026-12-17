"""Independent check of the WWW paper's numbers against the PUBLIC release file.

Nothing here reuses the code that produced the paper's macros (e01/e02/e11/...):
each quantity is recomputed from data/release/www/tareekh-v1.0.sqlite with fresh
SQL (or from the files it stores in `artefacts`), then compared with the value
the paper prints (the numbers block of latex/www/WWW-27-resource/www-main.tex). Retrieval scores
are recomputed from the shipped runs and qrels with an nDCG@10 written here;
accuracies from the shipped predictions; agreement from the shipped judgments.

Writes paper/data/www_independent_check.json and prints a table; exits 1 on a
mismatch beyond rounding.
"""

import collections
import json
import math
import os
import re
import sqlite3
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
DB = os.environ.get("INDB_RELEASE", os.path.join(ROOT, "data/release/www/tareekh-v1.0.sqlite"))
TEX = os.path.join(HERE, "..", "latex", "www", "WWW-27-resource", "www-main.tex")
OUT = os.path.join(HERE, "..", "data", "www_independent_check.json")


def paper_values():
    s = open(TEX, encoding="utf-8").read()
    out = {}
    for m in re.finditer(r"\\newcommand\{\\([A-Za-z]+)\}\{(.*)\}\s*$", s, flags=re.M):
        out[m.group(1)] = m.group(2)
    return out


def num(v):
    v = v.replace("{,}", "").replace(",", "").replace("$", "").replace("p=", "").replace("p<", "")
    try:
        return float(v)
    except ValueError:
        return None


def ndcg10(run, qrels):
    scores = []
    for t, rel in qrels.items():
        ranked = run.get(t, [])[:10]
        dcg = sum(rel.get(d, 0) / math.log2(i + 2) for i, d in enumerate(ranked))
        ideal = sorted(rel.values(), reverse=True)[:10]
        idcg = sum(g / math.log2(i + 2) for i, g in enumerate(ideal))
        scores.append(dcg / idcg if idcg else 0.0)
    return statistics.mean(scores)


def kappa(a, b):
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = collections.Counter(a), collections.Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return po, (po - pe) / (1 - pe)


def main():
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    q = lambda sql, *a: c.execute(sql, a).fetchone()[0]
    P = paper_values()
    R = {}  # recomputed: macro -> (value, decimals, note)

    S = q("SELECT COUNT(*) FROM stories WHERE is_complete=1 AND duplicate_of IS NULL")
    R["NStories"] = (S, 0, "complete, non-duplicate rows")
    R["NRowsTotal"] = (q("SELECT COUNT(*) FROM stories"), 0, "")
    R["NRowsExcluded"] = (q("SELECT COUNT(*) FROM stories WHERE is_complete=0"), 0, "")
    R["NDuplicateCaptures"] = (q("SELECT COUNT(*) FROM stories WHERE is_complete=1 AND duplicate_of IS NOT NULL"), 0, "")
    R["NStoriesEnglish"] = (q("SELECT COUNT(*) FROM corpus WHERE language='en'"), 0, "")
    named = c.execute("""SELECT o.name, COUNT(*), SUM(s.language='en') FROM corpus s JOIN outlets o USING(outlet_id)
                         GROUP BY o.outlet_id""").fetchall()
    real = [r for r in named if r[0].lower() != "unknown"]
    R["NOutletsWithStories"] = (len(real), 0, "outlets other than 'Unknown'")
    R["NOutletsThousand"] = (sum(1 for r in real if r[1] >= 1000), 0, "")
    R["NOutletsEnglish"] = (sum(1 for r in real if r[2] * 2 > r[1]), 0, "majority-English outlets")
    words = [w for (w,) in c.execute("SELECT word_count FROM corpus WHERE word_count IS NOT NULL")]
    R["WordsMillions"] = (round(sum(words) / 1e6), 0, "")
    R["NWordsMedian"] = (statistics.median(words), 0, "")
    R["PctDated"] = (100 * q("SELECT COUNT(*) FROM corpus WHERE published_date IS NOT NULL") / S, 1, "")
    R["PctTitled"] = (100 * q("SELECT COUNT(*) FROM corpus WHERE title IS NOT NULL AND trim(title)<>''") / S, 1, "")
    R["PctAuthored"] = (100 * q("SELECT COUNT(*) FROM corpus WHERE author IS NOT NULL AND trim(author)<>''") / S, 1, "")
    ev = dict(c.execute("SELECT COALESCE(date_evidence,'undated'), COUNT(*) FROM corpus GROUP BY 1"))
    for k, m in (("url", "DateEvPctUrl"), ("sitemap", "DateEvPctSitemap"), ("printed_dateline", "DateEvPctPrintedDateline"),
                 ("metadata", "DateEvPctMetadata"), ("earlier_crawl", "DateEvPctEarlierCrawl"), ("undated", "DateEvPctUndated")):
        R[m] = (100 * ev.get(k, 0) / S, 1, "")
    R["DateEvPctTextFree"] = (100 * (ev.get("url", 0) + ev.get("sitemap", 0)) / S, 1, "URL + sitemap")
    # routes, defined from the file alone: archive if a capture time or wayback source,
    # sitemap if this release's sitemap collector read it (provenance), else publisher page
    route = collections.Counter()
    for has_ts, live in c.execute("""SELECT s.wayback_timestamp IS NOT NULL OR s.source_type='wayback',
            EXISTS(SELECT 1 FROM provenance p WHERE p.article_id=s.article_id AND p.parser_version LIKE 'collect_live/%')
            FROM corpus s"""):
        route["archive" if has_ts else ("sitemap" if live else "live")] += 1
    R["SrcPctArchive"] = (100 * route["archive"] / S, 1, "")
    R["SrcPctSitemap"] = (100 * route["sitemap"] / S, 1, "")
    R["SrcPctLive"] = (100 * route["live"] / S, 1, "")
    ex = dict(c.execute("SELECT exclusion_reason, COUNT(*) FROM stories WHERE is_complete=0 GROUP BY 1"))
    for k, m in (("cloudflare_labyrinth", "ExclCloudflareLabyrinth"), ("section_or_index", "ExclSectionOrIndex"),
                 ("shared_boilerplate", "ExclSharedBoilerplate"), ("fabricated", "ExclFabricated")):
        R[m] = (ex.get(k, 0), 0, "")
    R["NReleaseSensitive"] = (q("SELECT COUNT(*) FROM corpus WHERE sensitive_topic=1"), 0, "")
    top = [n for (n,) in c.execute("SELECT COUNT(*) n FROM corpus GROUP BY outlet_id ORDER BY n DESC LIMIT 3")]
    R["PctTopThreeOutlets"] = (100 * sum(top) / S, 0, "")
    R["PctRecentTwoYears"] = (100 * q("SELECT COUNT(*) FROM corpus WHERE substr(published_date,1,4) IN ('2025','2026')") / S, 0, "")
    cells = c.execute("""SELECT outlet_id, substr(published_date,1,4) y, COUNT(*) n FROM corpus
                         WHERE CAST(substr(published_date,1,4) AS INT) BETWEEN 1997 AND 2026
                         GROUP BY 1, 2 HAVING n >= 30""").fetchall()
    R["NCellsThirty"] = (len(cells), 0, "(outlet, year) cells with >= 30, 1997-2026")
    per_outlet = collections.Counter(o for o, _, _ in cells)
    R["NOutletsFifteenYears"] = (sum(1 for v in per_outlet.values() if v >= 15), 0, "")
    R["JanOneAfter"] = (q("SELECT COUNT(*) FROM corpus WHERE substr(published_date,6,5)='01-01'"), 0, "stories now dated 1 January")

    # tasks
    R["DatNTest"] = (q("SELECT COUNT(*) FROM dating_examples WHERE split='test'"), 0, "")
    R["DatNYears"] = (q("SELECT COUNT(DISTINCT year) FROM dating_examples WHERE split='test'"), 0, "")
    R["DatNOutlets"] = (q("SELECT COUNT(DISTINCT outlet) FROM dating_examples WHERE split='test'"), 0, "")
    R["WireNPerClass"] = (q("SELECT MIN(n) FROM (SELECT COUNT(*) n FROM wire_examples WHERE split='test' GROUP BY label)"), 0, "")
    R["RetNTopics"] = (q("SELECT COUNT(*) FROM retrieval_topics"), 0, "")
    R["RetNSubjectAreas"] = (q("SELECT COUNT(DISTINCT category) FROM retrieval_topics"), 0, "")
    R["JudPoolPairs"] = (q("SELECT COUNT(*) FROM retrieval_qrels"), 0, "")
    R["RetNRuns"] = (q("SELECT COUNT(DISTINCT run) FROM retrieval_runs WHERE in_paper=1"), 0, "")
    pooled = q("""SELECT COUNT(*) FROM (SELECT DISTINCT topic_id, article_id FROM retrieval_runs
                  WHERE in_paper=1 AND rank <= 30)""")
    R["_PoolFromRunsTop30"] = (pooled, 0, "union of top-30 of the paper's runs (should equal the qrels)")

    art = lambda path: c.execute("SELECT content FROM artefacts WHERE path=?", (path,)).fetchone()[0]
    # dating accuracies from the shipped predictions
    dres = json.loads(art("tasks/dating/results.json"))
    tres = json.loads(art("tasks/transformer_results.json"))
    gold = [int(g) for g in dres["predictions"]["gold"]]
    outl = dres["predictions"]["outlet"]
    test = c.execute("SELECT year, outlet FROM dating_examples WHERE split='test' ORDER BY rowid").fetchall()
    R["_DatingGoldMatchesTable"] = (int([y for y, _ in test] == gold), 0, "1 if the shipped gold equals dating_examples(test)")
    by_year = collections.defaultdict(collections.Counter)
    for (y, o) in test:
        by_year[y][o] += 1
    mixed = {y for y, cnt in by_year.items() if max(cnt.values()) * 2 <= sum(cnt.values())}
    acc = lambda pred, idx=None: 100 * statistics.mean(
        int(int(p) == g) for i, (p, g) in enumerate(zip(pred, gold)) if idx is None or gold[i] in idx)
    R["DatTfidfLrMaskedAcc"] = (acc(dres["predictions"]["tfidf_lr_masked"]), 1, "")
    R["DatMixedMaskedAcc"] = (acc(dres["predictions"]["tfidf_lr_masked"], mixed), 1, "years no outlet supplies > half")
    R["DatMixedYears"] = (len(mixed), 0, "")
    R["TrDatingModernbertBaseAcc"] = (acc(tres["dating_modernbert_base"]["predictions"]), 1, "")
    R["TrDatingModernbertBaseMixedAcc"] = (acc(tres["dating_modernbert_base"]["predictions"], mixed), 1, "")
    R["TrDatingAcc"] = (acc(tres["dating"]["predictions"]), 1, "MiniLM")
    R["TrDatingMixedAcc"] = (acc(tres["dating"]["predictions"], mixed), 1, "MiniLM")
    # outlet prior: the most common training year of the story's outlet
    train = collections.defaultdict(collections.Counter)
    for y, o in c.execute("SELECT year, outlet FROM dating_examples WHERE split='train'"):
        train[o][y] += 1
    overall = collections.Counter(y for cnt in train.values() for y in cnt.elements()).most_common(1)[0][0]
    prior = [max(train[o].items(), key=lambda kv: (kv[1], -kv[0]))[0] if o in train else overall for _, o in test]
    R["DatOutletAcc"] = (acc(prior), 1, "outlet prior recomputed (tie-break: earliest year)")
    R["DatMixedPrior"] = (acc(prior, mixed), 1, "")

    wres = json.loads(art("tasks/wire/results.json"))
    wg = wres["predictions"]["gold"]
    wacc = lambda pred: 100 * statistics.mean(int(p == g) for p, g in zip(pred, wg))
    wtest = [l for (l,) in c.execute("SELECT label FROM wire_examples WHERE split='test' ORDER BY rowid")]
    R["_WireGoldMatchesTable"] = (int(wtest == wg), 0, "1 if the shipped gold equals wire_examples(test)")
    R["WireOutletPriorAcc"] = (wacc(wres["predictions"]["outlet_prior"]), 1, "")
    R["WireTfidfLrMaskedAcc"] = (wacc(wres["predictions"]["tfidf_lr_masked"]), 1, "")
    R["WireTfidfLrRawAcc"] = (wacc(wres["predictions"]["tfidf_lr_raw"]), 1, "")
    R["WireCharLrMaskedAcc"] = (wacc(wres["predictions"]["char_lr_masked"]), 1, "")
    R["TrWireModernbertBaseAcc"] = (wacc(tres["wire_modernbert_base"]["predictions"]), 1, "")

    # retrieval: nDCG@10 from the shipped runs and qrels
    qrels = collections.defaultdict(dict)
    for t, d, g in c.execute("SELECT topic_id, article_id, grade FROM retrieval_qrels"):
        qrels[t][d] = g
    runs = collections.defaultdict(lambda: collections.defaultdict(list))
    for r, t, d in c.execute("SELECT run, topic_id, article_id FROM retrieval_runs WHERE in_paper=1 ORDER BY run, topic_id, rank"):
        runs[r][t].append(d)
    for r, m in (("nd_bm25", "JudNdBmTwoFiveNdcg"), ("nd_rm3", "JudNdRmThreeNdcg"), ("nd_dense", "JudNdDenseNdcg"),
                 ("nd_qwen", "JudNdQwenNdcg"), ("nd_rm3_tfb", "JudNdRmThreeTfbNdcg"), ("nd_rm3_llm", "JudNdRmThreeLlmNdcg"),
                 ("nd_rm3_prior", "JudNdRmThreePriorNdcg"), ("td_bm25", "JudTdBmTwoFiveNdcg"), ("td_rm3", "JudTdRmThreeNdcg"),
                 ("td_qwen", "JudTdQwenNdcg"), ("td_rm3_text", "JudTdRmThreeTextNdcg"), ("td_rm3_prior", "JudTdRmThreePriorNdcg")):
        R[m] = (ndcg10(runs[r], qrels), 3, f"run {r}")
    # the paper's table prints the same scores under its own names (w07 computes them from the
    # ground_truth files); check those too, and the DeepSeek-majority column from its file
    ids = {"nd_bm25": "NdBm", "td_bm25": "TdBm", "nd_rm3": "NdRm", "td_rm3": "TdRm", "nd_dense": "NdDense",
           "dense_minilm": "TdDense", "nd_qwen": "NdQwen", "td_qwen": "TdQwen", "nd_rm3_tfb": "NdTfb",
           "nd_rm3_llm": "NdLlm", "td_rm3_text": "TdText", "nd_rm3_prior": "NdOracle", "td_rm3_prior": "TdOracle"}
    for r, k in ids.items():
        R[f"RelH{k}"] = (ndcg10(runs[r], qrels), 3, f"run {r}")
    mpath = os.path.join(ROOT, "data/release/www/ground_truth/retrieval/judgments/deepseek-v4.1-flash/majority.jsonl")
    if os.path.exists(mpath):
        maj = collections.defaultdict(dict)
        for line in open(mpath):
            x = json.loads(line)
            maj[x["topic_id"]][x["article_id"]] = x["grade"]
        for r, k in ids.items():
            R[f"RelD{k}"] = (ndcg10(runs[r], maj), 3, f"run {r}, DeepSeek majority")
        pairs = [(qrels[t][d], maj[t][d]) for t in qrels for d in qrels[t] if d in maj.get(t, {})]
        po2, k2 = kappa([a for a, _ in pairs], [b for _, b in pairs])
        R["RelDsKappa"] = (k2, 2, "qrels vs DeepSeek majority, unweighted")
        R["RelDsExact"] = (100 * po2, 0, "")
    # self-consistency: main grades against the blind re-grade
    main = {(t, d): g for t, d, g in c.execute("SELECT topic_id, article_id, grade FROM retrieval_judgments WHERE round='main'")}
    rep = [(main.get((t, d)), g) for t, d, g in c.execute(
        "SELECT topic_id, article_id, grade FROM retrieval_judgments WHERE round='repeat'") if (t, d) in main and g is not None]
    po, k = kappa([a for a, _ in rep], [b for _, b in rep])
    R["JudAgreePairs"] = (len(rep), 0, "repeat round pairs with a main grade")
    R["JudExactPct"] = (100 * po, 0, "")
    R["JudKappa"] = (k, 2, "unweighted Cohen's kappa")

    # re-fetch check, from the stored sample
    rows = [json.loads(l) for l in art("checks/refetch_sample.jsonl").splitlines() if l.strip()]
    main_rows = [r for r in rows if r["stratum"] != "earlier_crawl_archived"]
    fetched = [r for r in main_rows if r["outcome"] == "fetched"]
    R["RefetchSampled"] = (len(main_rows), 0, "")
    R["RefetchFetched"] = (len(fetched), 0, "")
    for thr in (0.5, 0.8, 0.9):
        R[f"_RefetchTextShare>={thr}"] = (100 * sum((r.get("text_share") or 0) >= thr for r in fetched) / len(fetched), 0, "")
    rb = json.loads(art("checks/robots_check.json"))
    R["RelRobotsReadable"] = (rb["checked"] - rb["unread_stories"], 0, "")
    R["RelRobotsUnread"] = (rb["unread_stories"], 0, "")
    evs = json.loads(art("checks/events.json"))
    R["_EventsJsonKeys"] = (len(evs), 0, "")

    report, bad = [], []
    for m, (v, dec, note) in sorted(R.items()):
        pv = P.get(m)
        shown = round(v, dec) if dec else round(v)
        ok = None
        if pv is not None and num(pv) is not None:
            ok = abs(num(pv) - shown) <= (10 ** -dec if dec else 0) + 1e-9
            if not ok:
                bad.append(m)
        report.append({"macro": m, "paper": pv, "recomputed": shown, "ok": ok, "note": note})
        flag = {True: "ok", False: "MISMATCH", None: "--"}[ok]
        print(f"{flag:9s} {m:32s} paper={pv!s:>14s} recomputed={shown!s:>12s} {note}")
    json.dump(report, open(OUT, "w"), indent=1)
    print(f"\n{sum(r['ok'] is True for r in report)} match, {len(bad)} mismatch, "
          f"{sum(r['ok'] is None for r in report)} not printed in the paper")
    if bad:
        print("MISMATCHES:", bad)
        sys.exit(1)


if __name__ == "__main__":
    main()
