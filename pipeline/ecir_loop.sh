#!/usr/bin/env bash
# ECIR 2027 background loop: collect, enrich, check, repeat, until data/ecir/STOP.
#
# SQLite takes one writer, so this is one process that alternates phases rather
# than several processes racing for the file. Every writing step runs under
# flock on data/.writer.lock, and anything else that writes (a manual pass, a
# cron-driven fix) must take the same lock:
#
#     flock data/.writer.lock <command>
#
# Phases per cycle:
#   collect   collect_era.py over the thinnest (outlet, year) cells, bounded by
#             --max-cells so the loop returns regularly
#   every ENRICH_EVERY cycles:
#     backup    compressed snapshot into data/backups/, newest three kept
#     enrich    URL dates, 1 January placeholders, language, sections, text
#               repair, then the integrity passes and the link layers
#     recover   bounded network recovery of titles, dates and bylines
#     snapshot  one line into data/ecir/progress.jsonl
#
# Start:   nohup pipeline/ecir_loop.sh >/dev/null 2>&1 &
# Stop:    touch data/ecir/STOP      (finishes the current step, then exits)
# Watch:   tail -f data/ecir/loop.log ; tail -1 data/ecir/progress.jsonl

set -u
cd "$(dirname "$0")/.."

PY=.venv/bin/python
ST=data/ecir
LOCK=data/.writer.lock
# three archive cells (about 2.5 h at the archive's pace) then enrichment every
# cycle: collect_live.py adds about 10,000 stories an hour, which should not
# wait most of a day for dating, dedup and text repair
MAX_CELLS=${MAX_CELLS:-3}
ENRICH_EVERY=${ENRICH_EVERY:-1}
YEARS=${YEARS:-1996-2026}
TARGET=${TARGET:-400}

mkdir -p "$ST" data/backups
touch "$LOCK"
LOG="$ST/loop.log"

# Only one loop. The loop lock is separate from the writer lock, which each
# step takes and releases, so a manual writer can slip in between steps.
exec 9>"$ST/.loop.lock"
if ! flock -n 9; then
    echo "$(date '+%F %T') another ecir_loop is running; exiting" >> "$LOG"
    exit 0
fi

log() { echo "$(date '+%F %T') [loop $$] $*" >> "$LOG"; }
stopped() { [ -f "$ST/STOP" ]; }
writer() {
    local name=$1; shift
    local t0=$SECONDS
    flock "$LOCK" "$@" >> "$LOG" 2>&1
    local rc=$?
    log "  $name rc=$rc in $((SECONDS - t0))s"
    return $rc
}

# network passes take data/.writer.lock themselves, only while they write
# (pipeline/writelock.py); running them under flock as well would deadlock
step() {
    local name=$1; shift
    local t0=$SECONDS
    "$@" >> "$LOG" 2>&1
    local rc=$?
    log "  $name rc=$rc in $((SECONDS - t0))s"
    return $rc
}

backup() {
    local stamp tmp
    stamp=$(date +%Y%m%d-%H%M%S)
    tmp="data/backups/news-$stamp.db"
    # the sqlite backup API copies a consistent snapshot even with readers open
    flock "$LOCK" $PY -c "import sqlite3; s=sqlite3.connect('data/news.db'); d=sqlite3.connect('$tmp'); s.backup(d); d.close()" \
        >> "$LOG" 2>&1 || { log "  backup FAILED"; rm -f "$tmp"; return 1; }
    zstd -3 -T8 -q --rm "$tmp" -o "$tmp.zst" >> "$LOG" 2>&1
    # keep the newest three
    ls -1t data/backups/news-*.db.zst 2>/dev/null | tail -n +4 | xargs -r rm -f
    log "  backup $tmp.zst ($(du -h "$tmp.zst" | cut -f1))"
}

log "start: years=$YEARS target=$TARGET max_cells=$MAX_CELLS enrich_every=$ENRICH_EVERY"
cycle=0
while ! stopped; do
    cycle=$((cycle + 1))
    log "cycle $cycle: collect"
    # collect_era.py waits for the writer lock itself and holds it for its run
    $PY pipeline/collect_era.py --years "$YEARS" --target "$TARGET" \
        --max-cells "$MAX_CELLS" --workers 6 --skip-live >> "$LOG" 2>&1
    log "  collect rc=$?"
    # stories the live-sitemap collector (collect_live.py, run separately) has
    # staged; it fetches without the lock and leaves writing to this step
    writer live_ingest $PY pipeline/collect_live.py --ingest
    stopped && break

    if (( cycle % ENRICH_EVERY == 0 )); then
        log "cycle $cycle: enrich"
        backup || log "  continuing without a fresh backup"
        # local passes first; repair_text changes bodies, so it must precede
        # clean-db, which rehashes and re-elects duplicates
        writer url_dates      $PY pipeline/fix_dates_from_url.py
        writer impossible_dates $PY pipeline/fix_impossible_dates.py
        writer jan1_dates     $PY pipeline/fix_placeholder_dates.py
        writer language       $PY pipeline/detect_language.py
        writer sections       $PY pipeline/infer_sections.py
        writer repair_text    $PY pipeline/repair_text.py
        writer bylines        $PY pipeline/normalize_bylines.py --show 0
        writer clean_db       make clean-db
        stopped && break
        # the link layers (politicians, parties, places) serve the coverage
        # study, not the ECIR tasks, and took 82 minutes a cycle by 3 October
        if (( cycle % 3 == 0 )); then
            writer links          make links
        fi
        stopped && break
        # network recovery, bounded so a cycle returns to collection. All three
        # are paced by pacing.py (about 1.5 s per archive request), so these
        # limits cost roughly 30, 40 and 15 minutes; dates come first in value,
        # since an undated story is outside the panel, bylines last.
        step titles_network    $PY pipeline/recover_titles.py --limit 600 --workers 4
        step dates_network     $PY pipeline/recover_missing_dates.py --limit 600 --workers 4
        # publishers' sitemaps vouch for (or correct) dates from earlier crawls
        step dates_sitemap     $PY pipeline/verify_dates_sitemap.py --limit 150
        step authors_network   $PY pipeline/recover_authors.py --limit 300 --workers 4
        $PY pipeline/ecir_progress.py >> "$ST/progress.jsonl" 2>> "$LOG"
        log "  snapshot: $(tail -1 "$ST/progress.jsonl" | $PY -c 'import sys,json; d=json.load(sys.stdin); print(d["stories"], "stories,", d["panel_cells_ge30"], "cells>=30,", d["panel_cells_ge100"], "cells>=100")')"
    fi
done
log "stopped after cycle $cycle"
