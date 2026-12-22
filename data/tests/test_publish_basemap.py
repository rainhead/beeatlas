"""data/publish_basemap.py: what a basemap publish uploads, names, keeps and deletes."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
from datetime import UTC, datetime, timedelta

import pytest

import publish_basemap
import publish_r2
from publish_basemap import MANIFEST, RECORD, inspect, publish
from publish_r2 import IMMUTABLE, PublishError
from tests.test_publish_r2 import FakeBucket, make_site

T0 = datetime(2026, 12, 1, 11, 0, tzinfo=UTC)
DAY = timedelta(days=1)
VECTOR = "wa-20260801.pmtiles"
TERRAIN = "wa-terrain-20260802.pmtiles"
NEWER = "wa-20261201.pmtiles"
NEWEST = "wa-20270301.pmtiles"
TILES = "basemap/tiles/"


class FakeBackup:
    """The backup's basemap/ folder, in memory."""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.fail_on: set[str] = set()

    def fetch(self, archive, dest):
        if archive not in self.files:
            raise PublishError(f"no {archive} in the backup")
        dest.write_bytes(self.files[archive])

    def md5(self, archive):
        return hashlib.md5(self.files[archive]).hexdigest() if archive in self.files else None

    def store(self, name, path):
        if name in self.fail_on:
            raise PublishError(f"could not back up {name}")
        self.files[name] = path.read_bytes()


class Host:
    """A staging folder, a bucket and a backup, with archives whose bytes are text."""

    def __init__(self, tmp_path):
        self.staging = tmp_path / "staging"
        self.bucket = FakeBucket()
        self.backup = FakeBackup()
        self.about = {"attribution": "Elevation: NOAA"}

    def build(self, archive, text=None):
        self.staging.mkdir(exist_ok=True)
        (self.staging / archive).write_text(text or f"tiles of {archive}")

    def publish(self, archive, now=T0):
        about = {"maxzoom": 11 if "terrain" in archive else 14, **self.about}
        clock = now if callable(now) else lambda: now
        publish(archive, self.staging, self.bucket, self.backup, clock=clock, inspect=lambda p: about, out=io.StringIO())

    def build_and_publish(self, archive, now=T0):
        self.build(archive)
        self.publish(archive, now)

    @property
    def manifest(self):
        return self.bucket.objects[MANIFEST]["json"]

    @property
    def record(self):
        return self.bucket.objects[RECORD]["json"]["archives"]

    def archives(self):
        return {k.removeprefix(TILES) for k in self.bucket.objects if k.endswith(".pmtiles")}


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path)


def test_the_manifest_names_both_kinds_as_the_app_reads_them(host):
    host.build_and_publish(VECTOR)
    host.build_and_publish(TERRAIN)

    assert host.manifest == {
        "regions": {
            "wa": {
                "archive": VECTOR,
                "bytes": len(f"tiles of {VECTOR}"),
                "maxzoom": 14,
                "attribution": "© OpenStreetMap contributors · Protomaps",
                "terrain": {
                    "archive": TERRAIN,
                    "bytes": len(f"tiles of {TERRAIN}"),
                    "maxzoom": 11,
                    "attribution": "Elevation: NOAA",
                },
            }
        }
    }


def test_an_archive_is_stored_as_immutable_bytes(host):
    host.build_and_publish(VECTOR)
    stored = host.bucket.objects[TILES + VECTOR]
    assert (stored["type"], stored["cache"], stored["encoding"]) == ("application/octet-stream", IMMUTABLE, None)


def test_the_manifest_is_written_after_the_archive_it_names(host):
    host.build_and_publish(VECTOR)
    writes = [key for _, key in host.bucket.log]
    assert writes.index(TILES + VECTOR) < writes.index(MANIFEST)


def test_a_vector_publish_leaves_the_terrain_entry_alone(host):
    host.build_and_publish(VECTOR)
    host.build_and_publish(TERRAIN)
    terrain = host.manifest["regions"]["wa"]["terrain"]
    host.build_and_publish(NEWER, T0 + DAY)

    assert host.manifest["regions"]["wa"]["archive"] == NEWER
    assert host.manifest["regions"]["wa"]["terrain"] == terrain
    assert host.record == {VECTOR: (T0 + DAY).isoformat(), TERRAIN: None, NEWER: None}


def test_a_terrain_archive_needs_a_vector_archive_first(host):
    host.build(TERRAIN)
    with pytest.raises(PublishError, match="vector archive first"):
        host.publish(TERRAIN)
    assert host.bucket.log == []


def test_a_terrain_archive_needs_its_attribution(host):
    host.build_and_publish(VECTOR)
    host.about = {"attribution": ""}
    host.build(TERRAIN)
    with pytest.raises(PublishError, match="no attribution"):
        host.publish(TERRAIN)
    assert TERRAIN not in host.archives()


# --- what is kept and what is deleted -------------------------------------


def test_a_superseded_archive_is_deleted_only_after_thirty_days(host):
    host.build_and_publish(VECTOR)
    host.build_and_publish(TERRAIN)
    host.build_and_publish(NEWER, T0 + 100 * DAY)
    assert host.archives() == {VECTOR, TERRAIN, NEWER}

    host.publish(NEWER, T0 + 130 * DAY)
    assert host.archives() == {VECTOR, TERRAIN, NEWER}
    host.publish(NEWER, T0 + 131 * DAY)
    assert host.archives() == {TERRAIN, NEWER}
    assert set(host.record) == {TERRAIN, NEWER}


def test_the_thirty_days_start_when_the_manifest_changes(host):
    """Not when the publish started, which a slow upload can make much earlier."""
    host.build_and_publish(VECTOR)

    def clock():
        assert host.manifest["regions"]["wa"]["archive"] == NEWER
        return T0 + DAY

    host.build_and_publish(NEWER, clock)
    assert host.record[VECTOR] == (T0 + DAY).isoformat()


def test_archives_from_before_the_record_are_superseded_like_any_other(host):
    """The trial copied the first two archives into the bucket by hand."""
    host.build_and_publish(VECTOR)
    host.build_and_publish(TERRAIN)
    del host.bucket.objects[RECORD]
    host.build_and_publish(NEWER, T0 + DAY)
    assert host.record == {VECTOR: (T0 + DAY).isoformat(), TERRAIN: None, NEWER: None}


def test_an_older_archive_can_be_made_current_again(host):
    host.build_and_publish(VECTOR)
    host.build_and_publish(NEWER, T0 + DAY)
    host.publish(VECTOR, T0 + 2 * DAY)
    assert host.manifest["regions"]["wa"]["archive"] == VECTOR
    assert host.record == {VECTOR: None, NEWER: (T0 + 2 * DAY).isoformat()}


def test_a_restored_archive_starts_its_thirty_days_afresh(host):
    """VECTOR is superseded, then restored long after by a run that stops once the
    manifest names it. The next publish must not delete it on its first supersession's
    date: it was current until that publish."""
    host.build_and_publish(VECTOR)
    host.build_and_publish(NEWER, T0 + DAY)
    put_json, failed = host.bucket.put_json, []

    def stop_after_the_manifest(key, value):
        if failed:
            raise OSError("network down")
        put_json(key, value)
        if key == MANIFEST:
            failed.append(key)

    host.bucket.put_json = stop_after_the_manifest
    with pytest.raises(OSError):
        host.publish(VECTOR, T0 + 90 * DAY)
    host.bucket.put_json = put_json
    assert host.manifest["regions"]["wa"]["archive"] == VECTOR

    host.build_and_publish(NEWEST, T0 + 91 * DAY)
    assert VECTOR in host.archives()
    assert host.record[VECTOR] == (T0 + 91 * DAY).isoformat()


def test_an_archive_whose_publish_was_abandoned_is_deleted_in_time(host):
    host.build_and_publish(VECTOR)
    put_json = host.bucket.put_json

    def fail_on_manifest(key, value):
        if key == MANIFEST:
            raise OSError("network down")
        put_json(key, value)

    host.bucket.put_json = fail_on_manifest
    with pytest.raises(OSError):
        host.build_and_publish(NEWER, T0 + DAY)
    host.bucket.put_json = put_json
    assert NEWER in host.archives()

    host.build_and_publish(NEWEST, T0 + 2 * DAY)
    host.publish(NEWEST, T0 + 40 * DAY)
    assert host.archives() == {NEWEST}


def test_a_failed_deletion_is_tried_again(host):
    host.build_and_publish(VECTOR)
    host.build_and_publish(NEWER, T0 + DAY)
    delete = host.bucket.delete

    def fail(keys):
        raise PublishError("delete failed")

    host.bucket.delete = fail
    with pytest.raises(PublishError, match="delete failed"):
        host.publish(NEWER, T0 + 40 * DAY)
    host.bucket.delete = delete
    host.publish(NEWER, T0 + 41 * DAY)
    assert host.archives() == {NEWER}


# --- refusing, and running again ------------------------------------------


def test_other_bytes_under_a_published_name_are_refused(host):
    host.build_and_publish(VECTOR)
    host.build(VECTOR, "a different build")
    host.bucket.log.clear()
    with pytest.raises(PublishError, match="other bytes"):
        host.publish(VECTOR, T0 + DAY)
    assert host.bucket.log == []
    assert host.backup.files[VECTOR] == f"tiles of {VECTOR}".encode()


def test_other_bytes_are_refused_after_the_bucket_has_deleted_the_archive(host):
    host.build_and_publish(VECTOR)
    host.build_and_publish(NEWER, T0 + DAY)
    host.publish(NEWER, T0 + 40 * DAY)
    assert host.archives() == {NEWER}

    host.build(VECTOR, "a different build")
    with pytest.raises(PublishError, match="other bytes"):
        host.publish(VECTOR, T0 + 41 * DAY)
    assert host.backup.files[VECTOR] == f"tiles of {VECTOR}".encode()

    host.build(VECTOR)
    host.publish(VECTOR, T0 + 41 * DAY)
    assert VECTOR in host.archives()


@pytest.mark.parametrize("name", ["wa-2026.pmtiles", "or-20260801.pmtiles", "../wa-20260801.pmtiles", "manifest.json"])
def test_a_name_that_is_not_an_archive_is_refused(host, name):
    with pytest.raises(PublishError, match="is not wa-"):
        host.publish(name)


def test_an_archive_with_no_backup_is_not_published(host):
    host.backup.fail_on = {VECTOR}
    host.build(VECTOR)
    with pytest.raises(PublishError, match="could not back up"):
        host.publish(VECTOR)
    assert host.bucket.log == []


def test_running_again_finishes_a_publish_whose_manifest_was_not_backed_up(host):
    host.backup.fail_on = {"manifest.json"}
    host.build(VECTOR)
    with pytest.raises(PublishError, match="could not back up"):
        host.publish(VECTOR)
    host.backup.fail_on = set()
    host.publish(VECTOR)
    assert json.loads(host.backup.files["manifest.json"]) == host.manifest


def test_an_unstaged_archive_comes_from_the_backup(host):
    host.backup.files[VECTOR] = b"tiles from another host"
    host.publish(VECTOR)
    assert host.bucket.objects[TILES + VECTOR]["body"] == b"tiles from another host"
    assert list(host.staging.iterdir()) == []


def test_publishing_the_current_archive_again_uploads_nothing(host):
    host.build_and_publish(VECTOR)
    host.bucket.log.clear()
    host.publish(VECTOR, T0 + DAY)
    assert host.bucket.puts() == []


@pytest.mark.parametrize(
    "archives",
    [{"index.html": None}, {VECTOR: "yesterday"}, {VECTOR: "2026-12-01T11:00:00"}, [VECTOR]],
)
def test_a_malformed_record_stops_the_publish(host, archives):
    host.bucket.objects[RECORD] = {
        "md5": "m", "type": "application/json", "cache": "no-cache", "encoding": None,
        "json": {"writer": publish_basemap.WRITER, "archives": archives},
    }
    host.build(VECTOR)
    with pytest.raises(PublishError, match="malformed"):
        host.publish(VECTOR)
    assert host.bucket.log == []


def test_a_malformed_manifest_stops_the_publish(host):
    host.bucket.objects[MANIFEST] = {
        "md5": "m", "type": "application/json", "cache": "no-cache", "encoding": None, "json": {"files": {}},
    }
    host.build(VECTOR)
    with pytest.raises(PublishError, match="not a basemap manifest"):
        host.publish(VECTOR)
    assert host.bucket.log == []


def test_a_site_publish_neither_deletes_nor_trips_over_the_basemap(host, tmp_path):
    """The two publishers share a bucket: the record must not count as a publish list."""
    host.build_and_publish(VECTOR)
    before = {k: v for k, v in host.bucket.objects.items() if k.startswith(TILES)}
    for day, text in enumerate(("one", "two")):
        site = make_site(tmp_path / text, page_text=text)
        assert publish_r2.publish(site, host.bucket, now=T0 + (day + 1) * 40 * DAY, out=io.StringIO())
    assert {k: v for k, v in host.bucket.objects.items() if k.startswith(TILES)} == before


# --- reading the archive ---------------------------------------------------


def fake_pmtiles(tmp_path, monkeypatch, *, verify=0, zoom="max zoom: 14", metadata='{"attribution": "A"}'):
    script = tmp_path / "pmtiles"
    script.write_text(
        "#!/bin/sh\n"
        f'case "$*" in verify*) echo truncated >&2; exit {verify} ;;\n'
        f"*--metadata) echo '{metadata}' ;; *) echo 'min zoom: 0'; echo '{zoom}' ;; esac\n"
    )
    script.chmod(0o755)
    monkeypatch.setenv("PMTILES", str(script))


def test_zoom_and_attribution_come_from_the_archive(tmp_path, monkeypatch):
    fake_pmtiles(tmp_path, monkeypatch)
    assert inspect(tmp_path / VECTOR) == {"maxzoom": 14, "attribution": "A"}


def test_an_archive_pmtiles_rejects_is_refused(tmp_path, monkeypatch):
    fake_pmtiles(tmp_path, monkeypatch, verify=1)
    with pytest.raises(PublishError, match="truncated"):
        inspect(tmp_path / VECTOR)


def test_without_the_pmtiles_command_it_says_so(tmp_path, monkeypatch):
    monkeypatch.delenv("PMTILES", raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(PublishError, match="not on PATH"):
        inspect(tmp_path / VECTOR)
