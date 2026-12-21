#!/usr/bin/env bash
# The Machine's one process (beeatlas-ryli, ADR 0042): Caddy, the deploy's render and
# a watchdog, under this script. The volume attaches to one Machine, and the render,
# the finishing step of the nightly's publish (data/finish-publish.sh), the export, the
# checkout and the site root all need that one filesystem.
#
# The same shape as salishsea's fly/start.sh. If Caddy exits or stops answering, this
# exits non-zero and Fly restarts the Machine (its default on-failure policy; a failing
# Fly health check only stops routing). There is no schedule: the nightly runs on
# Hostess (ADR 0046).
set -euo pipefail

# Fly mounts the volume owned by root. Lay it out once, as root, then run everything
# as `app`.
if [ "$(id -u)" = 0 ]; then
    bash /app/fly/prepare-volume.sh
    exec setpriv --reuid=app --regid=app --init-groups "$0" "$@"
fi

caddy_pid='' watchdog_pid=''

# Stopping. Fly sends SIGTERM (fly.toml's kill_signal) and SIGKILLs after
# kill_timeout, 300 s, the most it allows. The watchdog goes first, then Caddy, which
# serves until the end.
# shellcheck disable=SC2329 # invoked by the trap and the watchdog below
stop() {
    local status=${1:-0}
    echo "stopping: the watchdog, then Caddy" >&2
    # shellcheck disable=SC2086 # an empty pid is no argument
    kill -TERM $watchdog_pid 2> /dev/null || true
    if [ -n "$caddy_pid" ]; then
        kill -TERM "$caddy_pid" 2> /dev/null || true
        wait "$caddy_pid" || true
    fi
    exit "$status"
}
trap stop TERM INT

# Caddy, with the species redirects the last publish left (fly/caddy-redirects.sh).
bash /app/fly/caddy-redirects.sh || echo "species redirects unavailable; their meta-refresh pages still forward" >&2
caddy run --config /etc/caddy/Caddyfile --adapter caddyfile &
caddy_pid=$!

# A deploy changes the site's code without changing its data, so the first boot of a
# new image renders the site against the last published export (data/publish-code.sh
# in container mode, ADR 0042: a release_command Machine has no volume). It renders
# only if something a page is built from changed, and otherwise exits at once
# (ADR 0045). It takes the
# publish lock, so it waits for a running publish. Not watched: a failed render leaves
# the last good site in place, and the next nightly's publish renders anyway.
rendered=/data/var/rendered-commit
if [ "$(cat "$rendered" 2> /dev/null || true)" != "${GITHUB_SHA:-}" ] && [ -d /data/var/export ]; then
    (
        if /app/fly/logged.sh deploy-render bash /app/data/publish-code.sh; then
            echo "${GITHUB_SHA:-}" > "$rendered"
        fi
    ) &
fi

# The watchdog: Caddy answering is what this Machine is for, and a wedged Caddy does
# not exit. Three failed probes in a row, a minute and a half, stop the Machine so Fly
# restarts it.
(
    failures=0
    sleep 30
    while sleep 30; do
        if curl -fsS -o /dev/null --max-time 5 http://localhost:8080/healthz; then
            failures=0
        else
            failures=$((failures + 1))
            echo "watchdog: Caddy did not answer /healthz ($failures of 3)" >&2
            [ "$failures" -lt 3 ] || exit 1
        fi
    done
) &
watchdog_pid=$!

# Either ending is a failure, whatever its status: a clean exit would read to Fly as a
# finished Machine, not one to restart.
wait -n "$caddy_pid" "$watchdog_pid" || true
echo "caddy or the watchdog ended; stopping so Fly restarts the Machine" >&2
stop 1
