# TAREEKH: from the public release file to every number and figure of the paper.
#
#   make venv       a virtual environment with requirements.txt
#   make download   fetch the release file from Hugging Face into data/release/www/
#   make unpack     decompress it and lay out the task files the scripts read
#   make verify     recompute the paper's numbers from the file (independent check)
#   make paper      rebuild the WWW '27 paper: profile, figure, numbers block, PDF, gate
#   make card       regenerate the dataset card (docs/DATASET_CARD.md)
#   make help       this list
PY   ?= $(shell test -x .venv/bin/python && echo .venv/bin/python || echo python3)
REL  := data/release/www
FILE := $(REL)/tareekh-v1.0.sqlite
HF   := ShuvBan/tareekh

.PHONY: help venv download unpack verify paper card
help:
	@sed -n '3,9p' Makefile | sed 's/^# \{0,1\}//'

venv:
	python3 -m venv .venv
	.venv/bin/pip install -q -r requirements.txt

download:
	mkdir -p $(REL)
	$(PY) -c "from huggingface_hub import hf_hub_download as d; d('$(HF)', 'tareekh-v1.0.sqlite.zst', repo_type='dataset', local_dir='$(REL)')"

$(FILE): $(FILE).zst
	zstd -d -f $< -o $@
	$(PY) pipeline/unpack_release.py $@

unpack: $(FILE)

verify: $(FILE)
	$(MAKE) -C paper www-verify PY=$(abspath $(PY))

paper: $(FILE)
	$(MAKE) -C paper www PY=$(abspath $(PY))

card:
	$(PY) pipeline/make_dataset_card.py
	cp $(REL)/README.md docs/DATASET_CARD.md
