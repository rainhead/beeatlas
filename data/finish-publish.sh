#!/usr/bin/env bash
# The Machine's half of the handoff (ADR 0046, beeatlas-uibw.5): publish the nightly
# that Hostess built and sent to STAGING (data/send-build.sh). Hostess runs it over Fly
# SSH as the app user, after a send whose check passed:
#     setpriv --reuid=app --regid=app --init-groups bash /app/data/finish-publish.sh
#
# Under the publish lock, which every publish on the Machine takes:
#   1. Check the staged build against this checkout (scripts/build-receipt.mjs). A
#      deploy that landed after Hostess read the Machine's commit fails it, and the
#      Machine builds nothing in its place: Hostess builds again, which costs it
#      seconds and would cost the Machine minutes.
#   2. Install the staged build where the deploy render reads it: the export, _site,
#      and the build receipt and Vite manifest under .cache.
#   3. Merge-swap the installed _site into the served root (data/merge-swap.sh).
#
# The last line of output is "finish-publish: <outcome>", because flyctl's exit status
# is 1 both when this fails and when the connection does. Outcomes, with the exit status:
#   published  0   the site now serves this build
#   stale      79  the staged build does not match this checkout; nothing changed
#   busy       75  a lock was held past its wait; nothing changed
#   failed     1   anything else. If the install had begun, the build receipt is
#                  withdrawn, so the next deploy renders in full.
set -euo pipefail

# Over Fly SSH, HOME is root's even after setpriv has dropped to the app user, and the
# app user cannot read it. DuckDB looks for its extensions under HOME, so a step that
# loads one fails (the first publish did, 2026-11-03). Take HOME from the user this runs
# as, as a login would.
HOME="$(getent passwd "$(id -un)" | cut -d: -f6)"
export HOME

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BASE_DIR="${BASE_DIR:-/var/www/beeatlas.net}"
SITE_ROOT="${SITE_ROOT:-$BASE_DIR/htdocs}"
VAR_DIR="${VAR_DIR:-/data/var}"
EXPORT_DIR="${EXPORT_DIR:-$VAR_DIR/export}"
STAGING="${STAGING:-/data/staging}"
STAGING_LOCK="${STAGING_LOCK:-$VAR_DIR/staging.lock}"
LOCK_WAIT="${PUBLISH_LOCK_WAIT:-600}"
export VAR_DIR EXPORT_DIR

_outcome=failed
trap 'rc=$?; [[ $rc -eq 0 ]] && _outcome=published; echo "finish-publish: $_outcome"' EXIT

echo "=== finishing the nightly's publish $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="

# The publish lock first, as everywhere, then the staging lock, so that a send cannot
# rewrite STAGING while it is read.
exec 200>"$VAR_DIR/publish.lock"
if ! flock -w "$LOCK_WAIT" 200; then
    echo "the publish lock was held for more than ${LOCK_WAIT}s" >&2
    _outcome=busy; exit 75
fi
exec 201>"$STAGING_LOCK"
if ! flock -w "$LOCK_WAIT" 201; then
    echo "the staging lock was held for more than ${LOCK_WAIT}s" >&2
    _outcome=busy; exit 75
fi

cd "$REPO_ROOT"
for d in "$STAGING/export" "$STAGING/site" "$STAGING/cache/beeatlas-build" "$STAGING/cache/beeatlas-vite"; do
    [[ -d "$d" ]] || { echo "nothing staged: no $d" >&2; exit 1; }
done
# 1. Stale only when the receipt says so; any other failure of the check is a failure.
_check_rc=0
_check_out=$(EXPORT_DIR="$STAGING/export" BEEATLAS_SITE_DIR="$STAGING/site" BEEATLAS_CACHE_DIR="$STAGING/cache" \
        node scripts/build-receipt.mjs --check 2>&1) || _check_rc=$?
echo "$_check_out"
if [[ $_check_rc -ne 0 ]]; then
    if grep -q '^build receipt stale:' <<< "$_check_out"; then
        _outcome=stale; exit 79
    fi
    exit 1
fi

# 2. Each tree is copied beside its live one and renamed into place, so it is always
# either the old tree or the new. Several trees cannot change at one instant, so the
# receipt is withdrawn first and installed last: a run that dies in between leaves no
# receipt, and the next render is a full one, from whatever the trees then hold.
node scripts/build-receipt.mjs --invalidate
_install() {  # _install FROM TO
    local from="$1" to="$2"
    rm -rf "$to.next" "$to.prev"
    cp -a "$from" "$to.next"
    if [[ -e "$to" ]]; then mv "$to" "$to.prev"; fi
    mv "$to.next" "$to"
    rm -rf "$to.prev"
}
rm -rf "$EXPORT_DIR.next" "$EXPORT_DIR.prev"
cp -a "$STAGING/export" "$EXPORT_DIR.next"
if [[ -e "$EXPORT_DIR" ]]; then mv "$EXPORT_DIR" "$EXPORT_DIR.prev"; fi
mv "$EXPORT_DIR.next" "$EXPORT_DIR"
rm -rf "$EXPORT_DIR.prev"
# _site and .cache are symlinks into the volume in the image (fly/Dockerfile); replace
# what they point at, not the links.
site=$(realpath "$REPO_ROOT/_site")
cache=$(realpath "$REPO_ROOT/.cache")
_install "$STAGING/site" "$site"
_install "$STAGING/cache/beeatlas-vite" "$cache/beeatlas-vite"
_install "$STAGING/cache/beeatlas-build" "$cache/beeatlas-build"
echo "  installed the staged build ($(node scripts/build-receipt.mjs --check 2>&1))"

# 3. Merge-swap into the served root. A failure from here on withdraws the build
# receipt, so the next deploy renders in full instead of adding to a tree that was
# installed but never served. An absent SITE_ROOT (exit 3) is a failure here too.
_withdraw_receipt_on_failure() {
    local rc=$1
    if [[ $rc -ne 0 ]]; then
        echo "publish failed (rc=$rc); withdrawing the build receipt so the next deploy renders in full" >&2
        node "$REPO_ROOT/scripts/build-receipt.mjs" --invalidate || true
    fi
}
trap 'rc=$?; _withdraw_receipt_on_failure "$rc"; [[ $rc -eq 0 ]] && _outcome=published; echo "finish-publish: $_outcome"' EXIT
echo "--- publishing into $SITE_ROOT ---"
BASE_DIR="$BASE_DIR" SITE_ROOT="$SITE_ROOT" bash "$SCRIPT_DIR/merge-swap.sh"
