# ADR 0017: A note publish renders the species it touched, over a receipted full build

**Status:** Superseded by [0051](0051-beeatlas-is-a-static-site.md) (2026-12-21): notes are files in git, and nothing renders a subset of the site any more. Was: Accepted (implemented 2026-07-31; issue beeatlas-4oa, epic beeatlas-0gx)

---

## Context

[ADR 0016](0016-vite-backend-integration.md) took the bundle out of the note write
path. What was left was the render: measured on maderas, `eleventy` alone is **10.45s
of a ~16s publish** — 65%, and now the dominant cost. Every one of those publishes
renders 1668 pages because one note changed.

Three facts about this site make a partial render unusually safe, and they were
checked rather than assumed:

1. **Notes reach exactly one template.** `notes` appears in `_data/notes.js` and
   `_pages/species-detail.njk`, nowhere else in `_pages/`, `_layouts/` or
   `_includes/`.
2. **The site defines no Eleventy `collections`.** Dropping templates from a build
   therefore cannot change what the remaining ones emit — the usual incremental-render
   hazard (a page that lists its siblings) does not exist here.
3. **`notes/` is not a runtime artifact** (`lib/runtime-artifacts.js`), so `_site/data`
   and the slim manifest do not depend on a note.

`eleventy --incremental` is not the mechanism: it keys on input FILES, and all 591
species pages come from one paginated template, so it would rebuild all of them.

## Decision

**A note publish renders only the species whose notes moved, additively over the last
full build's `_site` — and refuses unless it can prove that tree is fit to add to.**

1. `BEEATLAS_RENDER_KEYS` (newline-separated, PRESENCE is the signal) selects a scoped
   render. It mirrors Stelis's `STELIS_REBUILD_KEYS` (st-pd1) exactly, including
   set-but-empty meaning "zero keys", because that is where the value comes from.
   `lib/render-scope.js` is the single reader; `eleventy.config.js` uses it to ignore
   every template but `species-detail.njk`, and `_data/species.js` to narrow the
   pagination list. Filtering only the pagination would save little — the other 1077
   pages are most of the render.
2. **The key set comes from Stelis, not from the API.** `stelis --moved-keys notes`
   reports which keys of the `notes/` dir moved in the build just run, off the same
   per-key observation that decided which keys to re-harvest (st-2k9 / st-066). The
   API knows the `canonical_name` it just wrote, but that is the wrong source: a
   publish deferred under lock leaves two species pending, and the store digest knows
   that where one request does not. Its exit code is the contract — non-zero means "no
   basis", and the caller must fall back to a full build, never to the empty set.
3. **`scripts/build-receipt.mjs` is the precondition.** A full build records a
   fingerprint of everything a scoped render will not re-derive — render code
   (templates, `_data`, `lib/`, `src/`, configs), the Vite manifest, the data dir
   excluding `notes/`, and the sorted path list of `_site`. A scoped render runs only
   if that fingerprint still holds. This is deliberately the same shape as Stelis's
   `prior-complete-build?` (st-243): a targeted run may merge into a tree that MATCHES
   the last clean receipt, never merely one that exists.
4. `build:content` = `validate → eleventy → postbuild-data`. It must not run
   `build:app`, whose `emptyOutDir: true` deletes `_site` (ADR 0016) — a scoped render
   after that would publish a handful of pages and nothing else. The validations stay:
   only the *render* is being narrowed here, not the safety gates.
   *Amended 2026-10-24: `build:content` no longer runs the validations; see the
   amendment at the end.*

Measured locally, same data, back to back:

| | eleventy | whole step |
|---|---:|---:|
| full build | 3.43s | 7.38s (`npm run build`) |
| scoped, one species | 0.24s | 2.22s (`build:content`) |

Equivalence was tested by building three times and diffing `_site` trees: a scoped
render with no data change left all 1668 files byte-identical, and a scoped render of
one species with a new note produced a page **byte-identical** to the full build that
baked the same note. Exactly one file in the tree ever differs between two builds —
`_scaffold-check/index.html`, which embeds wall-clock `builtAt` and so differs between
any two builds, scoped or not.

**Verified in production the same day**, by a real note *deletion* — which exercised the
subtlest arm first. Stelis reported `notes — 1 of 4 keys: -bombus rufocinctus.json
(build 35 vs 27)`; **exactly one of 1690 pages** re-rendered, and the published page lost
its notes section. On maderas the publish went 23s (full fallback) → **8.5s** (scoped),
with Eleventy 10.45s → 0.6s.

The deletion working is not incidental. A removed key must re-render the page *so that it
loses content*, so the render's key set unions added + changed + **removed** — whereas the
harvest's own targeted rebuild treats a removal as prune-not-rebuild. The two consumers
want different partitions of the same delta, which is why Stelis exposes the three arms
separately instead of one "changed" list.

One caveat that the first production comparison exposed: comparing a scoped page against
a *freshly built* full site showed differences in asset URLs, because the bundle was not
reproducible across builds — `vite.config.ts` baked a wall-clock minute into
`__APP_VERSION__`. **Fixed since, in `beeatlas-96m`**; at the time, holding the bundle
fixed made the pages identical. The equivalence claim here is about the render, and it
needed that condition stated.

## A hole this design opened, and how it is closed

A publish harvests `notes/` **first** and renders **second**, and Stelis records the
harvest's per-key observation as it goes. If the run then dies between the two, that
observation is *spent*: the next publish's harvest cache-skips, `--moved-keys` truthfully
reports "no keys moved", a zero-key render writes nothing, merge-swap succeeds, and the
author is told `live` for a note that was never rendered. None of the receipt's four
components notice, because `notes/` is deliberately excluded from the data fingerprint —
it is the one thing a note publish is *allowed* to change.

Found by review, not by the failure. Pre-coalescing it was masked: the writer's own build
would have rendered both keys. It opens when the build that consumed the delta fails.

So **a failed publish invalidates the receipt** (`scripts/build-receipt.mjs
--invalidate`), which forces the next publish to render in full — and a full render reads
the `notes/` dir directly, so it always heals. Both the script (an `EXIT` trap) and the
API do it, because the failure that matters most is the API's `subprocess` timeout: that
is a SIGKILL, and no bash trap survives it. Exit 75 (lock busy) is excluded — nothing was
harvested, so nothing was spent. The price is one extra full build after a failure; the
alternative is silently dropping a note.

## Consequences

**`_site` became load-bearing state.** It was disposable output; it is now the basis a
scoped render adds to, and the receipt is the only thing that says so. Deleting `_site`
is still safe — the receipt's `site` component stops matching and the next publish
builds in full — but *silently* deleting some of it is exactly what the receipt exists
to catch. The nastiest case it covers: `npm run build` empties `_site` via `build:app`
and then fails, leaving a partial tree under a receipt whose other components all still
match.

**The data component is stat-based, not content-based.** `occurrences.db` is large and
this runs on every note write. A false mismatch costs one full build; a false match
would publish stale pages. Cheap in the safe direction.

**Two engines now have to agree on one key set.** The render's scope and the harvest's
scope both come from the same Stelis observation, which is what keeps them from
drifting — but it does mean a note publish shells into Stelis twice (~0.6s locally for
the query). The alternative, passing the `canonical_name` from the API, is cheaper and
wrong.

**Filenames, not keys, cross the boundary.** Stelis reports `notes/` filenames
(`<canonical_name>.json`); `data/publish-notes.sh` strips the extension, which is the
same mapping `_data/notes.js` applies when it reads the dir (beeatlas-6x9). The
alternative — teaching Stelis that these keys are species — would put a beeatlas naming
convention inside the build engine.

**What this does NOT do.** The bundle steps are still gated only by *which script the
caller runs*, not by a general `src/`-changed test (beeatlas-bon) — the receipt now
computes the fact that gate needs, so bon is mostly wiring. The floor is now Eleventy
startup plus `_data` loading (~0.25s local, measured — not the ~1.0s the pre-0016
profile suggested), which only a warm process can remove. And a 16s critical section
becoming a ~6s one does not make concurrent note writes concurrent: the coalescing
queue (beeatlas-3nz) is still required before inviting authors.

## Amendment (2026-10-24): the scoped render skips `validate`

**Status:** Accepted (beeatlas-gcdo.2). Changes decision 4; the rest stands.

`build:content` is now `build-receipt --check → eleventy → postbuild-data`. On the Fly
Machine the three validations cost a note save 4.3 s of a 26–31 s publish, measured
there, and they re-check inputs that a scoped render is allowed to run on only when they
have not changed.

That is what the receipt now guarantees. A receipt is written only by a full build whose
`validate` passed: `build` runs `validate` first and writes the receipt last, in one `&&`
chain. That write used to be a `postbuild` hook, which can be run on its own and would
then vouch for inputs nothing validated, so it moved into the chain.

`validate` reads `content/species-photos.toml`, the data dir's `species.json` and
`occurrences.db`, and, for `tsc`, `tsconfig.json` and every file it lists (`src/`, plus
`scripts/sw-precache-globs.ts`, which `src/` imports). The data dir is the receipt's
`data` component. `content/`, `tsconfig.json`, `scripts/sw-precache-globs.ts` and the two
validator scripts joined its `render` component with this change, so a changed rule also
forces the full build that runs it. `content/` was a gap in any case: `_data/photos.js`
renders from `species-photos.toml`, so a changed photo manifest could previously pass
`--check` and publish stale pages. A passing `--check` therefore means every input
`validate` reads in the repo and the data dir is one it already passed on. Running it
again cannot fail, so it was a cost, not a safety gate.

`build:content` runs that check itself (0.14 s locally), although `data/publish-notes.sh`
has already run it to choose a scoped render, so that calling `build:content` directly
cannot render inputs nobody has validated. `src/tests/validate-species.test.ts` fails if a
file the validations read is not among the receipt's inputs; a new validation that reads
something new has to extend the receipt, or go back into `build:content`.

One input is outside the receipt on purpose: `tsc` also reads type declarations from
`node_modules`, and the receipt leaves `pnpm-lock.yaml` out for the render's sake (see
`scripts/build-receipt.mjs`). In production `node_modules` is installed when the image is
built and changes only with a new image, whose first boot is a full build. If that build
fails at `validate`, say because a dependency change breaks `tsc`, the old receipt still
matches the old tree, and note saves go on rendering over it unchecked. What they publish
is stale but consistent (the old bundle, templates and manifest), which is better than
every save failing until the deploy is fixed.

The nightly withdraws the receipt its build writes until its data-test gate (`test:data`)
passes, and writes it again after, so a receipt always means the gates passed. That does
not keep a rejected tree off the site. With no receipt, the next note save falls back to a
full build of the same export and publishes it, and that path runs neither of the
nightly's gates. This predates the amendment and is open as beeatlas-yvsd.

## Amendment (2026-10-25): the key set arrives in the build's report

Decision 2 is unchanged in substance: the key set is still Stelis's per-key observation of
`notes/` in the build just run. Only the way it is asked for changes. `stelis --moved-keys
notes` was a Racket launch of its own after the build, about 0.7 s on the Fly Machine, to
ask for something the build already knew when it finished; `--last-build`, for the publish
receipt, was another. Since Stelis st-3un the build writes both down when it is given a
report directory (`STELIS_REPORT_DIR`, passed through `scripts/fetch-data.sh` as
`--report-dir`): `moved-keys` holds what `--moved-keys notes` would have printed, and
`build` the line `--last-build` would have printed.

The exit code's contract becomes the file's presence. No `moved-keys` file means "no
basis", and `data/publish-notes.sh` falls back to a full build, exactly as it did on a
non-zero exit; an empty file means zero keys moved. The script empties the directory
before the build, and Stelis clears it again when it starts, so a publish that fails early
can never read the previous publish's answer.
