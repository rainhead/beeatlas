# Notes Store — Disaster Recovery Runbook

> **RETIRED 2026-12-21.** The notes store, its API, Litestream and the hourly snapshot were removed when notes moved into git ([ADR 0051](../adr/0051-beeatlas-is-a-static-site.md)). Notes now live in `content/notes/`, and git is their backup. The store's final snapshot, with every note, revision and removed note and the one user, is `archive/notes_20261221_161309.db.gz` in the authoritative backup bucket (the `BackupBucketName` output of the CDK stack); gunzip it and open it with `sqlite3`. Kept for the history.

**Covers:** STORE-03 (restore drill) + STORE-04 (nightly-isolation proof)
**Phase:** 177 (Authoritative Store, Migrations & Backup/DR)
**Related:** [ADR 0002 — Derived vs Authoritative Artifacts](../adr/0002-derived-vs-authoritative-artifacts.md)

---

## 1. Store Placement

The SQLite file lives at a **persistent, operator-chosen path outside the git checkout,
`EXPORT_DIR` (/tmp/beeatlas-export/), and `DB_PATH` (/tmp/beeatlas.duckdb)**. The pipeline
cannot accidentally reach it, and `git clean`, `git checkout .`, or a rogue `s3 sync` cannot
overwrite it.

**Production path:** `/data/notes/notes.db` on the Fly volume (`NOTES_DB_PATH` in
`fly/Dockerfile`). On maderas, until 2026-10-23, it was `~/beeatlas-store/notes.db`. The
`/opt/beeatlas-store` paths below are the original template's.

SQLite's WAL mode creates two sidecar files alongside the main DB:

```
/opt/beeatlas-store/
├── notes.db         ← the authoritative store
├── notes.db-wal     ← WAL journal (auto-managed by SQLite)
└── notes.db-shm     ← WAL shared-memory index (auto-managed by SQLite)
```

**Never move `notes.db` without its sidecars** — a raw copy of the `.db` file alone is
an inconsistent torn snapshot (Pitfall 1 in the RESEARCH doc). The backup script uses
`sqlite3.Connection.backup()` which handles WAL atomically.

**Set `NOTES_DB_PATH` in the environment for all scripts that reference the store:**

```bash
export NOTES_DB_PATH=/opt/beeatlas-store/notes.db
```

---

## 2. Bootstrap (First-Time Setup)

Run once on a new host with no store, before starting the app or running any backup.
The Fly Machine does not need it: it restores the store from its Litestream replica
(§6). These steps were written for maderas, which served production until 2026-10-23.

### 2a. Create the store directory

On a host without passwordless sudo (maderas was one), put the store in the operator's
home dir, outside `/tmp/beeatlas-export`, `/tmp/beeatlas.duckdb` and the git checkout,
which is all that STORE-04 requires. maderas used `~/beeatlas-store/notes.db`.

```bash
mkdir -p ~/beeatlas-store
export NOTES_DB_PATH=$HOME/beeatlas-store/notes.db
```

### 2b. Run the initial migration

```bash
cd ~/dev/beeatlas/data
uv run alembic -c notes_store/migrations/alembic.ini upgrade head
```

This creates `notes.db` (if it doesn't exist), applies the initial schema, and records
`version_num='0001'` in `alembic_version`.

### 2c. (Optional) Seed sample notes

```bash
uv run python -m notes_store.seed
```

### 2d. Confirm WAL mode is persisted

WAL is a **persisted header property** — running the migration or seed (which connect via
`make_engine()` and set `PRAGMA journal_mode=WAL`) flips the DB into WAL mode permanently.
The `-wal`/`-shm` sidecars are **transient**: they exist only while a connection is open and
are checkpointed away on clean close, so an idle store showing just `notes.db` is normal and
correct. What Phase 179's read-only harvest needs is WAL *mode*, not the sidecar files.

```bash
uv run python -c "import sqlite3,os; print(sqlite3.connect(os.environ['NOTES_DB_PATH']).execute('PRAGMA journal_mode').fetchone()[0])"
# expect: wal
```

---

## 3. Backup Cadence

**Separate cron from `nightly.sh`** — backup frequency is independent of pipeline
frequency. Recommended: hourly.

On the Fly Machine it is a line of [`fly/crontab`](../../fly/crontab), with
`NOTES_BACKUP_BUCKET` and the pipeline's AWS key set as Fly secrets:

```cron
0 * * * * /app/fly/logged.sh notes-backup /app/data/.venv/bin/python /app/data/backup_notes.py
```

Its history on maderas, where it ran from 2026-09-02 until the cutover, is a warning
about templates. The paths that worked there were not the ones this runbook shipped with. The original template named `/opt/beeatlas-store/notes.db` (the store is
under `$HOME`) and logged to `/var/log/beeatlas-backup.log` (not writable by the service user),
and it was line-continued across five lines, which a crontab does not accept. **It was never
installed.** From the store's creation until 2026-09-02 the only object in the backup bucket was
`notes_20260703_211606.db.gz` — the §4 restore-drill artifact — while the store carried committed
writes as recent as 2026-08-13. Keep this cron on one line.

`NOTES_BACKUP_BUCKET` is the CDK output `BackupBucketName`. The script takes its
credentials the way `data/s3_backup.py` does: the environment's key pair when the
machine has no `beeatlas` AWS profile, as on Fly.

A snapshot of a store that is no longer live never goes under `backups/`: a restore
takes the newest file there, so a stale copy would win. maderas's frozen store was
archived on 2026-10-24 as `archive/maderas-notes-final-20261024.db.gz` (15 notes, all
of them also on Fly, unchanged).

**What the script does:**
1. Opens `NOTES_DB_PATH` read-only via URI mode (`?mode=ro`)
2. Takes a consistent WAL-safe snapshot via `sqlite3.Connection.backup()`
3. Gzips at compresslevel=9 to a temp directory
4. Uploads to `s3://$NOTES_BACKUP_BUCKET/backups/notes_YYYYMMDD_HHMMSS.db.gz`
5. Cleans up the temp file
6. Prints `=== notes backup <ts> → s3://<bucket>/<key> ===`

RPO = 1 hour (hourly cron). On Fly, Litestream also replicates continuously, with an
RPO of about a second (§6).

---

## 4. Restore Drill (STORE-03 Gate)

**Run this before any public write endpoint accepts traffic** (D-12). Complete the
Drill Log below and commit the updated runbook.

Run it from a workstation, as your operator identity (the same AWS profile CDK uses,
e.g. `AWS_PROFILE=rainhead`), with `NOTES_BACKUP_BUCKET` set to the CDK output
`BackupBucketName`. The Fly Machine has no AWS CLI; its own drill is §6's.

### 4a. List recent backups

```bash
aws s3 ls s3://$NOTES_BACKUP_BUCKET/backups/ | tail -5
```

### 4b. Download the most recent snapshot

```bash
export LATEST_KEY=$(aws s3 ls s3://$NOTES_BACKUP_BUCKET/backups/ \
  | sort | tail -1 | awk '{print $4}')
aws s3 cp \
  "s3://$NOTES_BACKUP_BUCKET/backups/$LATEST_KEY" \
  /tmp/test-restore.db.gz
```

### 4c. Decompress

```bash
gunzip -k /tmp/test-restore.db.gz
# Produces /tmp/test-restore.db
```

### 4d. Verify the restored DB

```bash
python3 - <<'EOF'
import sqlite3
conn = sqlite3.connect("/tmp/test-restore.db")
tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
print("Tables:", [t[0] for t in tables])
notes = conn.execute("SELECT count(*) FROM notes").fetchone()
print("Note count:", notes[0])
version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
print("Schema version:", version[0])
conn.close()
print("RESTORE VERIFIED OK")
EOF
```

**Expected output (post-bootstrap):**
```
Tables: ['notes', 'note_revisions', 'alembic_version']
Note count: <N>
Schema version: 0001
RESTORE VERIFIED OK
```

### 4e. Clean up

```bash
rm /tmp/test-restore.db /tmp/test-restore.db.gz
```

### Drill Log

Append a row each time the drill is completed before the phase gate is closed.

| Date | Operator | Note count | Schema version | Result |
|------|----------|------------|----------------|--------|
| 2026-07-03 | Peter (via Claude) | 3 (live) == 3 (restored) | 0001 == 0001 | PASS ✅ |
| 2026-07-04 | Peter | re-run on the live 178-08 deployment before opening writes (WRITE-04) | counts/version not captured in-session | PASS ✅ |

| 2026-10-24 | Peter (via Claude) | 16 (live on Fly) == 16 (restored), both drills | 0004 == 0004 | PASS ✅ |

Drill details: snapshot `backups/notes_20260703_211606.db.gz` from `beeatlasstack-authoritativebackupbucket144dcc85-q0yzx52wsvse`, restored into a scratch DB; live vs restored matched on note count (3), `alembic_version` (0001), and table set (`notes`, `note_revisions`, `alembic_version`). Verified with `uv run python` (maderas has no `sqlite3` CLI). **STORE-03 / WRITE-04 launch gate satisfied.**

The 2026-10-24 row is the first drill against the Fly Machine, the day after cutover, run both ways. This section's procedure restored the Machine's hourly snapshot `backups/notes_20261024_220000.db.gz`: 16 notes, 16 revisions, schema 0004, `PRAGMA integrity_check` ok. §6's `fly/restore-drill.sh` restored the Litestream replica and matched the live store on every table's row count and row hash.

---

## 5. Nightly-Isolation Proof (STORE-04)

This demonstrates that a full `nightly.sh` pipeline run does NOT touch `notes.db`
or the backup bucket — confirming physical and IAM separation (D-17).

The proof below was recorded on maderas in 2026-07, when the nightly and the store
shared a host. They no longer do: the nightly runs on Hostess, which never holds the
store and reads the Machine's published notes instead
([ADR 0046](../adr/0046-the-nightly-runs-on-hostess-and-the-machine-keeps-the-interactive-parts.md)).

### 5a. Record pre-nightly baselines

```bash
# On maderas, before starting the nightly
sha256sum ~/beeatlas-store/notes.db
stat -c '%y' ~/beeatlas-store/notes.db

# Snapshot of backup bucket objects (count + latest key)
aws --profile beeatlas s3 ls s3://$NOTES_BACKUP_BUCKET/backups/ | wc -l
aws --profile beeatlas s3 ls s3://$NOTES_BACKUP_BUCKET/backups/ | sort | tail -1
```

**Baseline captured 2026-07-03 (pre first real nightly):**
- `notes.db` sha256 = `dba84d52b2120e1fcce57980d23208c779092bed823f46cc497351919c0f7478`
- `notes.db` mtime = `2026-07-03 14:15:46 -0700`
- backup bucket objects = 1 (`backups/notes_20260703_211606.db.gz`)
- Structural check: `grep -c "beeatlas-store\|AuthoritativeBackup\|<bucket>" nightly.sh` → **0** (the pipeline never names the store or backup bucket; `notes.db` is outside every path the nightly writes: `/tmp/beeatlas.duckdb`, `/tmp/beeatlas-export/`, `s3://sitebucket/{data,db,raw}`).
- **Post-nightly confirmation — 2026-07-03: PASS ✅.** A full `nightly.sh` was run on maderas (exit 0; dbt build + exports → `s3://sitebucket/data/`, CloudFront invalidation, DuckDB backup → `s3://sitebucket/db/`). After the run:
  - `notes.db` sha256 = `dba84d52b2120e1fcce57980d23208c779092bed823f46cc497351919c0f7478` (**unchanged**)
  - `notes.db` mtime = `2026-07-03 14:15:46 -0700` (**unchanged**)
  - backup bucket objects = 1 (**unchanged**)
  - The nightly could neither reach nor overwrite the authoritative store or its backups. **STORE-04 physical + IAM isolation demonstrated.**

### 5b. Run a full nightly pipeline

```bash
bash ~/dev/beeatlas/data/nightly.sh
```

### 5c. Confirm store and backup bucket are untouched

```bash
# notes.db sha256 and mtime must be UNCHANGED
sha256sum /opt/beeatlas-store/notes.db
ls -la /opt/beeatlas-store/notes.db

# Backup bucket object count must be UNCHANGED (no new objects from nightly.sh)
aws --profile beeatlas s3 ls s3://$NOTES_BACKUP_BUCKET/backups/ | wc -l
aws --profile beeatlas s3 ls s3://$NOTES_BACKUP_BUCKET/backups/ | sort | tail -1
```

**What to look for:**
- The sha256 hash of `notes.db` must be identical before and after the nightly run.
- The mtime of `notes.db` must be unchanged.
- The backup bucket object count must be identical (the nightly has no IAM access to
  the backup bucket — structural boundary; `pipelineUser` has `PutObject + GetObject`
  only on the backup bucket, granted explicitly in plan 177-02; `nightly.sh` never
  references `NOTES_BACKUP_BUCKET`).

**Why this matters:** STORE-04 proves that the pipeline cannot accidentally overwrite
or delete authoritative data. The `s3 cp --recursive` calls in `nightly.sh` target
`$EXPORT_DIR/feeds/`, `$EXPORT_DIR/species-maps/`, and `$EXPORT_DIR/place-maps/` (all
under `/tmp/beeatlas-export/`) — none of these paths can reach `/opt/beeatlas-store/`.

---

## 6. Litestream (Continuous Replication, on Fly)

On the Fly Machine the store is also replicated continuously (beeatlas-lwqi): the write
API runs under `litestream replicate -exec` ([`fly/start.sh`](../../fly/start.sh),
[`fly/litestream.yml`](../../fly/litestream.yml)), which ships each committed write to
`s3://<AuthoritativeBackupBucket>/replica/notes.db` within about a second. The hourly
snapshots of §3 go on beside it, as a second, simpler copy.

- **RPO:** about a second, while S3 is reachable. Measured in the image against an
  S3-compatible stand-in by committing a row every 50 ms and SIGKILLing the Machine:
  the restore lacked the last five rows, a quarter of a second of writes. During an S3
  outage the API still accepts notes; Litestream keeps them on the volume and ships
  them when S3 returns, so for that window the volume (and Fly's daily volume
  snapshot) is the only copy. A chosen trade, as salishsea's: refusing writes on
  replica lag would need Litestream watched from outside.
- **A fresh volume restores itself.** Before the API starts, `litestream restore
  -if-db-not-exists` brings the store back from the replica. With neither a store nor
  a replica the API stays down rather than start an empty store, which the next
  nightly would publish as a site with nobody's notes.
- **No unreplicated writes.** A Machine without `NOTES_REPLICA_URL` runs the API with
  writes refused.
- **Its own key.** Litestream deletes old WAL segments, which the pipeline user may
  not, so it has its own IAM user, `beeatlas-notes-replica`, with rights under
  `replica/` only ([`infra/lib/beeatlas-stack.ts`](../../infra/lib/beeatlas-stack.ts)).
  The bucket's versioning keeps anything it deletes for 180 days.

**Drill:** on the Machine, as `app`, with the replica's key in the environment:

```sh
AWS_ACCESS_KEY_ID=$NOTES_REPLICA_AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY=$NOTES_REPLICA_AWS_SECRET_ACCESS_KEY \
    bash /app/fly/restore-drill.sh
```

It restores the latest replicated state into a scratch file, never over the store, and
compares every table's row count and row hash with the live store.

---

## 7. Phase-179 Read Path

The Phase-179 nightly harvest opens `notes.db` **read-only in WAL mode** (`?mode=ro`,
D-16). This requires:

1. The WAL sidecars (`notes.db-wal`, `notes.db-shm`) must exist alongside `notes.db`.
   They are created the first time the app writes. Run the bootstrap (§2) and start the
   app at least once before running the Phase-179 harvest.
2. The harvest opens the DB directly as a file — no HTTP call to the app; the app need
   not be running during the nightly.
3. The directory containing `notes.db` must be readable by the pipeline user (confirm
   with `ls -la /opt/beeatlas-store/`).

The read-only WAL access pattern (`sqlite3.connect(f"file:{path}?mode=ro", uri=True)`)
is the same API used by `backup_notes.py` — both open the store without acquiring write
locks, so the app can continue serving writes concurrently.

---

*Last updated: 2026-07-03 (plan 177-06)*
