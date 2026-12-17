<!-- Rendered by pipeline/make_readme.py from docs/www/README.template.md; edit the template. -->
# TAREEKH — three decades of Indian news with audited, evidence-graded dates

*Tareekh* (Hindi–Urdu तारीख़ / تاریخ) means both **date** and **history**.

TAREEKH is a collection of **{NStories} news stories** from **{NOutletsWithStories} Indian outlets**, nearly all
dated 1997–2026 and in English. Every story records:
- its source URL and how it was collected;
- **what its publication date rests on**;
- **every correction made to it**.

It ships with three benchmarks that turn on time: document dating, wire-source
attribution, and temporal ad hoc retrieval.

| | |
|---|---|
| **Data** (one file, {RelZstMB} MB) | https://huggingface.co/datasets/ShuvBan/tareekh |
| **Paper** (WWW '27 resource track, under review) | [`paper/latex/www/www-main.pdf`](paper/latex/www/www-main.pdf) |
| **Dataset card** | [`docs/DATASET_CARD.md`](docs/DATASET_CARD.md) |
| **Datasheet** | [`docs/datasheet.md`](docs/datasheet.md) |
| **Licence** | data CC BY-NC-SA 4.0 (story text remains its publishers' copyright); code MIT — see [`LICENSE`](LICENSE) |

![TAREEKH by year, and two studies it enables](paper/latex/www/figures/fig_overview.png)

## Quick start

```bash
git clone https://github.com/Shuvam-Banerji-Seal/tareekh && cd tareekh
make venv            # Python environment (requirements.txt)
make download        # data/release/www/tareekh-v1.0.sqlite.zst from Hugging Face
make unpack          # decompress ({RelSqliteGB} GB SQLite) and lay out the task files
sqlite3 data/release/www/tareekh-v1.0.sqlite "SELECT date_evidence, COUNT(*) FROM corpus GROUP BY 1;"
```

Count stories through the `corpus` view: `is_complete = 1 AND duplicate_of IS NULL`.
Rows of `stories` also include the excluded rows and the duplicate captures, each
labelled. The dataset card describes every table and column.

## Ground truth

The benchmarks' ground truth is in [`ground_truth/`](ground_truth/), the same files as in the
dataset's `ground_truth/` folder on Hugging Face, written from the release file by
`pipeline/export_ground_truth.py` (see [`ground_truth/README.md`](ground_truth/README.md)):

- `retrieval/qrels.jsonl` and `qrels.txt` (TREC): qrels for the {RetNTopics} temporal retrieval topics,
  {JudPoolPairs} pairs graded 0 (not relevant), 1 (partly) or 2 (relevant).
- `retrieval/topics.dates_removed.txt` and `topics.dates_stated.txt`: the topics in TREC
  form, as systems read them and as the grades follow; `topics.jsonl` adds each event's
  dates and the source they were checked against.
- `retrieval/judgments/<assessor>/<round>.jsonl`: every assessor judgment with its rationale:
  Claude Haiku 5.5 (main, repeat, blind, dated, ...) and DeepSeek V4.1 Flash (independent
  rounds and their plurality vote).
- `retrieval/runs/*.run.gz`: the paper's 13 runs.
- `human/relevance.jsonl`, `human/audit.jsonl`, `human/byline.jsonl`: every answer of five
  annotators (`ann1` to `ann5`) on a stratified sample of qrels pairs, a hand audit of
  stories against their pages, and a check of the wire labels, with the instructions they
  had (`human/INSTRUCTIONS.txt`). They used an AI assistant to read the stories (below).
- `dating/*.jsonl` and `wire/*.jsonl`: the gold labels of the dating and wire-attribution
  splits.

How the pairs were judged: the top {RetPoolDepth} stories of each run were pooled, and a
Claude Haiku 5.5 assessor graded each pair against the topic's narrative under
[`docs/judging_guidelines.md`](docs/judging_guidelines.md), shown the story's outlet,
title and opening but not its date. A second assessor regraded {JudAgreePairs} pairs
({JudExactPct}% exact agreement, Cohen's κ {JudKappa}). Five annotators graded a sample of
{JudAuthorSample} pairs, stratified by event window and model grade, and agree with the qrels at
κ {JudAuthorKappa} ({JudAuthorExactPct}% exact). By their own account they read the stories with
an AI assistant's help (the instructions asked them not to use AI tools), and two annotators
gave the same grade to {RelHumTwiceSame} of the {RelHumTwicePairs} pairs they both graded, so this is an
AI-assisted check, not independent human validation; the qrels remain silver. From their
stratified hand audit, {AuditBodyErrPct}% of stories have a body that is incomplete or mixed with
other text, and {BylineOkPct}% of {BylineNChecked} checked wire labels are right (`ground_truth/README.md`). As a check on the assessor, {RelDsRounds} independent rounds of DeepSeek V4.1 Flash
graded the pool ({RelDsPairsAll} pairs in all ten) under the same conditions; they agree among themselves at Fleiss'
κ {RelDsFleiss}, their plurality vote agrees with the qrels at κ {RelDsKappa}, the run order holds
(Kendall's τ {RelTau}) and {RelSigSame} comparisons with BM25 are significant
(`paper/scripts/w07_retrieval_rigor.py`). Score a run with
`python pipeline/evaluate_retrieval.py ground_truth/retrieval/qrels.txt your.run`.

## Every number and figure comes from a script

The paper quotes **no hand-typed number**. Each count, share and score in
`paper/latex/www/WWW-27-resource/` is a LaTeX macro made by the scripts below, from the
database or from the result files they write:

| Step | Script | Output |
|---|---|---|
| Collection profile, audit counts | `paper/scripts/e01_ecir_profile.py` | `paper/data/ecir_profile.json` |
| Dating baselines | `e03_dating.py`, `e13_transformer.py` (fine-tuning) | `ecir_dating.json`, `ecir_transformer.json` |
| Retrieval runs, pool, grades, scores | `e05_retrieval.py`, `e16_pyserini.py`, `e06_dense.py`, `e19_query_dating.py`, `e18_assess.py`, `e11_eval_retrieval.py` | `ecir_retrieval.json`, `ecir_judged.json` |
| Wire attribution | `e10_wire.py` | `ecir_wire.json` |
| Re-fetch check against live and archived pages | `e17_refetch.py` | `ecir_refetch.json` |
| Event coverage over time | `e21_events.py` | `ecir_events.json` |
| All of the above → LaTeX macros | `e02_ecir_macros.py` | `paper/latex/ecir/numbers.tex` |
| Profile of the **public release file** | `w01_release_profile.py` | `paper/data/www_release.json` |
| Figure 2 (timeline) | `w02_www_figures.py` | `paper/latex/www/figures/fig_timeline.pdf` |
| Annotators' agreement, from the public `ground_truth/human/` | `w09_human_agreement.py` | `paper/data/www_human.json` |
| Numbers block of the paper (checks the bibliography's keys) | `w03_www_numbers.py` | `WWW-27-resource/www-main.tex` (preamble) |
| Every bibliography entry against Crossref, DataCite, arXiv or the page | `w08_check_citations.py` | `paper/data/www_citations.json` |
| Build gate (≤4 pages, no error, overfull box, undefined reference or BibTeX warning) | `w04_www_check.py` | — |
| **Independent recomputation** from the public file | `w05_independent_check.py` | `paper/data/www_independent_check.json` |

Figure 1 is drawn in TikZ inside the `.tex` from the same macros.

`make verify` recomputes {NVerified} of the paper's numbers from the downloaded file with
fresh SQL, written independently of the scripts above. These include every
nDCG@10 (from the shipped runs and qrels), every accuracy (from the shipped
predictions) and the assessors' agreement. `make paper` rebuilds the PDF.
Some scripts re-run models or fetch pages: `e03`, `e06`, `e13`, `e16`, `e17`,
`e18`, `e19` and `e21`. Their results are shipped in the release file (table
`artefacts`) and in `paper/data/`, and the build reads them rather than re-running
them. See [`docs/CODE.md`](docs/CODE.md).

## Repository layout

```
pipeline/            collection, extraction gates, dating, integrity and repair passes,
                     release builder (build_www_release.py), card (make_dataset_card.py),
                     unpacker (unpack_release.py)
src/                 shared parsers and scraper helpers used by the pipeline
archive/scrapers/    the earlier crawls' scripts, kept for audit (see archive/README.md;
                     they carry old absolute paths and are not meant to be run)
annotate/app.py      the hand-check site used for audit and grading sheets
paper/scripts/       every analysis behind the paper (e*: analyses, w*: WWW paper build)
paper/data/          the analyses' result files (JSON)
paper/latex/www/     the paper: WWW-27-resource/ (www-main.tex, its sections, www_sbs.bib),
                     figures/, www-main.pdf
ground_truth/        qrels, topics, judgments, runs and task labels as plain files
docs/                datasheet, dataset card, judging guidelines, code notes
tools/               sync_public_repo.sh (how this repository is assembled)
```

## How the collection was built

1. **Collect** through three routes. Internet Archive captures were found through
   the CDX index, using per-outlet URL eras and sharded queries. Sitemaps came from
   {NOutletsSitemap} publishers. Publisher pages were read by the project's earlier crawls ({PctCollectorEarlier}% of
   stories).
2. **Extract and gate** with trafilatura. Pages this release collected need at
   least 90 words. Index-like titles, known defect signatures and redirects are
   refused.
3. **Date by evidence**, in this order:
   - the URL's date;
   - the sitemap filing (a monthly `lastmod` only bounds the date);
   - the printed dateline;
   - page metadata, but never 1 January.

   No date may fall more than a day after the page was read.
4. **Audit and repair.** Each defect is measured before repair. Every change is a
   provenance record holding the old value or a hash. Rows are excluded with a
   reason, never deleted.

Some of what the audit found:
- Of 1 January dates that a printed dateline could check, {PctJanOneWrongYear}% had the wrong year.
- Sitemap `lastmod` stamps are edits, not publication dates.
- {ExclCloudflareLabyrinth} rows were decoy essays that Cloudflare's AI Labyrinth served to crawlers.

The datasheet gives every count.

## Ethics

- Stories name people, some of them private. {NReleaseSensitive} stories on sexual offences or
  juveniles are flagged (`sensitive_topic`). Do not use the collection to profile
  individuals.
- This release's sitemap collector obeyed `robots.txt`; its Tribune re-parse, the
  archive collector's live fallback, its recovery passes and the earlier crawls
  ({PctCollectorEarlier}% of stories) did not consult it, and crawls sent a browser's, a
  research bot's or a library's User-Agent until 30 October 2026, then their own. As of
  1 November 2026, `robots.txt` disallows to all crawlers none of the stories read from
  publishers' own hosts whose site's file could be read; a publisher's opt-out is
  honoured as a removal request.
- The retrieval grades come from language models (Claude Haiku 5.5, checked by ten
  DeepSeek V4.1 Flash rounds and by five annotators who used an AI assistant), not from
  independent human assessors.
- The collection over-represents English-language and national dailies.

The paper's ethics section and the datasheet give the details.

## Maintenance

Releases are versioned (this is **1.0**). Report corrections, and ask for takedowns,
through the issue tracker or at sbs22ms076@iiserkol.ac.in. Accepted corrections
enter the next version as provenance records.

## Citation

```bibtex
@inproceedings{banerjiseal2027tareekh,
  title     = {{TAREEKH}: Three Decades of Indian News with Evidence-Graded Dates and Temporal Retrieval Benchmarks},
  author    = {Banerji Seal, Shuvam and Datta, Suchana and Singh, Gautam and Sajjan, Youktik and Roy, Dwaipayan},
  booktitle = {Companion Proceedings of the ACM Web Conference 2027 (under review)},
  year      = {2027},
  url       = {https://huggingface.co/datasets/ShuvBan/tareekh}
}
```
