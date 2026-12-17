# Build the paper from the database. Nothing here is hand-maintained: the
# analysis writes JSON, the JSON writes the figures and the LaTeX macros, and
# the paper quotes only macros. Change the database and `make` moves the paper.

# Resolved against this Makefile's directory, because the analysis rules cd into
# scripts/ before running and a relative path would move with them.
DB   ?= $(abspath ../data/news.db)
# The repo ships no venv. Use ../.venv if someone made one, else system python3.
PY   ?= $(shell test -x $(abspath ../.venv/bin/python) \
           && echo $(abspath ../.venv/bin/python) || echo python3)
TEX  := latex/icwsm.tex
DATA := data/corpus_profile.json data/attention.json data/accountability.json \
        data/trends.json data/events.json

.PHONY: all analysis figures docs paper clean distclean check diagrams
all: paper

analysis: $(DATA)

data/corpus_profile.json: scripts/a01_corpus.py $(DB)
	cd scripts && NEWS_DB=$(DB) $(PY) a01_corpus.py
data/attention.json: scripts/a02_attention.py $(DB)
	cd scripts && NEWS_DB=$(DB) $(PY) a02_attention.py
data/accountability.json: scripts/a03_accountability.py $(DB)
	cd scripts && NEWS_DB=$(DB) $(PY) a03_accountability.py
data/trends.json: scripts/a04_trends.py $(DB)
	cd scripts && NEWS_DB=$(DB) $(PY) a04_trends.py
data/events.json: scripts/a05_events.py $(DB)
	cd scripts && NEWS_DB=$(DB) $(PY) a05_events.py

figures: $(DATA)
	cd scripts && $(PY) a06_figures.py

latex/numbers.tex: $(DATA) scripts/a07_macros.py
	cd scripts && $(PY) a07_macros.py

# latexmk runs bibtex, then pdflatex twice more so the label warning clears.
# Keep the prose documents in step with the database too.
docs: data/corpus_profile.json
	cd scripts && $(PY) a08_sync_docs.py

paper: latex/numbers.tex figures docs
	cd latex && latexmk -pdf -interaction=nonstopmode icwsm.tex >/dev/null
	cd latex && pdflatex -interaction=nonstopmode icwsm.tex >/dev/null
	cd latex && pdflatex -interaction=nonstopmode icwsm.tex >/dev/null
	@$(MAKE) --no-print-directory check

# The submission must build with nothing in the log. Fail loudly if it does not.
check:
	@w=$$(grep -cE 'Warning|Overfull|Underfull|^! ' latex/icwsm.log); \
	b=$$(grep -cE 'Warning|error' latex/icwsm.blg); \
	p=$$(pdfinfo latex/icwsm.pdf | awk '/Pages/{print $$2}'); \
	echo "pages: $$p  latex issues: $$w  bibtex issues: $$b"; \
	if [ "$$w" != "0" ] || [ "$$b" != "0" ]; then \
	  grep -nE 'Warning|Overfull|Underfull|^! ' latex/icwsm.log; exit 1; fi

# Regenerating the diagrams costs money and needs OPENAI_API_KEY in ../.env.
# The PNGs are committed, so this is only for when a diagram actually changes.
diagrams:
	$(PY) scripts/gen_diagram.py pipeline
	$(PY) scripts/gen_diagram.py layers

clean:
	cd latex && latexmk -C >/dev/null 2>&1 || true
distclean: clean
	rm -f $(DATA) latex/numbers.tex

# ------------------------------------------------------------------ ECIR 2027
# The resource paper (Springer LNCS) quotes only macros generated from the
# database, like the ICWSM paper, and must also build with nothing in the log.
ECIR := latex/ecir
.PHONY: sigir sigir-check ecir ecir-check ecir-dating ecir-wire ecir-transformer ecir-retrieval ecir-audit ecir-datasheet ecir-refetch
# The database writes through its WAL file, so news.db's own mtime rarely
# moves: the profile is rebuilt on every `make ecir` rather than by timestamp.
.PHONY: FORCE
data/ecir_profile.json: scripts/e01_ecir_profile.py FORCE
	cd scripts && NEWS_DB=$(DB) $(PY) e01_ecir_profile.py
# judgments of the retrieval pool, where the assessors have run (e18_assess.py merge)
JUDGMENTS := $(wildcard ../data/ecir/tasks/retrieval/judgments/*.jsonl)
JUDGED := $(if $(JUDGMENTS),data/ecir_judged.json)
# e07 writes data/ecir_figdata.json, from which some macros come, so it runs first
# the hand audit's error rates, scored once the authors' sheet is filled (annotate/app.py)
data/ecir_audit.json: scripts/e22_audit_score.py $(wildcard ../data/ecir/audit/audit_sample.csv)
	cd scripts && $(PY) e22_audit_score.py
# the hand check of the wire task's byline labels (e23_byline_score.py)
data/ecir_byline.json: scripts/e23_byline_score.py $(wildcard ../data/ecir/tasks/wire/byline_audit.csv)
	cd scripts && $(PY) e23_byline_score.py
$(ECIR)/numbers.tex: data/ecir_profile.json data/ecir_audit.json data/ecir_byline.json scripts/e02_ecir_macros.py $(ECIR)/fig_confusion.pdf \
                     $(wildcard data/ecir_dating.json data/ecir_retrieval.json data/ecir_wire.json data/ecir_transformer.json) $(JUDGED)
	cd scripts && $(PY) e02_ecir_macros.py
$(ECIR)/fig_collection.pdf: data/ecir_profile.json scripts/e04_ecir_figures.py
	cd scripts && $(PY) e04_ecir_figures.py
# the judged retrieval results, rebuilt whenever a judge has written more grades
# the authors' grades (author_sample.csv, filled by annotate/app.py) are scored here too
data/ecir_judged.json: scripts/e11_eval_retrieval.py $(JUDGMENTS) $(wildcard ../data/ecir/tasks/retrieval/author_sample.csv)
	cd scripts && $(PY) e11_eval_retrieval.py
# figures read from the database and from the task outputs; one script writes all five
$(ECIR)/fig_confusion.pdf: data/ecir_profile.json scripts/e07_figures.py $(wildcard data/ecir_dating.json data/ecir_wire.json data/ecir_transformer.json) $(JUDGED)
	cd scripts && $(PY) e07_figures.py
# the wire-attribution baselines take about 100 minutes, so they too run only on request
ecir-wire:
	cd scripts && NEWS_DB=$(DB) $(PY) e10_wire.py
# the dating baselines take about 12 hours on this machine (the 4,000-a-year curve point most), so they run only on request
ecir-dating:
	cd scripts && NEWS_DB=$(DB) $(PY) e03_dating.py
# the fine-tuned transformer baselines, after the two above, on the GPU (minutes
# a task for MiniLM; ModernBERT reads 512 tokens and takes about an hour)
ecir-transformer:
	cd scripts && TRANSFORMER_DEVICE=cuda ../../.venv-dense/bin/python e13_transformer.py
	cd scripts && TRANSFORMER_DEVICE=cuda TRANSFORMER_MODEL=answerdotai/ModernBERT-base \
	    TRANSFORMER_MAX_LEN=512 TRANSFORMER_BATCH=16 ../../.venv-dense/bin/python e13_transformer.py
# the retrieval runs, pool and authors' sample, on request: the FTS5 runs of the
# first pipeline (kept unpooled in runs/extra), the Pyserini runs (Java 21 in
# ../.venv-pyserini), the dense and re-ranker runs on the GPU, then the pool
PYSERINI := $(abspath ../.venv-pyserini)
ecir-retrieval:
	cd scripts && NEWS_DB=$(DB) $(PY) e05_retrieval.py
	cd scripts && JAVA_HOME=$(PYSERINI)/lib/jvm OPENAI_API_KEY=not-used $(PYSERINI)/bin/python e16_pyserini.py
	cd scripts && DENSE_DEVICE=cuda ../../.venv-dense/bin/python e06_dense.py dense densend qwen
	cd scripts && ../../.venv-dense/bin/python e19_query_dating.py
	cd scripts && $(PY) e05_retrieval.py --pool
	cd scripts && $(PY) e18_assess.py extend
# then grade the new batches (assess/prompts/, one Haiku subagent each), and
#   cd scripts && $(PY) e18_assess.py merge && $(PY) e12_author_sample.py
# the release datasheet, docs/ecir/datasheet.md in the main repository, from the same data as the paper
ecir-datasheet:
	cd scripts && $(PY) e15_datasheet.py
# the re-fetch check: a stratified sample fetched again from the archive or the
# publisher (network, paced by pipeline/pacing.py; pages cached in data/ecir/refetch_cache)
ecir-refetch:
	cd scripts && NEWS_DB=$(DB) $(PY) e17_refetch.py
# the random sample of stories the authors check by hand
ecir-audit:
	cd scripts && NEWS_DB=$(DB) $(PY) e14_audit_sample.py
ecir: $(ECIR)/numbers.tex $(ECIR)/fig_collection.pdf $(ECIR)/fig_confusion.pdf
	cd $(ECIR) && latexmk -pdf -interaction=nonstopmode ecir.tex >/dev/null || true
	cd $(ECIR) && pdflatex -interaction=nonstopmode ecir.tex >/dev/null || true
	@$(MAKE) --no-print-directory ecir-check
# the SIGIR resource-paper version (ACM sigconf), from the same macros and figures
sigir: $(ECIR)/numbers.tex $(ECIR)/fig_collection.pdf $(ECIR)/fig_confusion.pdf
	cd $(ECIR) && latexmk -pdf -interaction=nonstopmode sigir.tex >/dev/null || true
	cd $(ECIR) && pdflatex -interaction=nonstopmode sigir.tex >/dev/null || true
	@$(MAKE) --no-print-directory sigir-check
sigir-check:
	@$(PY) scripts/s02_sigir_check.py
ecir-check:
	@w=$$(grep -cE 'Warning|Overfull|Underfull|^! ' $(ECIR)/ecir.log); \
	b=$$(if test -f $(ECIR)/ecir.blg; then grep -cE 'Warning|error' $(ECIR)/ecir.blg; else echo 0; fi); \
	p=$$(pdfinfo $(ECIR)/ecir.pdf | awk '/Pages/{print $$2}'); \
	echo "ecir pages: $$p  latex issues: $$w  bibtex issues: $$b"; \
	if [ "$$w" != "0" ] || [ "$$b" != "0" ]; then \
	  grep -nE 'Warning|Overfull|Underfull|^! ' $(ECIR)/ecir.log | head -40; exit 1; fi

# ------------------------------------------------------------------ WWW 2027
# The TAREEKH resource paper (ACM sigconf, 4 pages including references), one
# self-contained file: w01 profiles the public release file (when it is present),
# w02 draws the figure from that profile, w03 writes the numbers block and the
# bibliography into the .tex, and w04 fails the build on anything a reviewer
# would see (over 4 pages, an error, an overfull box, an undefined reference or
# citation, a BibTeX warning, a draft marker).
WWW := latex/www
RELEASE_FILE := $(abspath ../data/release/www/tareekh-v1.0.sqlite)
.PHONY: www www-check
data/www_release.json: scripts/w01_release_profile.py $(wildcard $(RELEASE_FILE))
	cd scripts && $(PY) w01_release_profile.py
$(WWW)/figures/fig_timeline.pdf: data/www_release.json scripts/w02_www_figures.py
	cd scripts && $(PY) w02_www_figures.py
data/www_human.json: scripts/w09_human_agreement.py $(wildcard ../data/release/www/ground_truth/human/*.jsonl)
	cd scripts && $(PY) w09_human_agreement.py
# the paper is the co-authors' layout on Overleaf: WWW-27-resource/www-main.tex, which
# inputs its sections from the same folder; it compiles from latex/www (figures/ there)
www: data/www_release.json data/www_human.json $(WWW)/figures/fig_timeline.pdf
	cd scripts && $(PY) w03_www_numbers.py
	cd $(WWW) && BIBINPUTS=WWW-27-resource: latexmk -pdf -interaction=nonstopmode WWW-27-resource/www-main.tex >/dev/null || true
	@$(MAKE) --no-print-directory www-check
www-check:
	@$(PY) scripts/w04_www_check.py
# Recompute the paper's numbers independently from the public release file
# (w05 shares no code with the scripts that wrote the macros) and compare.
.PHONY: www-verify
www-verify:
	cd scripts && $(PY) w05_independent_check.py
