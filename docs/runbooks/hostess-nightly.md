# Operating the nightly on Hostess

The nightly data build runs on Hostess, Peter's workstation, not on the Fly Machine
([ADR 0046](../adr/0046-the-nightly-runs-on-hostess-and-the-machine-keeps-the-interactive-parts.md)).
A systemd user timer starts [`infra/hostess/nightly.sh`](../../infra/hostess/nightly.sh)
at 03:00 Pacific. It builds the nightly image (the `nightly` target of
[`fly/Dockerfile`](../../fly/Dockerfile)) at the commit the Machine is running, and runs it
with the layout below mounted at `/data`. Inside, [`fly/nightly-entry.sh`](../../fly/nightly-entry.sh)
runs [`data/nightly.sh`](../../data/nightly.sh). The image holds the Machine's toolchain plus
the pipeline, so nothing the run uses is installed on Hostess
([ADR 0047](../adr/0047-the-nightly-runs-in-a-container-on-hostess.md)). This page is what an
operator needs that the scripts don't say on their own.

A run that passes every gate sends its build to `/data/staging` on the Machine's volume
and checks it there against the Machine's checkout with the build receipt
([`data/send-build.sh`](../../data/send-build.sh)). With `FINISH_PUBLISH=1` in
`nightly.env`, the Machine then publishes it
([`data/finish-publish.sh`](../../data/finish-publish.sh)). Without that line the run
sends and checks only, which is how the parallel trial ran (`beeatlas-uibw.6`) while the
Machine's own nightly still published. Hostess has published the nightly since the
cutover on 2026-11-03, and the Machine's schedule no longer runs one.

The operator page, `/build-log.html`, is the nightly's, sent from Hostess when
`data/nightly.sh` exits, failed runs included. A run that fails before that script
starts, in the wrapper or the container's entry script (reading the Machine's commit, the
first `git fetch` or building the image), sends no page, so the one served is still
the last run's; its failure is only in `log/nightly-<date>.log`. The Machine runs no
Stelis build of its own since notes moved into git
([ADR 0051](../adr/0051-beeatlas-is-a-static-site.md)); it still renders the site after
a deploy ([fly-machine.md](fly-machine.md)). `/build-log-notes.html`, which described
its note saves, is gone.

## What a run's last lines mean

- `published on the Machine` — the site serves tonight's build. Only this advances the
  integration baseline, marks the build published in Stelis and pings the healthcheck.
- `not published: FINISH_PUBLISH is not set` — sent and checked, no more, as in the
  trial. Since the cutover this means `nightly.env` has lost its `FINISH_PUBLISH=1`.
- `the Machine moved from <sha> to <sha> during the build; building again` — a deploy
  landed mid-run, so the staged build failed its check. The run builds once more at the
  new commit; a second mismatch fails the run.
- `a lock on the Machine was held too long` — something held the publish lock for ten
  minutes. Nothing changed on the Machine; the next night publishes.
- `the Machine did not publish (outcome 'failed')` — the finishing step's own output is
  in the log above, and in `var/finish-publish.log`. If it failed after it began
  installing, it withdrew the build receipt, so the Machine's next render is a full one.
- `the call to the Machine failed (rc=…); trying again in 30s` — Fly's API or the
  tunnel failed; the call is retried three times over about four minutes.
- `published to R2` — the build is also in the R2 bucket (below). During the trial this
  comes only after the Machine has published.
- `FATAL: published on the Machine, but not to R2` — the live site has tonight's build
  and the baseline moved on, but the bucket does not. `publish_r2:` lines above say why.
  A failure there deletes nothing; the next night's publish, or one run by hand (below),
  uploads again whatever the bucket may lack.

## Asking why a species' numbers changed

Stelis keeps a history of every build in `var/stelis`, and records the two files behind a
species page, `occurrences.parquet` and `species.parquet`, by species. To find the build
that last changed one species' records, with its row counts before and after, use the
name in lower case, as `canonical_name` has it:

```bash
cd ~/dev/stelis
STELIS_STATE_DIR=~/beeatlas-nightly/var/stelis \
  bash scripts/with-this-engine.sh racket src/main.rkt \
  --project ~/dev/beeatlas/stelis/beeatlas.rkt \
  --history 'occurrences.parquet:andrena sulcata'
```

It only reads. `--history occurrences.parquet` says how many species changed in each
build, and `--history occurrences.parquet:` asks about the records with no species name.
The record begins with the first nightly that ran this change (December 2026), so nothing
earlier can be asked about by species. An answer names the build and the loader tables
that changed in it, not the Ecdysis or iNaturalist record that arrived; for a page's
template or a note, ask git. If every species changed in one build and their row counts
did not, suspect a DuckDB upgrade, because the digests use its hash.

## Cutover to the container

The nightly ran from host checkouts until `beeatlas-n1o7`. To move a host that does:

1. Deploy the change, so the Machine runs a commit whose `fly/Dockerfile` has the
   `nightly` target; the wrapper stops with a message otherwise.
2. Copy the new units from main (below, step 4 of setting up a host) and
   `systemctl --user daemon-reload`.
3. Move what the old checkout kept between nights into the layout, so the first run
   does not rebuild it: `data/dedup_candidate_pairs.csv`, `data/lineage_unresolved.csv`
   and `data/inactive_unresolved.csv` into `checkout-files/`, and `data/dbt/logs/` into
   `dbt-logs/`.
4. Start a run by hand and follow its log. Its first image build takes a few minutes.

Keep the host's Racket, uv, nvm and the `stelis/` checkout for two weeks: an older
wrapper, which a revert brings back, runs the nightly from them. Then remove them, and
point Racket's `stelis` link back at `~/dev/stelis` if the nightly's checkout still has it
(`raco pkg show -i`; `beeatlas-ey8e`).

## Cutover from the Machine

Done on 2026-11-03, in this order:

1. Remove the nightly from the Machine's schedule (`fly/crontab`) and deploy
   (`beeatlas-uibw.7`). This comes first: the Machine's nightly holds the publish lock
   for its whole run, and a Hostess run started at the same hour would wait on it.
2. Add `FINISH_PUBLISH=1` to `nightly.env`, and replace the trial's `HEALTHCHECK_URL=`
   and `SKIP_PIPELINE_BACKUP=1` with the backup settings described below.
3. Remove the timer's trial drop-in, `~/.config/systemd/user/beeatlas-nightly.timer.d/trial.conf`,
   so the run starts at 03:00.

## Layout

Everything lives under `~/beeatlas-nightly`, laid out like the Machine's volume
(`fly/Dockerfile` names the same paths under `/data`):

- `beeatlas/` — a clone that belongs to the nightly, where the Machine's commit is
  fetched. The image is built from `git archive` of the commit, never from this working
  tree, so nothing in it reaches a run; never work in it.
- `var/` — the DuckDB, the export, the integration baseline and the Stelis state dir.
- `raw/`, `ecdysis-zip/`, `dlt/`, `dbt-target/`, `dbt-logs/`, `cache/`, `site/` and the
  other caches, and `checkout-files/` (three CSV files Stelis's gates write into `data/`):
  reached from the checkout inside the image through symlinks the image makes.
- `fly-home/` — flyctl's config folder inside the container.
- `bin/` — the flyctl the wrapper itself uses (below), and the archive it came from.
- `notes/` — left over from when every run made an empty notes store there; nothing
  uses it since ADR 0051, and it can be deleted.
- `log/nightly-<date>.log` — the whole run's output, the image build included;
  `log/code-<date>.log`, `log/rollback-<date>.log` and `log/basemap-<date>.log` for the
  publishes run by hand (R2 on Hostess, below).
- `var/published-export/` — the export the last publish to R2 was built from, which a
  code publish renders against; and `sites/<time>-<build>/`, the last five sites
  published to R2, for a rollback. Both written by `data/keep-published.sh`.
- `var/basemap-staging/` — basemap archives built and not yet published (The basemap,
  below).

Files there are owned by Hostess's user, because the image's `app` user has the same
uid and gid, 1000; the wrapper refuses to run as any other.

Secrets and per-host switches are in `~/.config/beeatlas/nightly.env` (mode 600): the
Ecdysis sign-in, the Fly token below, `FINISH_PUBLISH=1`, and `PIPELINE_BACKUP_BUCKET`
with the `beeatlas-hostess-pipeline` key (`infra/lib/beeatlas-stack.ts`; the key is made
outside CDK). A second host on trial instead has `HEALTHCHECK_URL=` and
`SKIP_PIPELINE_BACKUP=1`, and no `FINISH_PUBLISH`. Every name in the file reaches the
container, and so do the one-run switches the wrapper lists (`PASS_THROUGH`); nothing
else of the host's environment does.

## Reaching the Machine

Every call the run makes to the Machine goes through `flyctl ssh console`: reading its
`GITHUB_SHA` and sending the build, which runs rsync with
[`data/fly-rsh.sh`](../../data/fly-rsh.sh) as its remote shell. They are authorised by
`FLY_API_TOKEN` in `nightly.env`, a token that can open SSH to the beeatlas app and
nothing else (`flyctl tokens create ssh -a beeatlas`; listing apps with it is refused).
The value contains a space, so it is written in double quotes. SSH arrives as root, which
is why each command drops to the `app` user with `setpriv`, and why a compromise of
Hostess is one of production (ADR 0046's consequences). To replace the token, create a
new one, put it in `nightly.env`, and revoke the old one by its name, `hostess nightly
(beeatlas-uibw.4)` (`flyctl tokens list`, `flyctl tokens revoke`).

The wrapper reads the commit before there is an image, so it runs flyctl on Hostess,
but never the host's own copy: it fetches the version `fly/nightly-downloads.tsv` pins
on main, the same one the image has, into `bin/`. The copy in `~/.fly/bin` updates
itself, and on 2026-12-03 it moved to v0.5.26, which opened SSH through a gateway that
refused this token (`token not authorized for wireguard access`), so the next run
stopped before building (`beeatlas-88u1`). flyctl v0.5.39 fixed that
([superfly/flyctl#6348](https://github.com/superfly/flyctl/pull/6348)). Before moving the
pin again, check two things with the new version and this token: that it opens SSH, and
that a remote command's failure still gives the command's own exit status with no line
starting `Error: `, which is how `data/fly-lib.sh` tells it from a failure at Fly:

```bash
systemd-run --user --quiet --pipe --wait --collect \
    -p EnvironmentFile="$HOME/.config/beeatlas/nightly.env" \
    -E FLY_NO_UPDATE_CHECK=1 -E FLY_AGENT_ISOLATED=1 -E FLY_CONFIG_DIR="$(mktemp -d)" \
    /path/to/new/flyctl ssh console -q -a beeatlas -C "sh -c 'exit 7'"; echo $?   # 7
```

Setting `FLYCTL` for a run uses that binary instead.

`flyctl ssh console -C` runs its command without a shell. Send anything longer than one
command as a script on standard input, `-C 'sh -s' < script.sh`; see
[lessons-learned](../lessons-learned.md) for what a quoted script did instead.

## AWS on Hostess

Two identities, kept apart on purpose:

- **`beeatlas-hostess-pipeline`**, in `nightly.env`: the nightly's backups. It reaches
  the pipeline bucket and nothing else, not the bucket that holds the retired notes
  store's backups.
- **`rainhead`**, as the AWS profile `beeatlas-operator`: an operator running
  `cdk diff`/`cdk deploy` and rotating the `beeatlas-*` users' keys. Its policy,
  `beeatlas-operator` (`infra/lib/beeatlas-stack.ts`), allows assuming CDK's bootstrap
  roles and managing those keys, so a deploy works and most other calls are refused.
  It is not small: CloudFormation's execution role has `AdministratorAccess`, and the
  user's hand-made inline policy `access-rainhead-files` grants `s3:*` on every
  object in the account. Never name this profile `beeatlas`, which `data/nightly.sh`
  would use for backups in preference to the pipeline key.

## R2 on Hostess

ADR 0051 moves the site to the R2 bucket `beeatlas-site`. Until the switch, the nightly
publishes there too, after the Machine (`data/publish_r2.py`, called from
`data/nightly.sh`). Its key, the R2 API token `beeatlas-nightly-publish` (Object Read &
Write on that bucket alone), is in two files that Peter puts in place with `put-secret`:
`~/.config/beeatlas-r2/access-key-id` and `~/.config/beeatlas-r2/secret-access-key`.
When both exist, `infra/hostess/nightly.sh` mounts the folder read-only into the
container; when they do not, the nightly publishes to the Machine alone. Each publish
records its files under `.publish/` in the bucket and deletes only what those records
named, so the basemap archives under `basemap/tiles/` are never touched.

To publish the last build by hand, as the operator, with the nightly not running:
`cd data && flock ~/beeatlas-nightly/var/publish.lock env
R2_CREDENTIALS_DIR=$HOME/.config/beeatlas-r2 R2_ACCOUNT_ID=26a5b05402e4a3e25166ac54124b247e
R2_BUCKET=beeatlas-site uv run python publish_r2.py upload --site ~/beeatlas-nightly/site
--lock ~/beeatlas-nightly/var/publish.lock --verify`. `--dry-run` instead of `--lock`
shows what it would change.

Two more publishes to R2 run by hand, without building data, each in the nightly image
built at `origin/main` and sending nothing to the Machine. Run main's wrapper, so that
both use the same code the service would:

```bash
git -C ~/beeatlas-nightly/beeatlas fetch -q origin
git -C ~/beeatlas-nightly/beeatlas show origin/main:infra/hostess/nightly.sh > ~/beeatlas-nightly/nightly.sh
bash ~/beeatlas-nightly/nightly.sh --code                 # or: --rollback <kept site>
```

- **`--code`** ships a change merged into `main` without waiting for the nightly
  (`data/publish-code.sh`). It renders `main` against `var/published-export`, the export
  of the last publish to R2, so the data on the site does not change; it runs the
  data-dependent JS tests and the build, then uploads. A change that needs a new or
  reshaped export has to go out with the nightly instead.
- **`--rollback <kept site>`** uploads one of the sites in `~/beeatlas-nightly/sites/`
  again (`ls` that folder for their names; a name it does not hold lists them). It takes the site back whole, its data
  included, to that publish. The next nightly or code publish replaces it, so after a
  rollback for a bad change, revert the change on `main` before 03:00. A code publish
  after a rollback still renders against the newest export, not the rolled-back one.

Either waits for a nightly in progress (the container's name is the same, and both take
the publish lock). The output goes to the terminal and to `log/`.

### The basemap

The basemap archives (`wa-<date>.pmtiles` and `wa-terrain-<date>.pmtiles`) are rebuilt by
hand a few times a year, and no nightly touches them. Build one in the newest nightly
image, which has the `pmtiles` command that Hostess lacks, then publish it with main's
wrapper, copied as above:

```bash
image=$(docker images beeatlas-nightly --format '{{.CreatedAt}}\t{{.Repository}}:{{.Tag}}' | sort -r | head -1 | cut -f2)
docker run --rm -v ~/beeatlas-nightly:/data "$image" \
  bash /app/data/build-basemap.sh                          # or build-terrain-basemap.sh
bash ~/beeatlas-nightly/nightly.sh --basemap wa-<date>.pmtiles
```

`--basemap` ([`data/publish_basemap.py`](../../data/publish_basemap.py)) verifies the
archive, backs it up, uploads it, and names it in `basemap/tiles/manifest.json`. After a
failure, run it again. An archive that is not in `var/basemap-staging/` is fetched from
the backup, so the same command goes back to an older archive or fills a new bucket (the
vector archive first). It deletes an archive that has not been current for 30 days, by
its own record, `basemap/tiles/published.json`.

Until the Machine is retired, publish a new archive there as well
([fly-machine.md](fly-machine.md), "The basemap"). Then run
`fly/serving-matrix.sh` against each origin, which reads a range of both archives.

## Setting up a host

1. Clone `beeatlas` into `~/beeatlas-nightly/beeatlas`.
2. Tools: git, Docker (the user in the `docker` group), curl and tar. The wrapper fetches
   the flyctl it needs (Reaching the Machine, above), and everything else the run uses is
   in the image. The user must be uid and gid 1000.
3. Seed `~/beeatlas-nightly` from the Machine's volume while the publish lock is free:
   `raw ecdysis-zip geography-cache burke-cache dlt dbt-target var/beeatlas.duckdb
   var/baseline var/stelis var/export`, as one `tar` through `flyctl ssh console`, under
   `flock /data/var/publish.lock` as the `app` user. This is the operator's own flyctl,
   signed in to Fly as themselves, not the nightly's token or its copy in `bin/`, which
   the wrapper fetches only when it first runs. Or restore the DuckDB and the Stelis
   state from the pipeline bucket (`db/`, `stelis/`) with `data/s3_backup.py restore`.
   Then write `nightly.env`, including the Fly token (above).
4. Install the units and turn on lingering, so the timer runs with nobody logged in.
   Copy them from main rather than linking them into the checkout, and copy them again
   when they change there. The service likewise runs a copy of main's `nightly.sh`, so
   that wrapper must work with whatever commit the Machine runs.

   ```bash
   mkdir -p ~/.config/systemd/user
   for u in service timer; do
     git -C ~/beeatlas-nightly/beeatlas show origin/main:infra/hostess/beeatlas-nightly.$u \
       > ~/.config/systemd/user/beeatlas-nightly.$u
   done
   systemctl --user daemon-reload && systemctl --user enable --now beeatlas-nightly.timer
   loginctl enable-linger
   ```

A host on trial beside one that publishes should start later than 03:00, with a timer
drop-in setting another `OnCalendar=` (the trial used 04:30): the publishing run holds
the Machine's publish lock while it finishes.

## Running it

- Now: `systemctl --user start beeatlas-nightly.service`; the log is in `log/`.
- A change that is not deployed yet: commit it, fetch the commit into
  `~/beeatlas-nightly/beeatlas` (from the development checkout, `git -C
  ~/beeatlas-nightly/beeatlas fetch ~/dev/beeatlas <branch>`, needs no push), and run the
  wrapper from the development checkout with `NIGHTLY_COMMIT=<sha>`, as a transient unit
  so it outlives the shell:
  `systemd-run --user --collect -p EnvironmentFile=$HOME/.config/beeatlas/nightly.env
  --setenv=NIGHTLY_COMMIT=<sha> /bin/bash $HOME/dev/beeatlas/infra/hostess/nightly.sh`
  (absolute: a transient unit does not start in the current directory). Such a run
  backs up nothing and sends no healthcheck ping, whatever `nightly.env` says, and sends
  nothing to the Machine. To try it without touching the real state, give it a copy of
  the layout with `--setenv=BASE_DIR=<copy>`: the container is named after the layout,
  so it runs beside the real one.
- Images and the build cache: the wrapper keeps the image it ran and the newest other
  `beeatlas-nightly` image, and trims Docker's build cache to 20 GB. That cache is the
  whole host's, so the limit applies to every project's builds on Hostess.
- The image alone: `bash fly/nightly-smoke.sh beeatlas-nightly:<sha>` checks that the
  pipeline's tools load in it, as CI does.
- Stopping a run: `systemctl --user stop beeatlas-nightly.service`. The signal reaches
  every process in the container, the run makes its backups, and the stop waits up to
  fifteen minutes for that. A container left running after its unit stopped (`docker ps`)
  is stopped by the unit's `ExecStopPost`; by hand, `docker stop -t 600 <name>`.
- A run missed while Hostess was asleep or off happens once when it wakes or next boots
  (the timer is `Persistent`), at a lower CPU share than other containers
  (`--cpu-shares 512`). A run made up on wake starts before the
  network is back, so the service retries its first `git fetch` for up to five minutes
  before failing. Until the run succeeds the data is older, and once the healthcheck is
  switched on, its late ping raises the alarm.
