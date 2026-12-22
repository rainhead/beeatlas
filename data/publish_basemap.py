"""Publish a built basemap archive to the R2 bucket Cloudflare serves (ADR 0051, Stage 2).

The archives are large, dated and immutable, and are rebuilt a few times a year, so no
build of the site contains them. They sit in the site's bucket under basemap/tiles/,
which data/publish_r2.py never writes to or deletes from. This module is the only
writer there. data/publish-basemap.sh does the same job on the Fly Machine's volume,
and goes when the Machine does.

TWO KINDS OF ARCHIVE, published one at a time: the vector basemap (wa-YYYYMMDD.pmtiles,
data/build-basemap.sh) and the elevation tiles the hillshade reads
(wa-terrain-YYYYMMDD.pmtiles, data/build-terrain-basemap.sh). Publishing one leaves the
other's entry in manifest.json as it was.

ORDER. Verify the archive, back it up, upload it, and only then name it in
manifest.json, the one file here that readers fetch to learn an archive's name. Every
step can be repeated, so the answer to a failure is to run the same command again.

NEVER REPLACED. Browsers keep an archive for a year under its name, and the app reads it
in byte ranges, so different bytes under a published name would mix two archives in one
map. An archive whose name the bucket or the backup already holds with other bytes is
refused: build it under another date. The backup keeps every archive, so this holds for
one the bucket has since deleted, too.

ITS OWN RECORD. basemap/tiles/published.json names every archive published here that is
still in the bucket, with the time each one stopped being current. The first publish more
than 30 days after that time deletes it; until then, a reader who holds the older manifest
can finish with it. The bucket is never listed to find archives to delete. The record is served,
like every key in the bucket, and names only public files.

BACKED UP under basemap/ in the pipeline backup bucket (PIPELINE_BACKUP_BUCKET,
data/s3_backup.py), with the manifest. An archive that is not in the staging folder is
fetched from there. So an older archive is published again, and a new bucket is filled,
with the same command.

    python publish_basemap.py wa-20260801.pmtiles --staging DIR --lock /data/var/publish.lock

On Hostess: bash ~/beeatlas-nightly/nightly.sh --basemap wa-20260801.pmtiles
(docs/runbooks/hostess-nightly.md). It needs the pmtiles command, and the same R2
variables as publish_r2.py.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import s3_backup
from publish_r2 import (
    BASEMAP_TILES,
    CONTENT_TYPES,
    IMMUTABLE,
    Bucket,
    Entry,
    PublishError,
    R2Bucket,
    _md5,
    _when,
    require_lock,
)

MANIFEST = BASEMAP_TILES + "manifest.json"
RECORD = BASEMAP_TILES + "published.json"
WRITER = "publish_basemap"
KEEP = timedelta(days=30)

# The names the two build scripts give, and fly/Caddyfile and fly/serving-matrix.sh expect.
ARCHIVE = re.compile(r"^wa-(terrain-)?[0-9]{8}\.pmtiles$")
VECTOR_ATTRIBUTION = "© OpenStreetMap contributors · Protomaps"


def inspect(path: Path) -> dict:
    """The archive's max zoom and attribution, read from the archive itself so that the
    manifest cannot disagree with its tiles. Raises PublishError when `pmtiles verify`
    rejects it, as it does a truncated file."""
    command = os.environ.get("PMTILES") or shutil.which("pmtiles") or shutil.which("go-pmtiles")
    if not command:
        raise PublishError("the pmtiles command is not on PATH (the nightly image has it)")

    def run(*args: str) -> str:
        r = subprocess.run([command, *args], capture_output=True, text=True)
        if r.returncode:
            raise PublishError(f"pmtiles {args[0]} rejected {path.name}: {(r.stderr or r.stdout).strip()}")
        return r.stdout

    run("verify", str(path))
    found = re.search(r"^max zoom:\s*(\d+)", run("show", str(path)), re.MULTILINE)
    if not found:
        raise PublishError(f"could not read the max zoom from {path.name}")
    try:
        metadata = json.loads(run("show", str(path), "--metadata"))
    except ValueError as e:
        raise PublishError(f"could not read the metadata of {path.name}: {e}") from None
    return {"maxzoom": int(found[1]), "attribution": metadata.get("attribution") or ""}


class S3Backup:
    """The basemap/ folder of the pipeline backup bucket."""

    def __init__(self, bucket: str):
        self.bucket = bucket

    def fetch(self, archive: str, dest: Path) -> None:
        s3_backup.restore(self.bucket, f"basemap/{archive}", dest)

    def md5(self, archive: str) -> str | None:
        """The MD5 of the backed-up archive's bytes, or None when there is no such
        archive. Read in full: the ETag of a multipart upload is not an MD5."""
        s3 = s3_backup.session()[0].client("s3")
        key = f"basemap/{archive}"
        if s3_backup._head(s3, self.bucket, key) is None:
            return None
        digest = hashlib.md5()
        for chunk in s3.get_object(Bucket=self.bucket, Key=key)["Body"].iter_chunks(1 << 20):
            digest.update(chunk)
        return digest.hexdigest()

    def store(self, name: str, path: Path) -> None:
        if not s3_backup.upload(self.bucket, [(f"basemap/{name}", path)]):
            raise PublishError(f"could not back up {name}; run this again to retry")


def _read(bucket: Bucket, key: str) -> dict | None:
    """The JSON object at KEY, or None when there is none. One that is there but is not
    an object raises: replacing it could drop the other archive's entry."""
    if bucket.head(key) is None:
        return None
    try:
        value = bucket.get_json(key)
    except ValueError as e:
        raise PublishError(f"{key} is not JSON: {e}") from None
    if not isinstance(value, dict):
        raise PublishError(f"{key} is not a JSON object")
    return value


def _current(manifest: dict) -> set[str]:
    """The archives a manifest names."""
    names = set()
    for region in manifest["regions"].values():
        for entry in (region, region.get("terrain")):
            if entry and entry.get("archive"):
                names.add(entry["archive"])
    return names


def _read_manifest(bucket: Bucket) -> dict:
    manifest = _read(bucket, MANIFEST)
    if manifest is None:
        return {"regions": {}}
    try:
        _current(manifest)
    except (AttributeError, KeyError, TypeError):
        raise PublishError(f"{MANIFEST} is not a basemap manifest; look at it before publishing") from None
    return manifest


def _read_record(bucket: Bucket) -> dict[str, str | None]:
    """The record's archives, each with the time it stopped being current, or None while
    it is current. Checked entry by entry, since deletions come from it."""
    value = _read(bucket, RECORD)
    if value is None:
        return {}
    try:
        if value["writer"] != WRITER:
            raise ValueError(f"not written by {WRITER}")
        archives = value["archives"]
        for name, superseded_at in archives.items():
            if not ARCHIVE.match(name):
                raise ValueError(f"{name!r} is not an archive's name")
            if superseded_at is not None:
                _when(superseded_at)
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        raise PublishError(f"{RECORD} is malformed: {e}") from None
    return archives


def _with_archive(manifest: dict, archive: str, size: int, about: dict) -> dict:
    """MANIFEST with ARCHIVE as the current one of its kind, and nothing else changed."""
    region = dict(manifest["regions"].get("wa", {}))
    entry = {"archive": archive, "bytes": size, "maxzoom": about["maxzoom"]}
    if archive.startswith("wa-terrain-"):
        if not region.get("archive"):
            raise PublishError("publish a vector archive first: the app rejects a manifest without one")
        if not about["attribution"]:
            raise PublishError(f"{archive} carries no attribution in its metadata")
        region["terrain"] = {**entry, "attribution": about["attribution"]}
    else:
        region = {**region, **entry, "attribution": VECTOR_ATTRIBUTION}
    return {**manifest, "regions": {**manifest["regions"], "wa": region}}


def publish(
    archive: str,
    staging: Path,
    bucket: Bucket,
    backup,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    inspect: Callable[[Path], dict] = inspect,
    out=sys.stdout,
) -> None:
    """Make ARCHIVE the current one of its kind in BUCKET."""
    if not ARCHIVE.match(archive):
        raise PublishError(f"{archive!r} is not wa-YYYYMMDD.pmtiles or wa-terrain-YYYYMMDD.pmtiles")
    key = BASEMAP_TILES + archive
    # Everything that can refuse the publish comes before the first write.
    manifest = _read_manifest(bucket)
    record = _read_record(bucket)

    path = staging / archive
    fetched = not path.exists()
    if fetched:
        print(f"publish_basemap: {archive} is not in {staging}; fetching it from the backup", file=out)
        staging.mkdir(parents=True, exist_ok=True)
        backup.fetch(archive, path)
    about = inspect(path)
    size = path.stat().st_size
    wanted = _with_archive(manifest, archive, size, about)
    entry = Entry(key, path, CONTENT_TYPES[path.suffix], IMMUTABLE, None, _md5(path), True)
    stored = bucket.head(key)
    if stored is not None and stored["md5"] != entry.md5:
        raise PublishError(f"{key} is already published with other bytes; build this one under another date")

    if not fetched:
        backed_up = backup.md5(archive)
        if backed_up is None:
            backup.store(archive, path)
        elif backed_up != entry.md5:
            raise PublishError(
                f"the backup already holds {archive} with other bytes; build this one under another date"
            )

    # Recorded before the upload, so that an archive this run leaves in the bucket and
    # never names in the manifest is found, and deleted in time, by a later one. What is
    # current now, or is about to be, is marked so first: a run that stops half way then
    # leaves nothing marked older than it is.
    for name in _current(manifest) | {archive}:
        record[name] = None
    _write_record(bucket, record)

    listed = {k: v for k, v in entry.listed().items() if k != "hashed"}
    if stored == listed:
        print(f"publish_basemap: the bucket already holds {archive}", file=out)
    else:
        print(f"publish_basemap: uploading {archive} ({size / 1e6:.1f} MB)", file=out)
        bucket.put(entry)
        stored = bucket.head(key)
        if stored != listed:
            raise PublishError(f"{key} is not what was sent: the bucket has {stored}")

    if wanted != manifest:
        bucket.put_json(MANIFEST, wanted)
    print(f"publish_basemap: {archive} is current", file=out)

    # Read only now: the thirty days start when the manifest stops naming an archive.
    now = clock()
    current = _current(wanted)
    for name, superseded_at in record.items():
        if name not in current and superseded_at is None:
            record[name] = now.isoformat()
            print(f"publish_basemap: {name} is superseded; kept for {KEEP.days} days", file=out)
    _write_record(bucket, record)

    expired = sorted(
        name
        for name, superseded_at in record.items()
        if name not in current and _when(superseded_at) < now - KEEP
    )
    if expired:
        bucket.delete([BASEMAP_TILES + name for name in expired])
        # Forgotten only once they are gone, so that a failed deletion is tried again.
        _write_record(bucket, {n: t for n, t in record.items() if n not in expired})
        print(f"publish_basemap: deleted {', '.join(expired)}", file=out)

    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "manifest.json"
        copy.write_text(json.dumps(wanted, indent=2, ensure_ascii=False) + "\n")
        backup.store("manifest.json", copy)
    # The bucket and the backup both have it now.
    path.unlink()


def _write_record(bucket: Bucket, archives: dict[str, str | None]) -> None:
    bucket.put_json(RECORD, {"writer": WRITER, "archives": archives})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", help="wa-YYYYMMDD.pmtiles or wa-terrain-YYYYMMDD.pmtiles")
    parser.add_argument("--staging", type=Path, required=True, help="folder the archive was built in")
    parser.add_argument("--lock", type=Path, required=True, help="publish.lock, which the caller must hold")
    args = parser.parse_args(argv)
    try:
        require_lock(args.lock)
        name = os.environ.get("PIPELINE_BACKUP_BUCKET")
        if not name:
            raise PublishError("PIPELINE_BACKUP_BUCKET is not set, so the archive would have no backup")
        publish(args.archive, args.staging, R2Bucket(), S3Backup(name))
    except (PublishError, *s3_backup.S3_ERRORS) as e:
        print(f"publish_basemap: FAILED: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
