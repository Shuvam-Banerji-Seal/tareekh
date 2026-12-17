---
pretty_name: "TAREEKH: Three Decades of Indian News with Evidence-Graded Dates and Temporal Retrieval Benchmarks"
license: other
license_name: tareekh-terms
license_link: https://github.com/Shuvam-Banerji-Seal/tareekh/blob/main/LICENSE
language:
- en
- hi
- mr
- te
- kn
- gu
- bn
multilinguality: multilingual
size_categories:
- 100K<n<1M
source_datasets:
- original
task_categories:
- text-retrieval
- text-classification
task_ids:
- document-retrieval
- multi-class-classification
annotations_creators:
- machine-generated
- found
tags:
- news
- india
- temporal-information-retrieval
- document-dating
- web-archive
- provenance
- test-collection
- sqlite
configs:
- config_name: corpus
  default: true
  data_files:
  - split: train
    path: data/corpus/*.parquet
- config_name: other_rows
  data_files:
  - split: train
    path: data/other_rows/*.parquet
- config_name: outlets
  data_files:
  - split: train
    path: data/outlets/*.parquet
- config_name: provenance
  data_files:
  - split: train
    path: data/provenance/*.parquet
- config_name: retrieval_topics
  data_files:
  - split: test
    path: data/retrieval_topics/test.parquet
- config_name: retrieval_qrels
  data_files:
  - split: test
    path: data/retrieval_qrels/test.parquet
- config_name: retrieval_judged_pairs
  data_files:
  - split: test
    path: data/retrieval_judged_pairs/test.parquet
- config_name: judgments_claude_haiku
  data_files:
  - split: main
    path: data/judgments_claude_haiku/main.parquet
  - split: blind
    path: data/judgments_claude_haiku/blind.parquet
  - split: blind_repeat
    path: data/judgments_claude_haiku/blind_repeat.parquet
  - split: dated
    path: data/judgments_claude_haiku/dated.parquet
  - split: predate
    path: data/judgments_claude_haiku/predate.parquet
  - split: repeat
    path: data/judgments_claude_haiku/repeat.parquet
- config_name: judgments_deepseek
  data_files:
  - split: round01
    path: data/judgments_deepseek/round01.parquet
  - split: round02
    path: data/judgments_deepseek/round02.parquet
  - split: round03
    path: data/judgments_deepseek/round03.parquet
  - split: round04
    path: data/judgments_deepseek/round04.parquet
  - split: round05
    path: data/judgments_deepseek/round05.parquet
  - split: round06
    path: data/judgments_deepseek/round06.parquet
  - split: round07
    path: data/judgments_deepseek/round07.parquet
  - split: round08
    path: data/judgments_deepseek/round08.parquet
  - split: round09
    path: data/judgments_deepseek/round09.parquet
  - split: round10
    path: data/judgments_deepseek/round10.parquet
- config_name: judgments_deepseek_majority
  data_files:
  - split: test
    path: data/judgments_deepseek_majority/test.parquet
- config_name: human_relevance
  data_files:
  - split: test
    path: data/human_relevance/test.parquet
- config_name: human_audit
  data_files:
  - split: test
    path: data/human_audit/test.parquet
- config_name: human_byline
  data_files:
  - split: test
    path: data/human_byline/test.parquet
- config_name: dating
  data_files:
  - split: train
    path: data/dating/train.parquet
  - split: dev
    path: data/dating/dev.parquet
  - split: test
    path: data/dating/test.parquet
- config_name: dating_within_outlet
  data_files:
  - split: within_deccan_herald
    path: data/dating_within_outlet/within_deccan_herald.parquet
  - split: within_economic_times
    path: data/dating_within_outlet/within_economic_times.parquet
  - split: within_hindustan_times
    path: data/dating_within_outlet/within_hindustan_times.parquet
  - split: within_indian_express
    path: data/dating_within_outlet/within_indian_express.parquet
  - split: within_rediff
    path: data/dating_within_outlet/within_rediff.parquet
  - split: within_the_telegraph
    path: data/dating_within_outlet/within_the_telegraph.parquet
  - split: within_toi
    path: data/dating_within_outlet/within_toi.parquet
- config_name: wire
  data_files:
  - split: train
    path: data/wire/train.parquet
  - split: dev
    path: data/wire/dev.parquet
  - split: test
    path: data/wire/test.parquet
---

# TAREEKH: three decades of Indian news with audited, evidence-graded dates

*Tareekh* (Hindi–Urdu तारीख़ / تاریخ) means both **date** and **history**. TAREEKH is a collection of **635,965 news stories** from **83 Indian outlets**, nearly all dated 1997–2026 and in English, in which every story records its source URL, how it was collected, **what its publication date rests on**, and **every correction made to it**. It ships with three benchmarks that turn on time: document dating, wire-source attribution, and temporal ad hoc retrieval.

- **Code, paper and documentation:** https://github.com/Shuvam-Banerji-Seal/tareekh
- **The data:** one file, [`tareekh-v1.0.sqlite.zst`](https://huggingface.co/datasets/ShuvBan/tareekh/blob/main/tareekh-v1.0.sqlite.zst) (696 MB compressed, 3.85 GB as SQLite)
- **Licence:** CC BY-NC-SA 4.0 for the data (story text remains its publishers' copyright; see [Terms](#licence-and-terms)); MIT for the code

![TAREEKH by year, and two studies it enables](https://raw.githubusercontent.com/Shuvam-Banerji-Seal/tareekh/main/paper/latex/www/figures/fig_overview.png)

## At a glance

| | |
|---|---|
| Stories (usable, distinct) | 635,965 |
| Rows held (incl. excluded and duplicates, each labelled) | 710,369 |
| Outlets with stories | 83 (+ an `Unknown` placeholder holding 2 stories); 72 mostly English, 32 with ≥1,000 stories |
| Years | 1997–2026 (289 dated outside this span) |
| Words | 300 million (median 373 a story) |
| English stories | 632,703 |
| Dated / titled / bylined | 97.4% / 98.7% / 70.1% |
| Dates whose year or month a URL or sitemap fixes independently of the page text | 77.2% |
| Provenance records (how each field was obtained or changed) | 1,722,629 |
| Retrieval topics / graded pairs / runs | 56 / 6,044 / 13 (+10 extra) |

## Why it exists

Temporal retrieval needs to know when each story was written. In news rebuilt from web archives and publishers' sites, dates fail in ways that look like valid data: extraction libraries fall back to 1 January of a year found on the page, sitemaps' `lastmod` stamps are edits, crawls store the day they read a page, and bot defences serve fluent decoy essays. TAREEKH grades every date by its evidence and keeps the audit trail, so a user can decide which dates to trust.

- Of 16,783 stories dated 1 January (against 1,696 a uniform calendar predicts), 83.0% of those a printed dateline could check had the **wrong year**.
- 6,011 rows were **decoy essays** served by a bot defence (Cloudflare's AI Labyrinth) at `/cdn-cgi/` paths.
- Re-fetched from their pages, stored dates agree on the **day** for about 95% (95% CI 87–97) and on the year for 99% of the 72% of dated stories the check covers.

## Quick start

```bash
pip install -U huggingface_hub
hf download ShuvBan/tareekh tareekh-v1.0.sqlite.zst --repo-type dataset --local-dir .
zstd -d tareekh-v1.0.sqlite.zst            # -> tareekh-v1.0.sqlite (3.85 GB)
sqlite3 tareekh-v1.0.sqlite "SELECT COUNT(*) FROM corpus;"   # 635,965
```

```python
import sqlite3, pandas as pd
con = sqlite3.connect('tareekh-v1.0.sqlite')
# stories whose date rests on independent evidence (URL or sitemap), with their outlet
df = pd.read_sql('''SELECT s.article_id, o.name AS outlet, s.published_date, s.date_evidence,
                           s.title, s.body_text
                    FROM corpus s JOIN outlets o USING(outlet_id)
                    WHERE s.date_evidence IN ('url', 'sitemap') AND s.language = 'en' ''', con)
# every recorded change to one story
pd.read_sql('SELECT * FROM provenance WHERE article_id = ?', con, params=(int(df.article_id[0]),))
```

The full-text index is left out to keep the file small; rebuild it once (a few minutes) with:

```sql
CREATE VIRTUAL TABLE corpus_fts USING fts5(title, body_text, content='stories', content_rowid='article_id');
INSERT INTO corpus_fts(corpus_fts) VALUES ('rebuild');
```

Always count **stories** through the `corpus` view (or `is_complete = 1 AND duplicate_of IS NULL`), not rows of `stories`.

## Repository structure

```
ShuvBan/tareekh
├── README.md                          this card
├── tareekh-v1.0.sqlite.zst         the release: one zstd-compressed SQLite database with every table
├── data/                              the main tables as Parquet, for the viewer and load_dataset
│   ├── corpus/part-*.parquet          the usable distinct stories (the `corpus` view), with outlet name
│   ├── other_rows/part-*.parquet      excluded rows (with reason) and duplicate captures
│   ├── outlets/outlets.parquet
│   ├── provenance/part-*.parquet      how each field was obtained or changed
│   └── retrieval_*/, judgments_*/, human_*/, dating*/, wire/   Parquet copies of the ground_truth/ tables
└── ground_truth/                      every gold label and assessor judgment, JSON Lines (+ TREC)
    ├── retrieval/topics.jsonl         topics, all fields; topics.dates_{removed,stated}.txt in TREC form
    ├── retrieval/qrels.jsonl          the graded pairs behind the results; qrels.txt in TREC form
    ├── retrieval/judged_pairs.jsonl   each pair with topic, story title, outlet, date, opening, all grades
    ├── retrieval/judgments/claude-haiku-5-5/<round>.jsonl     main, repeat, blind, dated, ...
    ├── retrieval/judgments/deepseek-v4.1-flash/round<NN>.jsonl, majority.jsonl
    ├── retrieval/runs/*.run.gz        the paper's runs, TREC run format
    ├── human/relevance.jsonl          five annotators' grades of a stratified sample of qrels pairs
    ├── human/audit.jsonl              their hand audit of sampled stories against the pages
    ├── human/byline.jsonl             their check of the wire task's source labels
    ├── human/INSTRUCTIONS.txt         the instructions and guidelines they had
    ├── dating/<split>.jsonl           article_id, gold year, outlet
    ├── wire/<split>.jsonl             article_id, label, outlet, year
    └── README.md, SHA256SUMS
```

Every table is a viewer config (the viewer reads Parquet, so the `ground_truth/` JSON Lines tables also have Parquet copies under `data/`); load one with the `datasets` library:

```python
from datasets import load_dataset
stories = load_dataset('ShuvBan/tareekh', 'corpus', split='train')            # 635k stories with text
qrels   = load_dataset('ShuvBan/tareekh', 'retrieval_qrels', split='test')
pairs   = load_dataset('ShuvBan/tareekh', 'retrieval_judged_pairs', split='test')
human   = load_dataset('ShuvBan/tareekh', 'human_relevance', split='test')    # annotators' grades
```

The Parquet and JSON Lines files hold the same rows as the SQLite file's tables, with two additions made after the v1.0 file, which live only in `ground_truth/` and their configs: the ten DeepSeek V4.1 Flash judgment rounds with their plurality vote (`judgments_deepseek*`), and the annotators' answers (`ground_truth/human/`, `human_*`). The SQLite file adds the task tables with text, the stored artefacts and the build metadata.

SHA-256 of `tareekh-v1.0.sqlite.zst`: `2506f0a1a1c087e1a3a0484518b66558407a6168c35cfaa5c2c74431ef4c76b2`

### Tables in the file

| Table | Rows | What it holds |
|---|---:|---|
| `stories` | 710,369 | every row collected, with its exclusion reason if it is not a usable story (`is_complete`, `exclusion_reason`, `duplicate_of`) |
| `outlets` | 139 | outlet name, type, language, city, owner group, base URL, founding year |
| `provenance` | 1,722,629 | how each field was obtained or changed: source URL, route, parser/pass and version, old value or body hash (`notes`, JSON) |
| `dating_examples` | 42,080 | document dating: split (`train`/`dev`/`test`/`within_<outlet>`), gold year, outlet, masked text |
| `wire_examples` | 28,027 | wire attribution: split, label (staff or one of six agencies), outlet, year, text and masked text |
| `retrieval_topics` | 56 | 56 TREC-style topics: event dates, category, title, description (dates removed / stated), narrative, date source |
| `retrieval_qrels` | 6,044 | graded relevance (0–2) of each pooled (topic, story) pair |
| `retrieval_runs` | 1,253,016 | the paper's runs (`in_paper = 1`) and exploratory runs (`in_paper = 0`), ranked lists of up to 1,000 |
| `retrieval_judgments` | 8,317 | every Claude Haiku 5.5 judgment, by round (main, repeat, blind, dated, …), with the assessor's rationale; the DeepSeek rounds came after this file and are in `ground_truth/` and the Parquet configs only |
| `retrieval_windows` | 112 | the time windows the LLM and feedback priors used |
| `retrieval_pool` | 6,044 | the judged pool |
| `artefacts` | 839 | every other release file verbatim with its SHA-256: guidelines, prompts, assessor batches and outputs, checks, results, datasheet |
| `meta` | 11 | version, licence, build time and the code commits that built the file |
| `corpus` (view) | 635,965 | the usable distinct stories |

### Columns of `stories`

| Column | Meaning |
|---|---|
| `article_id` | stable integer id |
| `outlet_id` | joins `outlets` |
| `canonical_url` | the story's URL |
| `published_date` | ISO date or timestamp; NULL if no admissible date |
| `published_date_precision` | `exact` (full time stamp), `day`, or NULL (not recorded) |
| `date_evidence` | what the date rests on: `url`, `sitemap`, `printed_dateline`, `metadata`, `earlier_crawl`, or NULL (undated) |
| `title / subtitle / author` | as extracted, after repairs |
| `byline_type` | `person`, `wire`, `house`, `desk`, or `none` |
| `section / article_type` | section (mostly from the URL); `news`, `opinion`, `analysis` |
| `language` | ISO 639-1 code |
| `word_count` | words in `body_text` |
| `source_type` | first route: `wayback`, `direct_scrape`, `common_crawl`, `rss`, `gdelt` |
| `wayback_timestamp` | capture time of an archived page, where recorded |
| `collection_date` | when the page was read, where recorded |
| `content_hash` | SHA-256 of the normalised body |
| `body_text` | the story's text |
| `is_complete / exclusion_reason` | 0 and a reason for rows that are not stories |
| `duplicate_of` | the canonical row of a duplicate capture |
| `text_withheld` | `decoy` or `fabricated`: text not distributed |
| `sensitive_topic` | 1 for stories on sexual offences or juveniles (see Ethics) |

## Statistics

### What each date rests on

| Evidence (strongest first) | Stories | Share |
|---|---:|---:|
| URL date (the story's own URL) | 166,199 | 26.1% |
| publisher sitemap filing | 324,784 | 51.1% |
| dateline printed on the page | 8,055 | 1.3% |
| page metadata | 1,624 | 0.3% |
| earlier crawl or recovery pass, no evidence named | 118,882 | 18.7% |
| undated | 16,421 | 2.6% |

### How stories were reached

| Route | Stories | Share |
|---|---:|---:|
| Internet Archive capture (CDX) | 125,691 | 19.8% |
| publisher sitemap (this release) | 200,473 | 31.5% |
| publisher page (earlier crawls; incl. Common Crawl) | 309,801 | 48.7% |

### Stories per year

| Year | Stories | Archive | Sitemap | Publisher | Dated by URL or sitemap |
|---|---:|---:|---:|---:|---:|
| 1997 | 3,530 | 99.9% | 0.0% | 0.1% | 0.9% |
| 1998 | 3,206 | 100.0% | 0.0% | 0.0% | 95.6% |
| 1999 | 3,146 | 100.0% | 0.0% | 0.0% | 89.8% |
| 2000 | 21,056 | 26.5% | 0.0% | 73.5% | 99.2% |
| 2001 | 17,848 | 17.0% | 2.2% | 80.8% | 88.5% |
| 2002 | 23,694 | 10.2% | 18.8% | 71.0% | 97.5% |
| 2003 | 26,927 | 20.0% | 14.7% | 65.3% | 84.7% |
| 2004 | 18,825 | 26.6% | 23.9% | 49.5% | 82.8% |
| 2005 | 22,528 | 54.5% | 20.5% | 25.0% | 96.6% |
| 2006 | 8,550 | 39.3% | 60.2% | 0.5% | 86.3% |
| 2007 | 8,651 | 46.2% | 51.9% | 1.9% | 80.5% |
| 2008 | 8,305 | 38.6% | 58.4% | 3.0% | 74.3% |
| 2009 | 61,004 | 5.0% | 7.4% | 87.6% | 95.4% |
| 2010 | 11,744 | 31.4% | 68.4% | 0.2% | 72.2% |
| 2011 | 13,023 | 29.6% | 70.2% | 0.2% | 74.0% |
| 2012 | 14,477 | 24.0% | 67.5% | 8.4% | 71.0% |
| 2013 | 19,323 | 46.1% | 53.7% | 0.2% | 62.4% |
| 2014 | 19,067 | 48.1% | 51.3% | 0.6% | 57.5% |
| 2015 | 16,474 | 34.4% | 64.9% | 0.7% | 72.6% |
| 2016 | 16,237 | 11.6% | 72.2% | 16.1% | 76.1% |
| 2017 | 16,056 | 14.1% | 71.1% | 14.8% | 76.6% |
| 2018 | 14,186 | 16.3% | 79.5% | 4.2% | 84.9% |
| 2019 | 17,964 | 37.7% | 51.1% | 11.3% | 58.2% |
| 2020 | 14,274 | 15.2% | 76.4% | 8.4% | 80.9% |
| 2021 | 14,203 | 3.2% | 75.8% | 21.1% | 81.8% |
| 2022 | 14,301 | 3.7% | 81.4% | 14.9% | 81.6% |
| 2023 | 15,606 | 6.1% | 73.7% | 20.2% | 74.2% |
| 2024 | 20,880 | 0.7% | 32.0% | 67.3% | 66.5% |
| 2025 | 54,215 | 0.3% | 10.2% | 89.5% | 75.2% |
| 2026 | 99,955 | 0.0% | 5.1% | 94.9% | 74.6% |

### Largest outlets

| Outlet | Stories | First–last year | Years with ≥30 stories |
|---|---:|---|---:|
| The Indian Express | 122,657 | 1997–2026 | 21 |
| The Times of India | 96,332 | 1998–2026 | 26 |
| The Tribune | 93,424 | 1997–2026 | 18 |
| Hindustan Times | 52,931 | 1996–2026 | 27 |
| Economic Times | 49,393 | 2001–2026 | 26 |
| The Hindu | 37,580 | 1996–2026 | 27 |
| Deccan Herald | 34,449 | 1997–2026 | 25 |
| The New Indian Express | 28,018 | 2013–2026 | 14 |
| ANI | 16,455 | 2026–2026 | 1 |
| The Quint | 15,489 | 2008–2026 | 8 |
| Rediff | 15,312 | 1996–2022 | 21 |
| Sify | 9,658 | 1997–2009 | 6 |
| The Wire | 7,091 | 2011–2026 | 9 |
| Countercurrents | 6,900 | 2016–2026 | 11 |
| The Telegraph (India) | 6,663 | 2000–2023 | 19 |
| NDTV | 5,368 | 1999–2026 | 21 |
| The Print | 3,584 | 2014–2026 | 7 |
| Opindia | 3,252 | 2014–2026 | 10 |
| Firstpost | 3,024 | 2007–2026 | 7 |
| Deccan Chronicle | 2,985 | 2024–2026 | 2 |
| Medianama | 2,817 | 2024–2026 | 3 |
| LiveMint | 2,328 | 2007–2026 | 12 |
| Siasat | 1,922 | 2023–2026 | 4 |
| Moneycontrol | 1,826 | 2007–2026 | 5 |
| Tehelka | 1,665 | 1995–2017 | 10 |

The three largest outlets hold 49% of the stories and 2025–26 alone 24%. Read the collection as a panel of (outlet, year) cells: 434 cells hold at least 30 stories, and 10 outlets reach 30 in 15 or more years; compare over time within an outlet's dense years.

### Languages, bylines, exclusions

99.5% of stories are in English; the others are kept but left out of the tasks.

| Language | Stories |
|---|---:|
| en | 632,703 |
| hi | 2,889 |
| mr | 139 |
| te | 131 |
| kn | 68 |
| gu | 32 |
| bn | 3 |

| Byline type | Stories |
|---|---:|
| none | 190,078 |
| person | 183,315 |
| wire | 97,551 |
| house | 96,547 |
| desk | 68,474 |

Of 710,369 rows, 34,031 are excluded (each with its reason) and 40,373 are duplicate captures of a kept story:

| Exclusion reason | Rows |
|---|---:|
| `junk_first_pass` | 8,482 |
| `section_or_index` | 7,450 |
| `cloudflare_labyrinth` | 6,011 |
| `shared_boilerplate` | 2,155 |
| `archive_crawl_notice` | 2,132 |
| `video_or_cartoon` | 2,113 |
| `fabricated` | 1,940 |
| `author_bio` | 1,608 |
| `sponsored_or_press_release` | 916 |
| `repeated_boilerplate` | 322 |
| `whole_page_dump` | 282 |
| `site_page` | 266 |
| `legacy_font` | 116 |
| `comment_page` | 85 |
| `too_short` | 60 |
| `non_news_source` | 49 |
| `nav_only` | 44 |

## Benchmarks

**Document dating** — predict a story's year from its text. Gold labels come only from URL dates and sitemap filings, which no model reads; 5,800 test stories over 29 years (1998–2026) from 18 outlets, balanced by year; dates, years and times are masked. Also per-outlet test sets (`within_<outlet>`).

**Wire attribution** — who wrote a story: the outlet's staff or one of six agencies (PTI, ANI, IANS, Reuters, AP, AFP); 500 test stories per class, 2002–2026, with agency names, credits, bylines and first and last lines masked.

**Temporal ad hoc retrieval** — 56 topics (two a year, 1998–2025, 9 subject areas), each in two forms: *dates removed* and *dates stated*. The top 30 of 13 runs were pooled and the 6,044 pairs graded 0–2 by Claude Haiku 5.5 assessors that saw the topic, guidelines and each story's outlet, title and opening but not its date field (grade 0: 2,866, 1: 1,446, 2: 1,732). A blind re-grade of 540 pairs agrees exactly on 90% (Cohen's κ 0.84): consistency, not validated against people.

| Dating (exact-year accuracy %, masked) | All years | Years no outlet dominates |
|---|---:|---:|
| Outlet prior (reads no text) | 16.8 | 11.1 |
| TF-IDF + logistic regression | 30.9 | 26.2 |
| MiniLM, fine-tuned | 27.9 | 22.0 |
| ModernBERT, fine-tuned | **38.4** | **31.5** |

| Wire attribution (accuracy %, 7 classes, masked) | Accuracy |
|---|---:|
| Outlet prior | 28.1 |
| Word TF-IDF + LR | 59.1 |
| Character 3–5-grams + LR | 58.1 |
| MiniLM, fine-tuned | 61.7 |
| ModernBERT, fine-tuned | **70.3** |

| Retrieval (nDCG@10) | Dates removed | Dates stated |
|---|---:|---:|
| BM25 | 0.563 | 0.568 |
| BM25 + RM3 | 0.530 | 0.525 |
| Dense (all-MiniLM-L6-v2) | 0.535 | 0.544 |
| Qwen3-Reranker-0.6B over RM3 | 0.599 | 0.655 |
| RM3 + prior from the feedback window | 0.548 | – |
| RM3 + prior from an LLM's date for the event | **0.755** | – |
| RM3 + prior from the description's dates | – | **0.847** |
| RM3 + prior from the event's dates (oracle) | 0.860 | 0.849 |

With dates removed, only the LLM-dated prior beats BM25 significantly among non-oracle runs (Holm-corrected p=0.001). Dating an event from the collection itself is the open problem.

### Ground truth

Every benchmark's ground truth is in the database (`retrieval_qrels`, `retrieval_topics`, `retrieval_judgments`, `retrieval_runs`, `dating_examples`, `wire_examples`) and, as plain files, in [`ground_truth/`](ground_truth/), written from the database by `pipeline/export_ground_truth.py` and checked by its `SHA256SUMS`. The same folder is in the GitHub repository.

- **Retrieval qrels.** `ground_truth/retrieval/qrels.jsonl` (and `qrels.txt`, TREC) holds 6,044 graded pairs over 56 topics. How they were judged: the top 30 stories of each of 13 runs were pooled; a Claude Haiku 5.5 assessor graded each pair 0–2 against the topic's narrative under the released guidelines (`docs/judging_guidelines.md` on GitHub), shown the topic and the story's outlet, title and opening but not its date. A prompt that graded a mere mention 0, against the narratives of 41 topics, was corrected and those topics regraded; the qrels hold the corrected grades. A second Haiku assessor regraded a stratified sample of 540 pairs: 90% exact agreement, unweighted Cohen's κ 0.84, which measures consistency between model assessors, not validity. **Human check (AI-assisted):** five annotators graded a sample of 336 pairs, stratified by event window and model grade; they agree with the qrels at Cohen's κ 0.82 (88% exact). By their own account they read the stories with an AI assistant's help, though the instructions asked them not to use AI tools, so this is an AI-assisted check, not independent human validation (see *Human annotations* below), and the qrels remain silver.
- **Topics.** `topics.dates_removed.txt` is what systems read; `topics.dates_stated.txt` is what the grades follow; `topics.jsonl` adds each event's start and end dates, subject area and reference source.
- **Runs.** The 13 runs the paper reports, so any score in the table above can be recomputed: `python pipeline/evaluate_retrieval.py ground_truth/retrieval/qrels.txt run.txt` (nDCG@10 with grades as gains, P@10, and the judged share of the top ten, which a new system should report because the pool was built from these runs).
- **Every judgment.** `retrieval/judgments/claude-haiku-5-5/<round>.jsonl` (main, repeat, blind, blind_repeat, dated, predate) and `retrieval/judgments/deepseek-v4.1-flash/` (independent rounds and their plurality vote), each with the assessor's rationale; `retrieval/judged_pairs.jsonl` lines them up per pair.
- **A second assessor family.** 10 independent rounds of DeepSeek V4.1 Flash graded the pool (5,960 pairs in all 10 rounds; a few failed batches left 10 to 20 pairs ungraded in some rounds) under the same conditions (guidelines, topic, story openings, date withheld), each with the stories reshuffled and answers sampled at temperature 0.7 (`paper/scripts/e24_assess_open.py`). The rounds agree among themselves at Fleiss' κ 0.88 (80% of pairs unanimous); their plurality vote (ties to the lower grade) agrees with the qrels at Cohen's κ 0.84 (90% exact). Under the plurality qrels the run order holds (Kendall's τ 0.95) and the same comparisons with BM25 are significant (`paper/scripts/w07_retrieval_rigor.py`, which recomputes every score from these files).
- **Pool bias.** With the prior family's own stories left out of the pool, the LLM-dated prior still scores 0.699 against BM25's 0.571 (paired randomization p = 0.003), with 82% of its top ten judged.
- **Human annotations** (`ground_truth/human/`, configs `human_relevance`, `human_audit`, `human_byline`). Five annotators, named only `ann1` to `ann5`, filled CSV sheets returned on 17 December 2026, every third item with a blind second annotator (`role`). The instructions (`human/INSTRUCTIONS.txt`) asked them not to use AI tools; afterwards they reported that they had used an AI assistant to understand the stories and had decided each answer themselves. *Relevance:* 448 grades of the 336 sampled pairs; the first grades agree with the qrels at κ 0.82 (88% exact) and with the DeepSeek plurality at κ 0.90. *Hand audit:* 528 checks of 396 stories (33 per route × era stratum) against their pages; weighted to the collection, 2.2% are not stories, and of the stories 3.6% have a wrong title, 53.9% (95% CI 47.7–60.0) a body that is incomplete or mixed with other text, and 5.3% (1.7–8.9) a date that disagrees with the one the page prints. *Wire labels:* 80.5% of 200 test labels are right (95% CI 74.5–85.4), most errors being agency labels on staff stories. Where two annotators answered the same item they agree on 111 of 112 grades, 127 of 132 body checks and 66 of 66 label checks, and 33 notes recur word for word across annotators: the assistant likely shaped many answers, so read these as AI-assisted checks, not independent human judgments (`paper/scripts/w09_human_agreement.py`).
- **Dating and wire labels.** `dating/<split>.jsonl` (gold year from a URL date or sitemap filing) and `wire/<split>.jsonl` (label from a typed byline; see the label check above); join `article_id` to `corpus` or the task tables for text.

## How it was built and audited

1. **Collect** through three routes: Internet Archive captures found through the CDX index (outlet URL eras, sharded queries), sitemaps of six publishers, and publisher pages read by the project's earlier crawls (63% of stories).
2. **Extract and gate** with trafilatura: ≥90 words for pages this release collected, index-like titles and known defect signatures refused, redirects refused.
3. **Date by evidence**: URL date → sitemap filing (a monthly `lastmod` only bounds) → printed dateline (publication cue over update cue) → page metadata (never 1 January); no date later than a day after the page was read.
4. **Audit and repair**: each defect measured before repair; every change is a provenance record with the old value or a hash; rows are excluded with a reason, never deleted.

| Failure | Signature → action | Rows |
|---|---|---:|
| 1 January placeholders | fallback year → dateline's date, else undated | 15,169 |
| URL-contradicted dates | more than 2 days from the URL's → corrected | 21,008 |
| Crawl and capture dates | filing time, volume, spike days → re-dated or undated | 3,074 |
| Impossible dates | more than a day after the page was read → undated | 276 |
| Bot-defence decoys | essays at `/cdn-cgi/` → excluded, text withheld | 6,011 |
| Listings and section pages | teasers, galleries, quotes → excluded | 7,450 |
| Shared boilerplate | one body across ≥3 articles → excluded | 2,155 |
| Fabricated rows | code strings, invented hosts → excluded, text withheld | 1,940 |
| Duplicate captures | one story under several URLs → one kept | 40,373 |
| Mis-decoded bodies | UTF-8 read as Latin-1/cp1252 → reversed (ftfy) | 44,961 |
| Mis-segmented archive | The Tribune 2000–05 split at datelines → re-parsed | 53,478 |

A complete account, with every count, is in the datasheet (stored in the file as the `artefacts` row `datasheet.md`, and in the [GitHub repository](https://github.com/Shuvam-Banerji-Seal/tareekh/blob/main/docs/datasheet.md)).

## Licence and terms

- **Data** (metadata, date evidence, provenance, exclusion labels, task files, topics, runs, grades, documentation): [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
- **Story text** remains its publishers' copyright. It is redistributed for **non-commercial research and text-and-data mining only**; do not republish it as news or use it commercially. Publishers and people named may request removal (see Contact); removals are logged as provenance records.
- **Code:** MIT, at https://github.com/Shuvam-Banerji-Seal/tareekh.

## Ethics and sensitive content

- Stories name people, some private. Indian law bars naming victims of sexual offences and children in conflict with the law; 13,412 stories on such offences are flagged (`sensitive_topic = 1`, by a word list, so with false positives and misses). Published names are not redacted: the text is the published record. Filter on the flag, do not re-identify anyone, and do not use the collection to profile individuals. Removal requests (issue tracker or sbs22ms076@iiserkol.ac.in) withhold the story's text from the next version and from the repository's history.
- **Collection compliance.** This release's sitemap collector obeyed `robots.txt`; its Tribune re-parse, the archive collector's live fallback (71 stories), its recovery passes and the earlier crawls (63% of stories) did not consult it, and crawls sent a browser's, a research bot's or a library's User-Agent until 30 October 2026, then their own (`INDB-research`). For stories read from publishers' own hosts (archive and Common Crawl copies aside), the `robots.txt` rules for all crawlers (`*`) as of 1 November 2026 disallow none of those whose site's file could be read; for 23,923 stories on 13 hosts the file could not be read (most answered 403). Those stories are included. A publisher's opt-out is honoured as a removal request: the text is withheld from the next version.
- The retrieval topics were drafted with a language model and their dates checked against a cited source; the relevance grades are a model's, checked by annotators who used an AI assistant, not by independent human assessors.
- Coverage over-represents English and national dailies; it is not a sample of the Indian press.

## Limitations

- 18.7% of stories carry a date that an earlier crawl or recovery pass supplied with no evidence named (`date_evidence = 'earlier_crawl'`); filter on `date_evidence` when time matters.
- 2,016 archived stories dated by an earlier crawl alone bear their capture's day.
- Some repairs are inferences (marked in `provenance`); a defect without a signature survives every pass.

## Maintenance and contact

- **Maintainer:** the first author, Shuvam Banerji Seal (sbs22ms076@iiserkol.ac.in), with the co-authors.
- **Versions:** numbered releases (this is **1.0**); the `meta` table records the build commit and the card gives the file's SHA-256. Each version stays downloadable from this repository's history, except text removed on request.
- **Corrections:** open an issue at https://github.com/Shuvam-Banerji-Seal/tareekh/issues. Accepted corrections enter the next version as provenance records, so earlier experiments stay reproducible.
- **Removal requests** (publishers, or people named in a story): an issue, or privately by e-mail to the maintainer. The story's text is withheld from the next version and from the repository history; the removal is recorded in the provenance table.
- **Planned:** independent human judgments, more topics and judgments, and the Indian-language press.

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
