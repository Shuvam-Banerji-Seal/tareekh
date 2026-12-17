# The code of the TAREEKH release

This repository holds the code that built TAREEKH, the analyses behind every number
and figure of the WWW '27 resource paper, and the benchmarks' ground truth. The data
itself is one file on Hugging Face (`ShuvBan/tareekh`, `tareekh-v1.0.sqlite.zst`).

## From the public file to the paper

```bash
make venv       # .venv with requirements.txt
make download   # tareekh-v1.0.sqlite.zst into data/release/www/ (check its SHA-256 against the card)
make unpack     # decompress; pipeline/unpack_release.py adds the `articles` view and writes
                # the stored task files and artefacts back to the paths the scripts read
make verify     # paper/scripts/w05_independent_check.py: the paper's numbers recomputed
                # with fresh SQL from the file and ground_truth/, compared with the paper
make paper      # w01 profile -> w02 figures -> w03 numbers block -> LaTeX -> w04 gate
```

`make paper` writes the release profile (`paper/data/www_release.json`) from the file,
draws the figures, writes the numbers block into `paper/latex/www/WWW-27-resource/www-main.tex` and
compiles it; `w04_www_check.py` fails the build on more than 4 pages, an overfull box,
an undefined reference or citation, or any BibTeX or acmart warning.

The paper's other macros come from `paper/latex/ecir/numbers.tex`, written by
`paper/scripts/e02_ecir_macros.py` from the result files in `paper/data/`. To rebuild those
from the public file as well (they reproduce byte for byte):

```bash
cd paper/scripts
NEWS_DB=$PWD/../../data/release/www/tareekh-v1.0.sqlite python e01_ecir_profile.py
python e02_ecir_macros.py
```

## What each script does

| Script | Role |
|---|---|
| `pipeline/` | collection, extraction gates, dating by evidence, repair and integrity passes; `build_www_release.py` (the release file), `export_parquet.py` and `export_ground_truth.py` (the viewer tables and `ground_truth/`), `make_dataset_card.py`, `unpack_release.py`, `evaluate_retrieval.py` (nDCG@10, P@10 and judged@10 of a TREC run) |
| `paper/scripts/e01`–`e02` | the collection profile and the macros file |
| `e03`, `e10`, `e13` | dating and wire-attribution baselines (TF-IDF, fine-tuned encoders) |
| `e05`, `e06`, `e16`, `e19` | retrieval runs (SQLite FTS5, dense, Pyserini BM25/RM3 and priors, LLM query dating) |
| `e11` | judged evaluation: nDCG@10, bootstrap intervals, randomization tests, leave-one-run-out and leave-family-out |
| `e12`, `e14`, `e22_audit_score`, `e23` | the human hand-check samples and their scoring |
| `e17` | the re-fetch check against live and archived pages |
| `e18` | the Claude Haiku 5.5 relevance assessments (prompts, batches, merge) |
| `e21` | the event-memory study |
| `e24_assess_open` | the ten DeepSeek V4.1 Flash judgment rounds (TokenRouter) and their plurality vote |
| `w01`–`w08` | the WWW paper build: release profile, figures, numbers block, gate, independent check, name drift by outlet, retrieval rigour under both assessors, citation check |

Scripts that call models or fetch pages (`e03`, `e06`, `e13`, `e16`, `e17`, `e18`, `e19`,
`e21`, `e24`) have their results shipped in `paper/data/` and in the release file; the
build reads those results rather than re-running them.

## Not included

The working repository also holds code for an earlier study of political coverage
built on the same database (its politician and election tables and enrichment scripts).
That code and those tables are not part of this release, and no number in the paper
depends on them. `archive/scrapers/` keeps the earlier crawls' scripts for audit; they
carry the paths of the machine they ran on and are not meant to be run.
