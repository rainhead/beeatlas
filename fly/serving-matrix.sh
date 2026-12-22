#!/usr/bin/env bash
# The serving policy's test (beeatlas-zsi8): request representative URLs and check the
# status, Cache-Control, Content-Encoding, Content-Type, Accept-Ranges and redirect of
# each response against what the policy says.
#
#   fly/serving-matrix.sh https://beeatlas.net        # production
#   fly/serving-matrix.sh http://localhost:8080       # Caddy in the image
#   fly/serving-matrix.sh https://trial.beeatlas.net  # the R2 bucket (ADR 0051)
#   fly/serving-matrix.sh <base URL> fly|r2           # name the policy instead
#
# Two policies, one per origin. Fly is Caddy (fly/Caddyfile). R2 is the bucket behind
# Cloudflare: the headers data/publish_r2.py stores, the zone's settings
# (infra/cloudflare/zone-settings.sh) and what Cloudflare's edge does on its own. Where
# they differ, and why that is expected (ADR 0051, Stage 2):
#   - Pages, scripts and JSON: Caddy chooses gzip, Cloudflare chooses Brotli.
#   - A hashed data file asked for by a client that does not accept Brotli: Caddy sends
#     the build's gzip sibling; R2 stores only the Brotli bytes, and Cloudflare decodes
#     them for that client, so it gets the file unencoded.
#   - A species name that is now a synonym: Caddy answers 301 from the build's
#     species-redirects.map; R2 serves the page the build writes at the old name, which
#     forwards with <meta http-equiv="refresh"> and names the accepted page as canonical.
#   - The redirect map: Caddy refuses it (403); R2 never holds it (404).
# The policy is taken from the response's Server header unless it is named.
#
# Run it against production and against the Fly origin before cutover, and again
# after. It checks what users get, which is what the policy is for: a wrong header
# breaks nothing visibly (ADR 0024: a response is not broken for being seven times
# larger), so this is the only place such a change shows.
#
# The hashed names change every publish, so they are read from the server's own
# manifests and home page. One redirect is a fixed example: Agapostemon texanus,
# folded into A. subtilior. If that fold is ever reversed, pick another from the
# build's species-redirects.map.
#
# Exit status: the number of failed checks, capped at 100; 0 means every check passed.

set -uo pipefail

base=${1:?usage: serving-matrix.sh <base URL, e.g. https://beeatlas.net> [fly|r2]}
base=${base%/}
origin=${2:-}
if [[ -z $origin ]]; then
    if curl -fsSI "$base/" | tr -d '\r' | grep -qi '^server: *cloudflare'; then origin=r2; else origin=fly; fi
fi
case $origin in
    fly) text_enc=gzip db_gzip_enc=gzip folded=301 map_status=403 ;;
    r2) text_enc=br db_gzip_enc=- folded=200 map_status=404 ;;
    *) echo "unknown policy '$origin': fly or r2" >&2; exit 100 ;;
esac
echo "policy: $origin"
fails=0

# manifest_value <json> <key>: one string value out of a flat JSON object.
manifest_value() { grep -o "\"$2\": *\"[^\"]*\"" <<< "$1" | head -1 | sed 's/.*: *"\(.*\)"/\1/'; }

data_manifest=$(curl -fsS "$base/data/manifest.json") || { echo "cannot read $base/data/manifest.json" >&2; exit 100; }
tiles_manifest=$(curl -fsS "$base/basemap/tiles/manifest.json") || { echo "cannot read $base/basemap/tiles/manifest.json" >&2; exit 100; }
db=$(manifest_value "$data_manifest" occurrences_db)
counties=$(manifest_value "$data_manifest" counties)
archive=$(manifest_value "$tiles_manifest" archive)
terrain=$(grep -o '"archive": *"[^"]*terrain[^"]*"' <<< "$tiles_manifest" | sed 's/.*: *"\(.*\)"/\1/')
asset=$(curl -fsS "$base/" | grep -o '/assets/[^"]*\.js' | head -1)
wasm=$(curl -fsS "$base/sw.js" | grep -o '/assets/[^"]*\.wasm' | head -1)
for v in db counties archive terrain asset wasm; do
    [[ -n "${!v}" ]] || { echo "could not discover $v from $base" >&2; exit 100; }
done

# check <label> <path> <accept-encoding> <range or -> <status> <cache-control> \
#       <content-encoding> <content-type> <accept-ranges> <location suffix>
# An expectation of * is not checked; - means the header must be absent.
check() {
    local label=$1 path=$2 ae=$3 range=$4
    local want_status=$5 want_cc=$6 want_enc=$7 want_type=$8 want_ranges=$9 want_loc=${10}
    local args=(-s -o /dev/null -D - -H "Accept-Encoding: $ae")
    [[ $range == - ]] || args+=(-H "Range: bytes=$range")
    local headers
    headers=$(curl "${args[@]}" "$base$path" | tr -d '\r')
    local status cc enc type ranges loc
    status=$(awk 'NR == 1 { print $2 }' <<< "$headers")
    field() { awk -v n="$1" 'BEGIN { IGNORECASE = 1 } tolower($0) ~ "^" n ":" { sub(/^[^:]*: */, ""); print; exit }' <<< "$headers"; }
    cc=$(field cache-control)
    enc=$(field content-encoding)
    type=$(field content-type); type=${type%%;*}
    ranges=$(field accept-ranges)
    loc=$(field location)
    local problems=()
    [[ $status == "$want_status" ]] || problems+=("status $status, want $want_status")
    expect() {  # expect <name> <got> <want>
        case $3 in
            '*') ;;
            -) [[ -z $2 ]] || problems+=("$1 '$2', want none") ;;
            *) [[ $2 == "$3" ]] || problems+=("$1 '${2:-none}', want '$3'") ;;
        esac
    }
    expect cache-control "$cc" "$want_cc"
    expect content-encoding "$enc" "$want_enc"
    expect content-type "$type" "$want_type"
    expect accept-ranges "$ranges" "$want_ranges"
    if [[ $want_loc != '*' && $loc != *"$want_loc" ]]; then
        problems+=("location '${loc:-none}', want …$want_loc")
    fi
    if ((${#problems[@]})); then
        printf 'FAIL  %-34s %s\n' "$label" "$path"
        printf '        %s\n' "${problems[@]}"
        fails=$((fails + 1))
    else
        printf 'ok    %-34s %s\n' "$label" "$path"
    fi
}

# check_304 <label> <path>: a request naming the response's own ETag gets 304.
check_304() {
    local etag status
    etag=$(curl -fsS -o /dev/null -D - "$base$2" | tr -d '\r' | awk 'BEGIN { IGNORECASE = 1 } tolower($0) ~ /^etag:/ { sub(/^[^:]*: */, ""); print; exit }')
    status=$(curl -s -o /dev/null -w '%{http_code}' -H "If-None-Match: $etag" "$base$2")
    if [[ -n $etag && $status == 304 ]]; then
        printf 'ok    %-34s %s\n' "$1" "$2"
    else
        printf 'FAIL  %-34s %s\n        etag %s, status %s, want 304\n' "$1" "$2" "${etag:-none}" "$status"
        fails=$((fails + 1))
    fi
}

# check_forward <label> <path> <target>: the page at a synonym's old name forwards to
# the accepted one (R2 has no redirect of its own; see the top).
check_forward() {
    if curl -fsS "$base$2" | grep -qi "http-equiv=\"refresh\" content=\"0; url=$3\""; then
        printf 'ok    %-34s %s\n' "$1" "$2"
    else
        printf 'FAIL  %-34s %s\n        no refresh to %s\n' "$1" "$2" "$3"
        fails=$((fails + 1))
    fi
}

immutable='public, max-age=31536000, immutable'
br='br, gzip'
# label                          path                                   accept  range   status cache-control content-encoding content-type accept-ranges location
check 'page'                     /                                      "$br"   -       200 'max-age=0'  "$text_enc" text/html          '*'   '*'
check 'page, by name'            /index.html                            "$br"   -       200 'max-age=0'  "$text_enc" text/html          '*'   '*'
check 'page, with a query'       '/index.html?__WB_REVISION__=x'        "$br"   -       200 'max-age=0'  '*'  text/html                 '*'   '*'
check 'species page, folder URL' /species/Bombus/caliginosus/           "$br"   -       200 'max-age=0'  '*'  text/html                 '*'   '*'
check 'service worker'           /sw.js                                 "$br"   -       200 'max-age=0'  "$text_enc" text/javascript    '*'   '*'
check 'no service worker there'  /app/sw.js                             "$br"   -       404 '*'          '*'  '*'                       '*'   '*'
check 'hashed bundle'            "$asset"                               "$br"   -       200 "$immutable" "$text_enc" text/javascript    '*'   '*'
check 'sqlite wasm'              "$wasm"                                "$br"   -       200 "$immutable" '*'  application/wasm          '*'   '*'
check 'data manifest'            /data/manifest.json                    "$br"   -       200 'no-cache'   "$text_enc" application/json   '*'   '*'
check 'hashed db, brotli'        "/data/$db"                            "$br"   -       200 "$immutable" br   application/octet-stream  '*'   '*'
check 'hashed db, gzip'          "/data/$db"                            gzip    -       200 "$immutable" "$db_gzip_enc" application/octet-stream '*' '*'
check 'hashed db, identity'      "/data/$db"                            identity -      200 "$immutable" -    application/octet-stream  '*'   '*'
check 'hashed geojson, brotli'   "/data/$counties"                      "$br"   -       200 "$immutable" br   application/json          '*'   '*'
check 'web app manifest'         /pwa/manifest.webmanifest              "$br"   -       200 'max-age=0'  '*'  application/manifest+json '*'   '*'
check 'maplibre worker'          /basemap/maplibre/maplibre-gl-worker.mjs "$br" -       200 'max-age=0'  "$text_enc" text/javascript    '*'   '*'
check_304 'revalidation'         /sw.js
check 'glyphs'                   '/basemap/fonts/Noto%20Sans%20Regular/0-255.pbf' "$br" - 200 'max-age=0' - '*'                     '*'   '*'
# Caddy leaves everything under /basemap/tiles/ unencoded, but on Fly the edge proxy
# Brotli-encodes this small JSON file on its own, and fly.toml has no setting to stop
# it. That is harmless: the manifest is fetched whole. The two archives below are what
# PMTiles reads by range, and those must stay unencoded.
check 'tiles manifest'           /basemap/tiles/manifest.json           "$br"   -       200 'no-cache'   '*'  application/json          '*'   '*'
check 'basemap archive, range'   "/basemap/tiles/$archive"              "$br"   0-99    206 "$immutable" -    application/octet-stream  bytes '*'
check 'terrain archive, range'   "/basemap/tiles/$terrain"              "$br"   0-99    206 "$immutable" -    application/octet-stream  bytes '*'
check 'range past the end'       "/basemap/tiles/$archive"              "$br"   999999999- 416 '*'       '*'  '*'                       '*'   '*'
if [[ $origin == fly ]]; then
    check 'folded species'        /species/Agapostemon/texanus/          "$br"   -       301 '*'          '*'  '*'                       '*'   /species/Agapostemon/subtilior/index.html
    check 'folded species, index' /species/Agapostemon/texanus/index.html "$br"  -       301 '*'          '*'  '*'                       '*'   /species/Agapostemon/subtilior/index.html
else
    check_forward 'folded species' /species/Agapostemon/texanus/ /species/Agapostemon/subtilior/index.html
fi
check 'redirect map is private'  /species-redirects.map                 "$br"   -       "$map_status" '*' '*' '*'                       '*'   '*'
check 'missing page'             /no-such-page                          "$br"   -       404 '*'          '*'  '*'                       '*'   '*'

echo "$fails failed"
exit $((fails > 100 ? 100 : fails))
