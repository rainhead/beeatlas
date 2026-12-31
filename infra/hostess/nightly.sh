#!/usr/bin/env bash
# The nightly on Hostess (ADR 0046, ADR 0047). Builds the nightly image (the nightly
# target of fly/Dockerfile) at the commit the Fly Machine is running, and runs it with
# ~/beeatlas-nightly mounted as its /data. Inside, fly/nightly-entry.sh runs
# data/nightly.sh. Setting up and operating it: docs/runbooks/hostess-nightly.md.
#
# beeatlas-nightly.service does not run this file where it sits: it copies main's
# version out of the checkout first and runs the copy, so this file must work with
# any commit the Machine may be running, not only with main. The body is functions,
# and the only call is on the last line, so that bash has read all of it before
# anything changes underneath.
#
# Hostess needs git, docker, curl and tar, nothing else: the pipeline's tools are the
# image's, and the flyctl this file uses is the one the image pins (_pinned_flyctl). The checkout at ~/beeatlas-nightly/beeatlas is only where commits are
# fetched; the image is built from `git archive` of one, never from its working tree.

set -euo pipefail

# Variables passed into the container from this run's environment, besides those named
# in nightly.env (which systemd has already put in the environment, and which are
# passed by name too): the switches an operator may set for one run by hand
# (data/nightly.sh and data/fly-lib.sh read them). Only these reach the container, so
# nothing else of the host's environment does.
PASS_THROUGH=(
    SKIP_INTEGRATION_GATE SKIP_STELIS_GATE SKIP_PIPELINE_BACKUP HEALTHCHECK_URL
    FLY_RETRY_WAITS ECDYSIS_CACHE_TTL_SECONDS ECDYSIS_SKIP_PROBE STELIS_REBUILD_KEYS
    SOURCE_DATE_EPOCH
)
# The image's user, app, is uid and gid 1000 (fly/Dockerfile). Files it writes under
# /data are this host's user's only if that user is 1000 too.
IMAGE_UID=1000

# The R2 bucket the site is published to (ADR 0051, Stage 2), and the folder holding
# the key that writes only to it: access-key-id and secret-access-key, each put there
# with put-secret (~/dev/workbench/practices/secrets.md). When the key is there, the
# folder is mounted read-only into the container and data/nightly.sh publishes to the
# bucket too; when it is not, nothing changes. The account and the bucket name are not
# secret.
R2_ACCOUNT_ID=26a5b05402e4a3e25166ac54124b247e
R2_BUCKET=beeatlas-site
R2_KEY_DIR="${R2_KEY_DIR:-$HOME/.config/beeatlas-r2}"
# Extra docker run arguments, and a command in place of the image's own; --code,
# --rollback and --basemap set them.
RUN_ARGS=()
RUN_CMD=()

main() {
    # Three publishes to R2 that build no data (ADR 0051, Stage 2), each run by hand in
    # the image built at origin/main, sending nothing to the Machine:
    #   --code             render origin/main against the export the last publish to R2
    #                      was built from, and upload it (data/publish-code.sh)
    #   --rollback <name>  upload a site that an earlier publish kept, under sites/
    #                      (data/keep-published.sh)
    #   --basemap <name>   upload a basemap archive from var/basemap-staging/, or from the
    #                      backup, and make it current (data/publish_basemap.py)
    local mode=nightly target=
    case "$#:${1:-}" in
        1:--code) mode=code ;;
        2:--rollback) mode=rollback target="$2" ;;
        2:--basemap) mode=basemap target="$2" ;;
        0:) ;;
        *) echo "usage: nightly.sh [--code | --rollback <kept site> | --basemap <archive>]" >&2; exit 64 ;;
    esac
    BASE_DIR="${BASE_DIR:-$HOME/beeatlas-nightly}"
    FLY_APP="${FLY_APP:-beeatlas}"
    NIGHTLY_ENV_FILE="${NIGHTLY_ENV_FILE:-$HOME/.config/beeatlas/nightly.env}"
    # One container per layout, so that a trial against a copy of the layout and the
    # 03:00 run never collide by name.
    CONTAINER="beeatlas-nightly-$(printf '%s' "$BASE_DIR" | sha256sum | cut -c1-8)"

    mkdir -p "$BASE_DIR/log"
    if [[ "$mode" == nightly ]]; then
        exec >> "$BASE_DIR/log/nightly-$(date +%F).log" 2>&1
    else
        # Run by hand: to the terminal as well as the log.
        exec > >(tee -a "$BASE_DIR/log/$mode-$(date +%F).log") 2>&1
    fi
    echo "=== hostess $mode $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="

    # systemd starts this with a bare PATH.
    export PATH="/usr/local/bin:/usr/bin:/bin"
    local tool
    for tool in git docker sha256sum curl tar; do
        command -v "$tool" > /dev/null || { echo "FATAL: $tool is not on PATH ($PATH)" >&2; exit 78; }
    done
    if [[ "$mode" != nightly ]]; then
        _publish_to_r2 "$mode" "$target"
        exit $?
    fi
    # flyctl updates itself unless told not to, and the setting that allows it is in the
    # host's ~/.fly/config.yml, shared with every flyctl this user runs. Turn it off for
    # this run's calls, so that the version used is the one pinned below throughout.
    export FLY_NO_UPDATE_CHECK=1
    if [[ -z "${FLYCTL:-}" ]]; then
        FLYCTL=$(_pinned_flyctl) || { echo "FATAL: could not get the flyctl fly/nightly-downloads.tsv pins" >&2; exit 78; }
    fi
    [[ -x "$FLYCTL" ]] || { echo "FATAL: no flyctl at $FLYCTL" >&2; exit 78; }
    if [[ "$(id -u)" != "$IMAGE_UID" || "$(id -g)" != "$IMAGE_UID" ]]; then
        echo "FATAL: this user is $(id -u):$(id -g), the image's app user is $IMAGE_UID:$IMAGE_UID;" \
            "files the run writes under $BASE_DIR would not be this user's" >&2
        exit 78
    fi

    # A deploy that lands while this run builds leaves the build made from code the
    # Machine no longer runs, and its check on the Machine fails: data/nightly.sh exits
    # 79. Then build again, once, at the Machine's new commit. A second 79, or a 79 with
    # the Machine still at the same commit, is a failure like any other.
    local attempt sha rc
    for attempt in 1 2; do
        sha=$(_machine_sha) || exit 69  # EX_UNAVAILABLE
        # Called plainly, so that set -e stops the run on any failure inside it; only
        # the container's status is caught. (A function called as `f || rc=$?` runs
        # with set -e off throughout.)
        _image_at "$sha"
        rc=0
        _run || rc=$?
        if [[ $rc -eq 79 && $attempt -eq 1 && -z "${NIGHTLY_COMMIT:-}" ]]; then
            local now
            now=$(_machine_sha) || exit 69
            if [[ "$now" != "$sha" ]]; then
                echo "=== the Machine moved from $sha to $now during the build; building again ==="
                continue
            fi
        fi
        _prune
        exit "$rc"
    done
}

# _pinned_flyctl: print the path of the flyctl that main's fly/nightly-downloads.tsv
# pins, fetching it with main's fly/fetch.sh if this layout does not have it yet.
# Never the host's own flyctl, which updates itself: v0.5.26 tunnelled SSH through a
# gateway that refused the nightly's SSH-only token, and the run that met it stopped
# before building (beeatlas-88u1). FLY_NO_UPDATE_CHECK (main) keeps it from updating
# itself; as a second guard, the archive is kept and checked each run, and the binary
# unpacked from it afresh.
# Main's pin rather than the Machine's commit's: this runs before that commit is known,
# and the service has just fetched main.
_pinned_flyctl() {
    local checkout="$BASE_DIR/beeatlas" dir="$BASE_DIR/bin" ref=origin/main tmp sha
    # Called as $(…), where set -e is off: every step that can fail says so itself.
    mkdir -p "$dir" || return 1
    tmp=$(mktemp -d "$dir/.fetch-XXXXXX") || return 1
    trap 'rm -rf "$tmp"' RETURN
    git -C "$checkout" show "$ref:fly/fetch.sh" > "$tmp/fetch.sh" || return 1
    git -C "$checkout" show "$ref:fly/nightly-downloads.tsv" > "$tmp/downloads.tsv" || return 1
    sha=$(grep -v '^#' "$tmp/downloads.tsv" | awk '$1 == "flyctl" { print $2 }')
    [[ "$sha" =~ ^[0-9a-f]{64}$ ]] || {
        echo "FATAL: no flyctl pin in $ref:fly/nightly-downloads.tsv" >&2
        return 1
    }
    local archive="$dir/flyctl-$sha.tgz"
    if ! echo "$sha  $archive" | sha256sum -c - > /dev/null 2>&1; then
        bash "$tmp/fetch.sh" flyctl "$tmp/flyctl.tgz" >&2 || return 1
        mv "$tmp/flyctl.tgz" "$archive" || return 1
        # Older pins' archives are no longer wanted.
        find "$dir" -maxdepth 1 -name 'flyctl-*.tgz' ! -name "flyctl-$sha.tgz" -delete
    fi
    tar -xzf "$archive" -C "$tmp" flyctl || return 1
    mv "$tmp/flyctl" "$dir/flyctl" || return 1
    echo "$dir/flyctl"
}

# The commit the Machine runs is its image's GITHUB_SHA. The manifest's build_id is
# not it: that names the commit that last rendered (ADR 0045). Retried, because Fly's
# API fails now and then (beeatlas-uibw.10).
_machine_sha() {
    local wait sha
    for wait in 30 60 120 ""; do
        sha=$("$FLYCTL" ssh console -q -a "$FLY_APP" -C 'printenv GITHUB_SHA' | tr -d '\r\n') || true
        if [[ "$sha" =~ ^[0-9a-f]{40}$ ]]; then
            echo "$sha"
            return 0
        fi
        [[ -n "$wait" ]] || break
        echo "  could not read the Machine's GITHUB_SHA (got '$sha'); trying again in ${wait}s" >&2
        sleep "$wait"
    done
    echo "FATAL: could not read the Machine's GITHUB_SHA (got '$sha')" >&2
    return 1
}

# _publish_to_r2 code|rollback|basemap [TARGET]: build the image at origin/main and run,
# in it, data/publish-code.sh (code), an upload of the kept site TARGET (rollback), or
# data/publish_basemap.py for the archive TARGET (basemap).
_publish_to_r2() {
    local mode="$1" target="$2"
    if [[ "$(id -u)" != "$IMAGE_UID" || "$(id -g)" != "$IMAGE_UID" ]]; then
        echo "FATAL: this user is $(id -u):$(id -g), the image's app user is $IMAGE_UID:$IMAGE_UID" >&2
        return 78
    fi
    if [[ ! -f "$R2_KEY_DIR/secret-access-key" || ! -f "$R2_KEY_DIR/access-key-id" ]]; then
        echo "FATAL: no R2 key in $R2_KEY_DIR; a $mode publish from Hostess publishes only to R2" >&2
        return 78
    fi
    if [[ "$mode" == code ]]; then
        if [[ ! -d "$BASE_DIR/var/published-export" ]]; then
            echo "FATAL: no $BASE_DIR/var/published-export: no nightly has published to R2" \
                "since data/keep-published.sh began keeping it" >&2
            if [[ -d "$BASE_DIR/var/published-export.old" ]]; then
                echo "A run stopped while replacing it; with no nightly running, put the old one back:" \
                    "mv $BASE_DIR/var/published-export.old $BASE_DIR/var/published-export" >&2
            fi
            return 78
        fi
        RUN_ARGS=(-e EXPORT_DIR=/data/var/published-export)
        RUN_CMD=(bash /app/data/publish-code.sh)
    elif [[ "$mode" == basemap ]]; then
        if [[ ! "$target" =~ ^wa-(terrain-)?[0-9]{8}\.pmtiles$ ]]; then
            echo "FATAL: '$target' is not wa-YYYYMMDD.pmtiles or wa-terrain-YYYYMMDD.pmtiles" >&2
            return 64
        fi
        # The backup's bucket and key are in nightly.env, which systemd reads for the
        # nightly and nobody has read for a run by hand. Only those names: the Fly token
        # and the Ecdysis sign-in stay unset, so _run passes no value for them.
        set -a
        # shellcheck source=/dev/null
        . <(grep -E '^[[:space:]]*(export[[:space:]]+)?(PIPELINE_BACKUP_BUCKET|AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY)=' \
            "$NIGHTLY_ENV_FILE")
        set +a
        if [[ -z "${PIPELINE_BACKUP_BUCKET:-}" ]]; then
            echo "FATAL: no PIPELINE_BACKUP_BUCKET in $NIGHTLY_ENV_FILE; an archive is published only with a backup" >&2
            return 78
        fi
        RUN_ARGS=()
        RUN_CMD=(flock /data/var/publish.lock uv run --no-sync --directory /app/data
            python publish_basemap.py "$target"
            --staging /data/var/basemap-staging --lock /data/var/publish.lock)
    else
        # A name keep-published.sh made: no slash, so it cannot leave sites/, and not a
        # copy it had not finished (.tmp).
        if [[ ! "$target" =~ ^2[0-9]{7}T[0-9.]+Z-[A-Za-z0-9._-]+$ || "$target" == *.tmp \
            || ! -d "$BASE_DIR/sites/$target" ]]; then
            echo "FATAL: '$target' is not a kept site; these are:" >&2
            ls "$BASE_DIR/sites" >&2 || true
            return 64
        fi
        echo "  rolling back to $target"
        RUN_ARGS=()
        # publish_r2.py publishes only while the publish lock is held. The site is looked
        # for again once the lock is taken: a nightly this waited for may have pruned it.
        # shellcheck disable=SC2016
        RUN_CMD=(flock /data/var/publish.lock bash -c '
            [[ -d $1 ]] || { echo "FATAL: $1 was removed while this waited for the lock" >&2; exit 66; }
            exec uv run --no-sync --directory /app/data python publish_r2.py upload \
                --site "$1" --lock /data/var/publish.lock --verify' _ "/data/sites/$target")
    fi
    local checkout="$BASE_DIR/beeatlas" sha
    git -C "$checkout" fetch -q origin
    sha=$(git -C "$checkout" rev-parse origin/main)
    NIGHTLY_COMMIT="" _image_at "$sha"
    unset SEND_TO_FLY_APP
    local rc=0
    _run || rc=$?
    _prune
    return "$rc"
}

# _image_at SHA: make sure the nightly image for SHA exists, building it if not, and
# set IMAGE and the run's switches. Not called in a subshell: the exports are the run's.
_image_at() {
    local sha="$1"
    local checkout="$BASE_DIR/beeatlas"
    git -C "$checkout" fetch -q origin
    # For testing a change to the image or to data/nightly.sh before it is deployed:
    # build another commit, which must already be in the checkout (fetched from origin
    # above, or by hand from a development checkout, as the runbook shows). Never for a
    # run whose build is sent to the Machine, which would then render deploys with
    # different code from the code that built the site. Such a run backs up nothing and
    # pings nobody, whatever nightly.env says: its DuckDB must not replace production's
    # backup, nor its success stand in for a night's.
    if [[ -n "${NIGHTLY_COMMIT:-}" ]]; then
        echo "WARN: NIGHTLY_COMMIT set — building $NIGHTLY_COMMIT, not the Machine's $sha;" \
            "no backup, no healthcheck ping, nothing sent to the Machine" >&2
        sha=$(git -C "$checkout" rev-parse --verify -q "$NIGHTLY_COMMIT^{commit}") || {
            echo "FATAL: NIGHTLY_COMMIT $NIGHTLY_COMMIT is not a commit in $checkout" >&2
            exit 78
        }
        export SKIP_PIPELINE_BACKUP=1 HEALTHCHECK_URL=
    fi
    git -C "$checkout" cat-file -e "$sha^{commit}" || {
        echo "FATAL: $sha is not in $checkout after a fetch" >&2
        exit 78
    }
    # A commit from before ADR 0047 has no nightly target. Say so, rather than fail
    # somewhere inside docker build. Read whole before matching: grep -q stops at the
    # match, and under pipefail a `git show` still writing would turn that into a miss.
    local dockerfile
    dockerfile=$(git -C "$checkout" show "$sha:fly/Dockerfile")
    if ! grep -q '^FROM base AS nightly' <<< "$dockerfile"; then
        echo "FATAL: the Machine runs $sha, whose fly/Dockerfile has no nightly target" >&2
        echo "(ADR 0047). Deploy a later commit to the Machine." >&2
        exit 78
    fi

    IMAGE="beeatlas-nightly:$sha"
    echo "  beeatlas $sha, stelis $(git -C "$checkout" show "$sha:fly/stelis-commit" | tr -d '[:space:]')"
    if docker image inspect "$IMAGE" > /dev/null 2>&1; then
        echo "  image $IMAGE already built"
    else
        _build "$checkout" "$sha"
    fi

    # Where the build goes. A run of another commit (NIGHTLY_COMMIT) builds with code
    # the Machine does not run, so it sends nothing, as it backs up nothing.
    if [[ -z "${NIGHTLY_COMMIT:-}" ]]; then
        export SEND_TO_FLY_APP="$FLY_APP"
    else
        unset SEND_TO_FLY_APP  # including one inherited from the environment
    fi
}

# _build CHECKOUT SHA: build the nightly target from the commit alone. `git archive`
# rather than the working tree, so that nothing git does not track (an old run's
# outputs, a developer's files) reaches the image.
_build() {
    local checkout="$1" sha="$2" stelis_sha stelis_digest t0
    stelis_sha=$(git -C "$checkout" show "$sha:fly/stelis-commit" | tr -d '[:space:]')
    stelis_digest=$(git -C "$checkout" show "$sha:fly/stelis-digest" | tr -d '[:space:]')
    [[ "$stelis_sha" =~ ^[0-9a-f]{40}$ ]] || { echo "FATAL: fly/stelis-commit at $sha: not a commit: '$stelis_sha'" >&2; exit 78; }
    [[ "$stelis_digest" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "FATAL: fly/stelis-digest at $sha: not a digest: '$stelis_digest'" >&2; exit 78; }
    echo "--- building $IMAGE ---"
    t0=$(date +%s)
    git -C "$checkout" archive --format=tar "$sha" \
        | docker build --progress=plain -f fly/Dockerfile --target nightly \
            --build-arg GITHUB_SHA="$sha" \
            --build-arg STELIS_SHA="$stelis_sha" \
            --build-arg STELIS_IMAGE="ghcr.io/rainhead/stelis@$stelis_digest" \
            -t "$IMAGE" -
    echo "  built in $(( $(date +%s) - t0 ))s"
}

# _run: run the image, and return its status. A run already going for this layout
# (a manual one, or last night's that has not finished) is waited for rather than
# removed: the old nightly queued on the publish lock the same way.
_run() {
    local state args=() name
    state=$(docker container inspect -f '{{.State.Status}}' "$CONTAINER" 2> /dev/null || true)
    if [[ "$state" == running ]]; then
        echo "  $CONTAINER is still running; waiting for it to finish"
        docker wait "$CONTAINER" > /dev/null || true
    fi
    # Gone with --rm, unless the daemon stopped mid-run; an exited one only holds the name.
    docker rm "$CONTAINER" > /dev/null 2>&1 || true

    # By name only (`-e NAME`): docker takes the value from this environment, so a
    # value is never on a command line, and an unset name is left out, while one set
    # but empty (HEALTHCHECK_URL= in a trial) arrives empty. Not --env-file, which
    # would keep nightly.env's quotes as part of the values.
    if [[ -f "$NIGHTLY_ENV_FILE" ]]; then
        while read -r name; do
            args+=(-e "$name")
        done < <(sed -n 's/^[[:space:]]*\(export[[:space:]]\+\)\{0,1\}\([A-Za-z_][A-Za-z0-9_]*\)=.*/\2/p' "$NIGHTLY_ENV_FILE")
    fi
    for name in "${PASS_THROUGH[@]}" SEND_TO_FLY_APP; do
        args+=(-e "$name")
    done
    if [[ -f "$R2_KEY_DIR/secret-access-key" && -f "$R2_KEY_DIR/access-key-id" ]]; then
        args+=(-v "$R2_KEY_DIR:/run/beeatlas-r2:ro"
            -e R2_CREDENTIALS_DIR=/run/beeatlas-r2
            -e "R2_ACCOUNT_ID=$R2_ACCOUNT_ID" -e "R2_BUCKET=$R2_BUCKET")
        echo "  publishing to R2 too: bucket $R2_BUCKET"
    fi

    echo "--- running $IMAGE as $CONTAINER ---"
    # --stop-timeout: `docker stop` (beeatlas-nightly.service's ExecStopPost) gives the
    # run ten minutes to finish its backups before it is killed. --cpu-shares: the
    # host's Nice=10 does not reach a container. No --memory: an out-of-memory kill
    # would read as a failed gate.
    # The labels say which layout the run is for and which systemd invocation started
    # it (INVOCATION_ID, which systemd sets for a unit's processes; "manual" otherwise).
    # beeatlas-nightly.service stops only a container its own invocation started, never
    # one it only waited for above.
    docker run --rm --name "$CONTAINER" \
        --label "beeatlas-nightly.base=$BASE_DIR" \
        --label "beeatlas-nightly.invocation=${INVOCATION_ID:-manual}" \
        --stop-timeout 600 --cpu-shares 512 \
        -v "$BASE_DIR:/data" \
        "${args[@]}" "${RUN_ARGS[@]}" \
        "$IMAGE" "${RUN_CMD[@]}"
}

# Keep this run's image and the newest other one (usually last night's); drop the rest.
# Then trim Docker's build cache to 20 GB. That cache is the whole host's, shared with
# every other project's builds, so the limit is for all of them. Housekeeping: a
# failure here never changes the run's status.
_prune() {
    docker images beeatlas-nightly --format '{{.CreatedAt}}\t{{.Repository}}:{{.Tag}}' \
        | sort -r | cut -f2 | grep -vxF "$IMAGE" | tail -n +2 \
        | xargs -r docker rmi > /dev/null 2>&1 || true
    docker builder prune -f --max-used-space 20GB > /dev/null 2>&1 || true
}

main "$@"
