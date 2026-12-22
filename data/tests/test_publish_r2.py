"""data/publish_r2.py: what a publish stores, in what order, and what it may delete."""

from __future__ import annotations

import fcntl
import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import publish_r2
from publish_r2 import IMMUTABLE, NO_CACHE, REVALIDATE, PublishError, plan_site, publish

T0 = datetime(2026, 12, 1, 11, 0, tzinfo=UTC)
H1 = "0123456789ab"
H2 = "ba9876543210"


class FakeBucket:
    """An in-memory bucket that records every write and deletion in order."""

    def __init__(self):
        self.objects: dict[str, dict] = {}
        self.log: list[tuple[str, str]] = []
        self.unreadable: set[str] = set()

    def put(self, entry):
        self.objects[entry.key] = {
            "md5": publish_r2._md5(entry.source),
            "type": entry.content_type,
            "cache": entry.cache_control,
            "encoding": entry.content_encoding,
            "body": entry.source.read_bytes(),
        }
        self.log.append(("put", entry.key))

    def put_json(self, key, value):
        self.objects[key] = {"json": json.loads(json.dumps(value))}
        self.log.append(("put_json", key))

    def get_json(self, key):
        if key in self.unreadable:
            raise OSError(f"cannot read {key}")
        return self.objects[key]["json"]

    def head(self, key):
        o = self.objects.get(key)
        return None if o is None else {k: o[k] for k in ("md5", "type", "cache", "encoding")}

    def list_keys(self, prefix):
        return sorted(k for k in self.objects if k.startswith(prefix))

    def delete(self, keys):
        for k in keys:
            self.objects.pop(k, None)
            self.log.append(("delete", k))

    def puts(self):
        return [k for op, k in self.log if op == "put"]

    def deletes(self):
        return [k for op, k in self.log if op == "delete"]


def write(root: Path, rel: str, text: str = "x") -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def make_site(root: Path, *, data_hash: str = H1, page_text: str = "species", extra: dict | None = None) -> Path:
    site = root / "_site"
    files = {
        "index.html": "<html>shell</html>",
        "sw.js": "precache",
        "data/manifest.json": json.dumps({"build_id": "abc1234"}),
        f"data/occurrences-{data_hash}.db": "raw db",
        f"data/occurrences-{data_hash}.db.br": "brotli db",
        f"data/occurrences-{data_hash}.db.gz": "gzip db",
        "data/feeds/genus-bombus.xml": "<feed/>",
        "assets/app-entry-BC-Idq35.js": "bundle",
        "species/Bombus/caliginosus/index.html": page_text,
        "basemap/fonts/Noto Sans Regular/0-255.pbf": "glyphs",
        "species-redirects.map": "old new;",
        **(extra or {}),
    }
    for rel, text in files.items():
        write(site, rel, text)
    return site


def run(site, bucket, now=T0, **kw):
    out = io.StringIO()
    publish(site, bucket, now=now, out=out, **kw)
    return out.getvalue()


# --- what is stored -------------------------------------------------------------


def test_headers_by_path(tmp_path):
    entries = {e.key: e for e in plan_site(make_site(tmp_path))}
    db = entries[f"data/occurrences-{H1}.db"]
    assert (db.cache_control, db.content_encoding, db.content_type) == (IMMUTABLE, "br", "application/octet-stream")
    assert db.source.name.endswith(".db.br")
    assert entries["assets/app-entry-BC-Idq35.js"].cache_control == IMMUTABLE
    assert entries["data/manifest.json"].cache_control == NO_CACHE
    page = entries["species/Bombus/caliginosus/index.html"]
    assert (page.cache_control, page.content_type, page.content_encoding) == (
        REVALIDATE,
        "text/html; charset=utf-8",
        None,
    )
    assert entries["data/feeds/genus-bombus.xml"].cache_control == REVALIDATE
    assert entries["basemap/fonts/Noto Sans Regular/0-255.pbf"].cache_control == REVALIDATE


def test_siblings_and_the_redirect_map_are_not_uploaded(tmp_path):
    keys = {e.key for e in plan_site(make_site(tmp_path))}
    assert "species-redirects.map" not in keys
    assert not any(k.endswith((".br", ".gz")) for k in keys)


@pytest.mark.parametrize(
    "rel, reason",
    [
        ("notes/readme.unknown", "no Content-Type"),
        ("basemap/tiles/wa-20260101.pmtiles", "publish-basemap.sh"),
        ("data/stray.json", "not named by a content hash"),
        ("data/other/thing.json", "unexpected data/ folder"),
    ],
)
def test_refuses_what_it_cannot_publish_safely(tmp_path, rel, reason):
    site = make_site(tmp_path, extra={rel: "x"})
    with pytest.raises(PublishError, match=reason):
        plan_site(site)


def test_refuses_a_hashed_data_file_without_brotli(tmp_path):
    site = make_site(tmp_path)
    (site / f"data/occurrences-{H1}.db.br").unlink()
    with pytest.raises(PublishError, match="no .br sibling"):
        plan_site(site)


# --- order ----------------------------------------------------------------------


def test_upload_order_ends_with_index_manifest_and_sw(tmp_path):
    bucket = FakeBucket()
    run(make_site(tmp_path), bucket)
    puts = bucket.puts()
    assert puts[-3:] == ["index.html", "data/manifest.json", "sw.js"]
    hashed = {f"data/occurrences-{H1}.db", "assets/app-entry-BC-Idq35.js"}
    first_stable = min(puts.index(k) for k in puts if k not in hashed)
    assert max(puts.index(k) for k in hashed) < first_stable


def test_the_list_is_written_before_uploads_and_marked_complete_after(tmp_path):
    bucket = FakeBucket()
    run(make_site(tmp_path), bucket)
    assert bucket.log[0][0] == "put_json"
    assert bucket.log[-1][0] == "put_json"
    (record_key,) = bucket.list_keys(".publish/")
    record = bucket.objects[record_key]["json"]
    assert record["complete"] is True
    assert record["build_id"] == "abc1234"


# --- skipping -------------------------------------------------------------------


def test_an_unchanged_build_uploads_nothing(tmp_path):
    bucket = FakeBucket()
    site = make_site(tmp_path)
    run(site, bucket)
    bucket.log.clear()
    run(site, bucket, now=T0 + timedelta(days=1))
    assert bucket.puts() == []


def test_only_changed_files_are_uploaded(tmp_path):
    bucket = FakeBucket()
    run(make_site(tmp_path / "a"), bucket)
    bucket.log.clear()
    run(make_site(tmp_path / "b", page_text="species, revised"), bucket, now=T0 + timedelta(days=1))
    assert bucket.puts() == ["species/Bombus/caliginosus/index.html"]


def test_after_an_interrupted_publish_the_next_uploads_again(tmp_path):
    bucket = FakeBucket()
    run(make_site(tmp_path / "a"), bucket)
    site_b = make_site(tmp_path / "b", page_text="revised")

    def fail(entry):
        raise OSError("network down")

    real_put = bucket.put
    bucket.put = fail
    with pytest.raises(OSError):
        run(site_b, bucket, now=T0 + timedelta(days=1))
    bucket.put = real_put
    bucket.log.clear()
    run(site_b, bucket, now=T0 + timedelta(days=2))
    assert "species/Bombus/caliginosus/index.html" in bucket.puts()


def test_verify_replaces_an_object_changed_outside_a_publish(tmp_path):
    bucket = FakeBucket()
    site = make_site(tmp_path)
    run(site, bucket)
    bucket.objects["sw.js"]["md5"] = "damaged"
    del bucket.objects["data/feeds/genus-bombus.xml"]
    bucket.log.clear()
    run(site, bucket, now=T0 + timedelta(days=1))
    assert bucket.puts() == []  # without --verify, the list is trusted
    run(site, bucket, now=T0 + timedelta(days=2), verify=True)
    assert sorted(bucket.puts()) == ["data/feeds/genus-bombus.xml", "sw.js"]


# --- deletions ------------------------------------------------------------------


def test_a_stable_file_no_longer_built_is_deleted_after_sw(tmp_path):
    bucket = FakeBucket()
    run(make_site(tmp_path / "a", extra={"places/gone.html": "x"}), bucket)
    bucket.log.clear()
    run(make_site(tmp_path / "b", page_text="changed"), bucket, now=T0 + timedelta(days=1))
    assert "places/gone.html" in bucket.deletes()
    # after the list is marked complete, which follows sw.js
    completed = max(i for i, (op, _) in enumerate(bucket.log) if op == "put_json")
    assert bucket.log.index(("delete", "places/gone.html")) > completed


def test_files_no_list_named_are_never_deleted(tmp_path):
    bucket = FakeBucket()
    bucket.objects["basemap/tiles/wa-20260101.pmtiles"] = {"md5": "m"}
    bucket.objects["basemap/tiles/manifest.json"] = {"md5": "m"}
    for day in range(0, 70, 7):
        run(make_site(tmp_path / str(day), data_hash=f"{day:012x}"), bucket, now=T0 + timedelta(days=day))
    assert "basemap/tiles/wa-20260101.pmtiles" in bucket.objects
    assert "basemap/tiles/manifest.json" in bucket.objects


def test_a_hashed_file_lives_30_days_after_its_last_list(tmp_path):
    bucket = FakeBucket()
    old = f"data/occurrences-{H1}.db"
    run(make_site(tmp_path / "a", data_hash=H1), bucket)
    run(make_site(tmp_path / "b", data_hash=H2), bucket, now=T0 + timedelta(days=1))
    run(make_site(tmp_path / "c", data_hash=H2), bucket, now=T0 + timedelta(days=29))
    assert old in bucket.objects
    run(make_site(tmp_path / "d", data_hash=H2), bucket, now=T0 + timedelta(days=31))
    assert old not in bucket.objects
    assert f"data/occurrences-{H2}.db" in bucket.objects
    # the lists older than 30 days went with it, but the last complete one stays
    assert len(bucket.list_keys(".publish/")) == 3


def test_the_previous_publish_is_kept_whatever_its_age(tmp_path):
    bucket = FakeBucket()
    run(make_site(tmp_path / "a", data_hash=H1), bucket)
    # Hostess off for six weeks: yesterday's readers still use H1
    run(make_site(tmp_path / "b", data_hash=H2), bucket, now=T0 + timedelta(days=42))
    assert f"data/occurrences-{H1}.db" in bucket.objects


def test_nothing_is_deleted_when_a_list_cannot_be_read(tmp_path):
    bucket = FakeBucket()
    run(make_site(tmp_path / "a", data_hash=H1, extra={"places/gone.html": "x"}), bucket)
    run(make_site(tmp_path / "b", data_hash=H2), bucket, now=T0 + timedelta(days=1))
    bucket.unreadable.add(bucket.list_keys(".publish/")[0])
    bucket.log.clear()
    out = run(make_site(tmp_path / "c", data_hash=H2), bucket, now=T0 + timedelta(days=40))
    assert bucket.deletes() == []
    assert "deleted nothing" in out


def test_the_first_publish_deletes_nothing(tmp_path):
    bucket = FakeBucket()
    bucket.objects["stray.html"] = {"md5": "m"}
    run(make_site(tmp_path), bucket)
    assert bucket.deletes() == []


def test_a_dry_run_writes_nothing(tmp_path):
    bucket = FakeBucket()
    run(make_site(tmp_path / "a"), bucket)
    bucket.log.clear()
    out = run(make_site(tmp_path / "b", page_text="new"), bucket, now=T0 + timedelta(days=1), dry_run=True)
    assert bucket.log == []
    assert "1 of" in out


def test_a_dry_run_with_no_bucket_prints_the_plan(tmp_path):
    out = run(make_site(tmp_path), None)
    assert "sw.js: 1 files" in out


# --- the lock -------------------------------------------------------------------


def test_refuses_unless_the_lock_is_held(tmp_path):
    lock = tmp_path / "publish.lock"
    with pytest.raises(PublishError, match="nobody holds"):
        publish_r2.require_lock(lock)
    with lock.open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        publish_r2.require_lock(lock)  # held by another open file: allowed


def test_main_requires_a_lock_for_a_real_publish(tmp_path, capsys):
    assert publish_r2.main(["upload", "--site", str(make_site(tmp_path))]) == 1
    assert "--lock is required" in capsys.readouterr().err
