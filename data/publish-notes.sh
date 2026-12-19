#!/usr/bin/env bash
# The st-nee note-write publish (stelis ADR 0007 — synchronous burned-in
# publish): the SAME build + place the nightly runs, scoped to notes.
#
# Invoked by the write API (api/main.py:_publish_notes) after a note CRUD
# commits. Commit-first is the CALLER's contract: this script failing never
# unwinds the note row — the API logs loudly, responds "saved; publish
# pending", and the nightly repairs.
#
# Steps:
#   1. Take the SAME publish flock the nightly takes ($VAR_DIR/publish.lock)
#      so a note write and the nightly never interleave a publish. Bounded
#      wait (PUBLISH_LOCK_WAIT, default 60s): if the nightly holds the lock,
#      exit 75 (EX_TEMPFAIL) — the run holding the lock reads the SAME
#      committed store and bakes the note itself (or the next nightly does),
#      so "pending" is the truthful outcome, not a failure.
#   2. Scoped stelis build: `--from notes-harvest … notes`. The notes-store
#      digest names the changed canonical_names, and the harvest rebuilds only
#      those keys of the per-species notes/ dir (STELIS_REBUILD_KEYS, st-pd1).
#      The notes.json roll-up is retired (beeatlas-6x9): _data/notes.js reads
#      the dir directly, so the keyed file IS the handoff.
#   3. The site render, SCOPED to the species whose notes moved when it can be
#      proven sound (beeatlas-4oa), and a full `pnpm run build` when it cannot.
#      Notes reach exactly one template, so this is a few pages instead of 1668.
#   4. Merge-swap into SITE_ROOT (data/merge-swap.sh, the shared contract).
#
# NO baseline restore/snapshot and NO integration gate: notes/ is not a
# baseline artifact (data/artifacts.py baseline-files) and the data tier is
# untouched by a note write.
#
# Env contract mirrors data/nightly.sh ($BASE_DIR htdocs+var layout).
#
# data/finish-publish.sh runs this too, to finish publishing the nightly that Hostess
# built (ADR 0046), and sets three variables the API never does:
#   PUBLISH_LOCK_HELD=1  the caller already holds the publish lock, on file
#                        descriptor 200, which this inherits; take it again and the
#                        two would wait on each other.
#   EXTRA_RENDER_KEYS    more species to re-render, one canonical_name per line, beside
#                        those whose notes the harvest moved.
#   PUBLISH_PATH         the path recorded in the publish receipt: note (the default)
#                        or nightly.

set -euo pipefail

# uv/racket install to ~/.local/bin, which the systemd user service omits.
export PATH="$HOME/.local/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
# in_container, use_pinned_node, describe_code: host checkout vs the Fly image.
# shellcheck source=data/runtime-env.sh
. "$SCRIPT_DIR/runtime-env.sh"

BASE_DIR="${BASE_DIR:-/var/www/beeatlas.net}"
SITE_ROOT="${SITE_ROOT:-$BASE_DIR/htdocs}"
VAR_DIR="${VAR_DIR:-$BASE_DIR/var}"
# Stelis's build state — the SAME one the nightly uses (nightly.sh sets this
# identically). The two are publishers of ONE project and must share one
# observation history and cache: a note publish that keeps its own has no record
# of what the nightly built, so it cannot skip an unchanged task, cannot do a
# TARGETED harvest (st-pd1 needs the previous per-key observation), and cannot
# answer --moved-keys — it falls back to a full harvest and a full render every
# time, silently.
#
# This was missed when the state moved out of the engine checkout (stelis st-7wu:
# "state belongs to the project, not the checkout"). nightly.sh was updated, this
# script was not, so from that relocation until now every note publish ran against
# a state dir that did not exist. Exported, because scripts/fetch-data.sh does
# `cd "$STELIS_DIR"` and the default is cwd-relative.
export STELIS_STATE_DIR="${STELIS_STATE_DIR:-$VAR_DIR/stelis}"
DB_PATH="${DB_PATH:-$VAR_DIR/beeatlas.duckdb}"
EXPORT_DIR="${EXPORT_DIR:-$VAR_DIR/export}"
NOTES_DB_PATH="${NOTES_DB_PATH:-$HOME/beeatlas-store/notes.db}"
STELIS_DIR="${STELIS_DIR:-$HOME/dev/stelis}"
STELIS_PROJECT="$REPO_ROOT/stelis/beeatlas.rkt"  # the graph, by module path (Stelis ADR 0020)

# One epoch for the run: stelis build determinism ONLY. A note publish renders notes
# into static pages and does not touch the runtime artifacts the freshness label
# describes, so it inherits the export's existing `generated_at` stamp rather than
# advancing it (beeatlas-923); its scoped fetch-data.sh run leaves that stamp alone.
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(date +%s)}"

_ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
_elapsed() { echo $(( $(date +%s) - $1 ))s; }

echo "=== note publish $(_ts) ==="

mkdir -p "$VAR_DIR" "$EXPORT_DIR"

# 1. Publish lock, shared with the nightly. Bounded wait, then EX_TEMPFAIL.
if [[ -z "${PUBLISH_LOCK_HELD:-}" ]]; then
    exec 200>"$VAR_DIR/publish.lock"
    if ! flock -w "${PUBLISH_LOCK_WAIT:-60}" 200; then
        echo "publish lock busy after ${PUBLISH_LOCK_WAIT:-60}s — the holder bakes the committed note" >&2
        exit 75
    fi
fi

# Node via NVM (the systemd user service has no login shell environment); in the
# Fly image, the image's node.
cd "$REPO_ROOT"
use_pinned_node

# A publish that dies AFTER the harvest has spent stelis's per-key delta: the harvest
# recorded its observation, so the next publish's harvest cache-skips, --moved-keys
# truthfully reports "no keys moved", and a zero-key scoped render publishes a site
# missing the note — while the author was told "live". notes/ is excluded from the
# receipt's data fingerprint by design, so nothing else notices.
#
# So any failure from here on invalidates the receipt, which forces the next publish to
# render in FULL — and a full render reads the notes/ dir directly, healing it. Costs
# one extra full build; the alternative is silently dropping a note.
#
# Installed after the nvm block so `node` resolves. Exit 75 is excluded: the lock was
# busy, nothing ran, there is nothing to heal. api/main.py does this too, because a
# subprocess timeout SIGKILLs this script and no trap survives that.
_invalidate_receipt_on_failure() {
    local rc=$?
    if [[ $rc -ne 0 && $rc -ne 75 ]]; then
        echo "publish failed (rc=$rc) — invalidating the build receipt so the next publish renders in full" >&2
        node "$REPO_ROOT/scripts/build-receipt.mjs" --invalidate || true
    fi
    # stelis st-8x1: report the publish outcome back (path `note` — this script
    # merge-swaps the same contract the nightly does, and without a receipt the
    # build log's "site last published" line would lie after every note write),
    # then refresh the served operator page. Both guarded (|| true): failure
    # costs a badge, never the exit code. A run that died before its scoped
    # build appended captured nothing and marks nothing; rc==75 never got here.
    if [[ -n "${_sb_num:-}" ]]; then
        local _outcome="not-published"
        [[ -n "${_note_published:-}" ]] && _outcome="published"
        ( cd "$STELIS_DIR" && env BEEATLAS_DIR="$REPO_ROOT" racket src/main.rkt \
            --project "$STELIS_PROJECT" --mark-publish "$_sb_num" "$_sb_epoch" "$_outcome" "${_stage:-unknown}" "${PUBLISH_PATH:-note}" ) || true
    fi
    # The Machine's state dir holds the note saves' builds and the finishing step's,
    # not the nightly's, which runs on Hostess and sends /build-log.html itself
    # (ADR 0046); so this state dir's page is served beside it.
    if [[ -f "$STELIS_STATE_DIR/build-log.html" && -d "$SITE_ROOT" ]]; then
        cp "$STELIS_STATE_DIR/build-log.html" "$SITE_ROOT/build-log-notes.html" || true
    fi
}
trap _invalidate_receipt_on_failure EXIT
_sb_num=""
_sb_epoch=""
_note_published=""
_stage="notes-build"

# 2. Scoped stelis build: only the notes suffix, targeted to the changed keys.
echo "--- building notes (stelis, scoped) ---"
_t0=$(date +%s)
# The build writes down which build it appended and which notes/ keys moved
# (stelis st-3un), so neither needs a Racket launch of its own to ask. Emptied
# first: Stelis clears it too, but only once it starts, and a run that fails
# before that must not read the previous publish's answers.
STELIS_REPORT_DIR="$VAR_DIR/stelis-report-note"
rm -rf "$STELIS_REPORT_DIR"
export DB_PATH EXPORT_DIR NOTES_DB_PATH STELIS_DIR STELIS_REPORT_DIR
_fetch_rc=0
bash "$REPO_ROOT/scripts/fetch-data.sh" --from notes-harvest notes || _fetch_rc=$?
# stelis st-8x1: capture WHICH build the scoped run just appended, positively —
# the report names it, and its epoch must be this run's exported
# SOURCE_DATE_EPOCH. A failed build appended too and deserves its not-published
# receipt, hence capturing before the exit below; no report means nothing was
# appended, so nothing is marked.
if [[ -f "$STELIS_REPORT_DIR/build" ]]; then
    read -r _num _epoch < "$STELIS_REPORT_DIR/build" || true
    if [[ "${_epoch:-}" == "$SOURCE_DATE_EPOCH" ]]; then
        _sb_num="$_num"
        _sb_epoch="$_epoch"
    fi
fi
if [[ $_fetch_rc -ne 0 ]]; then
    echo "--- notes build FAILED (rc=$_fetch_rc) in $(_elapsed $_t0) ---" >&2
    exit "$_fetch_rc"
fi
echo "--- notes build done in $(_elapsed $_t0) ---"

# 3. Site render. SCOPED when we can prove it is sound (beeatlas-4oa), full
# otherwise. Two independent facts have to line up, and either one missing means a
# full build — never a partial publish:
#
#   WHICH species moved. Stelis's per-key observation of the notes/ dir, i.e. the
#   same digest that decided which keys to re-harvest (st-2k9 / st-066). Taking it
#   from there rather than from the API's canonical_name is what makes the render
#   agree with the harvest by construction: a publish deferred earlier leaves two
#   species pending, and the store digest knows that where one request does not.
#   The build's report carries it (moved-keys, what `--moved-keys notes` prints);
#   no file = stelis has no basis to answer, so render everything.
#
#   WHETHER _site may be added to. A scoped render rewrites a few pages over the
#   last full build's output and publishes the whole tree, so that tree must BE the
#   last full build's output, for the current code, manifest and data
#   (scripts/build-receipt.mjs — the same precondition Stelis's own partial
#   rebuilds enforce with prior-complete-build?, st-243).
_stage="site-build"
echo "--- building site ---"
_t0=$(date +%s)
cd "$REPO_ROOT"

_scoped=""
if [[ -f "$STELIS_REPORT_DIR/moved-keys" ]]; then
    _moved=$(cat "$STELIS_REPORT_DIR/moved-keys")
    # Stelis reports notes/ FILENAMES; the render is keyed by canonical_name. Same
    # basename mapping _data/notes.js applies when it reads the dir (beeatlas-6x9).
    _keys=$(printf '%s' "$_moved" | sed 's/\.json$//')
    if [[ -n "${EXTRA_RENDER_KEYS:-}" ]]; then
        _keys=$(printf '%s\n%s\n' "$_keys" "$EXTRA_RENDER_KEYS" | grep . | sort -u || true)
    fi
    if node scripts/build-receipt.mjs --check; then
        _scoped=yes
    fi
fi

if [[ -n "$_scoped" ]]; then
    # Deliberately EXPORTED even when empty: presence is the signal (the
    # STELIS_REBUILD_KEYS convention). Empty means "no species moved" — a real
    # answer, and a legitimately empty render — not "render everything".
    echo "--- scoped render: $(printf '%s' "$_keys" | grep -c . || true) species ---"
    BEEATLAS_RENDER_KEYS="$_keys" pnpm run build:content
else
    pnpm run build
fi
echo "--- site build done in $(_elapsed $_t0) ---"

# 4. Merge-swap into the served root. Exit 3 (SITE_ROOT absent) propagates as
# a failure here — unlike the nightly, a note write with nowhere to publish
# IS a publish failure (the API responds "pending").
_stage="merge-swap"
echo "--- publishing into $SITE_ROOT ---"
_t0=$(date +%s)
BASE_DIR="$BASE_DIR" SITE_ROOT="$SITE_ROOT" bash "$SCRIPT_DIR/merge-swap.sh"
_note_published=1
echo "published in $(_elapsed $_t0)"

echo "=== note publish complete $(_ts) ==="
