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
complete once every upload is done. Deletions come only from those lists. The bucket
is never listed to find files to delete, so the basemap archives under basemap/tiles/,
which no build contains, cannot be deleted by a publish of the site.
  - A stable file that an earlier publish listed, since the last complete one, and
    this one does not, is deleted after sw.js.
  - A hashed file is deleted only when no list from the last 30 days names it and the
    last complete publish's list does not name it either, whatever its age. Lists older
    than 30 days are then removed, except that one.
  - If any list cannot be read, nothing is deleted.

SKIPPING. A file whose stored bytes (by MD5) and headers match the last complete
publish's list is not uploaded again. An incomplete list is never trusted for this,
because its publish may have stopped before uploading the file. --verify reads every
object's headers instead and uploads any that are missing or differ, which catches an
object changed or lost outside a publish (beeatlas-sg7j); R2's ETag for a single PUT
is the MD5 of the stored bytes.

ONE PUBLISH AT A TIME. The caller holds publish.lock (data/nightly.sh takes it for the
whole run), and this module refuses to run when nobody holds it, rather than taking it
itself, which would wait forever on the caller's own lock.

THE LISTS ARE SERVED. A custom domain serves every key in the bucket, so
/.publish/*.json is readable by anyone. It names only files that are public anyway.

    python publish_r2.py upload --site ../_site --lock /data/var/publish.lock [--verify]
    python publish_r2.py upload --site ../_site --dry-run

Credentials and the bucket come from the environment: R2_ACCOUNT_ID, R2_BUCKET,
R2_ACCESS_KEY_ID and R2_SECRET_ACCESS_KEY. A dry run without them only prints the plan.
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
from concurrent.futures import ThreadPoolExecutor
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
            if not brotli.is_file():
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


class R2Bucket:
    """The bucket, through R2's S3-compatible API."""

    def __init__(self, environ=os.environ):
        import boto3
        from botocore.config import Config

        missing = [
            name
            for name in ("R2_ACCOUNT_ID", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")
            if not environ.get(name)
        ]
        if missing:
            raise PublishError("not set: " + ", ".join(missing))
        self.name = environ["R2_BUCKET"]
        self.s3 = boto3.client(
            "s3",
            endpoint_url=f"https://{environ['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
            region_name="auto",
            aws_access_key_id=environ["R2_ACCESS_KEY_ID"],
            aws_secret_access_key=environ["R2_SECRET_ACCESS_KEY"],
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
    """PublishError unless some process holds an exclusive flock on PATH."""
    with path.open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        fcntl.flock(f, fcntl.LOCK_UN)
    raise PublishError(f"nobody holds {path}; the caller must take it before publishing")


@dataclass
class Record:
    key: str
    published_at: datetime
    complete: bool
    files: dict[str, dict]


def read_records(bucket: Bucket) -> list[Record]:
    """Every publish list in the bucket, oldest first. Raises on any that cannot be
    read, so that a caller cannot delete on a partial view."""
    records = []
    for key in bucket.list_keys(RECORDS_PREFIX):
        if not key.endswith(".json"):
            continue
        value = bucket.get_json(key)
        records.append(
            Record(
                key,
                datetime.fromisoformat(value["published_at"]),
                bool(value["complete"]),
                dict(value["files"]),
            )
        )
    return sorted(records, key=lambda r: (r.published_at, r.key))


def _differs(entry: Entry, stored: dict | None) -> bool:
    if stored is None:
        return True
    return any(stored.get(k) != v for k, v in entry.listed().items() if k != "hashed")


def publish(
    site: Path,
    bucket: Bucket | None,
    *,
    now: datetime | None = None,
    verify: bool = False,
    dry_run: bool = False,
    out=sys.stdout,
) -> None:
    """Publish SITE to BUCKET. A dry run with no bucket prints only the plan."""
    now = now or datetime.now(UTC)
    entries = plan_site(site)
    by_phase = [[e for e in entries if e.phase == i] for i in range(len(PHASES))]
    total = sum(e.source.stat().st_size for e in entries)
    print(f"publish_r2: {len(entries)} files, {total / 1e6:.1f} MB as stored", file=out)
    if bucket is None:
        for name, group in zip(PHASES, by_phase):
            print(f"  {name}: {len(group)} files", file=out)
        return

    records_ok = True
    try:
        records = read_records(bucket)
    except Exception as e:  # noqa: BLE001 — any failure means: upload all, delete nothing
        print(f"publish_r2: WARNING: cannot read the publish lists ({e}); uploading every file and deleting nothing", file=out)
        records, records_ok = [], False
    complete = [r for r in records if r.complete]
    last_complete = complete[-1] if complete else None
    known = last_complete.files if last_complete else {}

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
        "published_at": now.isoformat(),
        "build_id": _build_id(site),
        "complete": False,
        "files": {e.key: e.listed() for e in entries},
    }
    stale_stable, prune, old_records = _deletions(entries, records, last_complete, now) if records_ok else ([], [], [])
    print(
        f"  delete: {len(stale_stable)} stable files no longer built, "
        f"{len(prune)} hashed files no list of the last {KEEP.days} days names",
        file=out,
    )
    if dry_run:
        print("publish_r2: dry run; nothing written", file=out)
        return

    bucket.put_json(record_key, listing)
    for name, wanted in zip(PHASES, todo):
        if not wanted:
            continue
        with ThreadPoolExecutor(WORKERS) as pool:
            list(pool.map(bucket.put, wanted))
        print(f"publish_r2: uploaded {name} ({len(wanted)})", file=out)
    listing["complete"] = True
    bucket.put_json(record_key, listing)

    if not records_ok:
        print("publish_r2: deleted nothing (the publish lists could not be read)", file=out)
        return
    if last_complete is None:
        print("publish_r2: deleted nothing (no earlier complete publish)", file=out)
        return
    if stale_stable:
        bucket.delete(stale_stable)
    if prune:
        bucket.delete(prune)
    if old_records:
        bucket.delete(old_records)
    print(
        f"publish_r2: deleted {len(stale_stable)} stable files, {len(prune)} hashed files, "
        f"{len(old_records)} old publish lists",
        file=out,
    )


def _deletions(
    entries: list[Entry], records: list[Record], last_complete: Record | None, now: datetime
) -> tuple[list[str], list[str], list[str]]:
    """(stable files, hashed files, publish lists) to delete after this publish."""
    if last_complete is None:
        return [], [], []
    current = {e.key for e in entries}
    # Stable: what the last complete publish, or any begun since, listed and this
    # build does not.
    since = [r for r in records if r.published_at >= last_complete.published_at]
    stale_stable = sorted(
        {k for r in since for k, f in r.files.items() if not f["hashed"]} - current
    )
    cutoff = now - KEEP
    keep = {e.key for e in entries if e.hashed}
    keep |= {k for k, f in last_complete.files.items() if f["hashed"]}
    keep |= {k for r in records if r.published_at >= cutoff for k, f in r.files.items() if f["hashed"]}
    old = [r for r in records if r.published_at < cutoff and r is not last_complete]
    prune = sorted({k for r in old for k, f in r.files.items() if f["hashed"]} - keep)
    return stale_stable, prune, [r.key for r in old]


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
    args = parser.parse_args(argv)

    try:
        if not args.dry_run:
            if args.lock is None:
                raise PublishError("--lock is required except for a dry run")
            require_lock(args.lock)
        have_credentials = all(os.environ.get(n) for n in ("R2_ACCOUNT_ID", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"))
        bucket = R2Bucket() if (have_credentials or not args.dry_run) else None
        publish(args.site, bucket, verify=args.verify, dry_run=args.dry_run)
    except PublishError as e:
        print(f"publish_r2: FAILED: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
