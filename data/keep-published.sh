#!/usr/bin/env bash
# After a publish to R2, keep what a code publish and a rollback need (ADR 0051, Stage 2):
#
#   keep-published.sh <export dir> <site dir> <var dir> <sites dir>
#
# 1. The export the published site was built from, as <var dir>/published-export. A
#    code publish (data/publish-code.sh, run by `infra/hostess/nightly.sh --code`)
#    renders new code against it, because the nightly's own export may be from a run
#    whose gates failed. Skipped when the export given is that folder already, as in a
#    code publish. Replaced whole, so an interrupted copy never leaves half of one.
# 2. The rendered site, as <sites dir>/<UTC time>-<build id>/. Going back to an earlier
#    site is uploading one of these again (docs/runbooks/hostess-nightly.md). Files
#    unchanged since the newest kept tree are hard links to it, so five trees cost
#    little more than one. The newest KEEP_SITES (default 5) are kept.
#
# Both are conveniences: the publish has already happened, so callers treat a failure
# here as a warning.
set -euo pipefail

export_dir=${1:?usage: keep-published.sh <export dir> <site dir> <var dir> <sites dir>}
site=${2:?}
var_dir=${3:?}
# Absolute: rsync reads a relative --link-dest from the destination, not from here.
sites=$(realpath -m "${4:?}")
keep=${KEEP_SITES:-5}

kept_export="$var_dir/published-export"
# A run that stopped between the two renames below left only the old export.
if [[ ! -e "$kept_export" && -d "$kept_export.old" ]]; then
    mv "$kept_export.old" "$kept_export"
fi
if [[ "$(realpath -m "$export_dir")" != "$(realpath -m "$kept_export")" ]]; then
    mkdir -p "$var_dir"
    rm -rf "$kept_export.new"
    rsync -a "$export_dir/" "$kept_export.new/"
    rm -rf "$kept_export.old"
    [[ ! -e "$kept_export" ]] || mv "$kept_export" "$kept_export.old"
    mv "$kept_export.new" "$kept_export"
    rm -rf "$kept_export.old"
    echo "keep-published: export kept as $kept_export"
fi

build=$(grep -o '"build_id": *"[^"]*"' "$site/data/manifest.json" | head -1 | sed 's/.*"\([^"]*\)"$/\1/')
[[ "$build" =~ ^[0-9a-zA-Z._-]+$ ]] || build=unknown
mkdir -p "$sites"
# Left by an interrupted run. Runs hold the publish lock, so none is in progress.
find "$sites" -mindepth 1 -maxdepth 1 -type d -name '*.tmp' -exec rm -rf {} +
name="$(date -u +%Y%m%dT%H%M%S.%NZ)-$build"
previous=$(find "$sites" -mindepth 1 -maxdepth 1 -type d -name '2*' ! -name '*.tmp' | sort | tail -1)
# The build writes every file again, with a new time, so compare by content and ignore
# times; otherwise --link-dest would link nothing.
rsync -a --no-times --checksum ${previous:+--link-dest="$previous"} "$site/" "$sites/$name.tmp/"
mv "$sites/$name.tmp" "$sites/$name"
echo "keep-published: site kept as $sites/$name"

find "$sites" -mindepth 1 -maxdepth 1 -type d -name '2*' ! -name '*.tmp' | sort | head -n "-$keep" \
    | while read -r old; do
        rm -rf "$old"
        echo "keep-published: removed $old"
    done
