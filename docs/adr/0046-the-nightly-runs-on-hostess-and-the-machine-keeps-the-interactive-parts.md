# 0046 — The nightly runs on Hostess, and the Machine keeps only the interactive parts

Date: 2026-10-30
Status: Accepted; amended by [0047](0047-the-nightly-runs-in-a-container-on-hostess.md), which runs
the nightly in a container built from `fly/Dockerfile` instead of from host checkouts
Supersedes the pipeline half of [0042](0042-beeatlas-moves-to-fly-as-one-stateful-machine.md)
("the API does not split from the pipeline") and, with it, the parts of
[0044](0044-what-the-pipeline-writes-lives-on-the-volume.md) that put the pipeline's caches on the
volume. Keeps [0042](0042-beeatlas-moves-to-fly-as-one-stateful-machine.md)'s synchronous note
publish, [0017](0017-scoped-note-render.md)'s scoped render and
[0045](0045-a-deploy-renders-only-when-a-page-input-changed.md)'s deploy render. Work:
`beeatlas-uibw`.

## Context

The nightly of 2026-10-30 built the data and then published nothing. The Stelis pin it ran under
had changed Stelis's own task code, so every task re-ran: about 1,000 CPU-seconds, against about
700 on an ordinary night. That used up the burst allowance of the Machine's two shared CPUs, Fly
throttled it, and the JavaScript test gate that runs last took 660 s instead of 58 s and failed on
timeouts (`beeatlas-nm4n`). Any change that forces a full rebuild will do the same.

The same work measured the same morning on Hostess, Peter's workstation (a Ryzen 5 5600 with
30 GB), against production's DuckDB:

| Step | Hostess | Machine, ordinary night | Machine, 2026-10-30 |
|---|---|---|---|
| Data build, every task re-run | 301 s | — | 1,096 s |
| Data build, unchanged tasks skipped | 163 s | 585 s | — |
| Full site build | 10 s | 22 s | 283 s |
| `pnpm run test:data` | 13 s | 59 s | 685 s, failed |

So the Machine is sized and paid for all day to run a job that needs its CPU for ten minutes a
night, and it still runs that job three to four times slower than a computer that is already
on.

0042 kept the pipeline on the Machine because a note save runs a Stelis build, an Eleventy render
and a merge-swap before it answers, and so needs the Stelis state, the export, the checkout and
the site root on one filesystem. Reading what that build actually is shows that only a small part
of the pipeline is involved. The scoped build (`--from notes-harvest notes`) runs one task,
`notes-harvest`, which reads `collectors.json` from the export and the live `notes.db` and writes
`notes/<species>.json`. The render reads the export, the last full build's `_site`, and the build
receipt and Vite manifest under `.cache/`. No note save touches the DuckDB, dbt, an ingest or a
source credential. No task reads the `notes` artifact, so the rest of the graph can be built
without it.

## Decision

**The nightly runs on Hostess, from the same Stelis graph, with a state dir of its own.** The
graph stays one `beeatlas` project in the Stelis repository. Hostess builds every target except
`notes` into its own state dir. The Machine keeps a state dir of its own for the same project,
which note saves and the finishing step below share, so each state dir still has a single
writer. No change to Stelis or to the graph is needed. Splitting the graph into two projects
([Stelis ADR 0019](https://github.com/rainhead/stelis/blob/b922c1eb34171fcffe6366d84d0d89958d52e696/docs/adr/0019-one-state-dir-per-concurrent-build.md))
and moving it into this repository
([Stelis ADR 0020](https://github.com/rainhead/stelis/blob/b922c1eb34171fcffe6366d84d0d89958d52e696/docs/adr/0020-a-projects-graph-lives-in-its-repo.md))
are left for when the graph next changes, which is when ADR 0020 said beeatlas would move.

**Hostess builds at the commit the Machine is running.** A systemd user timer starts the run at
03:00 Pacific, with lingering enabled so it runs while nobody is logged in; a night missed while
Hostess was off runs once at the next boot, at low priority. The run reads the Machine's `GITHUB_SHA` (the manifest's `build_id` names
the commit that last rendered, not the one deployed) and checks out that commit, detached, in a
checkout of its own, never the development checkout, with Stelis at `fly/stelis-commit`. All of
its state lives outside that checkout, because the build receipt's deploy component counts
untracked files in it. The DuckDB, the Stelis state dir, the raw caches and the integration
baseline live on Hostess, and the DuckDB and the Stelis state dir are backed up to the pipeline
bucket.

**Hostess never holds the notes store.** At the start of the run it copies the Machine's
`export/notes/` into its own export, and renders the site from that.

**Every gate runs on Hostess, before anything is sent.** The integration gate, the full site build
and `test:data` run there. A failed gate sends nothing.

**Hostess sends the build with rsync, then runs the finishing step on the Machine.** The connection
is a Fly SSH tunnel opened with a token scoped to SSH on this app alone (`flyctl tokens create
ssh`). rsync runs on the Machine as the `app` user, preserves modification times to the
sub-second (the receipt compares them), and writes into a staging directory on the volume: the
export, `_site`, `build-log.html`, and the build receipt and Vite manifest from `.cache/`. Then,
over the same session, Hostess runs the finishing step as `app`. Under the publish lock it runs
`--from notes-harvest notes` in the Machine's state dir against the live `notes.db`, re-renders the
species whose notes moved since that state dir last looked, and merge-swaps. The species it
re-renders are a superset of those whose notes changed while the nightly ran, so a note saved
during the run is published from the live store and is not overwritten by Hostess's copy.

**The finishing step's exit code is the publish's outcome, and Hostess acts on it.** Hostess
advances the integration baseline, records Stelis's publish receipt (`--mark-publish`) and sends
the healthcheck ping only when the finishing step reports a publish. If the Machine was deployed to
a new commit after Hostess read it, the staged tree fails the receipt check, and the finishing step
exits with a code of its own instead of rendering in full. Hostess then checks out the new commit,
rebuilds and sends again, which costs it seconds and would cost the Machine minutes of the
throttling this decision removes. A full render on the Machine stays only as a last resort.

**The image keeps only what serving and a note save need:** Caddy, the API, Litestream, Racket and
Stelis, the DuckDB CLI with `sqlite_scanner` (the notes store's per-species keys are read through
it, and without them every note save would harvest every species), Node and Eleventy for the
render, and the Python that `notes_harvest` and the API import. dbt, the ingests' Python
dependencies and credentials, the nightly's schedule entry and the pipeline backups leave it. The
Machine's size is chosen afterwards by measurement; a note save whose receipt check fails falls
back to a full render, so that render's memory peak sets the floor.

## Consequences

- If Hostess is off at 03:00, the nightly waits for the next boot, and the data is older by
  however long that takes. Note saves, sign-in and serving do not depend on Hostess. The
  healthcheck ping moves to Hostess and is sent only after a publish, so a late or failed night
  still alerts.
- Hostess holds a Fly token that can open SSH to this app, as root, and so can read `notes.db` and
  the API's secrets. A compromise of Hostess is therefore a compromise of production. The scripts
  drop to the `app` user, but the token itself does not limit that. It also holds the Ecdysis
  credentials, a key for the pipeline bucket alone (`beeatlas-hostess-pipeline`), and the
  operator's key (IAM user `rainhead`), which deploys this app through CDK's bootstrap roles. That
  user keeps, by choice, a hand-made inline policy granting `s3:*` on every object in the
  account, so Hostess *can* read the notes store's backups: "Hostess never holds the notes store"
  is true of what the nightly copies, not of what its credentials allow. The Fly secrets for the
  ingests are removed once nothing on the Machine reads them.
- Before the Machine stops running the pipeline, its caches move to Hostess: the raw downloads,
  the Ecdysis ZIP (behind sign-in at the source), the geography and Burke caches, dlt's loader
  state and the integration baseline. The Machine's old Stelis state dir is archived, not left in
  place.
- The Machine keeps a copy of the export, because a deploy's render and a note's render both read
  it.
- The production nightly now depends on a workstation's operating system, updates and power. That
  is a step back in operational independence from 0042, taken knowingly: what fails is freshness,
  which the site already tolerates for a day, and not anything a user does.

## Rejected alternatives

**A larger or performance-class Machine.** It would end the throttling, but it pays all day for CPU
the nightly uses for minutes, and it would still be slower than Hostess.

**Make the note publish asynchronous** (0042's first rejected alternative). Still rejected, on 0042's
product grounds: an author saves a note and reloads to see it live. This decision keeps that.

**Hostess publishes into the site root directly**, building notes from a copy of the store and
sending the result straight to where Caddy serves it. It keeps the Machine simpler, but a note saved
after Hostess took its copy would be overwritten by the older page until the next save or nightly.

**Send the build through S3** (Hostess uploads, the Machine pulls). It needs no inbound connection
to the Machine and survives either side being down, and Hostess holds a bucket key for backups in
any case. But it uploads whole objects where rsync sends only changed files, and the publish's
outcome would need a channel of its own back to Hostess, where over SSH it is the finishing step's
exit code.

**Join the Machine to the tailnet** and rsync over it. It matches how Hostess shares other things,
but it adds `tailscaled` to the image and an auth key to the Fly secrets, for a connection Fly's
own SSH already provides.

**Split the graph and move it into this repository first.** That gives the cleaner model sooner,
but none of it is needed for the move: one project with two state dirs keeps each state dir to one
writer. It would put a Stelis change (a default for `--project` once no graph is registered) and a
cross-repository move on the critical path. Deferred, not rejected.

**Run the pipeline in GitHub Actions.** Rejected for 0042's reason: Stelis is fast because its state
and the DuckDB stay warm between runs, and CI would restore and save them every night.

## Amendment (2026-11-03): which species the finishing step re-renders, and how its outcome reaches Hostess

Built in `beeatlas-uibw.4`, `.5` and `.10`: [`data/send-build.sh`](../../data/send-build.sh)
sends, [`data/finish-publish.sh`](../../data/finish-publish.sh) finishes, and
[`data/fly-lib.sh`](../../data/fly-lib.sh) retries the calls between them.

**The species re-rendered are not only those the harvest moves.** The decision above says the
species whose notes moved since the Machine's state dir last looked are "a superset of those
whose notes changed while the nightly ran". They are not. A note saved on the Machine while
Hostess builds is published at once, and the Machine's state dir observes it then. When the
finishing step's harvest runs, that note has not moved since the last look, so the harvest does
not name it, yet Hostess's staged pages were rendered from the copy of `notes/` it took before
the save, and do not have it. Publishing them as they are would take the note off the site
until the next save or night. So the finishing step also re-renders every species whose
`notes/` file differs between Hostess's copy and the Machine's own, in either direction: added,
changed or deleted. Rehearsed on 2026-11-03 against a copy of the Machine's state dir: with the
harvest cached and moving nothing, the difference named all six species whose notes had gone,
and they were re-rendered.

**The export keeps the Machine's `notes/`.** The staged export is installed with the Machine's
own `notes/` in place of Hostess's copy, because that is what the Machine's state dir last
observed; the harvest then moves exactly the notes saved since.

**The install withdraws the build receipt first and puts the staged one in place last.** Each tree
(the export, `_site`, Vite's manifest, the receipt) is copied beside the live one and renamed into
place, but several trees cannot change at one instant. A finishing step that dies part way leaves
no receipt, so the next note save or deploy renders in full from whatever the trees then hold.

**The outcome travels as the last line of output.** `flyctl ssh console` reports any failure of
the remote command as exit 1 (until v0.5.24; since then it passes the command's own status on, which
still can't be told from a failed connection when it is 1), so the finishing step prints `finish-publish: published`, `stale`,
`busy` or `failed`, and Hostess reads that line. `stale` makes `data/nightly.sh` exit 79, and
Hostess's wrapper builds again at the Machine's new commit, once, and only if that commit has
really changed.

**Publishing is switched on separately.** Hostess sends and checks its build every night, but asks
the Machine to finish only when `FINISH_PUBLISH` is set in its `nightly.env`. It stays unset
during the parallel trial (`beeatlas-uibw.6`), while the Machine's own nightly publishes; setting
it is part of the cutover.

**Calls to the Machine are retried when Fly fails, not when the command does.** Reading the
Machine's commit, copying its `notes/`, the rsync and the check are retried after 30, 60 and 120
seconds when flyctl fails before the remote command has run, as Fly's API did with a 503 on
2026-11-01. A remote command that ran and failed is not retried. The finishing step is never
retried, because a dropped connection does not stop it on the Machine; a no-op is retried just
before it instead.

**Two operator pages after the cutover.** Stelis's page for a state dir used to be served at
`/build-log.html` by whatever had just published. After the cutover the nightly builds in
Hostess's state dir and only note saves and the finishing step build in the Machine's, so the
page would have described note harvests and never the nightly (`beeatlas-uibw.11`).
`/build-log.html` stays the nightly's: Hostess sends it at the end of every run, after it has
recorded whether the run published, failed nights included. The Machine's page is served beside
it, at `/build-log-notes.html`.

## Amendment (2026-11-07): what the image keeps, the Machine's size, and its state dir

Built in `beeatlas-uibw.7`.

**The Python dependencies are split, not duplicated.** [`data/pyproject.toml`](../../data/pyproject.toml)'s
own dependencies are what the Machine imports: the API, the notes store and its migrations, the
note harvest and the notes backup. The ingests and dbt are a `pipeline` dependency group, which
`[tool.uv] default-groups` installs on every bare `uv sync`, so Hostess, CI and a development
checkout are unchanged. The image sets `UV_NO_DEFAULT_GROUPS` for its whole environment, not only
for the sync, because Stelis launches the note harvest with a bare `uv run`, which must find the
environment in sync rather than reach for the groups it lacks. The image also drops the DuckDB
Python extensions, `data/`'s Node tree (mapshaper) and the volume links for the pipeline's caches,
and `data/nightly.sh` refuses to start in it. It went from 843 MB to 398 MB uncompressed. Editing
`pyproject.toml` and `uv.lock` is code for every Python task in the graph, so the first nightly
after this change re-runs them all, as the 2026-10-30 night did, which on Hostess takes about five
minutes.

**A note save needs no pipeline at all, and the gate proves it.** [`fly/offline-gate.sh`](../../fly/offline-gate.sh)'s
second form used to run the whole nightly in the image. It now runs what the Machine runs, with
the network off and no pipeline DuckDB: a deploy's render (the JS data tests and a full render)
against a copy of an export, a first note publish from a notes store it seeds itself, then one
edited note, which must harvest and render exactly one species. It passed on 2026-11-07 against
Hostess's export.

**The Machine is `shared-cpu-2x` with 2 GB**, down from 4 GB. The gate's memory limit
(`GATE_MEMORY`) is the measurement: the deploy render passed under 1.3 GB and was killed under
1.0 GB, in the JS data tests; a full render alone peaked near 0.6 GB and a note save near 0.3 GB.
Caddy, the API and Litestream hold about 0.25 GB beside it. Two CPUs stay, so a deploy's render
holds the publish lock that note saves wait on for no longer than before.

**The Machine's Stelis state dir is kept where it is and not backed up.** It holds the history of
the note saves and finishing steps, which are its only writers now, and it is derived: lost, the
next note save finds no earlier observation, harvests every species and renders in full by
itself, which is what a fresh volume does. A backup would buy back about a minute of one save.
What the Machine's nightly left behind on the volume (the pipeline's DuckDB, its caches, dbt's
sandbox, dlt's state, the integration baseline and the nightly's reports) is archived once to the
pipeline bucket and removed. Hostess holds and backs up its own copies of all of it.

**Two Fly secrets go**, `SOURCES__ECDYSIS__USERNAME` and `SOURCES__ECDYSIS__PASSWORD`, which only
the ingests read. `PIPELINE_BACKUP_BUCKET` and the AWS key stay: `data/publish-basemap.sh` backs
archives up to that bucket from the Machine, and the hourly notes snapshot uses the key.
