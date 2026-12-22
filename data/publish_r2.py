"""Publish a built _site to the R2 bucket Cloudflare serves (ADR 0051, Stage 2).

The bucket answers at beeatlas.net with no code running per request, so everything
Caddy decided per request is decided here, once, and stored on each object: its
Content-Type, its Cache-Control and, for the hashed data files, Content-Encoding: br
over the Brotli bytes the build already made (ADR 0024). This module keeps the
guarantees data/merge-swap.sh kept on disk:

ORDER. Five phases, each finished before the next starts: hashed files (assets/ and
data/<name>-<hash12>.<ext>), then every other file at a stable URL, then index.html,
then data/manifest.json, then sw.js. Anything a page or the manifest names is in place
before the page or the manifest, and sw.js, which lists /index.html by revision, goes
last, so a client that updates its service worker never pairs it with the old shell.

ITS OWN LISTS, NEVER THE BUCKET'S. Before uploading, a publish writes the list of
every file in its build to .publish/<time>.json, marked incomplete, and marks it
complete once every upload is done. .publish/ belongs to this module: a list it did
not write counts as unreadable. Deletions come only from those lists, after the new
list is marked complete. The bucket is never listed to find files to delete, so the
basemap archives under basemap/tiles/, which no build contains, cannot be deleted by a
publish of the site; and whatever a list says, nothing there is deleted.
  - A stable file that a kept list names and this build does not is deleted. Every
    kept list counts, so a deletion that failed is tried again.
  - A list is replaced when a later publish completes. Its hashed files are kept until
    30 days after that, then deleted unless a list still live names them, and the list
    goes with them. So after a month with no publish, the build that was live until now
    keeps its files for 30 days more.
  - If any list cannot be read, every file is uploaded, nothing is deleted, and the
    publish exits non-zero.
  - A clock that reads earlier than the newest list stops the publish.

SKIPPING. A file whose stored bytes (by MD5) and headers match the last complete
publish's list is not uploaded again, unless a later publish that did not complete
listed it differently: that publish may have uploaded its own version before it
stopped. --verify reads every object's headers instead and uploads any that are
missing or differ, which catches an object changed or lost outside a publish
(beeatlas-sg7j); R2's ETag for a single PUT is the MD5 of the stored bytes.

ONE PUBLISH AT A TIME. The caller holds publish.lock (data/nightly.sh takes it for the
whole run), and this module refuses to run when nobody holds it, rather than taking it
itself, which would wait forever on the caller's own lock.

THE LISTS ARE SERVED. A custom domain serves every key in the bucket, so
/.publish/*.json is readable by anyone. It names only files that are public anyway.

    python publish_r2.py upload --site ../_site --lock /data/var/publish.lock [--verify]
    python publish_r2.py upload --site ../_site --dry-run

    python publish_r2.py put-page build-log.html PATH

put-page stores one page outside any build: Stelis's build log, which the nightly writes
after it has published. No list names it, so no publish deletes it.

The bucket comes from R2_ACCOUNT_ID and R2_BUCKET. The key comes from R2_ACCESS_KEY_ID and
R2_SECRET_ACCESS_KEY, or else from the files access-key-id and secret-access-key in
R2_CREDENTIALS_DIR, which is how the nightly gets it (infra/hostess/nightly.sh). A dry
run without them only prints the plan.
"""

from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

RECORDS_PREFIX = ".publish/"
KEEP = timedelta(days=30)
WORKERS = 16

IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "max-age=0"
NO_CACHE = "no-cache"

# What Caddy sent for each extension (fly/Caddyfile and /etc/mime.types), so that
# moving to R2 changes no Content-Type. A file of any other type fails the publish:
# a new type is a decision, not a guess.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".geojson": "application/json",
    ".webmanifest": "application/manifest+json",
    ".map": "application/json",
    ".svg": "image/svg+xml",
    ".xml": "application/xml",
    ".png": "image/png",
    ".ico": "image/vnd.microsoft.icon",
    ".txt": "text/plain; charset=utf-8",
    ".wasm": "application/wasm",
    ".db": "application/octet-stream",
    ".pbf": "application/octet-stream",
    ".pmtiles": "application/octet-stream",
}

# data/<basename>-<12 hex>.<ext>: exactly what scripts/postbuild-data.mjs writes.
HASHED_DATA = re.compile(r"^data/[^/]+-[0-9a-f]{12}\.[A-Za-z0-9]+$")
SIBLING = re.compile(r"^data/[^/]+-[0-9a-f]{12}\.[A-Za-z0-9]+\.(br|gz)$")
STABLE_DATA_DIRS = ("data/feeds/", "data/species-maps/", "data/place-maps/")
# Never uploaded: the redirect map is an input to redirects, not a page.
NOT_PUBLISHED = {"species-redirects.map"}
# Written by data/publish-basemap.sh alone. A build that held anything here would
# put it in a list, and a later list without it would delete an archive.
BASEMAP_TILES = "basemap/tiles/"

WRITER = "publish_r2"
# Keys no site publish deletes, whatever a list says.
PROTECTED = (BASEMAP_TILES, RECORDS_PREFIX)

PHASES = ("hashed", "stable", "index.html", "data/manifest.json", "sw.js")


class PublishError(Exception):
    """A publish that must not go ahead, or did not finish, with the reason."""


@dataclass(frozen=True)
class Entry:
    """One object the publish stores: its key, the file whose bytes it holds, and
    the headers stored with it."""

    key: str
    source: Path
    content_type: str
    cache_control: str
    content_encoding: str | None
    md5: str
    hashed: bool

    @property
    def phase(self) -> int:
        if self.hashed:
            return 0
        if self.key in PHASES[2:]:
            return PHASES.index(self.key)
        return 1

    def listed(self) -> dict:
        """The entry as a publish list records it."""
        return {
            "md5": self.md5,
            "type": self.content_type,
            "cache": self.cache_control,
            "encoding": self.content_encoding,
            "hashed": self.hashed,
        }


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def plan_site(site: Path) -> list[Entry]:
    """Every object a publish of SITE stores, or PublishError naming what cannot be
    published as it stands."""
    site = site.resolve()  # in the nightly image, /app/_site is a link to /data/site
    if not (site / "index.html").is_file():
        raise PublishError(f"{site} has no index.html; is it a built _site?")
    entries: list[Entry] = []
    problems: list[str] = []
    for path in sorted(p for p in site.rglob("*") if p.is_file() or p.is_symlink()):
        key = path.relative_to(site).as_posix()
        if key in NOT_PUBLISHED or SIBLING.match(key):
            continue
        if path.is_symlink():
            problems.append(f"{key}: a symbolic link")
            continue
        if key.startswith(BASEMAP_TILES):
            problems.append(f"{key}: basemap/tiles/ belongs to publish-basemap.sh")
            continue
        if key.startswith(RECORDS_PREFIX):
            problems.append(f"{key}: {RECORDS_PREFIX} holds the publish lists")
            continue
        content_type = CONTENT_TYPES.get(path.suffix)
        if content_type is None:
            problems.append(f"{key}: no Content-Type for {path.suffix or 'a file with no extension'}")
            continue
        top_level_data = key.startswith("data/") and key.count("/") == 1
        hashed = key.startswith("assets/") or bool(HASHED_DATA.match(key))
        if top_level_data and not hashed and key != "data/manifest.json":
            problems.append(f"{key}: top-level data file not named by a content hash")
            continue
        if key.startswith("data/") and not top_level_data and not key.startswith(STABLE_DATA_DIRS):
            problems.append(f"{key}: under an unexpected data/ folder")
            continue
        source, encoding = path, None
        if HASHED_DATA.match(key):
            brotli = path.with_name(path.name + ".br")
            if brotli.is_symlink() or not brotli.is_file():
                problems.append(f"{key}: no .br sibling (scripts/postbuild-data.mjs writes one)")
                continue
            source, encoding = brotli, "br"
        if hashed:
            cache = IMMUTABLE
        elif key == "data/manifest.json":
            cache = NO_CACHE
        else:
            cache = REVALIDATE
        entries.append(Entry(key, source, content_type, cache, encoding, _md5(source), hashed))
    if problems:
        raise PublishError("cannot publish:\n  " + "\n  ".join(problems))
    keys = {e.key for e in entries}
    for required in ("index.html", "data/manifest.json", "sw.js"):
        if required not in keys:
            raise PublishError(f"{site} has no {required}")
    return entries


class Bucket(Protocol):
    def put(self, entry: Entry) -> None: ...
    def put_json(self, key: str, value: dict) -> None: ...
    def get_json(self, key: str) -> dict: ...
    def head(self, key: str) -> dict | None: ...
    def list_keys(self, prefix: str) -> list[str]: ...
    def delete(self, keys: list[str]) -> None: ...


def _credentials(environ=os.environ) -> tuple[str, str]:
    """The key's ID and secret, from the environment or from R2_CREDENTIALS_DIR. Never
    printed: errors name the variable or file, not its value."""
    if environ.get("R2_ACCESS_KEY_ID") and environ.get("R2_SECRET_ACCESS_KEY"):
        return environ["R2_ACCESS_KEY_ID"], environ["R2_SECRET_ACCESS_KEY"]
    folder = environ.get("R2_CREDENTIALS_DIR")
    if not folder:
        raise PublishError("no R2 key: set R2_ACCESS_KEY_ID and R2_SECRET_ACCESS_KEY, or R2_CREDENTIALS_DIR")
    values = []
    for name in ("access-key-id", "secret-access-key"):
        try:
            value = (Path(folder) / name).read_text().strip()
        except OSError as e:
            raise PublishError(f"cannot read {folder}/{name}: {e.strerror}") from None
        if not value:
            raise PublishError(f"{folder}/{name} is empty")
        values.append(value)
    return values[0], values[1]


def have_credentials(environ=os.environ) -> bool:
    try:
        _credentials(environ)
    except PublishError:
        return False
    return bool(environ.get("R2_ACCOUNT_ID") and environ.get("R2_BUCKET"))


class R2Bucket:
    """The bucket, through R2's S3-compatible API."""

    def __init__(self, environ=os.environ):
        import boto3
        from botocore.config import Config

        missing = [name for name in ("R2_ACCOUNT_ID", "R2_BUCKET") if not environ.get(name)]
        if missing:
            raise PublishError("not set: " + ", ".join(missing))
        key_id, secret = _credentials(environ)
        self.name = environ["R2_BUCKET"]
        self.s3 = boto3.client(
            "s3",
            endpoint_url=f"https://{environ['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
            region_name="auto",
            aws_access_key_id=key_id,
            aws_secret_access_key=secret,
            # boto3 adds checksum headers by default since 1.36; send only what R2
            # needs, and rely on Content-MD5, which R2 checks, for integrity.
            config=Config(
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
                max_pool_connections=WORKERS,
                retries={"max_attempts": 5, "mode": "standard"},
            ),
        )

    def put(self, entry: Entry) -> None:
        body = entry.source.read_bytes()
        digest = hashlib.md5(body)
        if digest.hexdigest() != entry.md5:
            raise PublishError(f"{entry.source} changed while publishing")
        extra = {"ContentEncoding": entry.content_encoding} if entry.content_encoding else {}
        self.s3.put_object(
            Bucket=self.name,
            Key=entry.key,
            Body=body,
            ContentMD5=base64.b64encode(digest.digest()).decode(),
            ContentType=entry.content_type,
            CacheControl=entry.cache_control,
            **extra,
        )

    def put_json(self, key: str, value: dict) -> None:
        self.s3.put_object(
            Bucket=self.name,
            Key=key,
            Body=json.dumps(value, sort_keys=True).encode(),
            ContentType="application/json",
            CacheControl=NO_CACHE,
        )

    def get_json(self, key: str) -> dict:
        return json.loads(self.s3.get_object(Bucket=self.name, Key=key)["Body"].read())

    def head(self, key: str) -> dict | None:
        from botocore.exceptions import ClientError

        try:
            r = self.s3.head_object(Bucket=self.name, Key=key)
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return None
            raise
        return {
            "md5": r.get("ETag", "").strip('"'),
            "type": r.get("ContentType"),
            "cache": r.get("CacheControl"),
            "encoding": r.get("ContentEncoding"),
        }

    def list_keys(self, prefix: str) -> list[str]:
        keys = []
        for page in self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.name, Prefix=prefix):
            keys += [o["Key"] for o in page.get("Contents", [])]
        return keys

    def delete(self, keys: list[str]) -> None:
        for i in range(0, len(keys), 1000):
            batch = keys[i : i + 1000]
            r = self.s3.delete_objects(
                Bucket=self.name, Delete={"Objects": [{"Key": k} for k in batch], "Quiet": True}
            )
            if r.get("Errors"):
                raise PublishError(f"delete failed: {r['Errors'][:5]}")


def require_lock(path: Path) -> None:
    """PublishError unless some process holds an exclusive flock on PATH. Proves the
    lock is held, not that the caller holds it: the caller's own discipline does that."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except FileNotFoundError:
        raise PublishError(f"{path} does not exist; the caller must create it and hold it") from None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
    raise PublishError(f"nobody holds {path}; the caller must take it before publishing")


@dataclass
class Record:
    key: str
    published_at: datetime
    complete: bool
    completed_at: datetime | None
    files: dict[str, dict]


def _when(value) -> datetime:
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError(f"{value!r} has no time zone")
    return moment


def _read_record(bucket: Bucket, key: str) -> Record:
    """One publish list, checked field by field: any list this module would not have
    written raises, so that it counts as unreadable and stops every deletion."""
    value = bucket.get_json(key)
    if not isinstance(value, dict) or value.get("writer") != WRITER:
        raise PublishError(f"{key} was not written by {WRITER}")
    try:
        complete = value["complete"]
        if not isinstance(complete, bool):
            raise ValueError("complete is not true or false")
        files = value["files"]
        if not isinstance(files, dict):
            raise ValueError("files is not an object")
        for name, f in files.items():
            if not (isinstance(f, dict) and isinstance(f.get("md5"), str) and isinstance(f.get("hashed"), bool)):
                raise ValueError(f"the entry for {name!r} lacks md5 or hashed")
        record = Record(
            key,
            _when(value["published_at"]),
            complete,
            _when(value["completed_at"]) if complete else None,
            files,
        )
    except (KeyError, TypeError, ValueError) as e:
        raise PublishError(f"{key} is malformed: {e}") from None
    protected = [k for k in files if k.startswith(PROTECTED)]
    if protected:
        raise PublishError(f"{key} names files no site publish owns: {protected[:3]}")
    return record


def read_records(bucket: Bucket) -> list[Record]:
    """Every publish list in the bucket, oldest first. Raises on any that cannot be
    read, or was not written by this module, so that nothing is deleted on a partial
    or foreign view."""
    keys = [k for k in bucket.list_keys(RECORDS_PREFIX) if k.endswith(".json")]
    with ThreadPoolExecutor(WORKERS) as pool:
        records = list(pool.map(lambda k: _read_record(bucket, k), keys))
    return sorted(records, key=lambda r: (r.published_at, r.key))


def _headers(listed: dict) -> dict:
    return {k: v for k, v in listed.items() if k != "hashed"}


def _differs(entry: Entry, stored: dict | None) -> bool:
    return stored is None or _headers(stored) != _headers(entry.listed())


def _known(records: list[Record]) -> dict[str, dict]:
    """What the bucket holds, as far as the lists can tell: the last complete list,
    less every file a later, interrupted publish listed differently, because it may
    have uploaded its own version before it stopped."""
    last = max((i for i, r in enumerate(records) if r.complete), default=None)
    if last is None:
        return {}
    known = dict(records[last].files)
    for r in records[last + 1 :]:
        for k, f in r.files.items():
            if k in known and _headers(known[k]) != _headers(f):
                del known[k]
    return known


def _deletions(
    entries: list[Entry], records: list[Record], now: datetime
) -> tuple[list[str], list[str], list[str]]:
    """(stable files, hashed files, publish lists) to delete once this publish is
    complete.

    A list stops being live when a complete publish replaces it: when the next
    complete list after it finished uploading, or now, for this publish. Its hashed files are kept until 30 days after
    that, so a reader holding a page from it, or from the publish before a long gap,
    still finds them. Stable files are taken from every list still kept, so a
    deletion that failed is tried again by the next publish."""
    if not records:
        return [], [], []
    current = {e.key for e in entries}
    cutoff = now - KEEP
    replaced_at = {}
    for i, r in enumerate(records):
        later = [s.completed_at for s in records[i + 1 :] if s.complete]
        replaced_at[r.key] = later[0] if later else now
    stale_stable = sorted({k for r in records for k, f in r.files.items() if not f["hashed"]} - current)
    live = [r for r in records if replaced_at[r.key] >= cutoff]
    old = [r for r in records if replaced_at[r.key] < cutoff]
    keep = current | {k for r in live for k, f in r.files.items() if f["hashed"]}
    prune = sorted({k for r in old for k, f in r.files.items() if f["hashed"]} - keep)
    return stale_stable, prune, [r.key for r in old]


def _put_all(bucket: Bucket, entries: list[Entry]) -> None:
    """Upload ENTRIES concurrently; on the first failure, start no more and raise."""
    pool = ThreadPoolExecutor(WORKERS)
    try:
        for future in as_completed([pool.submit(bucket.put, e) for e in entries]):
            future.result()
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def publish(
    site: Path,
    bucket: Bucket | None,
    *,
    now: datetime | None = None,
    clock=None,
    verify: bool = False,
    dry_run: bool = False,
    out=sys.stdout,
) -> bool:
    """Publish SITE to BUCKET. A dry run with no bucket prints only the plan. False
    when the publish lists could not be read: every file was uploaded, but nothing
    was deleted, and an operator needs to look."""
    # NOW (tests) fixes the time; CLOCK (tests) supplies it at each reading.
    if clock is None:
        clock = (lambda: now) if now else (lambda: datetime.now(UTC))
    now = clock()
    entries = plan_site(site)
    by_phase = [[e for e in entries if e.phase == i] for i in range(len(PHASES))]
    total = sum(e.source.stat().st_size for e in entries)
    print(f"publish_r2: {len(entries)} files, {total / 1e6:.1f} MB as stored", file=out)
    if bucket is None:
        for name, group in zip(PHASES, by_phase):
            print(f"  {name}: {len(group)} files", file=out)
        return True

    records_ok = True
    try:
        records = read_records(bucket)
    except Exception as e:  # noqa: BLE001 — any failure means: upload all, delete nothing
        print(f"publish_r2: WARNING: cannot read the publish lists ({e}); uploading every file and deleting nothing", file=out)
        records, records_ok = [], False
    newest = max((t for r in records for t in (r.published_at, r.completed_at) if t), default=None)
    if newest and now <= newest:
        raise PublishError(
            f"the clock reads {now.isoformat()}, not after the newest publish list "
            f"({records[-1].key}); a list from the future would be trusted as current"
        )
    known = _known(records)

    suspect: set[str] = set()
    if verify:
        with ThreadPoolExecutor(WORKERS) as pool:
            heads = dict(zip((e.key for e in entries), pool.map(lambda e: bucket.head(e.key), entries)))
        suspect = {e.key for e in entries if _differs(e, heads[e.key])}
        print(f"publish_r2: verify: {len(suspect)} of {len(entries)} objects missing or different", file=out)

    todo = [[e for e in group if e.key in suspect or _differs(e, known.get(e.key))] for group in by_phase]
    for name, group, wanted in zip(PHASES, by_phase, todo):
        print(f"  {name}: {len(wanted)} of {len(group)} to upload", file=out)

    record_key = f"{RECORDS_PREFIX}{now.strftime('%Y%m%dT%H%M%S.%fZ')}.json"
    listing = {
        "writer": WRITER,
        "published_at": now.isoformat(),
        "build_id": _build_id(site),
        "complete": False,
        "files": {e.key: e.listed() for e in entries},
    }
    stale_stable, prune, old_records = _deletions(entries, records, now)
    print(
        f"  delete: {len(stale_stable)} stable files no longer built, "
        f"{len(prune)} hashed files out of use for {KEEP.days} days",
        file=out,
    )
    if dry_run:
        print("publish_r2: dry run; nothing written", file=out)
        return records_ok

    bucket.put_json(record_key, listing)
    for name, wanted in zip(PHASES, todo):
        if wanted:
            _put_all(bucket, wanted)
            print(f"publish_r2: uploaded {name} ({len(wanted)})", file=out)
    listing["complete"] = True
    listing["completed_at"] = clock().isoformat()
    bucket.put_json(record_key, listing)

    if not records_ok:
        print("publish_r2: deleted nothing, because the publish lists could not be read", file=out)
        return False
    # Last line of defence: whatever the lists say, a site publish deletes nothing
    # under basemap/tiles/ or .publish/ (other than old lists) and nothing it just
    # uploaded.
    uploaded = {e.key for e in entries}
    for key in stale_stable + prune:
        if key.startswith(PROTECTED) or key in uploaded:
            raise PublishError(f"refusing to delete {key}")
    if stale_stable:
        bucket.delete(stale_stable)
    if prune:
        bucket.delete(prune)
    if old_records:
        bucket.delete(old_records)
    print(
        f"publish_r2: deleted {len(stale_stable)} stable files (some may be gone already), "
        f"{len(prune)} hashed files, {len(old_records)} old publish lists",
        file=out,
    )
    return True


def put_page(bucket: Bucket, key: str, path: Path, out=sys.stdout) -> None:
    """Store one page that no build contains, such as Stelis's build log."""
    if key.startswith(PROTECTED) or "/" in key:
        raise PublishError(f"put-page stores a page at the top of the site, not {key}")
    content_type = CONTENT_TYPES.get(path.suffix)
    if content_type is None:
        raise PublishError(f"no Content-Type for {path.suffix}")
    bucket.put(Entry(key, path, content_type, REVALIDATE, None, _md5(path), False))
    print(f"publish_r2: stored {key}", file=out)


def _build_id(site: Path) -> str | None:
    try:
        return json.loads((site / "data" / "manifest.json").read_text()).get("build_id")
    except (OSError, ValueError):
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    up = sub.add_parser("upload", help="publish a built _site")
    up.add_argument("--site", type=Path, required=True)
    up.add_argument("--lock", type=Path, help="publish.lock, which the caller must hold")
    up.add_argument("--verify", action="store_true", help="check every object's bytes and headers")
    up.add_argument("--dry-run", action="store_true", help="print what would change; write nothing")
    page = sub.add_parser("put-page", help="store one page that no build contains")
    page.add_argument("key")
    page.add_argument("path", type=Path)
    args = parser.parse_args(argv)

    if args.command == "put-page":
        try:
            put_page(R2Bucket(), args.key, args.path)
        except PublishError as e:
            print(f"publish_r2: FAILED: {e}", file=sys.stderr)
            return 1
        return 0

    try:
        if not args.dry_run:
            if args.lock is None:
                raise PublishError("--lock is required except for a dry run")
            require_lock(args.lock)
        bucket = R2Bucket() if (have_credentials() or not args.dry_run) else None
        ok = publish(args.site, bucket, verify=args.verify, dry_run=args.dry_run)
    except PublishError as e:
        print(f"publish_r2: FAILED: {e}", file=sys.stderr)
        return 1
    if not ok:
        print("publish_r2: FAILED: published, but deleted nothing; see the warning above", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
