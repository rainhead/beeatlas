import csv
import hashlib
import io
import json
import os
import sys
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib import parse

import dlt
import duckdb
import pyarrow as pa
import requests
from bs4 import BeautifulSoup

from canonical_name import normalize_scientific_name

DB_PATH = os.environ.get('DB_PATH', str(Path(__file__).parent / 'beeatlas.duckdb'))

ECDYSIS_BASE = "https://ecdysis.org/collections/individual/index.php"
RATE_LIMIT_SECONDS = 1 / 20  # max 20 req/sec

# On-disk cache for the Ecdysis ZIP download. The server-side ZIP build takes
# ~2 minutes which dominates the pipeline runtime during dev iteration. The
# cache is keyed by dataset_id and expires by mtime. Default TTL is 6 hours so
# the nightly cron (24h interval) always sees fresh data, while same-day dev
# iteration reuses the cached ZIP. Set ECDYSIS_CACHE_TTL_SECONDS=0 to force a
# refetch on the next call.
ECDYSIS_CACHE_DIR = Path(os.environ.get(
    "ECDYSIS_CACHE_DIR",
    str(Path(__file__).parent / ".ecdysis_cache"),
))
ECDYSIS_CACHE_TTL_SECONDS = int(os.environ.get("ECDYSIS_CACHE_TTL_SECONDS", "21600"))


# Ecdysis/Symbiota now requires an authenticated session for the dataset-44 bulk
# download (anonymous publicsearch=1 POSTs return 401 {"error":"Unauthorized access"}).
# The login form has NO CSRF token (no pre-GET needed); the real credential form's
# submit control is `action=login` and its username field is `login` (verified live
# 2026-06-24 — see 163-RESEARCH.md Q1). Credentials live in data/.dlt/secrets.toml
# [sources.ecdysis] (gitignored) or in SOURCES__ECDYSIS__USERNAME/PASSWORD, as on
# Hostess (data/README.md), and are NEVER logged.
ECDYSIS_LOGIN_URL = "https://ecdysis.org/profile/index.php"
ECDYSIS_DOWNLOAD_URL = "https://ecdysis.org/collections/download/downloadhandler.php"
_ZIP_MAGIC = b"PK\x03\x04"  # ZIP local-file-header magic bytes

# --- Cheap source change-probe (skip the ~2-minute ZIP build when nothing moved) -
# The server-side ZIP build is the pipeline's dominant cost, and past the mtime TTL
# the loader used to pay it unconditionally (nightly always downloads). Ecdysis's v2
# occurrence API lets us instead ask two cheap, UNAUTHENTICATED questions about the
# SAME population the ZIP pulls — scoped by datasetID (dataset 44 is a subset of the
# WSUC collection, so datasetID — not collid — is the correct scope):
#
#   * total count           -> catches deletions / net membership changes
#   * modified-since count   -> catches adds + edits (omoccurrences.dateLastModified
#                               is bumped on every edit and is populated on 100% of
#                               dataset-44 records, so adds/edits of records OUTSIDE
#                               the baseline window are always caught)
#
# If NEITHER moved since the cached ZIP was pulled, reuse the cache — letting even the
# nightly skip an unchanged source. Two known blind spots remain, both rare and both
# healed by the next full pull (a third — a record inserted DURING the ~2-minute ZIP
# build — is closed by reading the baseline before the download rather than after):
#   - a re-edit of a record ALREADY inside the baseline `since` window: its
#     dateLastModified stays >= since, so the modified-since COUNT is unchanged (and
#     total is flat), so the probe skips. The window is only ~1 day wide, so this is
#     limited to same-day-hot records edited again before any other change trips it.
#   - a same-interval compensating replace (N deleted + N inserted, total flat) whose
#     inserts carry back-dated dateLastModified.
#
# API quirk (verified live 2026-07-23): dateLastModifiedMin WITHOUT a Max returns
# HTTP 500 (a loose whereRaw binding in OccurrenceController), so probe calls always
# pass a far-future Max, turning the bound into a plain "modified since" filter.
ECDYSIS_API_URL = "https://ecdysis.org/api/v2/occurrence"
_API_FAR_FUTURE = "2999-01-01"
# Set ECDYSIS_SKIP_PROBE=0 to disable the probe and keep the download-every-time-
# past-TTL behaviour.
ECDYSIS_SKIP_PROBE = os.environ.get("ECDYSIS_SKIP_PROBE", "1") != "0"


def _api_occurrence_count(**filters) -> int:
    """Return the v2 API's reported occurrence `count` for `filters` (e.g.
    datasetID=44, dateLastModifiedMin=..., dateLastModifiedMax=...).

    Cheap, unauthenticated GET — limit=1, we read only the total `count`. Raises on
    any transport/JSON error so a failed probe is treated as "unknown → must
    download", never as a silent green light to reuse a stale cache.
    """
    resp = requests.get(
        ECDYSIS_API_URL,
        params={"limit": 1, **filters},
        headers={"User-Agent": "beeatlas-data/1.0"},
        timeout=30,
    )
    resp.raise_for_status()
    return int(resp.json()["count"])


def _api_changed_since_count(dataset_id: int, since: str) -> int:
    """Count dataset-`dataset_id` occurrences modified since `since` (YYYY-MM-DD).

    Always pairs the min bound with a far-future Max: the v2 API's dateLastModifiedMin
    ALONE returns HTTP 500 (see the module note above), so the Max is mandatory, not
    cosmetic. Single home for that quirk-knowledge.
    """
    return _api_occurrence_count(
        datasetID=dataset_id,
        dateLastModifiedMin=since,
        dateLastModifiedMax=_API_FAR_FUTURE,
    )


def _probe_sidecar_path(dataset_id: int) -> Path:
    """Path to the per-dataset probe-baseline sidecar (JSON) beside the cached ZIP."""
    return ECDYSIS_CACHE_DIR / f"{dataset_id}.probe.json"


def _read_probe_baseline(dataset_id: int) -> dict | None:
    """Read the source's change-signals to serve as the baseline for a download that
    is ABOUT to start, so a later run can cheaply tell whether anything moved.

    Read BEFORE the download, not after: the server-side ZIP build takes ~2 minutes,
    and a record inserted during that window may or may not have made it into the
    ZIP. Reading the signals first makes such a record read as "changed" on the next
    run (it is past the baseline either way) — so the worst case is a redundant
    download, never a record the probe permanently hides.

    `since` is pulled back one day so day-boundary/timezone skew between us and the
    server can never push a concurrent edit below the min bound. We store the
    modified-since count AT DOWNLOAD TIME as a baseline (not zero): every record in
    that window is already captured in the fresh ZIP, so "changed" later means the
    count GREW past this baseline. Best-effort — a probe hiccup must not fail the
    download; it just means the next run can't skip.
    """
    try:
        since = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 86400))
        return {
            "dataset_id": dataset_id,
            "since": since,
            "total": _api_occurrence_count(datasetID=dataset_id),
            "baseline_changed": _api_changed_since_count(dataset_id, since),
        }
    except Exception as e:  # noqa: BLE001 — probe is advisory; never break the download
        print(f"  WARNING: could not read Ecdysis probe baseline ({e})")  # noqa: T201
        return None


def _write_probe_baseline(baseline: dict | None) -> None:
    """Persist a baseline read by `_read_probe_baseline`, iff the download it was read
    for actually succeeded. A None baseline (probe hiccup) writes nothing, leaving any
    older sidecar in place — a stale sidecar can only be MORE conservative, since its
    counts predate this download's.

    Catches broadly on purpose: this runs AFTER the fresh ZIP is already committed to
    cache, so anything raising here would turn a successful download into a hard
    failure. The baseline is advisory; the bytes are not.
    """
    if baseline is None:
        return
    try:
        _probe_sidecar_path(baseline["dataset_id"]).write_text(json.dumps(baseline))
    except Exception as e:  # noqa: BLE001 — advisory; never break a done download
        print(f"  WARNING: could not record Ecdysis probe baseline ({e})")  # noqa: T201


@dataclass(frozen=True)
class SourceReport:
    """What the probe concluded about the source this run.

    This is the payload of Stelis's boundary-receipt contract (stelis st-8bj): a
    'boundary loader that short-circuits an unchanged source never touches its outputs,
    so Stelis's output comparison can only ever say "identical" — it cannot say WHY.
    The receipt is the loader speaking for itself, so `--why`/`--explain` can report
    "source unchanged, 0 records since <date>" as a first-class build fact instead of
    the probe reusing a cache behind Stelis's back.

    Field names and JSON shape are the cross-repo contract — see
    stelis/src/cache.rkt (`source-report`) and stelis/src/boundary-report-test.rkt.
      unchanged: the source did not move; the loader skipped ingestion.
      records:   records new since `since`, or None when we didn't quantify it.
      since:     the watermark compared against (display only).
    """

    unchanged: bool
    records: int | None
    since: str | None

    def to_json(self) -> str:
        return json.dumps(
            {"unchanged": self.unchanged, "records": self.records, "since": self.since}
        )


def _probe_source(dataset_id: int) -> SourceReport | None:
    """Ask the source whether anything moved since the baseline recorded at the last
    download, so an unchanged source can reuse the cached ZIP.

    Returns None when the probe reaches no conclusion — no baseline, or the API didn't
    answer. Conservative by construction: None and a `unchanged=False` report both mean
    the caller downloads; only an explicit `unchanged=True` licenses a skip.
    """
    sidecar = _probe_sidecar_path(dataset_id)
    if not sidecar.exists():
        return None
    try:
        meta = json.loads(sidecar.read_text())
        since = meta["since"]
        if _api_occurrence_count(datasetID=dataset_id) != meta["total"]:
            # A deletion / net membership change. Don't pay the second query just to
            # quantify it — the receipt contract lets `records` be null when we didn't.
            return SourceReport(unchanged=False, records=None, since=since)
        changed = _api_changed_since_count(dataset_id, since)
        delta = changed - meta["baseline_changed"]
        # The DECISION turns on equality, not on growth: records deleted from inside
        # the window shrink the count, and a shrunken count is still a change. Only the
        # reported QUANTITY is clamped — "minus two records new" is nonsense to report.
        return SourceReport(unchanged=delta == 0, records=max(0, delta), since=since)
    except Exception as e:  # noqa: BLE001 — uncertainty ⇒ download
        print(f"  Ecdysis change-probe failed ({e}); will download")  # noqa: T201
        return None


def _write_boundary_receipt(report: SourceReport | None) -> None:
    """Hand `report` to Stelis via the STELIS_BOUNDARY_RECEIPT contract.

    Stelis sets that env var on every 'boundary run, clears any stale receipt first,
    and reads it back after a clean exit. Silence is a valid answer: no env var (not
    running under Stelis) or no report (the probe reached no conclusion) writes
    nothing, which Stelis reads as "the loader said nothing" rather than an error.
    Advisory — a write failure must never break the load.
    """
    path = os.environ.get("STELIS_BOUNDARY_RECEIPT")
    if not path or report is None:
        return
    try:
        Path(path).write_text(report.to_json())
    except Exception as e:  # noqa: BLE001 — telemetry; never break the load
        print(f"  WARNING: could not write Stelis boundary receipt ({e})")  # noqa: T201


def _get_credentials() -> tuple[str, str]:
    """Read (username, password) from data/.dlt/secrets.toml [sources.ecdysis].

    Bracket access (not .get) so a missing key fails loudly when creds aren't
    provisioned. Standalone module-level function so tests can monkeypatch this seam
    instead of touching dlt.secrets.
    """
    return (
        dlt.secrets["sources.ecdysis.username"],
        dlt.secrets["sources.ecdysis.password"],
    )


def _login_session(session: requests.Session, username: str, password: str) -> None:
    """Authenticate the Symbiota session in place by POSTing the real credential form.

    Credentials are passed in (resolved by the caller BEFORE the resilience try) so a
    missing/misprovisioned credential fails loudly instead of being swallowed by the
    cache-fallback. The password is NEVER interpolated into any log/print/exception
    (V7). The download response guard — not this login response — is the authoritative
    success signal (163-RESEARCH.md Q2), so the login HTML is not parsed for a marker.
    """
    session.post(
        ECDYSIS_LOGIN_URL,
        data={
            "login": username,
            "password": password,
            "action": "login",
            "remember": "0",
        },
        headers={"User-Agent": "curl/8.7.1"},
        timeout=120,
    )


def _assert_zip_response(response: requests.Response) -> None:
    """Raise loudly unless `response` is a real ZIP, so a JSON/401 error body is never
    cached as a corrupt ZIP. Never includes credentials in the message."""
    response.raise_for_status()
    content_type = response.headers.get("Content-Type", "")
    if "application/json" in content_type or "text/html" in content_type:
        raise RuntimeError(
            f"Ecdysis download returned {content_type!r}, not a ZIP: "
            f"{response.content[:200]!r}"
        )
    if not response.content.startswith(_ZIP_MAGIC):
        raise RuntimeError(
            "Ecdysis download body is not a ZIP (missing PK\\x03\\x04 magic): "
            f"{response.content[:200]!r}"
        )


def _is_valid_cached_zip(path: Path) -> bool:
    """True iff `path` exists, is non-empty, and opens as a ZIP with no corrupt members."""
    if not path.exists() or path.stat().st_size == 0:
        return False
    try:
        with zipfile.ZipFile(path) as zf:
            return zf.testzip() is None
    except zipfile.BadZipFile:
        return False


def _download_zip(dataset_id: int) -> bytes:
    cache_path = ECDYSIS_CACHE_DIR / f"{dataset_id}.zip"
    if ECDYSIS_CACHE_TTL_SECONDS > 0 and cache_path.exists():
        age = time.time() - cache_path.stat().st_mtime
        if age < ECDYSIS_CACHE_TTL_SECONDS:
            print(  # noqa: T201
                f"  Using cached Ecdysis ZIP ({cache_path.stat().st_size / 1024**2:.1f} MB, "
                f"age {age/60:.0f}min, TTL {ECDYSIS_CACHE_TTL_SECONDS/60:.0f}min)"
            )
            return cache_path.read_bytes()

    # Past the TTL window (e.g. the nightly): rather than unconditionally paying the
    # ~2-minute server-side ZIP build, ask the source whether anything actually moved.
    # Probe only when there is a cache worth reusing — with no valid cached ZIP we
    # download regardless, so the API calls would be pure waste.
    report = (
        _probe_source(dataset_id)
        if ECDYSIS_SKIP_PROBE and _is_valid_cached_zip(cache_path)
        else None
    )
    if report is not None and report.unchanged:
        print(  # noqa: T201
            "  Ecdysis source unchanged since last pull (change-probe); reusing cached ZIP"
        )
        _write_boundary_receipt(report)
        return cache_path.read_bytes()

    params = {
        "schema": "symbiota",
        "identifications": "1",
        "images": "0",
        "identifiers": "1",
        "format": "tab",
        "cset": "utf-8",
        "zip": "1",
        "publicsearch": "1",
        "taxonFilterCode": 0,
        "sourcepage": "specimen",
        "searchvar": parse.urlencode({
            "usethes": "1",
            "taxontype": "4",
            "association-type": "none",
            "comingFrom": "newsearch",
            "datasetid": str(dataset_id),
        }),
        "submitaction": "",
    }
    # Resolve credentials BEFORE the resilience try (WR-01): a missing or
    # misprovisioned credential must fail loudly per _get_credentials' contract,
    # not be silently masked by the cache-fallback when a (possibly stale) cache
    # exists. This is the exact silent-staleness trap D-3 is meant to avoid.
    username, password = _get_credentials()
    # Read the change-signals BEFORE paying for the ZIP (see _read_probe_baseline):
    # they describe the source as of the moment this download started. Skipped
    # entirely when the probe is disabled, so ECDYSIS_SKIP_PROBE=0 is a true revert
    # to the old download-every-time behaviour — no v2-API traffic at all, which is
    # the point of the switch if the API itself is what is misbehaving.
    baseline = _read_probe_baseline(dataset_id) if ECDYSIS_SKIP_PROBE else None
    try:
        session = requests.Session()
        _login_session(session, username, password)
        response = session.post(
            ECDYSIS_DOWNLOAD_URL,
            data=parse.urlencode(params),
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "curl/8.7.1",
            },
            timeout=120,
        )
        _assert_zip_response(response)
    except Exception as e:  # login / download / guard / network failure
        # Degrade gracefully: reuse a valid cached ZIP rather than zeroing out
        # the nightly. The exception `e` carries no credentials (login/guard never
        # interpolate the password), so it is safe to print.
        if _is_valid_cached_zip(cache_path):
            print(  # noqa: T201
                f"  WARNING: Ecdysis download failed ({e}); reusing cached ZIP "
                f"at {cache_path}"
            )
            return cache_path.read_bytes()
        raise  # no usable cache → hard-fail loudly

    # Atomic write so a kill mid-download can't leave a half-written cache file.
    ECDYSIS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = cache_path.with_suffix(".zip.tmp")
    tmp_path.write_bytes(response.content)
    tmp_path.replace(cache_path)
    # Commit the pre-download signals now that the pull succeeded, so the next run can
    # skip if the source stays put. Advisory: failure here never affects the bytes.
    _write_probe_baseline(baseline)
    # Tell Stelis the source moved (or stay silent if the probe couldn't tell), so a
    # real re-ingest is distinguishable from a loader that never probed at all.
    _write_boundary_receipt(report)
    return response.content


def _tab_file_delimiter(header_line: str) -> str:
    """The delimiter of a file in the archive, read off its header line.

    The archive's meta.xml declares every file tab-delimited, but Ecdysis writes
    identifications.tab with commas, so the declaration cannot be trusted. The header
    can: it is a row of Darwin Core term names, which contain neither a tab nor a
    comma. This replaced csv.Sniffer, a heuristic over the first 4 KB that CPython
    3.14.9 stopped resolving on occurrences.tab (beeatlas-3je9's offline gate), and
    that turned off doubled-quote escaping on identifications.tab, so a remark
    holding ""quoted"" text kept a stray quote.
    """
    return "\t" if "\t" in header_line else ","


def _iter_tab_file(zf: zipfile.ZipFile, filename: str):
    """Yield rows from a file in the ZIP: quoted with ", quotes doubled inside a
    field (meta.xml's fieldsEnclosedBy, and the csv module's default)."""
    with zf.open(filename) as f:
        header_line = f.readline().decode("utf-8")
    delimiter = _tab_file_delimiter(header_line)
    with zf.open(filename) as f:
        reader = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8"), delimiter=delimiter)
        yield from reader


@dlt.source(name="ecdysis")
def ecdysis_source(zip_bytes: bytes):
    """Occurrences and identifications from an Ecdysis (Symbiota) dataset's ZIP.

    Args:
        zip_bytes: the archive, as _download_zip returns it.

    Example:
        pipeline.run(ecdysis_source(_download_zip(44)))
    """

    @dlt.resource(name="occurrences", primary_key="id", write_disposition="replace")
    def occurrences():
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            yield from _iter_tab_file(zf, "occurrences.tab")

    @dlt.resource(name="identifications", primary_key="recordID", write_disposition="replace")
    def identifications():
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            yield from _iter_tab_file(zf, "identifications.tab")

    return occurrences(), identifications()


# --- Skipping a load the tables already hold (ADR 0023 amendment) ---------------
# The change-probe spares the ZIP build, but the dlt load that follows it still ran
# every night, to replace both tables with the rows they already held. So the loader
# records what it last loaded, and loads again only when that differs: the archive's
# bytes, or the code that turns them into rows. The record is a table beside the two
# it describes, so it travels with them when the DuckDB is restored from a backup or
# replaced, and can never describe some other copy.
LOADED_ARCHIVE_TABLE = "ecdysis_data.loaded_archive"
ECDYSIS_TABLES = ("ecdysis_data.occurrences", "ecdysis_data.identifications")


def _loader_fingerprint() -> str:
    """What decides the rows a given archive becomes: this file, dlt and Python.

    This file holds the parsing rules (_iter_tab_file's quoting and delimiter); dlt
    normalizes the column names and types; Python's csv module did once change how
    an archive parsed (3.14.9, beeatlas-3je9). A change to any of them reloads once,
    including a change that turns out not to matter, which is the safe direction.
    """
    h = hashlib.sha256()
    h.update(Path(__file__).read_bytes())
    h.update(f"\0dlt {dlt.__version__}\0python {sys.version}".encode())
    return h.hexdigest()


def _archive_already_loaded(con: duckdb.DuckDBPyConnection, archive_sha256: str,
                            loader: str) -> bool:
    """True iff both tables exist and were last loaded from this archive by this loader."""
    present = con.execute(
        "SELECT count(*) FROM information_schema.tables "
        "WHERE table_schema = 'ecdysis_data' "
        "AND table_name IN ('occurrences', 'identifications', 'loaded_archive')"
    ).fetchone()[0]
    if present != 3:
        return False
    row = con.execute(
        f"SELECT archive_sha256, loader FROM {LOADED_ARCHIVE_TABLE}"
    ).fetchall()
    return row == [(archive_sha256, loader)]


def _forget_loaded_archive(con: duckdb.DuckDBPyConnection) -> None:
    """Drop the record before a load, so a load that fails part way, having replaced
    one table but not the other, can never be taken for a complete one."""
    con.execute(f"DROP TABLE IF EXISTS {LOADED_ARCHIVE_TABLE}")


def _record_loaded_archive(con: duckdb.DuckDBPyConnection, archive_sha256: str,
                           loader: str) -> None:
    con.execute(
        f"CREATE OR REPLACE TABLE {LOADED_ARCHIVE_TABLE} "
        "(archive_sha256 VARCHAR, loader VARCHAR, loaded_at TIMESTAMPTZ)"
    )
    con.execute(
        f"INSERT INTO {LOADED_ARCHIVE_TABLE} VALUES (?, ?, now())",
        [archive_sha256, loader],
    )


def _materialize_canonical_name(con: duckdb.DuckDBPyConnection, table: str) -> None:
    """Set canonical_name on an ecdysis_data table from its scientific_name.

    normalize_scientific_name is called once per DISTINCT scientific_name (a few
    thousand), then mapped back with one UPDATE. A row whose scientific_name is
    NULL or empty keeps a NULL canonical_name. The result depends only on
    scientific_name, so running it again on rows it already set changes nothing.
    """
    con.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS canonical_name VARCHAR")
    rows = con.execute(f"""
        SELECT DISTINCT scientific_name FROM {table}
        WHERE scientific_name IS NOT NULL AND scientific_name != ''
    """).fetchall()
    mapping = [(normalize_scientific_name(r[0]), r[0]) for r in rows]
    if mapping:
        canon_col, sci_col = zip(*mapping)
        arrow_tbl = pa.table({
            "canonical_name": pa.array(canon_col, type=pa.string()),
            "scientific_name": pa.array(sci_col, type=pa.string()),
        })
        try:
            con.register("_canon_map", arrow_tbl)
            con.execute(
                f"UPDATE {table} AS o "
                "SET canonical_name = m.canonical_name "
                "FROM _canon_map AS m "
                "WHERE o.scientific_name = m.scientific_name"
            )
        finally:
            con.unregister("_canon_map")
    updated = con.execute(
        f"SELECT count(*) FROM {table} WHERE canonical_name IS NOT NULL"
    ).fetchone()[0]
    print(f"  {table} canonical_name: {updated} rows set")  # noqa: T201


def materialize_canonical_names(con: duckdb.DuckDBPyConnection) -> None:
    """canonical_name on both tables: the join key that int_synonyms, the taxon-id
    bridge and the checklist key on, so that 'Lasioglossum (Dialictus)' and an
    authority-bearing name land on the shared vocabulary (beeatlas-fc4).

    The loader's own column, set on every run, whether or not it loaded: a skipped
    load must still pick up a change to canonical_name.py. It used to be written by
    the checklist task, into this task's output, after the load had dropped it.
    """
    for table in ECDYSIS_TABLES:
        _materialize_canonical_name(con, table)


def _extract_inat_id(html: str | None) -> int | None:
    """Extract iNaturalist observation ID from Ecdysis specimen page HTML."""
    if not html:
        return None
    anchor = BeautifulSoup(html, "html.parser").select_one(
        '#association-div a[target="_blank"]'
    )
    if anchor:
        try:
            return int(anchor["href"].split("/")[-1])
        except (ValueError, IndexError, KeyError):
            pass
    return None


@dlt.source(name="ecdysis_links")
def ecdysis_links_source(
    db_path: str = dlt.config.value,
    html_cache_dir: str = dlt.config.value,
):
    """Scrape Ecdysis occurrence pages to extract iNaturalist observation links.

    Reads occurrences from ecdysis_data.occurrences in the destination DB,
    skips any occurrenceIDs already in occurrence_links, fetches/parses the
    rest (using an HTML disk cache), and yields {occurrenceID, host_observation_id}.
    A specimen whose page could not be fetched yields nothing, so the next run tries
    it again.

    Args:
        db_path: Path to beeatlas.duckdb.
                 Auto-loaded from config.toml [sources.ecdysis_links] db_path.
        html_cache_dir: Directory for caching raw HTML pages.
                        Auto-loaded from config.toml [sources.ecdysis_links] html_cache_dir.

    Example:
        pipeline.run(ecdysis_links_source())
    """
    @dlt.resource(name="occurrence_links", primary_key="occurrence_id", write_disposition="merge")
    def occurrence_links():
        cache_dir = Path(html_cache_dir)
        cache_dir.mkdir(parents=True, exist_ok=True)

        # Read occurrences and already-processed IDs upfront, then close connection
        # before dlt opens it for writing.
        con = duckdb.connect(db_path, read_only=True)
        all_occurrences = con.execute(
            "SELECT id, occurrence_id FROM ecdysis_data.occurrences"
        ).fetchall()
        try:
            already_done = {
                row[0] for row in con.execute(
                    "SELECT occurrence_id FROM ecdysis_data.occurrence_links"
                ).fetchall()
            }
        except Exception:
            already_done = set()
        con.close()

        to_process = [(eid, oid) for eid, oid in all_occurrences if oid not in already_done]
        print(f"[ecdysis_links] {len(to_process)} to process, {len(already_done)} already done")  # noqa: T201

        last_fetch_time = time.monotonic()
        for ecdysis_id, occurrence_id in to_process:
            cache_path = cache_dir / f"{ecdysis_id}.html"

            if cache_path.exists():
                html = cache_path.read_text(encoding="utf-8")
            else:
                elapsed = time.monotonic() - last_fetch_time
                if elapsed < RATE_LIMIT_SECONDS:
                    time.sleep(RATE_LIMIT_SECONDS - elapsed)
                try:
                    response = requests.get(
                        f"{ECDYSIS_BASE}?occid={int(ecdysis_id)}&clid=0",
                        headers={"User-Agent": "Mozilla/5.0 (compatible; beeatlas-data/1.0)"},
                        timeout=10,
                    )
                    response.raise_for_status()
                    html = response.text
                    cache_path.write_text(html, encoding="utf-8")
                except requests.RequestException as exc:
                    # Record nothing: a row with no link would count as done, and no
                    # later run would read this page again (beeatlas-ep4e).
                    print(f"[ecdysis_links] {ecdysis_id}: {type(exc).__name__}; "  # noqa: T201
                          "trying again next run")
                    continue
                finally:
                    last_fetch_time = time.monotonic()

            obs_id = _extract_inat_id(html)

            yield {"occurrence_id": occurrence_id, "host_observation_id": obs_id}

    return occurrence_links()


def load_ecdysis(dataset_id: int | None = None) -> None:
    if dataset_id is None:
        dataset_id = dlt.config["sources.ecdysis.dataset_id"]
    zip_bytes = _download_zip(dataset_id)
    archive_sha256 = hashlib.sha256(zip_bytes).hexdigest()
    loader = _loader_fingerprint()

    with duckdb.connect(DB_PATH) as con:
        con.execute("CREATE SCHEMA IF NOT EXISTS ecdysis_data")
        skip = _archive_already_loaded(con, archive_sha256, loader)
        if not skip:
            _forget_loaded_archive(con)

    if skip:
        print(  # noqa: T201
            f"  ecdysis_data already holds this archive (sha256 {archive_sha256[:12]}); "
            "not reloading"
        )
    else:
        pipeline = dlt.pipeline(
            pipeline_name="ecdysis",
            destination=dlt.destinations.duckdb(DB_PATH),
            dataset_name="ecdysis_data",
        )
        # Parquet, here and in every dlt loader: by default dlt writes the rows as SQL
        # INSERT ... VALUES statements, and DuckDB 2.0 takes about 9 GB to parse this
        # archive's (0.5 GB as Parquet, with identical tables; beeatlas-7n6n).
        load_info = pipeline.run(ecdysis_source(zip_bytes), loader_file_format="parquet")
        load_info.raise_on_failed_jobs()
        print(load_info)  # noqa: T201

    with duckdb.connect(DB_PATH) as con:
        materialize_canonical_names(con)
        if not skip:
            _record_loaded_archive(con, archive_sha256, loader)


def load_links() -> None:
    pipeline = dlt.pipeline(
        pipeline_name="ecdysis",
        destination=dlt.destinations.duckdb(DB_PATH),
        dataset_name="ecdysis_data",
    )
    load_info = pipeline.run(
        ecdysis_links_source(db_path=DB_PATH), loader_file_format="parquet"
    )
    print(load_info)  # noqa: T201


if __name__ == "__main__":
    load_ecdysis()
    load_links()
