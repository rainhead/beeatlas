# 0051 — BeeAtlas is a static site: notes live in git, and Cloudflare R2 serves what Hostess builds

Date: 2026-12-20
Status: Accepted (2026-12-21). Stage 1 built in `beeatlas-7sll.1`; Stage 2 in progress in `beeatlas-7sll.2`.
Would supersede [0013](0013-event-driven-incremental-notes-publish.md),
[0017](0017-scoped-note-render.md), [0018](0018-coalescing-publish-queue.md),
[0027](0027-identity-survives-going-offline.md), [0042](0042-beeatlas-moves-to-fly-as-one-stateful-machine.md)
and [0045](0045-a-deploy-renders-only-when-a-page-input-changed.md), and the parts of
[0046](0046-the-nightly-runs-on-hostess-and-the-machine-keeps-the-interactive-parts.md) that send
the build to the Fly Machine. Keeps [0046](0046-the-nightly-runs-on-hostess-and-the-machine-keeps-the-interactive-parts.md)
and [0047](0047-the-nightly-runs-in-a-container-on-hostess.md)'s nightly on Hostess.

## Context

BeeAtlas is static except for one part: community notes. A note is written through the API at
`api.beeatlas.net`, which needs sign-in with iNaturalist, a SQLite store replicated by Litestream,
an hourly snapshot, and a publish that renders the species page before the API answers. That
publish is why production is one Fly Machine with one volume
([0042](0042-beeatlas-moves-to-fly-as-one-stateful-machine.md)): the API, the notes store, the
Machine's Stelis state and the site root have to share a filesystem. Since
[0046](0046-the-nightly-runs-on-hostess-and-the-machine-keeps-the-interactive-parts.md) the nightly
builds on Hostess, so everything the Machine still does exists either to serve files or to support
notes.

Notes are not used. On 2026-12-20 the store held six published notes, all written by Peter
between July and October 2026, and a handful of removed ones. Peter is the only author and
expects to stay so. 0042 named making the note publish asynchronous as "the decision to revisit
first if the single-machine shape ever becomes the binding constraint"; dropping the write side
altogether goes further than that, because there is nothing left to write asynchronously.
Sign-in serves only notes: the work half of the product needs self-identification, not
authentication (PRODUCT.md).

What the Machine does today, and what each part needs once notes are files in git:

| The Machine does | Afterwards |
|---|---|
| Serves the site, with the header policy in `fly/Caddyfile` | An R2 bucket on a custom domain, with the headers stored on each file at upload |
| Serves the basemap archives from the volume, by range request | The same bucket, under `basemap/tiles/` |
| Runs the write API, Litestream and the hourly notes snapshot | Nothing: removed |
| Renders the site after a deploy ([0045](0045-a-deploy-renders-only-when-a-page-input-changed.md)) | Nothing: Hostess renders every publish |
| Finishes the nightly's publish: harvests notes, re-renders, merge-swaps | Hostess uploads to the bucket itself |
| Keeps hashed files for 30 days for older service workers (`merge-swap.sh`) | A prune by reference, run by the upload |

## Decision

### Notes become files in the repository, and the write side is removed

Each note is a Markdown file in `content/notes/`, one file per note, with front matter naming the
species (`canonical_name`), the author's iNaturalist login, and the dates it was written and last
edited. A species can still have several notes, as the page allows today. `_data/notes.js` reads
that folder instead of the export, renders the Markdown with markdown-it with raw HTML off, and
resolves the byline from `collectors.json` as `data/notes_harvest.py` does today, falling back to
`@login`. A note naming a species that is not in the species data fails the build, so a typo
cannot quietly hide a note. That failure stops the night's publish, data included; with one author
who edits rarely, a loud failure is better than a missing note, and a local `pnpm run dev` against
current data shows it before merging.

The species page keeps the notes section it renders today, headed "Notes" instead of "Community
notes": that name described notes by who writes them (CONTEXT.md), and with one author and no way
to contribute it no longer fits (Peter, 2026-12-20). The `<bee-notes>` element that offered
editing goes. Notes leave the Stelis graph: they are a page input, read by Eleventy the way
`content/species-photos.toml` is, and `content/` is already an input of the build receipt.

Only published notes move into git, because the repository is public. The last copy of the store,
which also holds removed notes, every revision and the iNaturalist logins of everyone who signed
in, is archived once to the authoritative backup bucket under `archive/`. Not under `backups/`,
which expires after 180 days.

Sign-in goes with the API. The account menu loses its sign-in and identity rows and keeps the
rest, and the new build erases the identity that `src/auth-client.ts` stored in `localStorage`.

### Cloudflare R2 serves the site, with no code running at request time

One R2 bucket holds the pages, the app's files, the data files and the basemap archives, and is
served at `beeatlas.net` and `www.beeatlas.net` as the bucket's custom domains. Nothing runs per
request. The header policy that `fly/Caddyfile` holds today becomes metadata that the upload
script stores on each file, so it stays in this repository, in the script, as it was in the S3
upload before 2026-07:

- **Cache-Control** by path: `public, max-age=31536000, immutable` for hashed files under
  `assets/` and `data/` and for the dated basemap archives; `no-cache` for `data/manifest.json`
  and `basemap/tiles/manifest.json`; `max-age=0` for everything else.
- **Content-Type** by extension, including `application/json` for `.geojson`,
  `application/octet-stream` for `.db` and `.pmtiles`, and `application/wasm`.
- **Compression.** Each hashed data file is stored as its Brotli bytes, with
  `Content-Encoding: br`, under its usual URL ([0024](0024-compression-is-a-build-artifact.md)).
  There is no choice by `Accept-Encoding`: every browser accepts Brotli over HTTPS. The `.br` and
  `.gz` siblings are not uploaded. Cloudflare compresses pages, scripts and styles itself. A script
  that fetches data files with `curl` must pass `--compressed` (`scripts/pull-published.sh`,
  `fly/serving-matrix.sh`). What Cloudflare does for a client that does not accept Brotli is to be
  checked in the trial; it matters only for clients that are not browsers.

R2 and Cloudflare's edge already do what Caddy did without being told: range requests for the
basemap archives (206 and 416), ETags and 304s, HEAD, a 404 for a missing file rather than the app
shell (`src/sw-registration.ts` relies on `/app/sw.js` answering 404), the query string left out of
the file lookup (Workbox requests `/index.html?__WB_REVISION__=…`), and percent-decoded paths (the
precache names `/basemap/fonts/Noto Sans Regular/…`). The trial checks each of these rather than
assuming them.

Two things need zone settings, because a bucket has no notion of a folder's index or a redirect:

- **A folder's `index.html`.** Collector pages are linked as `/collectors/<login>/index.html`
  (`_pages/collector-detail.njk`), a habit from the CloudFront years, but `/` and every species
  page (`/species/Bombus/caliginosus/`, the permalink in `_pages/species-detail.njk` and the form
  the site links to) are folder URLs. One URL rewrite rule appends `index.html` to a path ending in
  `/`, so it carries those pages, not only links typed by hand (corrected 2026-12-21). `/index.html`
  itself is answered without a redirect, as `src/sw.ts` requires.
- **Species redirects.** The meta-refresh pages the build writes already forward a renamed
  species. If real 301s are wanted, Cloudflare's bulk redirects take them as a list generated from
  `species-redirects.map`, which is itself never uploaded.

The zone's settings that affect responses are kept in a script in this repository
([`infra/cloudflare/zone-settings.sh`](../../infra/cloudflare/zone-settings.sh)) that sets them
through Cloudflare's API, not only in the dashboard. They are: the rewrite rule; browser cache
TTL set to respect the stored headers; Rocket Loader, email obfuscation and other features that
rewrite responses off; bot blocking off for `curl`; HTTPS redirection on. pnwmoths's ADRs record
what dashboard-only settings cost: a second site shipped broken until they were rediscovered.

The zone `beeatlas.net` moves from Route 53 to Cloudflare, because an R2 custom domain must be in a
zone Cloudflare serves. The domain is registered with DNC Holdings (Directnic) and has no mail
records. `beeatlas.com` and its redirect stay in AWS, with the backup buckets.

### Only the nightly publishes

Hostess builds `origin/main` every night at 03:00, as it does today, runs every gate, and uploads
the result. A change merged into `main` reaches the site at the next nightly, or sooner when the
operator starts the nightly unit by hand. GitHub Actions keeps checking pull requests and `main`
but deploys nothing.

Because a code change would otherwise wait behind the data gates (an Ecdysis outage or a gate
that needs a one-time skip would hold back a fix to a page), Hostess keeps a second, hand-run
entry: it renders the current `main` against the last export that passed its gates and uploads
the result, which is what `data/publish-code.sh` does on the Machine today. Hostess also keeps the
last few rendered `_site` trees, so that going back is uploading one of them again, not rebuilding
old code over today's data.

### The upload keeps `merge-swap.sh`'s guarantees in object storage

**One publish at a time.** The nightly and the hand-run code publish both take Hostess's
`publish.lock`, as `data/nightly.sh` and `data/publish-code.sh` do today, before the first upload,
and hold it until the last deletion. A publish that cannot take the lock waits; none uploads
without it. Everything below assumes it: two publishes that interleave would mix the pages of two
builds, and one could delete a page the other's `index.html` links to.

**Order.** Hashed files first (`assets/` and the hashed files in `data/`), then pages and other
files at stable URLs, then `index.html`, then `data/manifest.json`, and `sw.js` last. `sw.js` is a
manifest too: it lists `/index.html`, the fonts, sprites and MapLibre's worker by revision, and
Workbox does not check content, so a client that updates its service worker before the new
`index.html` is in place would store the old shell under the new revision and lose its offline
start. rsync keeps that window to milliseconds; an object upload makes it minutes, so the order has
to be explicit.

**The upload deletes only what its own earlier uploads listed** ([`data/publish_r2.py`](../../data/publish_r2.py)).
Before uploading, each publish writes the list of every file in its build to `.publish/`, marked
incomplete, and marks it complete when the last upload is done. Only a complete list says which
files the bucket already holds, so a publish that stopped part way is uploaded again in full by
the next. A custom domain serves every key, so the lists are public; they name only files that
are public anyway (corrected 2026-12-21: this said "a prefix that is not served"). The upload never
lists the bucket to find files to delete. So the basemap archives, which no build contains, cannot
be deleted by a publish of the site, which is the guarantee `data/publish-basemap.sh` states
today. It holds by construction, as it does now, not by an exclude rule. (The bucket key Hostess
holds can reach the archives; so can the Fly token it holds today.)

- A file at a stable URL that a kept list names and this build does not is deleted after `sw.js`.
  Every kept list counts, so a deletion that failed is tried again.
- A list stops being live when a later publish completes. Its hashed files are deleted 30 days
  after that, unless a list still live names them. A Hostess that was off for a month cannot then
  delete what yesterday's readers still use. If any list cannot be read, every file is uploaded,
  nothing is deleted, and the publish fails so that someone looks.
- A file the last complete list names is skipped only when no later, interrupted publish listed it
  differently, since that publish may have uploaded its own version before it stopped.

An age rule on the bucket cannot replace this: an unchanged file keeps its first upload date, so a
rule by age would delete files that are still live, which is the trap 0042 recorded.

[`data/publish_basemap.py`](../../data/publish_basemap.py) uploads a new archive and its manifest to
the same bucket, from Hostess (`infra/hostess/nightly.sh --basemap`), and prunes superseded archives
by its own record of what it published, because it can no longer touch files and read their
modification times. The record is `basemap/tiles/published.json`, not a file in `.publish/`, where
anything the site's upload did not write stops its deletions. `data/publish-basemap.sh`, which does
this on the Machine's volume, goes when the Machine does. (Corrected 2026-12-22: this described
reworking the shell script, but the Machine still needs it until it is retired.)

## How we get there

Two stages, each shipped and left to run before the next. The first works on Fly as it is.

**Stage 1: notes into git, the write side off (on Fly).**

1. Turn writes off on the Machine (`WRITES_ENABLED=false`); the six notes stay on their pages.
2. Write the six published notes into `content/notes/` with a one-off script, render them with the
   new loader, and compare each species page's notes section, text and byline, with the live page.
3. Archive the final `notes.db` to the authoritative backup bucket under `archive/`.
4. **In Stelis first:** remove or make optional the notes contract test
   (`src/notes-digest-contract-test.rkt`), which under the nightly's `STELIS_REQUIRE_GATED=1` fails
   once `data/notes_store/` and `data/notes_harvest.py` are gone. Then, in this repository, move
   `fly/stelis-commit` and `fly/stelis-digest` in the same change that removes the notes code.
5. Point `_data/notes.js` at `content/notes/`; take `<bee-notes>` off the species page; remove
   `src/bee-notes.ts`, `src/auth-client.ts`, sign-in and identity in `bee-header`, `bee-atlas`,
   `src/entries/bee-header.ts` and `src/diagnostics.ts`, `VITE_NOTES_API_BASE_URL`
   (`scripts/build-app.mjs`, `.env.development`, `src/env.d.ts`), and their tests and design proofs.
6. Remove the notes from the pipeline and the Machine, in one change so that no nightly runs
   between them:
   - the `notes` targets in `stelis/beeatlas.rkt` and the graph tests that expect them
     (`stelis/plan-test.rkt`, `stelis/moved-keys-cli-test.rkt`);
   - the store's migrations in `fly/nightly-entry.sh`, the copying of the Machine's `notes/` in
     `data/nightly.sh` and `infra/hostess/nightly.sh`, and `NOTES_DB_PATH` throughout;
   - in `data/finish-publish.sh`, the note harvest and the comparison of `notes/`, so that it calls
     `merge-swap.sh` itself, which `publish-notes.sh` does today;
   - `api/`, `data/notes_store/`, `notes_harvest.py`, `backup_notes.py`, `publish-notes.sh`,
     `roles_allowlist.toml`, `../api/tests` in `data/pyproject.toml`, the scoped render
     (`build:content`, `lib/render-scope.js`) once nothing else uses it;
   - in `fly/`: the API loop and Litestream in `start.sh`, `litestream.yml` and its pin in
     `downloads.tsv`, the snapshot job in `crontab`, the API's host in `Caddyfile`, the note saves
     in `offline-gate.sh`, and the notes parts of `Dockerfile`, `nightly-smoke.sh`, `parity.sh`,
     `restore-drill.sh` and `prepare-volume.sh`.
7. Remove `api.beeatlas.net`'s records, including its `_acme-challenge` record, and the
   `NotesReplicaWriter` user from the CDK stack, and the API's Fly secrets. Peter deletes the
   iNaturalist OAuth application.
8. Update PRODUCT.md, CONTEXT.md (roles; "community note" becomes "note"), CLAUDE.md and the runbooks, and mark the
   superseded ADRs.


**Stage 2: Cloudflare serves, and the Machine goes.**

1. Peter creates an R2 access key for the site bucket alone and puts it in Hostess's
   `nightly.env` with `put-secret`, and a token that can edit the zone's settings and the bucket,
   for his own use from the operator's machine. The DNS token already on Hostess (for
   amandrai.net) can list R2 buckets, but its write rights are untested, and it is not used for
   this.
2. Write the upload script, with the headers, the order and the deletions above, the hand-run code
   publish and the kept `_site` trees, and add the uploader to the `nightly` image. Write the script
   that applies the zone's settings. Write `publish_basemap.py`, which puts basemap archives in the
   bucket.
3. Change the nightly to build `origin/main` instead of the Machine's commit; this removes the
   rebuild for a stale commit (exit 79) once Fly is gone. Keep the healthcheck ping after a
   publish, and upload `build-log.html`.
4. **Move the zone to Cloudflare, still pointing at Fly.** Export the Route 53 zone rather than
   trusting the CDK stack's list of records, and import it with the records unproxied, including
   Fly's `_acme-challenge` records so that Fly can renew its certificates while it is the fallback.
   Check Directnic for DS records before the change. Peter changes the nameservers at Directnic;
   the parent zone's delegation can take up to two days to settle. Apply the zone's settings.
5. **Trial inside the zone.** Create the bucket, copy the basemap archives into it from the
   pipeline backup bucket, and give it a spare hostname in `beeatlas.net` as a custom domain, so
   that the zone's settings are part of the trial. Publish every night to both Fly and the bucket
   for at least a week. Decide first which differences are expected (Cloudflare will choose Brotli
   for pages and scripts where Caddy chose gzip, and will compress the basemap glyphs), update
   `fly/serving-matrix.sh` to match, and add the checks it lacks: a 304 for a matching
   `If-None-Match`, a 416, `application/wasm`, a 404 for `/app/sw.js`, a query string, a path with a
   space, and a client that does not accept Brotli. Add a comparison of the two origins: every path
   in `_site`, comparing status, those headers, and the hash of the decoded body. Run
   `scripts/offline-uat.mjs` against it, and install the app from it on a real iPhone.
6. **Switch.** Point `beeatlas.net` and `www` at the bucket as custom domains. Going back is
   pointing them at Fly again, which takes minutes inside Cloudflare, so the nightly keeps
   publishing to Fly until the Machine is destroyed.
7. After two weeks on Cloudflare: destroy the Fly app, remove the Fly deploy and image workflows
   and `FLY_API_TOKEN`, revoke Hostess's Fly SSH token, delete `data/publish-basemap.sh`, drop the `machine` target from the
   Dockerfile, remove the publish to Fly from the nightly, and remove the `beeatlas.net` zone and
   the unused `SiteCert` (`infra/lib/global-stack.ts`), which is validated through that zone, from
   the CDK stacks.

## Consequences

- Nothing serves the site but a bucket, and nothing holds state of its own. The site is rebuilt
  from git, the upstream sources and Hostess's DuckDB, which is backed up; no user-written data is
  left anywhere.
- **A merged change waits for the nightly**, or for the hand-run code publish. If Hostess is off,
  neither data nor code reaches the site until it is on again. "Every push to `main` deploys" stops
  being true, and CLAUDE.md says so.
- Hostess becomes the only publisher and holds a key that can overwrite the bucket. Today it holds
  a Fly token that can open a root shell on the Machine, which reaches the notes store and the
  API's secrets, so what a compromise of Hostess reaches shrinks. It cannot change the zone.
- The cost falls from about $25–45 a month on Fly to roughly nothing: R2's free tier covers about
  2.5 GB of storage, Cloudflare's edge caches what readers fetch, and R2 charges no egress.
- The read path no longer depends on one Machine and its restarts.
- The header policy lives in the upload script, so a change to it reaches a file only when the file
  is uploaded again. A hashed file is never uploaded again, so changing the headers of existing
  hashed files means rewriting their metadata in place, once. A wrong header still breaks nothing
  visibly ([0024](0024-compression-is-a-build-artifact.md)), so the serving matrix carries that
  policy from now on.
- What Caddy did without being told now depends on Cloudflare's defaults, which we do not
  control. The serving matrix checks them, and runs after every change to the zone's settings.
- The origin stays `https://beeatlas.net`, so installed apps keep their service worker, Cache
  Storage and offline basemap across the move.

## Rejected alternatives

**A Worker in front of the bucket**, porting the Caddyfile to TypeScript. It would choose between
`.br` and `.gz` by `Accept-Encoding` and could do redirects and folder indexes in code. But that is
code running for every request of a static site, with its own tests, deploys, plan limits (the free
plan stops answering after 100,000 requests a day), and a deploy permission that covers the whole
Cloudflare account. Stored headers and one rewrite rule do the same for browsers.

**The basemap on a hostname of its own, from a second bucket.** It would keep the archives out of
the site's bucket altogether. But the app reads them from `/basemap/tiles` on its own origin, and
moving them would change the offline basemap's code ([0025](0025-offline-basemap-is-a-byte-store.md))
and add CORS, for a guarantee the upload's deletion rule already gives.

**S3 and CloudFront, in the existing CDK stack.** It would keep everything in one AWS account, and
the earlier fixes for CloudFront's limits are in git history. Cloudflare was chosen instead: egress
costs nothing, the account already exists, and the policy fits in stored headers and a few zone
settings kept in a script.

**Bunny Storage with a pull zone.** The sibling pnwmoths project uses it and records edge rules
that could not be reproduced and a storage outage in its ADRs.

**Keep the Fly Machine, serving with Caddy alone.** The smallest change: only the API and notes
leave. But it keeps a Machine with a volume and nearly all of its cost, and the deploy render and
the handoff from Hostess with it.

**Render in GitHub Actions on every push to `main`.** Every push would keep deploying, but CI would
need the nightly's export, which only Hostess has, so Hostess would also upload its export to a
bucket for CI to fetch, and the site would have two publishers that could interleave. Peter chose
one publisher.

**Refresh each live object's upload date and prune by age**, as `merge-swap.sh` does with rsync. It
needs no stored lists, but it rewrites every live hashed object each night and still depends on
every publish having run.

**Keep the write API for Peter alone.** It would keep editing in the browser, at the price of every
piece of server, store and backup this decision removes, for six notes.

**Keep notes in the Stelis graph, as an input artifact read from git.** Notes are a page input, not
data the pipeline derives anything from, and Eleventy already reads hand-written content directly.
