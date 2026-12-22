#!/usr/bin/env bash
# Apply, or with --check only compare, the beeatlas.net zone's settings on Cloudflare
# (ADR 0051, "Two things need zone settings"). The dashboard is not the record: a
# setting changed there and not here is put back the next time this runs.
#
#   infra/cloudflare/zone-settings.sh            apply, then read every setting back
#   infra/cloudflare/zone-settings.sh --check    read only; exit 1 if anything differs
#
# The token is the operator's Cloudflare API token, read by curl from a config file so
# that it never appears on a command line: CF_CURLRC, by default
# ~/.config/cloudflare/curlrc (a line `header = "Authorization: Bearer …"`). It needs
# Zone Read, Zone Settings Edit and Transform Rules Edit on the zone.
#
# What it sets, and why:
#   browser_cache_ttl = 0      "Respect existing headers": browsers follow the
#                              Cache-Control the upload stores on each file.
#   rocket_loader, email_obfuscation, server_side_exclude, automatic_https_rewrites,
#   hotlink_protection = off   Each rewrites or blocks responses. The service worker
#                              precaches by revision, so a page Cloudflare rewrote
#                              would not match what the build hashed.
#   browser_check = off        Browser Integrity Check challenges clients that do not
#                              look like browsers, such as curl in the nightly's checks.
#   always_use_https = on      http:// redirects to https://.
#   One URL rewrite rule       A path ending in "/" is looked up as that path plus
#                              index.html, since a bucket has no folder index: "/" and
#                              every species page (/species/Bombus/caliginosus/). The
#                              phase's rules are replaced as a whole, so this script
#                              owns them.
set -euo pipefail

ZONE_NAME=beeatlas.net
CF=https://api.cloudflare.com/client/v4
CURLRC=${CF_CURLRC:-$HOME/.config/cloudflare/curlrc}
CHECK=0
case "${1:-}" in
  --check) CHECK=1 ;;
  "") ;;
  *) echo "usage: $0 [--check]" >&2; exit 2 ;;
esac

[ -r "$CURLRC" ] || { echo "no Cloudflare token config at $CURLRC (set CF_CURLRC)" >&2; exit 2; }

# cf METHOD PATH [JSON-BODY] — prints the response; fails unless Cloudflare says success.
cf() {
  local method=$1 path=$2 body=${3:-}
  local args=(-q -s -K "$CURLRC" -X "$method" "$CF$path")
  [ -n "$body" ] && args+=(-H 'Content-Type: application/json' --data "$body")
  local out
  out=$(curl "${args[@]}")
  python3 -c '
import json, sys
d = json.loads(sys.argv[1])
if not d.get("success"):
    sys.exit("Cloudflare: %s %s: %s" % (sys.argv[2], sys.argv[3], d.get("errors")))
' "$out" "$method" "$path"
  printf '%s' "$out"
}

ZONE_ID=$(cf GET "/zones?name=$ZONE_NAME" | python3 -c '
import json, sys
r = json.load(sys.stdin)["result"]
sys.exit("zone not found") if len(r) != 1 else print(r[0]["id"])')

# name and wanted value, one per line
SETTINGS='browser_cache_ttl 0
rocket_loader off
email_obfuscation off
server_side_exclude off
automatic_https_rewrites off
hotlink_protection off
browser_check off
always_use_https on'

RULE_DESCRIPTION="A path ending in / is that folder's index.html (ADR 0051)"
RULE_EXPRESSION='ends_with(http.request.uri.path, "/")'
RULE_PATH='concat(http.request.uri.path, "index.html")'

drift=0

while read -r name want; do
  have=$(cf GET "/zones/$ZONE_ID/settings/$name" | python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["value"])')
  if [ "$have" = "$want" ]; then
    echo "ok       $name = $want"
  elif [ "$CHECK" = 1 ]; then
    echo "DIFFERS  $name = $have (want $want)"; drift=1
  else
    value=$want
    [[ "$want" =~ ^[0-9]+$ ]] || value="\"$want\""
    cf PATCH "/zones/$ZONE_ID/settings/$name" "{\"value\":$value}" > /dev/null
    have=$(cf GET "/zones/$ZONE_ID/settings/$name" | python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["value"])')
    [ "$have" = "$want" ] || { echo "FAILED   $name reads $have after setting $want" >&2; exit 1; }
    echo "set      $name = $want"
  fi
done <<< "$SETTINGS"

# The rewrite rule. A zone with no rules in the phase answers 404 for its entrypoint.
rules_now() {
  curl -q -s -K "$CURLRC" "$CF/zones/$ZONE_ID/rulesets/phases/http_request_transform/entrypoint" \
    | python3 -c '
import json, sys
d = json.load(sys.stdin)
rules = (d.get("result") or {}).get("rules") or [] if d.get("success") else []
print(json.dumps([
    {"description": r.get("description"), "expression": r.get("expression"),
     "action": r.get("action"), "action_parameters": r.get("action_parameters"),
     "enabled": r.get("enabled", True)}
    for r in rules], sort_keys=True))'
}
# The whole rule as the API returns it, less the fields it generates (id, version,
# ref, last_updated), so that anything added in the dashboard, such as a query
# rewrite, counts as a difference.
want_rule() {
  python3 -c '
import json, sys
print(json.dumps({"description": sys.argv[1], "expression": sys.argv[2], "action": "rewrite",
    "action_parameters": {"uri": {"path": {"expression": sys.argv[3]}}}, "enabled": True},
    sort_keys=True))
' "$RULE_DESCRIPTION" "$RULE_EXPRESSION" "$RULE_PATH"
}
want_rules="[$(want_rule)]"

have_rules=$(rules_now)
if [ "$have_rules" = "$want_rules" ]; then
  echo "ok       rewrite rule: $RULE_EXPRESSION -> $RULE_PATH"
elif [ "$CHECK" = 1 ]; then
  echo "DIFFERS  rewrite rules are $have_rules"; drift=1
else
  body="{\"rules\": [$(want_rule)]}"
  cf PUT "/zones/$ZONE_ID/rulesets/phases/http_request_transform/entrypoint" "$body" > /dev/null
  [ "$(rules_now)" = "$want_rules" ] || { echo "FAILED   rewrite rule did not read back" >&2; exit 1; }
  echo "set      rewrite rule: $RULE_EXPRESSION -> $RULE_PATH"
fi

exit $drift
