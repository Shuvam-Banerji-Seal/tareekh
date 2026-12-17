"""Write the Hugging Face dataset card (README.md) for the TAREEKH release.

Every number comes from paper/data/www_release.json (the profile of the release
file, paper/scripts/w01_release_profile.py) or from the paper's macros
(paper/latex/ecir/numbers.tex), so the card, the paper and the file agree.

  python pipeline/make_dataset_card.py   ->   data/release/www/README.md
"""

import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILE = os.path.join(ROOT, "paper/data/www_release.json")
NUMBERS = os.path.join(ROOT, "paper/latex/ecir/numbers.tex")
OUT = os.path.join(ROOT, "data/release/www/README.md")
HF = "ShuvBan/tareekh"
GH = "Shuvam-Banerji-Seal/tareekh"
RB = {}
FIG = f"https://raw.githubusercontent.com/{GH}/main/paper/latex/www/figures/fig_overview.png"


def macros():
    s = open(NUMBERS, encoding="utf-8").read()
    out = {}
    for m in re.finditer(r"\\newcommand\{\\([A-Za-z]+)\}\{", s):
        i, depth, j = m.end(), 1, m.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(s[j], 0)
            j += 1
        v = s[i:j - 1].replace("{,}", ",").replace("$", "").replace("\\%", "%")
        out[m.group(1)] = v
    return out


def n(x):
    return f"{x:,}"


def pct(a, b):
    return f"{100 * a / b:.1f}%"


def viewer_configs():
    """configs: block declaring every Parquet and JSON Lines table for the dataset viewer,
    from the files export_parquet.py and export_ground_truth.py wrote."""
    import glob as _g
    rel = os.path.join(ROOT, "data/release/www")
    out = ["configs:"]

    def cfg(name, splits, default=False):
        splits = [(sp, pth) for sp, pth in splits if _g.glob(os.path.join(rel, pth))]
        if not splits:
            return
        out.append(f"- config_name: {name}")
        if default:
            out.append("  default: true")
        out.append("  data_files:")
        for sp, pth in splits:
            out.append(f"  - split: {sp}\n    path: {pth}")

    cfg("corpus", [("train", "data/corpus/*.parquet")], default=True)
    cfg("other_rows", [("train", "data/other_rows/*.parquet")])
    cfg("outlets", [("train", "data/outlets/*.parquet")])
    cfg("provenance", [("train", "data/provenance/*.parquet")])
    for name in ("retrieval_topics", "retrieval_qrels", "retrieval_judged_pairs", "judgments_claude_haiku",
                 "judgments_deepseek", "judgments_deepseek_majority", "human_relevance", "human_audit", "human_byline",
                 "dating", "dating_within_outlet", "wire"):
        sp = sorted(os.path.basename(f)[:-8] for f in _g.glob(os.path.join(rel, "data", name, "*.parquet")))
        order = {"train": 0, "dev": 1, "test": 2, "main": 0}
        sp.sort(key=lambda x: (order.get(x, 5), x))
        cfg(name, [(x, f"data/{name}/{x}.parquet") for x in sp])
    return "\n".join(out)


def main():
    global RB
    p = json.load(open(PROFILE))
    M = macros()
    RB = json.load(open(os.path.join(ROOT, "paper/data/ecir_robots.json")))
    S = p["stories"]
    ev = p["date_evidence"]
    ev_label = {"url": "URL date (the story's own URL)", "sitemap": "publisher sitemap filing",
                "printed_dateline": "dateline printed on the page", "metadata": "page metadata",
                "earlier_crawl": "earlier crawl or recovery pass, no evidence named", "undated": "undated"}
    route_label = {"archive": "Internet Archive capture (CDX)", "sitemap": "publisher sitemap (this release)",
                   "publisher": "publisher page (earlier crawls; incl. Common Crawl)"}
    zst_mb = p["zst_bytes"] / 1e6
    sq_gb = p["sqlite_bytes"] / 1e9

    L = []
    w = L.append
    w("---")
    w('pretty_name: "TAREEKH: Three Decades of Indian News with Evidence-Graded Dates and Temporal Retrieval Benchmarks"')
    w("license: other")
    w("license_name: tareekh-terms")
    w(f"license_link: https://github.com/{GH}/blob/main/LICENSE")
    w("language:\n- en\n- hi\n- mr\n- te\n- kn\n- gu\n- bn")
    w("multilinguality: multilingual")
    w("size_categories:\n- 100K<n<1M")
    w("source_datasets:\n- original")
    w("task_categories:\n- text-retrieval\n- text-classification")
    w("task_ids:\n- document-retrieval\n- multi-class-classification")
    w("annotations_creators:\n- machine-generated\n- found")
    w("tags:\n- news\n- india\n- temporal-information-retrieval\n- document-dating\n- web-archive"
      "\n- provenance\n- test-collection\n- sqlite")
    w(viewer_configs())
    w("---")
    w("")
    w("# TAREEKH: three decades of Indian news with audited, evidence-graded dates")
    w("")
    w("*Tareekh* (Hindi–Urdu तारीख़ / تاریخ) means both **date** and **history**. TAREEKH is a "
      f"collection of **{n(S)} news stories** from **{p['outlets_with_stories'] - 1} Indian outlets**, "
      "nearly all dated 1997–2026 and in English, in which every story records its source URL, how it "
      "was collected, **what its publication date rests on**, and **every correction made to it**. "
      "It ships with three benchmarks that turn on time: document dating, wire-source attribution, "
      "and temporal ad hoc retrieval.")
    w("")
    w(f"- **Code, paper and documentation:** https://github.com/{GH}")
    w(f"- **The data:** one file, [`{p['zst_file']}`](https://huggingface.co/datasets/{HF}/blob/main/{p['zst_file']}) "
      f"({zst_mb:,.0f} MB compressed, {sq_gb:.2f} GB as SQLite)")
    w("- **Licence:** CC BY-NC-SA 4.0 for the data (story text remains its publishers' copyright; "
      "see [Terms](#licence-and-terms)); MIT for the code")
    w("")
    w(f"![TAREEKH by year, and two studies it enables]({FIG})")
    w("")
    w("## At a glance")
    w("")
    w("| | |\n|---|---|")
    rows = [
        ("Stories (usable, distinct)", n(S)),
        ("Rows held (incl. excluded and duplicates, each labelled)", n(p["stories_rows"])),
        ("Outlets with stories", f"{p['outlets_with_stories'] - 1} (+ an `Unknown` placeholder holding {M['NStoriesNoOutlet']} stories); {M['NOutletsEnglish']} mostly English, {M['NOutletsThousand']} with ≥1,000 stories"),
        ("Years", f"1997–2026 ({n(p['dated_outside_span'])} dated outside this span)"),
        ("Words", f"{p['words_total']/1e6:,.0f} million (median {p['words_median']} a story)"),
        ("English stories", n(p["languages"].get("en", 0))),
        ("Dated / titled / bylined", f"{M['PctDated']}% / {M['PctTitled']}% / {M['PctAuthored']}%"),
        ("Dates whose year or month a URL or sitemap fixes independently of the page text", f"{M['DateEvPctTextFree']}%"),
        ("Provenance records (how each field was obtained or changed)", n(p["tables"]["provenance"])),
        ("Retrieval topics / graded pairs / runs", f"{p['retrieval']['topics']} / {n(p['retrieval']['qrels'])} / {p['retrieval']['runs_in_paper']} (+{p['retrieval']['runs_extra']} extra)"),
    ]
    for a, b in rows:
        w(f"| {a} | {b} |")
    w("")
    w("## Why it exists")
    w("")
    w("Temporal retrieval needs to know when each story was written. In news rebuilt from web archives "
      "and publishers' sites, dates fail in ways that look like valid data: extraction libraries fall back "
      "to 1 January of a year found on the page, sitemaps' `lastmod` stamps are edits, crawls store the day "
      "they read a page, and bot defences serve fluent decoy essays. TAREEKH grades every date by its "
      "evidence and keeps the audit trail, so a user can decide which dates to trust.")
    w("")
    w(f"- Of {M['JanOneBefore']} stories dated 1 January (against {M['JanOneExpected']} a uniform calendar predicts), "
      f"{M['PctJanOneWrongYear']}% of those a printed dateline could check had the **wrong year**.")
    w(f"- {M['ExclCloudflareLabyrinth']} rows were **decoy essays** served by a bot defence (Cloudflare's AI Labyrinth) at `/cdn-cgi/` paths.")
    w(f"- Re-fetched from their pages, stored dates agree on the **day** for about {M['RefetchStratifiedSameDayPct']}% "
      f"(95% CI {M['RefetchStratifiedSameDayLo']}–{M['RefetchStratifiedSameDayHi']}) and on the year for "
      f"{M['RefetchStratifiedSameYearPct']}% of the {M['RefetchStratifiedCoverPct']}% of dated stories the check covers.")
    w("")
    w("## Quick start")
    w("")
    w("```bash")
    w(f"pip install -U huggingface_hub")
    w(f"hf download {HF} {p['zst_file']} --repo-type dataset --local-dir .")
    w(f"zstd -d {p['zst_file']}            # -> {p['file']} ({sq_gb:.2f} GB)")
    w(f"sqlite3 {p['file']} \"SELECT COUNT(*) FROM corpus;\"   # {n(S)}")
    w("```")
    w("")
    w("```python")
    w("import sqlite3, pandas as pd")
    w(f"con = sqlite3.connect('{p['file']}')")
    w("# stories whose date rests on independent evidence (URL or sitemap), with their outlet")
    w("df = pd.read_sql('''SELECT s.article_id, o.name AS outlet, s.published_date, s.date_evidence,")
    w("                           s.title, s.body_text")
    w("                    FROM corpus s JOIN outlets o USING(outlet_id)")
    w("                    WHERE s.date_evidence IN ('url', 'sitemap') AND s.language = 'en' ''', con)")
    w("# every recorded change to one story")
    w("pd.read_sql('SELECT * FROM provenance WHERE article_id = ?', con, params=(int(df.article_id[0]),))")
    w("```")
    w("")
    w("The full-text index is left out to keep the file small; rebuild it once (a few minutes) with:")
    w("")
    w("```sql")
    w("CREATE VIRTUAL TABLE corpus_fts USING fts5(title, body_text, content='stories', content_rowid='article_id');")
    w("INSERT INTO corpus_fts(corpus_fts) VALUES ('rebuild');")
    w("```")
    w("")
    w("Always count **stories** through the `corpus` view (or `is_complete = 1 AND duplicate_of IS NULL`), "
      "not rows of `stories`.")
    w("")
    w("## Repository structure")
    w("")
    w("```")
    w(f"{HF}")
    w("├── README.md                          this card")
    w(f"├── {p['zst_file']}         the release: one zstd-compressed SQLite database with every table")
    w("├── data/                              the main tables as Parquet, for the viewer and load_dataset")
    w("│   ├── corpus/part-*.parquet          the usable distinct stories (the `corpus` view), with outlet name")
    w("│   ├── other_rows/part-*.parquet      excluded rows (with reason) and duplicate captures")
    w("│   ├── outlets/outlets.parquet")
    w("│   ├── provenance/part-*.parquet      how each field was obtained or changed")
    w("│   └── retrieval_*/, judgments_*/, human_*/, dating*/, wire/   Parquet copies of the ground_truth/ tables")
    w("└── ground_truth/                      every gold label and assessor judgment, JSON Lines (+ TREC)")
    w("    ├── retrieval/topics.jsonl         topics, all fields; topics.dates_{removed,stated}.txt in TREC form")
    w("    ├── retrieval/qrels.jsonl          the graded pairs behind the results; qrels.txt in TREC form")
    w("    ├── retrieval/judged_pairs.jsonl   each pair with topic, story title, outlet, date, opening, all grades")
    w("    ├── retrieval/judgments/claude-haiku-5-5/<round>.jsonl     main, repeat, blind, dated, ...")
    w("    ├── retrieval/judgments/deepseek-v4.1-flash/round<NN>.jsonl, majority.jsonl")
    w("    ├── retrieval/runs/*.run.gz        the paper's runs, TREC run format")
    w("    ├── human/relevance.jsonl          five annotators' grades of a stratified sample of qrels pairs")
    w("    ├── human/audit.jsonl              their hand audit of sampled stories against the pages")
    w("    ├── human/byline.jsonl             their check of the wire task's source labels")
    w("    ├── human/INSTRUCTIONS.txt         the instructions and guidelines they had")
    w("    ├── dating/<split>.jsonl           article_id, gold year, outlet")
    w("    ├── wire/<split>.jsonl             article_id, label, outlet, year")
    w("    └── README.md, SHA256SUMS")
    w("```")
    w("")
    w("Every table is a viewer config (the viewer reads Parquet, so the `ground_truth/` JSON Lines tables also "
      "have Parquet copies under `data/`); load one with the `datasets` library:")
    w("")
    w("```python")
    w("from datasets import load_dataset")
    w(f"stories = load_dataset('{HF}', 'corpus', split='train')            # 635k stories with text")
    w(f"qrels   = load_dataset('{HF}', 'retrieval_qrels', split='test')")
    w(f"pairs   = load_dataset('{HF}', 'retrieval_judged_pairs', split='test')")
    w(f"human   = load_dataset('{HF}', 'human_relevance', split='test')    # annotators' grades")
    w("```")
    w("")
    w("The Parquet and JSON Lines files hold the same rows as the SQLite file's tables, with two additions made "
      "after the v1.0 file, which live only in `ground_truth/` and their configs: the ten DeepSeek V4.1 Flash judgment "
      "rounds with their plurality vote (`judgments_deepseek*`), and the annotators' answers (`ground_truth/human/`, "
      "`human_*`). The SQLite file adds the task tables with text, the "
      "stored artefacts and the build metadata.")
    w("")
    w(f"SHA-256 of `{p['zst_file']}`: `{p['zst_sha256']}`")
    w("")
    w("### Tables in the file")
    w("")
    w("| Table | Rows | What it holds |\n|---|---:|---|")
    desc = {
        "stories": "every row collected, with its exclusion reason if it is not a usable story (`is_complete`, `exclusion_reason`, `duplicate_of`)",
        "outlets": "outlet name, type, language, city, owner group, base URL, founding year",
        "provenance": "how each field was obtained or changed: source URL, route, parser/pass and version, old value or body hash (`notes`, JSON)",
        "dating_examples": "document dating: split (`train`/`dev`/`test`/`within_<outlet>`), gold year, outlet, masked text",
        "wire_examples": "wire attribution: split, label (staff or one of six agencies), outlet, year, text and masked text",
        "retrieval_topics": "56 TREC-style topics: event dates, category, title, description (dates removed / stated), narrative, date source",
        "retrieval_qrels": "graded relevance (0–2) of each pooled (topic, story) pair",
        "retrieval_runs": "the paper's runs (`in_paper = 1`) and exploratory runs (`in_paper = 0`), ranked lists of up to 1,000",
        "retrieval_judgments": "every Claude Haiku 5.5 judgment, by round (main, repeat, blind, dated, …), with the assessor's rationale; the DeepSeek rounds came after this file and are in `ground_truth/` and the Parquet configs only",
        "retrieval_windows": "the time windows the LLM and feedback priors used",
        "retrieval_pool": "the judged pool",
        "artefacts": "every other release file verbatim with its SHA-256: guidelines, prompts, assessor batches and outputs, checks, results, datasheet",
        "meta": "version, licence, build time and the code commits that built the file",
    }
    for t, d in desc.items():
        w(f"| `{t}` | {n(p['tables'].get(t, 0))} | {d} |")
    w(f"| `corpus` (view) | {n(S)} | the usable distinct stories |")
    w("")
    w("### Columns of `stories`")
    w("")
    cols = [
        ("article_id", "stable integer id"), ("outlet_id", "joins `outlets`"),
        ("canonical_url", "the story's URL"),
        ("published_date", "ISO date or timestamp; NULL if no admissible date"),
        ("published_date_precision", "`exact` (full time stamp), `day`, or NULL (not recorded)"),
        ("date_evidence", "what the date rests on: `url`, `sitemap`, `printed_dateline`, `metadata`, `earlier_crawl`, or NULL (undated)"),
        ("title / subtitle / author", "as extracted, after repairs"),
        ("byline_type", "`person`, `wire`, `house`, `desk`, or `none`"),
        ("section / article_type", "section (mostly from the URL); `news`, `opinion`, `analysis`"),
        ("language", "ISO 639-1 code"), ("word_count", "words in `body_text`"),
        ("source_type", "first route: `wayback`, `direct_scrape`, `common_crawl`, `rss`, `gdelt`"),
        ("wayback_timestamp", "capture time of an archived page, where recorded"),
        ("collection_date", "when the page was read, where recorded"),
        ("content_hash", "SHA-256 of the normalised body"), ("body_text", "the story's text"),
        ("is_complete / exclusion_reason", "0 and a reason for rows that are not stories"),
        ("duplicate_of", "the canonical row of a duplicate capture"),
        ("text_withheld", "`decoy` or `fabricated`: text not distributed"),
        ("sensitive_topic", "1 for stories on sexual offences or juveniles (see Ethics)"),
    ]
    w("| Column | Meaning |\n|---|---|")
    for a, b in cols:
        w(f"| `{a}` | {b} |")
    w("")
    w("## Statistics")
    w("")
    w("### What each date rests on")
    w("")
    w("| Evidence (strongest first) | Stories | Share |\n|---|---:|---:|")
    for k in ("url", "sitemap", "printed_dateline", "metadata", "earlier_crawl", "undated"):
        w(f"| {ev_label[k]} | {n(ev.get(k, 0))} | {pct(ev.get(k, 0), S)} |")
    w("")
    w("### How stories were reached")
    w("")
    w("| Route | Stories | Share |\n|---|---:|---:|")
    for k in ("archive", "sitemap", "publisher"):
        w(f"| {route_label[k]} | {n(p['route_totals'][k])} | {pct(p['route_totals'][k], S)} |")
    w("")
    w("### Stories per year")
    w("")
    w("| Year | Stories | Archive | Sitemap | Publisher | Dated by URL or sitemap |")
    w("|---|---:|---:|---:|---:|---:|")
    for y, tot in p["by_year"].items():
        r = p["by_year_route"][y]
        e = p["by_year_evidence"][y]
        indep = e.get("url", 0) + e.get("sitemap", 0)
        w(f"| {y} | {n(tot)} | {pct(r.get('archive', 0), tot)} | {pct(r.get('sitemap', 0), tot)} | "
          f"{pct(r.get('publisher', 0), tot)} | {pct(indep, tot)} |")
    w("")
    w("### Largest outlets")
    w("")
    w("| Outlet | Stories | First–last year | Years with ≥30 stories |\n|---|---:|---|---:|")
    for o in p["outlets"][:25]:
        w(f"| {o['outlet']} | {n(o['stories'])} | {o['first']}–{o['last']} | {o['years_ge30']} |")
    w("")
    w(f"The three largest outlets hold {M['PctTopThreeOutlets']}% of the stories and 2025–26 alone "
      f"{M['PctRecentTwoYears']}%. Read the collection as a panel of (outlet, year) cells: "
      f"{M['NCellsThirty']} cells hold at least 30 stories, and {M['NOutletsFifteenYears']} outlets reach 30 in "
      "15 or more years; compare over time within an outlet's dense years.")
    w("")
    w("### Languages, bylines, exclusions")
    w("")
    w(f"{pct(p['languages'].get('en', 0), S)} of stories are in English; the others are kept but left out of the tasks.")
    w("")
    w("| Language | Stories |\n|---|---:|")
    for k, v in p["languages"].items():
        w(f"| {k} | {n(v)} |")
    w("")
    w("| Byline type | Stories |\n|---|---:|")
    for k, v in p["byline_types"].items():
        w(f"| {k} | {n(v)} |")
    w("")
    w(f"Of {n(p['stories_rows'])} rows, {n(p['excluded_rows'])} are excluded (each with its reason) and "
      f"{n(p['duplicate_rows'])} are duplicate captures of a kept story:")
    w("")
    w("| Exclusion reason | Rows |\n|---|---:|")
    for k, v in p["exclusion_reasons"].items():
        w(f"| `{k}` | {n(v)} |")
    w("")
    w("## Benchmarks")
    w("")
    w(f"**Document dating** — predict a story's year from its text. Gold labels come only from URL dates "
      f"and sitemap filings, which no model reads; {n(p['dating']['test'])} test stories over {M['DatNYears']} "
      f"years ({M['DatFirstYear']}–{M['DatLastYear']}) from {M['DatNOutlets']} outlets, balanced by year; dates, "
      "years and times are masked. Also per-outlet test sets (`within_<outlet>`).")
    w("")
    w(f"**Wire attribution** — who wrote a story: the outlet's staff or one of six agencies (PTI, ANI, IANS, "
      f"Reuters, AP, AFP); {M['WireNPerClass']} test stories per class, {M['WireFirstYear']}–{M['WireLastYear']}, "
      "with agency names, credits, bylines and first and last lines masked.")
    w("")
    w(f"**Temporal ad hoc retrieval** — {p['retrieval']['topics']} topics (two a year, 1998–2025, "
      f"{M['RetNSubjectAreas']} subject areas), each in two forms: *dates removed* and *dates stated*. "
      f"The top {M['RetPoolDepth']} of {p['retrieval']['runs_in_paper']} runs were pooled and the "
      f"{n(p['retrieval']['qrels'])} pairs graded 0–2 by Claude Haiku 5.5 assessors that saw the topic, "
      "guidelines and each story's outlet, title and opening but not its date field "
      f"(grade 0: {n(int(p['retrieval']['grades']['0']))}, 1: {n(int(p['retrieval']['grades']['1']))}, "
      f"2: {n(int(p['retrieval']['grades']['2']))}). A blind re-grade of {M['JudAgreePairs']} pairs agrees "
      f"exactly on {M['JudExactPct']}% (Cohen's κ {M['JudKappa']}): consistency, not validated against people.")
    w("")
    w("| Dating (exact-year accuracy %, masked) | All years | Years no outlet dominates |\n|---|---:|---:|")
    w(f"| Outlet prior (reads no text) | {M['DatOutletAcc']} | {M['DatMixedPrior']} |")
    w(f"| TF-IDF + logistic regression | {M['DatTfidfLrMaskedAcc']} | {M['DatMixedMaskedAcc']} |")
    w(f"| MiniLM, fine-tuned | {M['TrDatingAcc']} | {M['TrDatingMixedAcc']} |")
    w(f"| ModernBERT, fine-tuned | **{M['TrDatingModernbertBaseAcc']}** | **{M['TrDatingModernbertBaseMixedAcc']}** |")
    w("")
    w("| Wire attribution (accuracy %, 7 classes, masked) | Accuracy |\n|---|---:|")
    w(f"| Outlet prior | {M['WireOutletPriorAcc']} |")
    w(f"| Word TF-IDF + LR | {M['WireTfidfLrMaskedAcc']} |")
    w(f"| Character 3–5-grams + LR | {M['WireCharLrMaskedAcc']} |")
    w(f"| MiniLM, fine-tuned | {M['TrWireAcc']} |")
    w(f"| ModernBERT, fine-tuned | **{M['TrWireModernbertBaseAcc']}** |")
    w("")
    w("| Retrieval (nDCG@10) | Dates removed | Dates stated |\n|---|---:|---:|")
    w(f"| BM25 | {M['JudNdBmTwoFiveNdcg']} | {M['JudTdBmTwoFiveNdcg']} |")
    w(f"| BM25 + RM3 | {M['JudNdRmThreeNdcg']} | {M['JudTdRmThreeNdcg']} |")
    w(f"| Dense (all-MiniLM-L6-v2) | {M['JudNdDenseNdcg']} | {M['JudDenseMinilmNdcg']} |")
    w(f"| Qwen3-Reranker-0.6B over RM3 | {M['JudNdQwenNdcg']} | {M['JudTdQwenNdcg']} |")
    w(f"| RM3 + prior from the feedback window | {M['JudNdRmThreeTfbNdcg']} | – |")
    w(f"| RM3 + prior from an LLM's date for the event | **{M['JudNdRmThreeLlmNdcg']}** | – |")
    w(f"| RM3 + prior from the description's dates | – | **{M['JudTdRmThreeTextNdcg']}** |")
    w(f"| RM3 + prior from the event's dates (oracle) | {M['JudNdRmThreePriorNdcg']} | {M['JudTdRmThreePriorNdcg']} |")
    w("")
    w("With dates removed, only the LLM-dated prior beats BM25 significantly among non-oracle runs "
      f"(Holm-corrected {M['JudNdRmThreeLlmHolmP']}). Dating an event from the collection itself is the open problem.")
    w("")
    w("### Ground truth")
    w("")
    w("Every benchmark's ground truth is in the database (`retrieval_qrels`, `retrieval_topics`, "
      "`retrieval_judgments`, `retrieval_runs`, `dating_examples`, `wire_examples`) and, as plain files, "
      "in [`ground_truth/`](ground_truth/), written from the database by `pipeline/export_ground_truth.py` "
      "and checked by its `SHA256SUMS`. The same folder is in the GitHub repository.")
    w("")
    w(f"- **Retrieval qrels.** `ground_truth/retrieval/qrels.jsonl` (and `qrels.txt`, TREC) holds {n(p['retrieval']['qrels'])} graded pairs "
      f"over {p['retrieval']['topics']} topics. How they were judged: the top {M['RetPoolDepth']} stories of each of "
      f"{p['retrieval']['runs_in_paper']} runs were pooled; a Claude Haiku 5.5 assessor graded each pair 0–2 against "
      "the topic's narrative under the released guidelines (`docs/judging_guidelines.md` on GitHub), shown the topic "
      "and the story's outlet, title and opening but not its date. A prompt that graded a mere mention 0, against "
      f"the narratives of {M['JudRegradedTopics']} topics, was corrected and those topics regraded; the qrels hold "
      f"the corrected grades. A second Haiku assessor regraded a stratified sample of {M['JudAgreePairs']} pairs: "
      f"{M['JudExactPct']}% exact agreement, unweighted Cohen's κ {M['JudKappa']}, which measures consistency between model "
      "assessors, not validity. **Human check (AI-assisted):** five annotators graded a sample of "
      f"{M['JudAuthorSample']} pairs, stratified by event window and model grade; they agree with the qrels at "
      f"Cohen's κ {M['JudAuthorKappa']} ({M['JudAuthorExactPct']}% exact). By their own account they read the stories "
      "with an AI assistant's help, though the instructions asked them not to use AI tools, so this is an "
      "AI-assisted check, not independent human validation (see *Human annotations* below), and the qrels remain silver.")
    w("- **Topics.** `topics.dates_removed.txt` is what systems read; `topics.dates_stated.txt` is what the grades "
      "follow; `topics.jsonl` adds each event's start and end dates, subject area and reference source.")
    w(f"- **Runs.** The {p['retrieval']['runs_in_paper']} runs the paper reports, so any score in the table above "
      "can be recomputed: `python pipeline/evaluate_retrieval.py ground_truth/retrieval/qrels.txt run.txt` "
      "(nDCG@10 with grades as gains, P@10, and the judged share of the top ten, which a new system should report "
      "because the pool was built from these runs).")
    w("- **Every judgment.** `retrieval/judgments/claude-haiku-5-5/<round>.jsonl` (main, repeat, blind, "
      "blind_repeat, dated, predate) and `retrieval/judgments/deepseek-v4.1-flash/` (independent rounds and their "
      "plurality vote), each with the assessor's rationale; `retrieval/judged_pairs.jsonl` lines them up per pair.")
    rp = os.path.join(ROOT, "paper/data/www_rigor.json")
    if os.path.exists(rp):
        rg = json.load(open(rp))
        dsr, ag = rg.get("deepseek_rounds", {}), rg["agreement_haiku_majority"]
        lf = rg["prior_family_held_out"]["haiku"]
        w(f"- **A second assessor family.** {dsr.get('rounds')} independent rounds of DeepSeek V4.1 Flash graded the "
          f"pool ({dsr.get('pairs_all_rounds'):,} pairs in all {dsr.get('rounds')} rounds; a few failed batches left 10 to 20 "
          "pairs ungraded in some rounds) under the same conditions (guidelines, topic, story openings, date withheld), each with the "
          "stories reshuffled and answers sampled at temperature 0.7 (`paper/scripts/e24_assess_open.py`). The rounds "
          f"agree among themselves at Fleiss' κ {dsr.get('fleiss_kappa'):.2f} ({dsr.get('unanimous_pct'):.0f}% of pairs "
          f"unanimous); their plurality vote (ties to the lower grade) agrees with the qrels at Cohen's κ {ag['kappa']:.2f} ({ag['exact_pct']:.0f}% "
          f"exact). Under the plurality qrels the run order holds (Kendall's τ {rg['tau_haiku_deepseek']:.2f}) and "
          f"{'the same' if rg['significant_vs_bm25']['same'] else 'not the same'} comparisons with BM25 are significant "
          "(`paper/scripts/w07_retrieval_rigor.py`, which recomputes every score from these files).")
        w(f"- **Pool bias.** With the prior family's own stories left out of the pool, the LLM-dated prior still scores "
          f"{lf['nd_rm3_llm']['ndcg10']:.3f} against BM25's {lf['nd_bm25']['ndcg10']:.3f} (paired randomization "
          f"p = {lf['nd_rm3_llm']['p_vs_bm25']:.3f}), with {100 * lf['nd_rm3_llm']['judged10']:.0f}% of its top ten judged.")
    hp = os.path.join(ROOT, "paper/data/www_human.json")
    if os.path.exists(hp):
        hu = json.load(open(hp))
        r, t = hu["relevance"], hu["audit"]["twice"]
        w(f"- **Human annotations** (`ground_truth/human/`, configs `human_relevance`, `human_audit`, `human_byline`). "
          f"Five annotators, named only `ann1` to `ann5`, filled CSV sheets returned on 17 December 2026, every third "
          "item with a blind second annotator (`role`). The instructions (`human/INSTRUCTIONS.txt`) asked them not to "
          "use AI tools; afterwards they reported that they had used an AI assistant to understand the stories and had "
          "decided each answer themselves. "
          f"*Relevance:* {r['answers']} grades of the {r['pairs']} sampled pairs; the first grades agree with the qrels at "
          f"κ {r['vs_qrels']['kappa']:.2f} ({r['vs_qrels']['exact_pct']:.0f}% exact) and with the DeepSeek plurality at "
          f"κ {r['vs_deepseek']['kappa']:.2f}. *Hand audit:* {hu['audit']['answers']} checks of {hu['audit']['stories']} "
          f"stories (33 per route × era stratum) against their pages; weighted to the collection, {M['AuditNotStoryErrPct']}% "
          f"are not stories, and of the stories {M['AuditTitleErrPct']}% have a wrong title, {M['AuditBodyErrPct']}% "
          f"(95% CI {M['AuditBodyErrLo']}–{M['AuditBodyErrHi']}) a body that is incomplete or mixed with other text, and "
          f"{M['AuditDateErrPct']}% ({M['AuditDateErrLo']}–{M['AuditDateErrHi']}) a date that disagrees with the one the "
          f"page prints. *Wire labels:* {M['BylineOkPct']}% of {M['BylineNChecked']} test labels are right "
          f"(95% CI {M['BylineOkLo']}–{M['BylineOkHi']}), most errors being agency labels on staff stories. "
          f"Where two annotators answered the same item they agree on {r['twice']['same']} of {r['twice']['pairs']} grades, "
          f"{t['body_ok']['same']} of {t['body_ok']['pairs']} body checks and {hu['byline']['twice']['same']} of "
          f"{hu['byline']['twice']['pairs']} label checks, and {hu['notes']['shared_across_annotators']} notes recur word "
          "for word across annotators: the assistant likely shaped many answers, so read these as AI-assisted checks, "
          "not independent human judgments (`paper/scripts/w09_human_agreement.py`).")
    w("- **Dating and wire labels.** `dating/<split>.jsonl` (gold year from a URL date or sitemap filing) and "
      "`wire/<split>.jsonl` (label from a typed byline; see the label check above); join `article_id` to `corpus` "
      "or the task tables for text.")
    w("")
    w("## How it was built and audited")
    w("")
    w("1. **Collect** through three routes: Internet Archive captures found through the CDX index (outlet URL "
      f"eras, sharded queries), sitemaps of {M['NOutletsSitemap']} publishers, and publisher pages read by the project's "
      f"earlier crawls ({M['PctCollectorEarlier']}% of stories).")
    w("2. **Extract and gate** with trafilatura: ≥90 words for pages this release collected, index-like titles and "
      "known defect signatures refused, redirects refused.")
    w("3. **Date by evidence**: URL date → sitemap filing (a monthly `lastmod` only bounds) → printed dateline "
      "(publication cue over update cue) → page metadata (never 1 January); no date later than a day after the page was read.")
    w("4. **Audit and repair**: each defect measured before repair; every change is a provenance record with the "
      "old value or a hash; rows are excluded with a reason, never deleted.")
    w("")
    w("| Failure | Signature → action | Rows |\n|---|---|---:|")
    fail = [
        ("1 January placeholders", "fallback year → dateline's date, else undated", "NJanOneTotal"),
        ("URL-contradicted dates", "more than 2 days from the URL's → corrected", "NUrlDateCorrections"),
        ("Crawl and capture dates", "filing time, volume, spike days → re-dated or undated", "NCrawlDates"),
        ("Impossible dates", "more than a day after the page was read → undated", "NImpossibleDatesCleared"),
        ("Bot-defence decoys", "essays at `/cdn-cgi/` → excluded, text withheld", "ExclCloudflareLabyrinth"),
        ("Listings and section pages", "teasers, galleries, quotes → excluded", "ExclSectionOrIndex"),
        ("Shared boilerplate", "one body across ≥3 articles → excluded", "ExclSharedBoilerplate"),
        ("Fabricated rows", "code strings, invented hosts → excluded, text withheld", "ExclFabricated"),
        ("Duplicate captures", "one story under several URLs → one kept", "NDuplicateCaptures"),
        ("Mis-decoded bodies", "UTF-8 read as Latin-1/cp1252 → reversed (ftfy)", "RepairBodyEncoding"),
        ("Mis-segmented archive", "The Tribune 2000–05 split at datelines → re-parsed", "NTribuneReparsed"),
    ]
    for a, b, k in fail:
        w(f"| {a} | {b} | {M[k]} |")
    w("")
    w("A complete account, with every count, is in the datasheet (stored in the file as the `artefacts` row "
      f"`datasheet.md`, and in the [GitHub repository](https://github.com/{GH}/blob/main/docs/datasheet.md)).")
    w("")
    w("## Licence and terms")
    w("")
    w("- **Data** (metadata, date evidence, provenance, exclusion labels, task files, topics, runs, grades, "
      "documentation): [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).")
    w("- **Story text** remains its publishers' copyright. It is redistributed for **non-commercial research and "
      "text-and-data mining only**; do not republish it as news or use it commercially. Publishers and people "
      "named may request removal (see Contact); removals are logged as provenance records.")
    w(f"- **Code:** MIT, at https://github.com/{GH}.")
    w("")
    w("## Ethics and sensitive content")
    w("")
    w(f"- Stories name people, some private. Indian law bars naming victims of sexual offences and children in "
      f"conflict with the law; {M['NReleaseSensitive']} stories on such offences are flagged (`sensitive_topic = 1`, by a "
      "word list, so with false positives and misses). Published names are not redacted: the text is the "
      "published record. Filter on the flag, do not re-identify anyone, and do not use the collection to "
      "profile individuals. Removal requests (issue tracker or sbs22ms076@iiserkol.ac.in) withhold the "
      "story's text from the next version and from the repository's history.")
    w(f"- **Collection compliance.** This release's sitemap collector obeyed `robots.txt`; its Tribune re-parse, the "
      f"archive collector's live fallback ({M['NCollectEraLive']} stories), its recovery passes and the earlier crawls "
      f"({M['PctCollectorEarlier']}% of stories) did not consult it, and crawls sent a browser's, a research bot's or a "
      "library's User-Agent until 30 October 2026, then their own (`INDB-research`). For stories read from publishers' "
      "own hosts (archive and Common Crawl copies aside), the `robots.txt` rules for all crawlers (`*`) as of "
      f"1 November 2026 disallow none of those whose site's file could be read; for {n(RB['unread_stories'])} stories on "
      f"{RB['unread_hosts']} hosts the file could not be read (most answered 403). Those stories are included. A "
      "publisher's opt-out is honoured as a removal request: the text is withheld from the next version.")
    w("- The retrieval topics were drafted with a language model and their dates checked against a cited source; "
      "the relevance grades are a model's, checked by annotators who used an AI assistant, not by independent "
      "human assessors.")
    w("- Coverage over-represents English and national dailies; it is not a sample of the Indian press.")
    w("")
    w("## Limitations")
    w("")
    w(f"- {M['DateEvPctEarlierCrawl']}% of stories carry a date that an earlier crawl or recovery pass supplied with no evidence named "
      "(`date_evidence = 'earlier_crawl'`); filter on `date_evidence` when time matters.")
    w(f"- {M['NCaptureDayLeft']} archived stories dated by an earlier crawl alone bear their capture's day.")
    w("- Some repairs are inferences (marked in `provenance`); a defect without a signature survives every pass.")
    w("")
    w("## Maintenance and contact")
    w("")
    w("- **Maintainer:** the first author, Shuvam Banerji Seal (sbs22ms076@iiserkol.ac.in), with the co-authors.")
    w("- **Versions:** numbered releases (this is **1.0**); the `meta` table records the build commit and the card "
      "gives the file's SHA-256. Each version stays downloadable from this repository's history, except text removed "
      "on request.")
    w(f"- **Corrections:** open an issue at https://github.com/{GH}/issues. Accepted corrections enter the next "
      "version as provenance records, so earlier experiments stay reproducible.")
    w("- **Removal requests** (publishers, or people named in a story): an issue, or privately by e-mail to the "
      "maintainer. The story's text is withheld from the next version and from the repository history; the removal "
      "is recorded in the provenance table.")
    w("- **Planned:** independent human judgments, more topics and judgments, and the Indian-language press.")
    w("")
    w("## Citation")
    w("")
    w("```bibtex")
    w("@inproceedings{banerjiseal2027tareekh,")
    w("  title     = {{TAREEKH}: Three Decades of Indian News with Evidence-Graded Dates and Temporal Retrieval Benchmarks},")
    w("  author    = {Banerji Seal, Shuvam and Datta, Suchana and Singh, Gautam and Sajjan, Youktik and Roy, Dwaipayan},")
    w("  booktitle = {Companion Proceedings of the ACM Web Conference 2027 (under review)},")
    w("  year      = {2027},")
    w(f"  url       = {{https://huggingface.co/datasets/{HF}}}")
    w("}")
    w("```")
    w("")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, "w", encoding="utf-8").write("\n".join(L))
    print("wrote", OUT, f"({len(L)} lines)")


if __name__ == "__main__":
    main()
