# beeatlas-data

Ingestion pipelines that load observation, specimen, and geographic data into `beeatlas.duckdb` for export as Parquet files.

All commands below assume `data/` is your working directory.

## Data sources

### iNaturalist observations (`inaturalist_pipeline.py`)

Loads observations from the [iNaturalist v2 API](https://api.inaturalist.org/v2/) for a single project. Configured via `.dlt/config.toml`:

```toml
[sources.inaturalist]
project_id = 166376
```

Loads incrementally by `updated_at`. Writes to `inaturalist_data.observations` (with an `is_deleted` flag, maintained by the anti-entropy pipeline) and `inaturalist_data.observations__observation_projects` (join table of observation ↔ project memberships).

### iNaturalist projects (`projects_pipeline.py`)

Looks up project names from the [iNaturalist v1 API](https://api.inaturalist.org/v1/) for every project ID referenced in `observations__observation_projects`. Projects are treated as immutable — already-loaded projects are skipped. Writes to `inaturalist_data.projects`.

### Ecdysis specimens (`ecdysis_pipeline.py`)

Loads occurrence and identification records from the [Ecdysis portal](https://ecdysis.org/). Configured via `.dlt/config.toml`:

```toml
[sources.ecdysis]
dataset_id = 44

[sources.ecdysis_links]
db_path = "beeatlas.duckdb"
html_cache_dir = "raw/ecdysis_cache"
```

Writes to `ecdysis_data`.

The bulk download needs an authenticated Symbiota session and costs a ~2-minute
server-side ZIP build, so the loader caches the ZIP and asks the source whether
anything moved before paying for a rebuild — see
[ADR 0023](../docs/adr/0023-ecdysis-change-probe.md) for the mechanism, its accepted
blind spots, and the two escape hatches (`ECDYSIS_CACHE_TTL_SECONDS`,
`ECDYSIS_SKIP_PROBE`).

### Geographic boundaries (`geographies_pipeline.py`)

Loads polygon boundaries for spatial annotation from the following upstream sources:

| Table | Source |
|---|---|
| `geographies.ecoregions` | [EPA Level III Ecoregions (North America)](https://dmap-prod-oms-edc.s3.us-east-1.amazonaws.com/ORD/Ecoregions/cec_na/NA_CEC_Eco_Level3.zip) |
| `geographies.us_states` | [US Census TIGER 2024](https://www2.census.gov/geo/tiger/TIGER2024/STATE/tl_2024_us_state.zip) |
| `geographies.us_counties` | [US Census Cartographic Boundary 1:500k 2024](https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_county_500k.zip) |
| `geographies.ca_provinces` (British Columbia only) | [Statistics Canada 2021 Census](https://www12.statcan.gc.ca/census-recensement/2021/geo/sip-pis/boundary-limites/files-fichiers/lpr_000b21a_e.zip) |
| `geographies.ca_census_divisions` (British Columbia only) | [Statistics Canada 2021 Census](https://www12.statcan.gc.ca/census-recensement/2021/geo/sip-pis/boundary-limites/files-fichiers/lcd_000b21a_e.zip) |

Geometries are stored in `geom` columns of DuckDB's `GEOMETRY` type. The Canadian layers keep only the provinces in `CA_PRUIDS` ([geographies_pipeline.py](geographies_pipeline.py)): the national files are ~520 MiB of Arctic coastline nothing reads. Downloads are cached in `.geography_cache/` and support resumable downloads. Expect ~8–9 minutes on first run.

### Anti-entropy (`anti_entropy_pipeline.py`)

Detects observations that have been deleted from iNaturalist or removed from the project since they were loaded. Samples observations from the local database (weighted toward recency using harmonic decay) and re-fetches them from the API. Observations not returned by the API are soft-deleted by setting `is_deleted = true` in `inaturalist_data.observations`.

Run periodically alongside the main pipeline to keep soft-delete state current.

## Before the first build

A full build (`pnpm run fetch-data` at the repository root, which runs Stelis) needs four
things that nothing installs for you:

- **DuckDB's `spatial` and `sqlite_scanner` extensions**, for the Python DuckDB in
  `.venv`. The pipeline never downloads them; without `spatial`, `places-validation`
  fails and blocks dbt and everything after it. Install them once with the command the
  image uses (the `INSTALL spatial` line in [`fly/Dockerfile`](../fly/Dockerfile)).
- **A notes store**, named by `NOTES_DB_PATH`. Unset, Stelis looks for
  `/opt/beeatlas-store/notes.db` and `notes-harvest` fails. An empty one will do: make it
  with the `alembic ... upgrade head` command in [`api/README.md`](../api/README.md) and
  export `NOTES_DB_PATH`.
- **Stelis's Racket packages, and the engine linked as the `stelis` collection.** The
  graph Stelis builds is this repo's [`stelis/beeatlas.rkt`](../stelis/beeatlas.rkt), which
  requires the engine as `stelis/model` and the rest, so the collection must name the same
  checkout `STELIS_DIR` does: `bash ~/dev/stelis/scripts/link-collection.sh` (add
  `--scope user` for a distro Racket). `scripts/fetch-data.sh` refuses to run when the two
  differ. Where the standing link belongs to another checkout (on Hostess it is the old
  nightly checkout's), run one build against yours with
  `~/dev/stelis/scripts/with-this-engine.sh pnpm run fetch-data`. `scripts/preflight.sh` in the Stelis checkout prints the `raco pkg install` line
  for any package that is missing.
- **The Ecdysis sign-in**, either in the gitignored `.dlt/secrets.toml` under
  `[sources.ecdysis]` or as the environment variables `SOURCES__ECDYSIS__USERNAME` and
  `SOURCES__ECDYSIS__PASSWORD`, which dlt reads the same way. The nightly on Hostess
  takes the variables from its `nightly.env`
  ([hostess-nightly.md](../docs/runbooks/hostess-nightly.md)).

With Node 26, which ships no corepack, install pnpm with npm under that Node, at the
version `package.json`'s `packageManager` names.

## Loading data

Install dependencies:

```bash
uv sync
```

The nightly runs every loader through Stelis. To run one by hand, in this order:

```bash
uv run python inaturalist_pipeline.py
uv run python projects_pipeline.py
uv run python ecdysis_pipeline.py
uv run python geographies_pipeline.py
```

The geography layers are loaded **out of band** — the nightly never reloads them
(the Stelis graph declares them producerless `'upstream`), so a host that needs a
new or refreshed layer must be told to load it. Two layers have targeted
subcommands, so bringing one up does not re-derive every other layer with it:

```bash
uv run python geographies_pipeline.py wilderness      # PAD-US (ADR 0012)
uv run python geographies_pipeline.py ecoregions_l4   # EPA Level IV (ADR 0035)
```

Run the `ecoregions_l4` one on a serving host **before** the first nightly that
carries the Level IV places: `places_load` degrades to zero ecoregion places when
the table is absent, so the failure is a quietly incomplete publish, not an error.

Optionally run anti-entropy to detect soft-deleted observations (defaults to sampling 200 observations):

```bash
uv run python anti_entropy_pipeline.py
uv run python anti_entropy_pipeline.py 500  # sample more observations
```

### Compacting the database

DuckDB never shrinks its file: each `CREATE OR REPLACE TABLE` leaves the old table's blocks free inside it. The nightly runs [compact_duckdb.py](compact_duckdb.py) after the data build, which rewrites the file when at least a quarter of it is free. Run it by hand the same way (`uv run python compact_duckdb.py`); a `DELETE` frees no blocks, so after one pass `--min-free 0`.

### Full reload

To drop all iNaturalist observation data and reload from scratch (e.g. after adding new fields):

```bash
uv run python inaturalist_pipeline.py --full-reload
```

The geographies pipeline always does a full reload. The projects pipeline skips already-loaded projects automatically.

## Performance

### Nightly pipeline timing

Each task's time and memory peak are in the build's own output and in Stelis's build
log (`/build-log.html` for the nightly). The nightly runs on Hostess; [ADR 0046](../docs/adr/0046-the-nightly-runs-on-hostess-and-the-machine-keeps-the-interactive-parts.md)
has the measurements that moved it there, against the Fly Machine. On an ordinary night
the data build takes two to three minutes on Hostess, and the whole run about six.

### Species page LCP (PERF-02)

The species page (`/species/`) has a Largest Contentful Paint budget of < 3000 ms on a mobile-throttled measurement. To re-run the measurement locally:

```bash
pnpm run measure-lcp
```

This builds the site, serves `_site` on `localhost:8080`, runs Lighthouse with `--form-factor=mobile --throttling.cpuSlowdownMultiplier=4`, parses the `largest-contentful-paint` audit, and exits non-zero if it exceeds 3000 ms.

The canary URL is pinned in `scripts/measure-lcp.sh` as `CANARY_PATH`. Re-derive it (after data shifts or per-species page work) via the DuckDB query recorded as a comment at the top of the script.

This check is intentionally NOT part of CI — Lighthouse on shared runners is ±15% noisy on mobile throttle and would burn trust. Run it before tagging a release.
