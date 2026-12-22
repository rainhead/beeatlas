#!/usr/bin/env bash
# Code-only deploy (st-azn): ship a site-code change — templates, JS, CSS,
# pages — WITHOUT running the data pipeline. The render reuses the
# LAST-PUBLISHED export in $EXPORT_DIR, so the data tier is untouched:
# identical export inputs produce identical hashed data artifacts, and the
# slim manifest stays coherent. Fills the gap Model Y left when deploy.yml's
# deploy leg (push -> GH Actions -> S3/CloudFront) was deleted.
#
# On the Fly Machine it runs by itself on a new image's first boot (fly/start.sh),
# so a push to main, which deploys, needs no step here. By hand, as app:
#     fly ssh console -C 'setpriv --reuid=app --regid=app --init-groups bash /app/data/publish-code.sh'
#
# Steps:
#   1. Take the SAME publish flock the nightly's finishing step takes
#      ($VAR_DIR/publish.lock) so publishes never interleave. Waits (with a
#      note) rather than tempfailing — an interactive deploy queued behind
#      the nightly is better than one silently skipped.
#   2. Source NVM, `nvm use`, git pull --ff-only, `pnpm install --frozen-lockfile`.
#      In the Fly image (data/runtime-env.sh) none of this: a code change arrives as
#      a new image, and this script is the render that follows its deploy.
#   2b. Stop here, publishing nothing, when the build receipt shows a full build of
#      these inputs is already what is served (beeatlas-ky6d).
#   3. Gate: `pnpm run test:data` — the data-dependent JS suites run for real
#      here because $EXPORT_DIR exists (same gate as nightly step 4b).
#   4. `pnpm run build` against $EXPORT_DIR (lib/build-data-dir.js resolves
#      it ahead of public/data), then merge-swap (data/merge-swap.sh, the
#      shared publish contract). SITE_ROOT absent is a FAILURE here — a code
#      deploy with nowhere to publish is an error.
#
# NO stelis invocation, NO integration gate, NO baseline restore/snapshot:
# those all belong to the data tier, which this path never touches.
#
# CAVEAT — data-contract changes ship via the nightly, not here. If the code
# change expects a new or reshaped export artifact, the stale export in
# $EXPORT_DIR won't satisfy it: best case the build/test gate fails, worst
# case the site renders against data it misreads. For those, run the full
# `bash data/nightly.sh` (and see its note on intended contract changes and
# SKIP_INTEGRATION_GATE).
#
# Env contract mirrors data/nightly.sh ($BASE_DIR htdocs+var layout).
#
# ON HOSTESS, TO R2 (ADR 0051, Stage 2). `infra/hostess/nightly.sh --code` runs this in
# the nightly image built at origin/main, with the R2 key mounted (R2_CREDENTIALS_DIR)
# and EXPORT_DIR set to $VAR_DIR/published-export, the export the last publish to R2
# was built from (data/keep-published.sh keeps it). Then step 2b is skipped, since what
# R2 serves is not on this disk and the upload skips unchanged files anyway, and step 4
# uploads with data/publish_r2.py instead of merge-swapping, then keeps the rendered
# site for rollback.

set -euo pipefail

# pnpm-adjacent tooling installs to ~/.local/bin, which non-login shells omit.
export PATH="$HOME/.local/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
# in_container, use_pinned_node, describe_code: host checkout vs the Fly image.
# shellcheck source=data/runtime-env.sh
. "$SCRIPT_DIR/runtime-env.sh"

BASE_DIR="${BASE_DIR:-/var/www/beeatlas.net}"
SITE_ROOT="${SITE_ROOT:-$BASE_DIR/htdocs}"
VAR_DIR="${VAR_DIR:-$BASE_DIR/var}"
EXPORT_DIR="${EXPORT_DIR:-$VAR_DIR/export}"

# One epoch for the run, for BUILD DETERMINISM ONLY. It deliberately does not
# reach the slim manifest's generated_at: this path rebuilds the site against an
# unchanged export, so the freshness label must keep whatever the last real data
# refresh stamped (beeatlas-923). That stamp lives in the export dir and is written
# by scripts/fetch-data.sh, which this path never runs.
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(date +%s)}"
R2="${R2_CREDENTIALS_DIR:+1}"

_ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
_elapsed() { echo $(( $(date +%s) - $1 ))s; }

echo "=== code publish $(_ts) ==="

# The render needs the last-published export; without one there is nothing
# to inline (fresh host, or wrong VAR_DIR). That's a nightly's job to fix.
if [[ ! -d "$EXPORT_DIR" ]] || [[ -z "$(ls -A "$EXPORT_DIR")" ]]; then
    echo "ERROR: no export at $EXPORT_DIR — run the full nightly first (bash data/nightly.sh)" >&2
    exit 1
fi

mkdir -p "$VAR_DIR"

# 1. Publish lock, shared with the nightly's finishing step.
exec 200>"$VAR_DIR/publish.lock"
if ! flock -n 200; then
    echo "publish lock busy (the nightly's finishing step in flight) — waiting..."
    flock 200
fi

# 2. Sync source + dependencies.
echo "--- syncing source + dependencies ---"
_t0=$(date +%s)
cd "$REPO_ROOT"
use_pinned_node
if in_container; then
    describe_code
else
    git pull --ff-only
    # `--frozen-lockfile` is pnpm's `npm ci`: fail rather than silently rewrite the
    # lockfile. The lockfile-hash cache this used to share with the nightly is gone
    # — see the rationale in data/nightly.sh; in short, pnpm neither wipes the tree
    # nor compiles anything now, and an unconditional install verifies node_modules
    # instead of trusting a hash that could not see it.
    pnpm install --frozen-lockfile
fi
echo "sync done in $(_elapsed $_t0)"

# 2b. Skip the render when it would reproduce the site already served (beeatlas-ky6d,
# ADR 0045). A deploy re-rendered all ~1,700 pages even when it changed nothing a page
# is built from, holding the publish lock for minutes on a Machine whose CPU credit the
# restart had just reset, so a publish queued behind it waited that long.
# --check-deploy passes only when every repo file a full build reads (`deploy`), the
# data dir, the Vite manifest and _site's file list all match the last full build's
# receipt. The receipt describes _site, not what is served, so also require the served
# manifest to be _site's: merge-swap writes it last, so a match means this _site was
# published in full. The manifest keeps naming the commit that rendered it.
export EXPORT_DIR  # the receipt's data dir; step 3 relies on it too
if [[ -z "$R2" ]] && node scripts/build-receipt.mjs --check-deploy \
    && cmp -s "$REPO_ROOT/_site/data/manifest.json" "$SITE_ROOT/data/manifest.json"; then
    echo "=== code publish skipped: the served site is already a full build of these inputs $(_ts) ==="
    exit 0
fi

# 3. JS data-dependent test gate (nightly step 4b): the artifacts exist, so
# these run for real. A failure means the rendered site would be wrong —
# abort rather than publish.
echo "--- JS data-dependent test gate ---"
_t0=$(date +%s)
if ! pnpm run test:data; then
    echo "JS DATA TEST GATE FAILED in $(_elapsed $_t0) — aborting publish" >&2
    exit 1
fi
echo "JS data test gate passed in $(_elapsed $_t0)"

# 4. Render against the last-published export, then merge-swap.
echo "--- building site ---"
_t0=$(date +%s)
pnpm run build
echo "--- site build done in $(_elapsed $_t0) ---"

if [[ -n "$R2" ]]; then
    echo "--- publishing to R2 ($R2_BUCKET) ---"
    _t0=$(date +%s)
    uv run --no-sync --directory "$SCRIPT_DIR" python publish_r2.py upload \
        --site "$REPO_ROOT/_site" --lock "$VAR_DIR/publish.lock" --verify
    echo "published to R2 in $(_elapsed $_t0)"
    bash "$SCRIPT_DIR/keep-published.sh" "$EXPORT_DIR" "$REPO_ROOT/_site" "$VAR_DIR" "$BASE_DIR/sites" \
        || echo "WARN: could not keep the published site for rollback (above)" >&2
else
    echo "--- publishing into $SITE_ROOT ---"
    _t0=$(date +%s)
    BASE_DIR="$BASE_DIR" SITE_ROOT="$SITE_ROOT" bash "$SCRIPT_DIR/merge-swap.sh"
    echo "published in $(_elapsed $_t0)"
fi

echo "=== code publish complete $(_ts) ==="
