#!/usr/bin/env bash
# Copy what the public TAREEKH repository publishes from this working repository
# into a separate checkout (default /store/shuvam/tareekh), file by file from an
# allow-list, so nothing private (data/, .env, logs, the earlier political-coverage
# study's tables) can slip in. Run from the working repository's root:
#
#   tools/sync_public_repo.sh [DEST]
#
# then review `git -C DEST status`, commit and push there.
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${1:-/store/shuvam/tareekh}"
mkdir -p "$DEST"
cd "$SRC"

copy() { mkdir -p "$DEST/$(dirname "$1")"; cp -p "$1" "$DEST/$1"; }

# collection, repair, release and card code (not the earlier study's political layers,
# not the private uploader)
for f in pipeline/*.py pipeline/*.sh; do
  case "$(basename "$f")" in
    upload_hf.py|enrich_politicians.py|enrich_election_results.py) continue ;;
  esac
  copy "$f"
done
for f in $(find src -name '*.py' -not -path '*/__pycache__/*'); do copy "$f"; done
copy annotate/app.py
copy archive/README.md
for f in archive/scrapers/*; do copy "$f"; done
copy tools/sync_public_repo.sh

# the benchmarks' ground truth, as on Hugging Face
rm -rf "$DEST/ground_truth"; cp -rp data/release/www/ground_truth "$DEST/ground_truth"
# judged_pairs.jsonl carries story openings (publishers' text): Hugging Face only
rm -f "$DEST/ground_truth/retrieval/judged_pairs.jsonl"
rm -rf "$DEST"/ground_truth/retrieval/judgments/*/raw
grep -v -e ' retrieval/judged_pairs.jsonl$' -e '/raw/round[0-9]*.jsonl.gz$' data/release/www/ground_truth/SHA256SUMS > "$DEST/ground_truth/SHA256SUMS"

# the analysis behind every number and figure of the papers
copy paper/Makefile
for f in paper/scripts/*.py; do copy "$f"; done
for f in paper/data/ecir_*.json paper/data/www_*.json paper/data/events.json; do copy "$f"; done
copy paper/latex/ecir/numbers.tex
copy paper/latex/ecir/references.bib
# the paper as the co-authors keep it on Overleaf: www-main.tex and its sections in WWW-27-resource/
rm -rf "$DEST/paper/latex/www/WWW-27-resource"
for f in paper/latex/www/WWW-27-resource/*.tex paper/latex/www/WWW-27-resource/*.bib; do copy "$f"; done
for f in www-main.pdf acmart.cls ACM-Reference-Format.bst; do copy "paper/latex/www/$f"; done
rm -f "$DEST"/paper/latex/www/www_sbs.{tex,bib,pdf}     # the earlier single-file paper
for f in paper/latex/www/figures/*; do copy "$f"; done

# documentation
mkdir -p "$DEST/docs"
cp -p docs/ecir/datasheet.md "$DEST/docs/datasheet.md"
cp -p docs/ecir/datasheet.template.md "$DEST/docs/datasheet.template.md"
{ printf '%s\n\n' '> These are the guidelines as the assessors received them, when the collection was still called INDB; paths name the working repository. The Haiku and DeepSeek assessors read their grading section (`data/ecir/tasks/retrieval/assess/guidelines.v2.md` in the working repository; stored in the release file'"'"'s `artefacts`).'; cat docs/ecir/judging_guidelines.md; } > "$DEST/docs/judging_guidelines.md"
cp -p docs/www/public/CODE.md "$DEST/docs/CODE.md"
cp -p docs/www/STYLE_CHECK.md "$DEST/docs/WWW_CALL_CHECK.md"
cp -p data/release/www/README.md "$DEST/docs/DATASET_CARD.md"
mkdir -p "$DEST/docs/www"; cp -p docs/www/README.template.md "$DEST/docs/www/README.template.md"
copy requirements.txt
copy pyproject.toml
# public-only files (the working repository keeps its own LICENSE and Makefile)
for f in LICENSE Makefile CITATION.cff .gitignore; do cp -p "docs/www/public/$f" "$DEST/$f"; done

# the README, rendered from its template with the analysis's values
(cd "$DEST" && python3 pipeline/make_readme.py README.md >/dev/null)

# secrets gate: refuse to finish if anything that looks like a credential got in
if grep -rIlE '(hf_[A-Za-z0-9]{30,}|sk-(proj-)?[A-Za-z0-9]{32,}|ghp_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16})' "$DEST" \
     --exclude-dir=.git; then
  echo "possible credential found above; aborting" >&2; exit 1
fi
echo "synced into $DEST"
