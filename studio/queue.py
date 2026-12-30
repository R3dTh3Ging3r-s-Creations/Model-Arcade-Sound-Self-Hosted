"""Durable job queue for local audio generation."""

from contextlib import closing, contextmanager, nullcontext
import json
from pathlib import Path
import re
import sqlite3
from threading import Event
from uuid import uuid4

from .stable_medium_sfx import MODEL as MEDIUM_SFX_MODEL, is_medium_sfx
from .sfx_master import SFX_RATE, SfxMasterStore, is_long_sfx
from .ace_duration import ACE_DEFAULT_SEED, accepts_duration, accepts_seed, ACE_DURATIONS, ACE_MODEL, ACE_MODELS, ACE_XL_MODEL, ACE_GPU_MODELS, supports_ace_pcm24, RATE as ACE_RATE, ace_pcm24_byte_limit, expected_frames
from .master_files import MAX_MASTER_SECONDS, Master, MasterCancelled, MasterStore
from .song_profiles import HEART_MODEL, HEART_RL_VARIANTS, SONG_PROFILES, YUE_MODEL, supports_heart_pcm24
from .domain import WOOSH_MODEL
from .native_guest_cap import apply_cap, ensure_cap_schema, read_cap
from .queue_policy import CREATOR_QUEUE_REASON, DispatchCandidate, choose_dispatch
from .stable_open_small_profile import MODEL as SMALL_OPEN_MODEL, RATE as SMALL_OPEN_RATE, is_small_open
from .small_music_24 import (MODEL as SMALL_MUSIC_24_MODEL, byte_limit as small_music_byte_limit,
                             matches_recipe as is_small_music_24, check_shape as check_small_music_24)


# This legacy worker must opt in to each model explicitly. Adding a catalog
# entry does not give this worker permission to claim or recover its jobs.

_PREVIEW_MODEL_IDS = ("small-sfx-cpu", "small-music-cpu")
_EXACT_LOCAL_CPU_MODEL_IDS = frozenset((*_PREVIEW_MODEL_IDS, SMALL_MUSIC_24_MODEL))


class QueueFull(ValueError):
    """An owner reached a queue or storage limit."""
    def __init__(self, message="Studio limit reached", code="library_limit"):
        super().__init__(message)
        self.code = code


class VariationSourceUnavailable(LookupError):
    """Missing, not ready, or not owned; never reveal which."""


class VariationRecipeMismatch(ValueError):
    """The same-recipe, new-seed contract was not met."""


# Store an explicit relationship outside the worker recipe. A historical
# source ID can remain identifiable in its owner's jobs even after expiry.
_VARIATION_SELECT = """(SELECT v.source_id FROM job_variations v
    WHERE v.job_id=jobs.id) AS variation_of"""
_LYRIC_REVISION_SELECT = """(SELECT json_object('id', l.draft_id,
    'revision', l.revision, 'origin', l.origin) FROM job_lyric_revisions l
    WHERE l.job_id=jobs.id) AS lyric_revision"""
_JOB_PROVENANCE = (f"{_VARIATION_SELECT},{_LYRIC_REVISION_SELECT},"
                   "(SELECT profile FROM job_render_profiles WHERE job_id=jobs.id) AS render_profile")


_BATCH_FIELD = "(SELECT b.{} FROM job_batch_takes b WHERE b.job_id=jobs.id)"
_JOB_BATCH = (
    _BATCH_FIELD.format("batch_id") + " AS batch_id,"
    + _BATCH_FIELD.format("take_number") + " AS take_number,"
    + "(SELECT count(*) FROM job_batch_takes WHERE batch_id="
    + _BATCH_FIELD.format("batch_id") + ") AS batch_size"
)


class ExpiredTake(ValueError):
    """An owner replayed an exact request whose result is quarantined."""


class Store:
    """Use a separate short-lived SQLite connection per operation.

    The single fixture worker must call recover only after any old worker is
    stopped. Generation happens outside transactions. State and the bounded
    output are published in one transaction, fenced by job and attempt.
    """

    MAX_WAV_BYTES = 2 * 1024 * 1024

    def __init__(self, path: str | Path, *, active_limit: int = 8, stored_limit: int = 128,
                 fixture_priority_owners: frozenset[str] = frozenset(), native_guest_cap: bool = False):
        if type(native_guest_cap) is not bool:
            raise ValueError("Expected explicit native guest cap enablement")
        self._native_guest_cap = native_guest_cap
        # Internal fixture-only opt-in, never derived from prompts or API input.
        if (not isinstance(fixture_priority_owners, frozenset)
                or any(not isinstance(owner, str) or not owner
                       for owner in fixture_priority_owners)):
            raise ValueError("Expected a frozen set of fixture priority owners")
        self._fixture_priority_owners = json.dumps(sorted(fixture_priority_owners)) if fixture_priority_owners else None
        self.working_bytes = 8 * 1024**3
        self.retained_bytes = 16 * 1024**3
        self.render_builds = {}
        self.work_available = Event()
        self.path = Path(path)
        self.active_limit = active_limit
        self.stored_limit = stored_limit
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    position INTEGER PRIMARY KEY AUTOINCREMENT,
                    id TEXT NOT NULL UNIQUE,
                    owner TEXT NOT NULL,
                    request_key TEXT NOT NULL,
                    recipe TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN
                        ('queued','running','ready','cancelled','failed')),
                    attempt INTEGER NOT NULL DEFAULT 0,
                    audio BLOB,
                    UNIQUE(owner, request_key),
                    CHECK ((status = 'ready') = (audio IS NOT NULL))
                );
                CREATE TABLE IF NOT EXISTS job_workspace_archive (
                    job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS jobs_owner_history ON jobs(owner,position);
                CREATE TABLE IF NOT EXISTS job_render_profiles (
                    job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
                    profile TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS job_variations (
                    job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
                    source_id TEXT NOT NULL CHECK(length(source_id)=32 AND source_id!=job_id)
                );
                CREATE TABLE IF NOT EXISTS job_lyric_revisions (
                    job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
                    draft_id TEXT NOT NULL CHECK(length(draft_id)=32),
                    revision INTEGER NOT NULL CHECK(revision > 0),
                    origin TEXT NOT NULL CHECK(origin IN ('submitted','inherited'))
                );
                CREATE TABLE IF NOT EXISTS job_batches (
                    id TEXT PRIMARY KEY NOT NULL,
                    owner TEXT NOT NULL, request_key TEXT NOT NULL, fingerprint TEXT NOT NULL,
                    UNIQUE(owner, request_key)
                );
                CREATE TABLE IF NOT EXISTS job_batch_takes (
                    batch_id TEXT NOT NULL REFERENCES job_batches(id) ON DELETE CASCADE,
                    take_number INTEGER NOT NULL CHECK(take_number BETWEEN 1 AND 3),
                    job_id TEXT NOT NULL UNIQUE,
                    PRIMARY KEY(batch_id, take_number)
                );
                CREATE TABLE IF NOT EXISTS sound_edits (
                    job_id TEXT PRIMARY KEY REFERENCES jobs(id),
                    recipe TEXT NOT NULL,
                    revision INTEGER NOT NULL CHECK(revision > 0)
                );
                CREATE TABLE IF NOT EXISTS kept_takes (
                    position INTEGER PRIMARY KEY AUTOINCREMENT,
                    id TEXT NOT NULL UNIQUE,
                    job_id TEXT NOT NULL UNIQUE REFERENCES jobs(id) ON DELETE RESTRICT,
                    metadata TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0)
                );
                CREATE TABLE IF NOT EXISTS kept_sound_versions (
                    id TEXT NOT NULL UNIQUE,
                    take_id TEXT NOT NULL REFERENCES kept_takes(id) ON DELETE RESTRICT,
                    saved_revision INTEGER NOT NULL CHECK(saved_revision > 0),
                    recipe TEXT NOT NULL,
                    PRIMARY KEY(take_id, saved_revision)
                );
                CREATE TABLE IF NOT EXISTS current_project_audio (
                    owner TEXT PRIMARY KEY NOT NULL,
                    take_id TEXT NOT NULL REFERENCES kept_takes(id) ON DELETE RESTRICT,
                    version_id TEXT REFERENCES kept_sound_versions(id) ON DELETE RESTRICT
                );
                CREATE TABLE IF NOT EXISTS current_project_items (
                    position INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner TEXT NOT NULL,
                    take_id TEXT NOT NULL REFERENCES kept_takes(id) ON DELETE RESTRICT,
                    version_id TEXT REFERENCES kept_sound_versions(id) ON DELETE RESTRICT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS project_exact_item
                    ON current_project_items(owner,take_id,COALESCE(version_id,''));
                CREATE INDEX IF NOT EXISTS project_order
                    ON current_project_items(owner,position);
                CREATE TABLE IF NOT EXISTS collections (
                    id TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    name TEXT NOT NULL,
                    name_key TEXT NOT NULL,
                    UNIQUE(owner, name_key)
                );
                CREATE TABLE IF NOT EXISTS collection_members (
                    collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE RESTRICT,
                    take_id TEXT NOT NULL REFERENCES kept_takes(id) ON DELETE RESTRICT,
                    PRIMARY KEY(collection_id, take_id)
                );
                CREATE INDEX IF NOT EXISTS jobs_by_owner ON jobs (owner, position);
                CREATE INDEX IF NOT EXISTS jobs_by_status ON jobs (status, position);
            """)

        self._upgrade_file_results()
        self._upgrade_kept_takes()
        self._upgrade_master_duration()
        self._ensure_take_completion_tracking()
        self._ensure_pcm24()
        self._ensure_retention_state()
        if self._native_guest_cap:
            with self._write() as db:
                ensure_cap_schema(db)
        if self._fixture_priority_owners is not None:
            with self._write() as db:
                db.execute("""
                    CREATE TABLE IF NOT EXISTS fixture_dispatch_state (
                        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                        priority_streak INTEGER NOT NULL CHECK(priority_streak BETWEEN 0 AND 2)
                    )
                """)

    def _ensure_pcm24(self):
        with closing(self._connect()) as db:
            if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='job_pcm24'").fetchone():
                return
        with self._write() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS job_pcm24 (
                    job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
                    master_hash TEXT NOT NULL REFERENCES audio_masters(sha256) ON DELETE RESTRICT
                )
            """)


    def _ensure_take_completion_tracking(self):
        """Stamp only new ready transitions; legacy rows have no assumed age."""
        with closing(self._connect()) as db:
            if db.execute("""
                SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='record_take_completion'
            """).fetchone():
                return
        with self._write() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS take_completion (
                    job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
                    completed_at INTEGER NOT NULL CHECK(completed_at >= 0)
                )
            """)
            db.execute("""
                CREATE INDEX IF NOT EXISTS take_completion_by_time
                ON take_completion(completed_at, job_id)
            """)
            db.execute("""
                CREATE TRIGGER IF NOT EXISTS record_take_completion
                AFTER UPDATE OF status ON jobs
                WHEN OLD.status='running' AND NEW.status='ready'
                BEGIN
                    INSERT INTO take_completion(job_id,completed_at)
                    VALUES(NEW.id,CAST(strftime('%s','now') AS INTEGER))
                    ON CONFLICT(job_id) DO NOTHING;
                END
            """)

    def _ensure_retention_state(self):
        with closing(self._connect()) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='view' AND name='visible_jobs'").fetchone():
                return
        with self._write() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS take_quarantine (
                    job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
                    window_utc INTEGER NOT NULL CHECK(window_utc >= 0)
                )
            """)
            db.execute("""
                CREATE VIEW IF NOT EXISTS visible_jobs AS
                SELECT j.* FROM jobs j WHERE NOT EXISTS (
                    SELECT 1 FROM take_quarantine q WHERE q.job_id=j.id)
            """)

    @property
    def master_root(self):
        return self.path.with_name(self.path.name + ".masters")

    def _upgrade_file_results(self):
        with closing(self._connect()) as db:
            if "master_hash" in {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}:
                return
            # Keep child tables pointing at jobs, not at a renamed legacy table.
            # Foreign-key enforcement is disabled on this migration connection
            # only; the transaction must pass foreign_key_check before commit.
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("BEGIN IMMEDIATE")
            try:
                columns = {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}
                if "master_hash" in columns:
                    db.commit()
                    return
                db.execute("""
                    CREATE TABLE audio_masters (
                        sha256 TEXT PRIMARY KEY NOT NULL,
                        size INTEGER NOT NULL CHECK(size>0),
                        channels INTEGER NOT NULL CHECK(channels IN (1,2)),
                        sample_rate INTEGER NOT NULL CHECK(sample_rate BETWEEN 1 AND 48000),
                        frames INTEGER NOT NULL CHECK(frames BETWEEN 1 AND 180*sample_rate)
                    )
                """)
                db.execute("""
                    CREATE TABLE jobs_file_results (
                        position INTEGER PRIMARY KEY AUTOINCREMENT,
                        id TEXT NOT NULL UNIQUE, owner TEXT NOT NULL,
                        request_key TEXT NOT NULL, recipe TEXT NOT NULL,
                        status TEXT NOT NULL CHECK(status IN ('queued','running','ready','cancelled','failed')),
                        attempt INTEGER NOT NULL DEFAULT 0,
                        audio BLOB, gpu_count INTEGER CHECK(gpu_count IN (1,2)),
                        master_hash TEXT REFERENCES audio_masters(sha256) ON DELETE RESTRICT,
                        UNIQUE(owner, request_key),
                        CHECK ((status='ready') = (audio IS NOT NULL OR master_hash IS NOT NULL)),
                        CHECK (audio IS NULL OR master_hash IS NULL)
                    )
                """)
                highest = db.execute("SELECT seq FROM sqlite_sequence WHERE name='jobs'").fetchone()
                gpu_column = "gpu_count" if "gpu_count" in columns else "NULL"
                db.execute("""
                    INSERT INTO jobs_file_results(position,id,owner,request_key,recipe,status,attempt,audio,gpu_count)
                    SELECT position,id,owner,request_key,recipe,status,attempt,audio,
                """+gpu_column+" FROM jobs")
                db.execute("DROP TABLE jobs")
                db.execute("ALTER TABLE jobs_file_results RENAME TO jobs")
                if highest:
                    if not db.execute("UPDATE sqlite_sequence SET seq=max(seq,?) WHERE name='jobs'",
                                      (highest[0],)).rowcount:
                        db.execute("INSERT INTO sqlite_sequence(name,seq) VALUES ('jobs',?)", (highest[0],))
                db.execute("CREATE INDEX jobs_by_owner ON jobs (owner,position)")
                db.execute("CREATE INDEX jobs_by_status ON jobs (status,position)")
                if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise ValueError("Cannot migrate job storage with invalid references")
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def _upgrade_master_duration(self):
        """Widen the file-backed descriptor limit without moving audio."""
        schema = "SELECT sql FROM sqlite_schema WHERE type='table' AND name='audio_masters'"
        with closing(self._connect()) as db:
            if f"{MAX_MASTER_SECONDS}*sample_rate" in db.execute(schema).fetchone()[0]:
                return
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("BEGIN IMMEDIATE")
            try:
                definition = db.execute(schema).fetchone()[0]
                if f"{MAX_MASTER_SECONDS}*sample_rate" not in definition:
                    if definition.count("180*sample_rate") != 1:
                        raise ValueError("Unknown audio_masters duration constraint")
                    db.execute(f"""
                        CREATE TABLE audio_masters_duration (
                            sha256 TEXT PRIMARY KEY NOT NULL,
                            size INTEGER NOT NULL CHECK(size>0),
                            channels INTEGER NOT NULL CHECK(channels IN (1,2)),
                            sample_rate INTEGER NOT NULL CHECK(sample_rate BETWEEN 1 AND 48000),
                            frames INTEGER NOT NULL CHECK(frames BETWEEN 1 AND {MAX_MASTER_SECONDS}*sample_rate)
                        )
                    """)
                    db.execute("""
                        INSERT INTO audio_masters_duration(sha256,size,channels,sample_rate,frames)
                        SELECT sha256,size,channels,sample_rate,frames FROM audio_masters
                    """)
                    db.execute("DROP TABLE audio_masters")
                    db.execute("ALTER TABLE audio_masters_duration RENAME TO audio_masters")
                if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise ValueError("Cannot widen master duration with invalid references")
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def _upgrade_kept_takes(self):
        with closing(self._connect()) as db:
            if "owner" in {r["name"] for r in db.execute("PRAGMA table_info(kept_takes)")}:
                return
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("BEGIN IMMEDIATE")
            try:
                if "owner" in {r["name"] for r in db.execute("PRAGMA table_info(kept_takes)")}:
                    db.commit()
                    return
                db.execute("""
                    CREATE TABLE kept_takes_retained (
                        position INTEGER PRIMARY KEY AUTOINCREMENT,
                        id TEXT NOT NULL UNIQUE, job_id TEXT NOT NULL UNIQUE,
                        owner TEXT NOT NULL, recipe TEXT NOT NULL,
                        metadata TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0) DEFAULT 1,
                        audio BLOB, master_hash TEXT REFERENCES audio_masters(sha256) ON DELETE RESTRICT,
                        CHECK ((audio IS NOT NULL) != (master_hash IS NOT NULL))
                    )
                """)
                old_count = db.execute("SELECT count(*) FROM kept_takes").fetchone()[0]
                db.execute("""
                    INSERT INTO kept_takes_retained
                    (position,id,job_id,owner,recipe,metadata,revision,audio,master_hash)
                    SELECT t.position,t.id,t.job_id,j.owner,json_remove(j.recipe,'$.lyrics'),t.metadata,t.revision,j.audio,j.master_hash
                    FROM kept_takes t JOIN jobs j ON j.id=t.job_id AND j.status='ready'
                """)
                if old_count != db.execute("SELECT count(*) FROM kept_takes_retained").fetchone()[0]:
                    raise ValueError("Cannot migrate incomplete kept takes")
                db.execute("DROP TABLE kept_takes")
                db.execute("ALTER TABLE kept_takes_retained RENAME TO kept_takes")
                db.execute("CREATE INDEX kept_takes_by_owner ON kept_takes (owner,position)")
                if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise ValueError("Cannot migrate kept takes with invalid references")
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.execute("PRAGMA foreign_keys=ON")
        db.row_factory = sqlite3.Row
        return db

    @contextmanager
    def _write(self, *, wake_worker=False):
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
                if wake_worker and db.total_changes:
                    self.work_available.set()
            except BaseException:
                db.rollback()
                raise

    @staticmethod
    def _job(row):
        if row is None:
            return None
        job = {"id": row["id"], "status": row["status"],
               "recipe": json.loads(row["recipe"]), "attempt": row["attempt"]}
        if "render_profile" in row.keys() and row["render_profile"]:
            job["render"] = json.loads(row["render_profile"])
        if "variation_of" in row.keys() and row["variation_of"] is not None:
            job["variation_of"] = row["variation_of"]
        if "lyric_revision" in row.keys() and row["lyric_revision"] is not None:
            job["lyric_revision"] = json.loads(row["lyric_revision"])
        if row["status"] == "queued" and row["gpu_count"] is not None:
            job["waiting_for_gpus"] = row["gpu_count"]
        if "batch_id" in row.keys() and row["batch_id"] is not None:
            job.update(batch_id=row["batch_id"], take_number=row["take_number"], batch_size=row["batch_size"])
        return job

    @staticmethod
    def _resolve_lyric_revision(db, owner, recipe, lyric_reference):
        if lyric_reference is None:
            return None
        draft_id, revision = lyric_reference
        saved = db.execute("""
            SELECT r.lyrics FROM lyric_drafts d
            JOIN lyric_draft_revisions r ON r.draft_id=d.id AND r.revision=?
            WHERE d.owner=? AND d.id=?
        """, (revision, owner, draft_id)).fetchone()
        if (saved is None or recipe.get("kind") != "music" or recipe.get("mode") != "lyrics"
                or saved["lyrics"].strip() != recipe.get("lyrics")):
            raise ValueError("Invalid resolved lyric draft reference")
        return {"id": draft_id, "revision": revision, "origin": "submitted"}

    def native_guest_cap(self):
        if not self._native_guest_cap:
            raise PermissionError("Native guest cap is disabled")
        with closing(self._connect()) as db:
            return read_cap(db)

    def update_native_guest_cap(self, active_jobs, *, expected_revision, actor_id):
        """Trusted native route only; caller must establish current owner authority."""
        if not self._native_guest_cap:
            raise PermissionError("Native guest cap is disabled")
        with self._write() as db:
            return apply_cap(db, active_jobs, expected_revision=expected_revision, actor_id=actor_id)

    def _submission_active_limit(self, db, owner):
        if self._native_guest_cap and owner.startswith("studio-guest:"):
            return read_cap(db).active_jobs
        return self.active_limit

    def usage(self, db, owner):
        """Logical bytes per take. Archived originals still consume storage."""
        usage = db.execute("""
            SELECT coalesce(sum(CASE WHEN a.job_id IS NULL THEN bytes ELSE 0 END),0),
                   coalesce(sum(bytes),0), count(a.job_id),
                   count(CASE WHEN j.status IN ('queued','running') THEN 1 END)
              FROM (SELECT j.id,j.status,
                       coalesce(length(j.audio),0)+coalesce(m.size,0)+coalesce(p.size,0) AS bytes
                    FROM jobs j LEFT JOIN audio_masters m ON j.master_hash=m.sha256
                    LEFT JOIN job_pcm24 x ON x.job_id=j.id
                    LEFT JOIN audio_masters p ON p.sha256=x.master_hash WHERE j.owner=?) j
              LEFT JOIN job_workspace_archive a ON a.job_id=j.id
        """, (owner,)).fetchone()
        return dict(working_bytes=usage[0], retained_bytes=usage[1], archived=usage[2], active=usage[3],
                    active_limit=self._submission_active_limit(db,owner),
                    working_limit=self.working_bytes, retained_limit=self.retained_bytes)

    def _check_submission_quota(self, db, owner, count):
        if self.render_builds:
            usage = self.usage(db, owner)
            active = usage["active"]
            # Worst case 240 s at 48 kHz stereo, 16-bit playback plus 24-bit master.
            reserve = (active + count) * 128 * 1024**2
            if usage["retained_bytes"] + reserve > self.retained_bytes:
                raise QueueFull("Retained audio storage is full. Archiving keeps files on disk.", "storage_full")
            if usage["working_bytes"] + reserve > self.working_bytes:
                raise QueueFull("Working audio budget reached. Archive unused takes to make room.", "workspace_full")
        else:
            total, active = db.execute("""
                SELECT count(*), count(CASE WHEN status IN ('queued','running') THEN 1 END)
                FROM jobs WHERE owner=?
            """, (owner,)).fetchone()
            if total + count > self.stored_limit:
                raise QueueFull("Your Studio job history is full. Ask the Studio administrator for help. "
                                "Existing jobs and takes are unchanged.", "history_full")
        if active + count > self._submission_active_limit(db, owner):
            raise QueueFull("You have too many active jobs. Wait for one to finish, then try again.", "active_limit")

    def archive_take(self, owner, job_id, archived):
        """Only change Takes membership. All files, references and receipts survive."""
        from .job_origin import has_dedicated_origin, has_browser_origin
        with self._write() as db:
            if has_dedicated_origin(db,job_id) or has_browser_origin(db,job_id):
                return False
            if not db.execute("SELECT 1 FROM visible_jobs WHERE owner=? AND id=? AND status='ready'",
                              (owner,job_id)).fetchone():
                return False
            if archived:
                if db.execute("""SELECT 1 FROM kept_takes WHERE job_id=?
                     UNION ALL SELECT 1 FROM sound_edits WHERE job_id=?
                     UNION ALL SELECT 1 FROM job_variations WHERE job_id=? OR source_id=?""",
                              (job_id,)*4).fetchone():
                    raise ValueError("This take has a saved edit, Library or variation link. It stays in Takes.")
                db.execute("INSERT OR IGNORE INTO job_workspace_archive VALUES(?)", (job_id,))
            else:
                db.execute("DELETE FROM job_workspace_archive WHERE job_id=?", (job_id,))
                if self.usage(db,owner)["working_bytes"] > self.working_bytes:
                    raise ValueError("Archive another take first to make room.")
            return True

    def take_page(self, owner, *, before=None, archived=False, summary=False, dedicated=False):
        from .job_origin import ordinary_job_predicate
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            where = "jobs.owner=? AND " + ("EXISTS" if archived else "NOT EXISTS") + (
                "(SELECT 1 FROM job_workspace_archive a WHERE a.job_id=jobs.id)")
            if not dedicated:
                where += " AND " + ordinary_job_predicate(db,"jobs")
            params = [owner]
            result = {"usage":self.usage(db,owner)}
            if summary:
                # No prompts, lyrics or settings while the queue is unchanged.
                result["active"] = [dict(row) for row in db.execute(
                    f"SELECT id,status,attempt FROM visible_jobs jobs WHERE {where} "
                    "AND status IN ('queued','running') ORDER BY position DESC", params)]
                return result
            if before:
                cursor = db.execute(f"SELECT position FROM visible_jobs jobs WHERE {where} AND id=?",
                                    (owner,before)).fetchone()
                if not cursor:
                    return None
                where += " AND jobs.position<?"
                params.append(cursor[0])
            columns=f"id,status,recipe,attempt,gpu_count,{_JOB_PROVENANCE},{_JOB_BATCH}"
            rows = db.execute(f"SELECT {columns} FROM visible_jobs jobs WHERE {where} "
                              "ORDER BY position DESC LIMIT 27", params).fetchall()
            jobs = [self._job(row) for row in rows]
            size = 24
            while size<len(jobs) and jobs[size].get("batch_id") and jobs[size]["batch_id"]==jobs[size-1].get("batch_id"):
                size+=1
            result.update(jobs=jobs[:size], more=jobs[size-1]["id"] if size<len(jobs) else None)
            if not before and not archived:
                seen={j["id"] for j in result["jobs"]}
                for row in db.execute(f"SELECT {columns} FROM visible_jobs jobs WHERE {where} "
                                      "AND status IN ('queued','running') ORDER BY position DESC",params):
                    if row["id"] not in seen:
                        result["jobs"].append(self._job(row))
            return result

    @staticmethod
    def _record_lyric_revision(db, job_id, revision):
        if revision is not None:
            db.execute("INSERT INTO job_lyric_revisions(job_id,draft_id,revision,origin) VALUES (?,?,?,?)",
                       (job_id, revision["id"], revision["revision"], revision["origin"]))

    @classmethod
    def _replay_batch(cls, db, owner, key, fingerprint):
        batch = db.execute("SELECT id,fingerprint FROM job_batches WHERE owner=? AND request_key=?",
                           (owner, key)).fetchone()
        if batch is None:
            return None
        if batch["fingerprint"] != fingerprint:
            raise ValueError("Idempotency key already used for a different batch")
        takes = db.execute(f"""
            SELECT jobs.id,jobs.status,jobs.recipe,jobs.attempt,jobs.gpu_count,{_JOB_PROVENANCE},
                   b.batch_id,b.take_number,b.job_id,
                   (SELECT count(*) FROM job_batch_takes WHERE batch_id=b.batch_id) AS batch_size
            FROM job_batch_takes b LEFT JOIN visible_jobs AS jobs ON jobs.id=b.job_id AND jobs.owner=?
            WHERE b.batch_id=? ORDER BY b.take_number
        """, (owner, batch["id"])).fetchall()
        # A completed receipt never re-creates a later expired job.
        return {"batch_id": batch["id"], "jobs": [
            cls._job(row) if row["id"] is not None else
            {"id": row["job_id"], "status": "expired", "batch_id": batch["id"], "take_number": row["take_number"], "batch_size": row["batch_size"]}
            for row in takes]}

    def replay_batch(self, owner, key, fingerprint):
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            return self._replay_batch(db, owner, key, fingerprint)

    def _record_render(self, db, job_id, recipe, automatic, label=None):
        model = recipe.get("model")
        if model not in self.render_builds:
            return None
        from .ace_duration import ACE_FULL_STEP_MODELS, ACE_FIXED_MUSIC
        profile = dict(model=model, build=self.render_builds[model], seed=recipe["seed"],
                       automatic_seed=automatic)
        if label:
            profile["label"] = label
        if model in ACE_MODELS:
            profile.update({k: recipe.get(k, v) for k, v in ACE_FIXED_MUSIC.items()})
            profile["vocal_language"] = recipe.get("vocal_language", "en") if recipe["mode"]=="lyrics" else "unknown"
            profile["steps"] = 50 if model in ACE_FULL_STEP_MODELS else 8
        elif model.startswith(("small-", "stable-audio-3-medium")):
            profile["steps"] = 8
        db.execute("INSERT INTO job_render_profiles VALUES(?,?)", (job_id, json.dumps(profile)))
        return profile

    def submit_batch(self, owner, key, fingerprint, recipes, *, reserve_gpus=None, lyric_reference=None,
                     before_insert=None):
        if (not isinstance(owner, str) or not owner or not isinstance(key, str) or not key
                or len(recipes) not in (2, 3) or reserve_gpus not in (None, 1)):
            raise ValueError("Invalid batch admission")
        if self._native_guest_cap and owner.startswith("studio-guest:"):
            raise ValueError("Guest requests cannot contain batches")
        if key.startswith("studio:v1:owner-range:"):
            raise PermissionError("Dedicated owner keys cannot submit batches")
        with self._write(wake_worker=True) as db:
            accepted = self._replay_batch(db, owner, key, fingerprint)
            if accepted is not None:
                return accepted
            if db.execute("SELECT 1 FROM jobs WHERE owner=? AND request_key=?", (owner, key)).fetchone():
                raise ValueError("Idempotency key already used for a single job")
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stable_open_owner_range_receipts'").fetchone():
                raise PermissionError("Use a separate local database")
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stable_open_owner_mcp_receipts'").fetchone():
                raise PermissionError("Use a separate local database")
            self._check_submission_quota(db, owner, len(recipes))
            if before_insert is not None:
                before_insert(db)
            batch_id = uuid4().hex
            db.execute("INSERT INTO job_batches VALUES(?,?,?,?)", (batch_id, owner, key, fingerprint))
            for number, recipe in enumerate(recipes, 1):
                job_id = uuid4().hex
                # ':' is outside the public Idempotency-Key alphabet.
                child_key = f"batch:{batch_id}:{number}"
                payload = json.dumps(recipe, sort_keys=True, separators=(",", ":"), allow_nan=False)
                db.execute("""
                    INSERT INTO jobs (id,owner,request_key,recipe,status,gpu_count)
                    VALUES (?,?,?,?,'queued',?)
                """, (job_id, owner, child_key, payload, reserve_gpus))
                self._record_render(db, job_id, recipe, True)
                db.execute("INSERT INTO job_batch_takes VALUES(?,?,?)", (batch_id, number, job_id))
                revision = self._resolve_lyric_revision(db, owner, recipe, lyric_reference)
                self._record_lyric_revision(db, job_id, revision)
            return self._replay_batch(db, owner, key, fingerprint)

    def submit(self, owner, key, recipe, *, reserve_gpus=None, variation_of=None,
               lyric_reference=None, before_insert=None, owner_range_admission=None, owner_mcp_admission=None, label=None) -> dict:
        """An optional trusted admission hook joins the job transaction, never a replay."""
        if not isinstance(owner, str) or not owner or not isinstance(key, str) or not key:
            raise ValueError("owner and idempotency key are required")
        if reserve_gpus is not None and (type(reserve_gpus) is not int or reserve_gpus not in (1, 2)):
            raise ValueError("Expected one or two GPUs")
        if variation_of is not None and (not isinstance(variation_of, str)
                                            or not re.fullmatch(r"[a-f0-9]{32}", variation_of)):
            raise ValueError("Invalid variation source")
        payload = json.dumps(recipe, sort_keys=True, separators=(",", ":"), allow_nan=False)
        guard = nullcontext()
        if owner_range_admission is not None or owner_mcp_admission is not None or key.startswith("studio:v1:owner-range:"):
            raise PermissionError("Dedicated admissions are not supported in this edition")
        admission = owner_range_admission if owner_range_admission is not None else owner_mcp_admission
        if admission is not None:
            guard = admission.commit_guard(store=self, owner=owner, request_key=key,
                recipe=recipe, reserve_gpus=reserve_gpus, variation_of=variation_of,
                lyric_reference=lyric_reference)
        with guard, self._write(wake_worker=True) as db:
            if variation_of is not None:
                from .job_origin import has_dedicated_origin
                if has_dedicated_origin(db, variation_of):
                    raise VariationSourceUnavailable("Variation source not found")
            row = db.execute(
                f"""SELECT id,status,recipe,attempt,gpu_count,{_JOB_PROVENANCE},
                    EXISTS(SELECT 1 FROM take_quarantine q WHERE q.job_id=jobs.id) AS expired
                    FROM jobs WHERE owner=? AND request_key=?""",
                (owner, key),
            ).fetchone()
            if row is not None:
                saved = json.loads(row["render_profile"] or "{}")
                if saved.get("automatic_seed") and "seed" not in recipe:
                    payload = json.dumps(dict(recipe, seed=saved["seed"]), sort_keys=True,
                                         separators=(",", ":"), allow_nan=False)
                if row["recipe"] != payload or row["variation_of"] != variation_of:
                    raise ValueError("idempotency key already used for a different recipe")
                job = self._job(row)
                if owner_mcp_admission is not None:
                    # Dedicated origin must be proven even for an expired replay.
                    owner_mcp_admission.verify_commit(self, db, owner=owner, request_key=key, job=job)
                else:
                    from .job_origin import has_dedicated_origin
                    if has_dedicated_origin(db,job["id"]):
                        raise PermissionError("Explicit dedicated owner-origin receipt admission required")
                if row["expired"]:
                    raise ExpiredTake("This request’s temporary take has expired. Start a new generation to try again.")
                if owner_range_admission is not None:
                    owner_range_admission.verify_commit(self, db, owner=owner, request_key=key, job=job)
                elif owner_mcp_admission is None:
                    from .job_origin import has_browser_origin as has_owner_range_receipt
                    if has_owner_range_receipt(db, job["id"]):
                        raise PermissionError("Explicit owner-range receipt admission required")
                return job
            if admission is not None:
                admission.before_new(db, owner=owner, request_key=key)
            else:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stable_open_owner_range_receipts'").fetchone():
                    raise PermissionError("Use a separate local database")
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stable_open_owner_mcp_receipts'").fetchone():
                    raise PermissionError("Use a separate local database")
            if db.execute("SELECT 1 FROM job_batches WHERE owner=? AND request_key=?", (owner, key)).fetchone():
                raise ValueError("Idempotency key already used for a batch")
            self._check_submission_quota(db, owner, 1)
            lyric_revision = self._resolve_lyric_revision(db, owner, recipe, lyric_reference)
            if variation_of is not None:
                row = db.execute(
                    f"SELECT recipe,{_LYRIC_REVISION_SELECT} FROM visible_jobs AS jobs WHERE owner=? AND id=? AND status='ready'",
                    (owner, variation_of)).fetchone()
                if row is None:
                    raise VariationSourceUnavailable("Variation source not found")
                original = json.loads(row["recipe"])
                seed = recipe.get("seed")
                valid_seed = (type(seed) is int and 0 <= seed < 2**31
                              if recipe.get("model") in self.render_builds else accepts_seed(recipe.get("model"), seed))
                if (not valid_seed
                        or seed == original.get("seed", ACE_DEFAULT_SEED)
                        or {k: v for k, v in original.items() if k != "seed"}
                        != {k: v for k, v in recipe.items() if k != "seed"}):
                    raise VariationRecipeMismatch("A variation keeps the source settings and uses a different seed.")
                if lyric_revision is None and row["lyric_revision"] is not None:
                    lyric_revision = json.loads(row["lyric_revision"])
                    lyric_revision["origin"] = "inherited"
            if before_insert is not None:
                before_insert(db)
            automatic = recipe.get("model") in self.render_builds and "seed" not in recipe
            if automatic:
                from secrets import randbelow
                recipe = dict(recipe, seed=1 + randbelow(2**31 - 1))
                payload = json.dumps(recipe, sort_keys=True, separators=(",", ":"), allow_nan=False)
            row = db.execute("""
                INSERT INTO jobs (id,owner,request_key,recipe,status,gpu_count)
                VALUES (?,?,?,?,'queued',?) RETURNING id,status,recipe,attempt,gpu_count
            """, (uuid4().hex, owner, key, payload, reserve_gpus)).fetchone()
            job = self._job(row)
            profile = self._record_render(db, job["id"], recipe, automatic, label)
            if profile:
                job["render"] = profile
            if variation_of is not None:
                db.execute("INSERT INTO job_variations(job_id,source_id) VALUES (?,?)",
                           (job["id"], variation_of))
                job["variation_of"] = variation_of
            if lyric_revision is not None:
                self._record_lyric_revision(db, job["id"], lyric_revision)
                job["lyric_revision"] = lyric_revision
            if admission is not None:
                admission.record_new(db, owner=owner, request_key=key, job=job)
                admission.verify_commit(self, db, owner=owner, request_key=key, job=job)
            return job

    def owner_job_queue_state(self, owner, job_id) -> dict[str, str] | None:
        """Coarse state for a trusted caller that resolved the creator principal."""
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT status FROM jobs WHERE owner=? AND id=?", (owner, job_id)
            ).fetchone()
        if row is None:
            return None
        status = row["status"]
        return {"status": status, "reason": CREATOR_QUEUE_REASON[status]}

    def active_job_counts(self) -> dict[str, int]:
        """Internal admin-service snapshot. Do not return through creator routes."""
        with closing(self._connect()) as db:
            counts = db.execute("""
                SELECT status, count(*) FROM jobs
                WHERE status IN ('queued', 'running') GROUP BY status
            """).fetchall()
        return {"queued": 0, "running": 0} | dict(counts)

    def dedicated_origin(self, job_id):
        from .job_origin import has_dedicated_origin
        with closing(self._connect()) as db:
            return has_dedicated_origin(db,job_id)

    def list(self, owner, *, include_dedicated=True) -> list[dict]:
        with closing(self._connect()) as db:
            from .job_origin import ordinary_job_predicate
            origin = "" if include_dedicated else " AND " + ordinary_job_predicate(db,"jobs")
            return [self._job(row) for row in db.execute(
                f"SELECT id,status,recipe,attempt,gpu_count,{_JOB_PROVENANCE},{_JOB_BATCH} FROM visible_jobs AS jobs WHERE owner=?{origin} ORDER BY position DESC",
                (owner,))]

    def generations(self, owner: str, before: str | None = None, *, kind: str | None = None, include_dedicated=True) -> dict | None:
        """Ready originals only; do not expose queue keys, lyrics, or master locations."""
        page_size = 24
        with closing(self._connect()) as db:
            from .job_origin import ordinary_job_predicate
            origin = "" if include_dedicated else " AND " + ordinary_job_predicate(db,"j")
            cursor = None
            if before is not None:
                cursor = db.execute(f"""
                    SELECT j.position FROM visible_jobs j WHERE j.owner=? AND j.id=? AND j.status='ready'
                    AND (? IS NULL OR json_extract(j.recipe,'$.kind')=?)
                    {origin}
                """, (owner,before,kind,kind)).fetchone()
                if cursor is None:
                    return None
            rows = db.execute(f"""
                SELECT j.id,j.recipe,m.frames,m.sample_rate,t.id AS kept_take_id,
                       json_extract(t.metadata,'$.archived') AS kept_archived
                FROM visible_jobs j
                LEFT JOIN audio_masters m ON m.sha256=j.master_hash
                LEFT JOIN kept_takes t ON t.owner=j.owner AND t.job_id=j.id
                WHERE j.owner=? AND j.status='ready' AND (? IS NULL OR j.position<?)
                  AND (? IS NULL OR json_extract(j.recipe,'$.kind')=?)
                  {origin}
                ORDER BY j.position DESC LIMIT ?
            """, (owner, cursor["position"] if cursor else None,
                  cursor["position"] if cursor else None, kind, kind, page_size + 1)).fetchall()
        results = []
        for row in rows[:page_size]:
            recipe = json.loads(row["recipe"])
            results.append({
                "id": row["id"], "prompt": recipe.get("prompt"), "kind": recipe.get("kind"),
                "model": recipe.get("model"), "mode": recipe.get("mode"),
                "requested_duration_seconds": recipe.get("duration"),
                "duration_seconds": row["frames"] / row["sample_rate"] if row["sample_rate"] else None,
                "kept_take_id": row["kept_take_id"],
                "kept_archived": bool(row["kept_archived"]),
            })
        return {"generations": results, "next_before": results[-1]["id"] if len(rows) > page_size else None}

    def get(self, owner, id) -> dict | None:
        with closing(self._connect()) as db:
            return self._job(db.execute(
                f"SELECT id,status,recipe,attempt,gpu_count,{_JOB_PROVENANCE},{_JOB_BATCH} FROM visible_jobs AS jobs WHERE owner=? AND id=?",
                (owner, id)).fetchone())

    def retry_batch_take(self, owner, id, attempt, enabled_models, *, before_requeue=None):
        """Requeue the same job and recipe; a claim always increments attempt."""
        if self._native_guest_cap and owner.startswith("studio-guest:"):
            return None
        with self._write(wake_worker=True) as db:
            from .job_origin import has_dedicated_origin
            if has_dedicated_origin(db,id):
                return None
            row = db.execute(f"""
                SELECT id,status,recipe,attempt,gpu_count,{_JOB_PROVENANCE},{_JOB_BATCH}
                FROM visible_jobs AS jobs WHERE owner=? AND id=?
                AND EXISTS(SELECT 1 FROM job_batch_takes b WHERE b.job_id=jobs.id)
            """, (owner, id)).fetchone()
            if row is None:
                return None
            job = self._job(row)
            if job["recipe"]["model"] not in enabled_models:
                raise ValueError("This engine is no longer available.")
            if job["attempt"] != attempt or job["status"] not in ("failed", "cancelled"):
                return job
            if self.render_builds:
                self._check_submission_quota(db, owner, 1)
            elif db.execute("SELECT count(*) FROM jobs WHERE owner=? AND status IN ('queued','running')",
                            (owner,)).fetchone()[0] >= self._submission_active_limit(db, owner):
                raise QueueFull("You have too many active jobs. Wait for one to finish, then try again.", "active_limit")
            if before_requeue is not None:
                before_requeue(db)
            # Increment now to fence duplicate retries even if the waiting job is cancelled
            # again before the worker claims it. Claim still increments to fence the renderer.
            db.execute("UPDATE jobs SET status='queued',attempt=attempt+1 WHERE id=?", (id,))
            job.update(status="queued", attempt=attempt+1)
            if row["gpu_count"] is not None:
                job["waiting_for_gpus"]=row["gpu_count"]
            return job

    def cancel(self, owner, id, *, dedicated_browser_cancel=None) -> dict | None:
        guard=nullcontext()
        if dedicated_browser_cancel is not None:
            raise PermissionError("Dedicated cancellations are unavailable")
        with guard,self._write() as db:
            from .job_origin import has_dedicated_origin
            dedicated=has_dedicated_origin(db,id)
            if dedicated and dedicated_browser_cancel is None:
                return None
            if dedicated_browser_cancel is not None:
                dedicated_browser_cancel.verify(self,db,owner,id)
            db.execute("""
                UPDATE jobs SET status='cancelled'
                WHERE owner=? AND id=? AND status IN ('queued','running')
            """, (owner, id))
            job=self._job(db.execute(
                f"SELECT id,status,recipe,attempt,gpu_count,{_JOB_PROVENANCE},{_JOB_BATCH} FROM visible_jobs AS jobs WHERE owner=? AND id=?",
                (owner, id)).fetchone())
            if dedicated_browser_cancel is not None:
                dedicated_browser_cancel.verify(self,db,owner,id)
            return job

    def running(self, id, attempt) -> bool:
        with closing(self._connect()) as db:
            return db.execute("SELECT 1 FROM jobs WHERE id=? AND attempt=? AND status='running'",
                              (id, attempt)).fetchone() is not None

    @staticmethod
    def _require_unreserved_origin(db, job_id):
        from .job_origin import has_dedicated_origin
        if has_dedicated_origin(db, job_id):
            raise PermissionError("Dedicated owner origin cannot enter an unreserved worker")

    def _claim_unreserved_candidate(self, db, candidate):
        if candidate is None:
            return None
        job_id = candidate["id"]
        self._require_unreserved_origin(db, job_id)
        return self._job(db.execute("""
            UPDATE jobs SET status='running',attempt=attempt+1
            WHERE id=? AND status='queued' AND gpu_count IS NULL
            RETURNING id,status,recipe,attempt,gpu_count
        """, (job_id,)).fetchone())

    def claim(self, *, local_cpu=False, small_music_24=False) -> dict | None:
        with self._write() as db:
            if self._fixture_priority_owners is not None and not local_cpu:
                return self._claim_fair_fixture(db)
            candidate = db.execute("""
                SELECT id FROM jobs WHERE status='queued' AND gpu_count IS NULL
                AND (json_extract(recipe,'$.model') IS NULL
                     OR json_extract(recipe,'$.model')='fixture'
                     OR (? AND json_extract(recipe,'$.model') IN (?,?))
                     OR (? AND json_extract(recipe,'$.model')=?))
                ORDER BY position LIMIT 1
            """, (local_cpu, *_PREVIEW_MODEL_IDS,
                  local_cpu and small_music_24, SMALL_MUSIC_24_MODEL)).fetchone()
            return self._claim_unreserved_candidate(db, candidate)

    def _claim_fair_fixture(self, db):
        """Atomically commit one fixture attempt and the fixture lane's next turn."""
        def oldest(priority):
            comparison = "IN" if priority else "NOT IN"
            row = db.execute(f"""
                SELECT id,position FROM jobs
                WHERE status='queued' AND gpu_count IS NULL
                AND (json_extract(recipe,'$.model') IS NULL
                     OR json_extract(recipe,'$.model')='fixture')
                AND owner {comparison} (SELECT value FROM json_each(?))
                ORDER BY position LIMIT 1
            """, (self._fixture_priority_owners,)).fetchone()
            return DispatchCandidate(row["id"], row["position"]) if row is not None else None

        streak = db.execute("""
            SELECT priority_streak FROM fixture_dispatch_state WHERE singleton=1
        """).fetchone()
        decision = choose_dispatch(oldest(False), oldest(True), enabled=True,
                                   priority_streak=streak[0] if streak is not None else 0)
        if decision.candidate is None:
            return None
        self._require_unreserved_origin(db, decision.candidate.job_id)
        row = db.execute("""
            UPDATE jobs SET status='running',attempt=attempt+1
            WHERE id=? AND status='queued'
            RETURNING id,status,recipe,attempt,gpu_count
        """, (decision.candidate.job_id,)).fetchone()
        if row is None:
            return None
        db.execute("""
            INSERT INTO fixture_dispatch_state(singleton,priority_streak) VALUES(1,?)
            ON CONFLICT(singleton) DO UPDATE SET priority_streak=excluded.priority_streak
        """, (decision.next_priority_streak,))
        return self._job(row)

    def has_queued_woosh(self):
        with closing(self._connect()) as db:
            return db.execute("""SELECT 1 FROM jobs WHERE status='queued' AND gpu_count IS NULL
                               AND json_extract(recipe,'$.model')=? LIMIT 1""",(WOOSH_MODEL,)).fetchone() is not None

    def claim_ace(self, *, model=ACE_MODEL):
        """Claim only the pinned ACE profile of this private worker."""
        if model not in ACE_MODELS:
            raise ValueError("Unknown ACE-Step profile")
        return self.claim_file_model(model=model)

    def claim_file_model(self, *, model):
        """Claim exactly one configured private model, never a reserved job."""
        if model not in (WOOSH_MODEL, SMALL_OPEN_MODEL, MEDIUM_SFX_MODEL) and model not in ACE_MODELS and model not in SONG_PROFILES:
            raise ValueError("Unknown dedicated worker profile")
        return self._claim_exact_unreserved_model(model)

    def claim_local_cpu_exact(self, model: str) -> dict | None:
        """Claim the oldest queued take for one explicitly bound Small CPU model."""
        if type(model) is not str or model not in _EXACT_LOCAL_CPU_MODEL_IDS:
            raise ValueError("Unknown exact local CPU profile")
        return self._claim_exact_unreserved_model(model)

    def _claim_exact_unreserved_model(self, model: str) -> dict | None:
        with self._write() as db:
            candidate = db.execute("""
                SELECT id FROM jobs WHERE status='queued' AND gpu_count IS NULL
                AND json_extract(recipe,'$.model')=?
                ORDER BY position LIMIT 1
            """, (model,)).fetchone()
            return self._claim_unreserved_candidate(db, candidate)

    def recover_ace(self, *, model=ACE_MODEL):
        """Call only after confirming this worker's process tree has exited."""
        if model not in ACE_MODELS:
            raise ValueError("Unknown ACE-Step profile")
        return self.recover_file_model(model=model)

    def recover_file_model(self, *, model):
        """Call only under the runtime process lock after its renderer exits."""
        if model not in (WOOSH_MODEL, SMALL_OPEN_MODEL, MEDIUM_SFX_MODEL) and model not in ACE_MODELS and model not in SONG_PROFILES:
            raise ValueError("Unknown dedicated worker profile")
        with self._write() as db:
            return db.execute("""
                UPDATE jobs SET status='failed' WHERE status='running' AND gpu_count IS NULL
                AND json_extract(recipe,'$.model')=?
            """, (model,)).rowcount

    def wait_for_gpus(self, id, count: int) -> bool:
        if type(count) is not int or count not in (1, 2):
            raise ValueError("Expected one or two GPUs")
        with self._write() as db:
            return db.execute(
                """UPDATE jobs SET gpu_count=?
                WHERE id=? AND status='queued' AND (gpu_count IS NULL OR gpu_count=?)""",
                (count, id, count),
            ).rowcount == 1

    def oldest_reserved(self, *, model, count):
        """Internal owner+job lookup for the next queued exact reserved model."""
        if not isinstance(model, str) or not model or type(count) is not int or count not in (1, 2):
            raise ValueError("Invalid reserved queue selector")
        with closing(self._connect()) as db:
            row = db.execute("""
                SELECT owner,id,status,recipe,attempt,gpu_count FROM jobs
                WHERE status='queued' AND gpu_count=?
                AND json_extract(recipe,'$.model')=?
                ORDER BY position LIMIT 1
            """, (count, model)).fetchone()
            return None if row is None else (row["owner"], self._job(row))

    def claim_reserved(self, id, count: int, *, model=None, expected_attempt=None, owner_range_claim=None, owner_mcp_claim=None) -> dict | None:
        """Trusted internal call after broker grant, never exposed to API clients."""
        if type(count) is not int or count not in (1, 2):
            raise ValueError("Expected one or two GPUs")
        if model is not None and (not isinstance(model, str) or not model):
            raise ValueError("Expected a model identifier")
        if expected_attempt is not None and (type(expected_attempt) is not int or expected_attempt < 1):
            raise ValueError("Expected a positive attempt number")
        guard = nullcontext()
        if owner_range_claim is not None or owner_mcp_claim is not None:
            raise PermissionError("Dedicated claims are not supported in this edition")
        claim = owner_range_claim if owner_range_claim is not None else owner_mcp_claim
        if claim is not None:
            guard = claim.guard(self, id, count, model, expected_attempt)
        with guard, self._write() as db:
            if owner_mcp_claim is None:
                from .job_origin import has_dedicated_origin
                if has_dedicated_origin(db,id):
                    raise PermissionError("Exact dedicated current-key claim required for both base and expanded")
            if claim is not None:
                claim.verify(self, db)
            elif db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stable_open_owner_range_receipts'").fetchone():
                from .job_origin import has_browser_origin as has_owner_range_receipt
                if has_owner_range_receipt(db, id):
                    raise PermissionError("Exact owner-range claim receipt required")
            claimed = self._job(db.execute(
                """UPDATE jobs SET status='running',attempt=attempt+1
                WHERE id=? AND status='queued' AND gpu_count=?
                AND (? IS NULL OR json_extract(recipe,'$.model')=?)
                AND (? IS NULL OR attempt+1=?)
                RETURNING id,status,recipe,attempt,gpu_count""",
                (id, count, model, model, expected_attempt, expected_attempt)).fetchone())
            if claim is not None:
                claim.verify_claimed(self, db, claimed)
            return claimed

    @contextmanager
    def _publication(self, job_id, attempt, publication_guard):
        # Guard before opening the catalog, after BEGIN IMMEDIATE, and after
        # mutations immediately before commit. Other Store writes are unchanged.
        from .publication_scope import resolve_publication_guard
        publication_guard=resolve_publication_guard(publication_guard)
        if publication_guard is not None:
            publication_guard(self,job_id,attempt)
        with self._write() as db:
            if publication_guard is not None:
                publication_guard(self,job_id,attempt,db)
            try:
                yield db
            except BaseException:
                # A replaced SQLite file may first surface as a write error.
                # Recheck authority before a normal job-level handler can
                # treat it as an ordinary render failure.
                if publication_guard is not None:
                    publication_guard(self,job_id,attempt,db)
                raise
            if publication_guard is not None:
                publication_guard(self,job_id,attempt,db)

    def complete(self, id, attempt, wav: bytes, *, publication_guard=None) -> bool:
        if not isinstance(wav, bytes) or not 0 < len(wav) <= self.MAX_WAV_BYTES:
            raise ValueError("fixture audio is missing or exceeds the size cap")
        with self._publication(id,attempt,publication_guard) as db:
            return db.execute("""
                UPDATE jobs SET status='ready',audio=?
                WHERE id=? AND attempt=? AND status='running'
                AND COALESCE(json_extract(recipe,'$.model'),'')<>?
            """, (wav, id, attempt, SMALL_MUSIC_24_MODEL)).rowcount == 1

    def complete_sfx_master(self, job_id, attempt, source, *, pcm24=None, stopping=lambda: False, publication_guard=None):
        """Publish only the authorized long-SFX profile, not arbitrary job audio."""
        from .publication_scope import resolve_publication_guard
        publication_guard=resolve_publication_guard(publication_guard)
        if publication_guard is not None:
            publication_guard(self,job_id,attempt)
        with closing(self._connect()) as db:
            row = db.execute("SELECT recipe FROM jobs WHERE id=? AND attempt=? AND status='running'",
                             (job_id, attempt)).fetchone()
        if row is None or stopping():
            return False
        recipe = json.loads(row["recipe"])
        if is_small_open(recipe):
            return self._complete_small_open(job_id,attempt,recipe,source,pcm24,stopping,
                                             publication_guard=publication_guard)
        if pcm24 is not None or not (is_long_sfx(recipe) or is_medium_sfx(recipe)):
            return False
        cancelled = lambda: stopping() or not self.running(job_id, attempt)
        try:
            master = SfxMasterStore(MasterStore(self.master_root)).publish(
                source, cancelled=cancelled, expected_frames=recipe["duration"] * SFX_RATE)
        except MasterCancelled:
            return False
        return self._complete_existing_master(job_id, attempt, master, stopping,
                                              publication_guard=publication_guard)

    def _complete_small_open(self, job_id, attempt, recipe, source, pcm24, stopping, *, publication_guard=None):
        if pcm24 is None:
            return False
        frames = recipe["duration"] * SMALL_OPEN_RATE
        cancelled = lambda: stopping() or not self.running(job_id, attempt)

        def check_shape(_size, channels, rate, count):
            if (channels, rate, count) != (2, SMALL_OPEN_RATE, frames):
                raise ValueError("Incorrect Small SFX shape")

        store = MasterStore(self.master_root)
        try:
            canonical = store.publish(source, cancelled=cancelled,
                                      byte_limit=frames * 4 + 4096, check_shape=check_shape)
            alternate = store.publish(pcm24, cancelled=cancelled,
                                      byte_limit=frames * 6 + 4096, check_shape=check_shape, pcm_bits=24)
        except MasterCancelled:
            return False
        return self._complete_existing_master(job_id, attempt, canonical, stopping, pcm24=alternate,
                                              publication_guard=publication_guard)


    def complete_master(self, job_id, attempt, source, *, pcm24=None, stopping=lambda: False, publication_guard=None):
        """Trusted worker-only completion. Short jobs keep their inline path."""
        from .publication_scope import resolve_publication_guard
        publication_guard=resolve_publication_guard(publication_guard)
        if publication_guard is not None:
            publication_guard(self,job_id,attempt)
        with closing(self._connect()) as db:
            row = db.execute("""
                SELECT recipe FROM jobs WHERE id=? AND attempt=? AND status='running'
                    AND json_extract(recipe,'$.kind')='music'
            """, (job_id,attempt)).fetchone()
        if row is None or stopping():
            return False
        recipe = json.loads(row["recipe"])
        length = recipe.get("duration")
        if type(length) is not int or not 1 <= length <= MAX_MASTER_SECONDS:
            raise ValueError("File-backed music requires a supported duration")
        model = recipe.get("model")
        if pcm24 is not None and not (
            model in (YUE_MODEL, SMALL_MUSIC_24_MODEL)
            or supports_heart_pcm24(model, length)
            or supports_ace_pcm24(model, length)
        ):
            raise ValueError("No native high-precision source for this profile")
        if model in ACE_MODELS and not accepts_duration(model, length, recipe.get("mode")):
            raise ValueError("Unsupported private ACE-Step duration for this mode")
        ace_frames = expected_frames(model,length) if model in ACE_MODELS else None
        cancelled = lambda: stopping() or not self.running(job_id,attempt)
        try:
            if model == SMALL_MUSIC_24_MODEL:
                if not is_small_music_24(recipe):
                    raise ValueError("Unsupported Small-Music trial recipe")
                master = MasterStore(self.master_root).publish(source,cancelled=cancelled,byte_limit=small_music_byte_limit(length),check_shape=lambda *shape: check_small_music_24(*shape, seconds=length))
            else:
                master = MasterStore(self.master_root).publish(source,cancelled=cancelled)
        except MasterCancelled:
            return False
        profile = SONG_PROFILES.get(model)
        if ace_frames is not None:
            matches = master.sample_rate == ACE_RATE and master.frames == ace_frames
        elif profile is not None and profile.can_end_early:
            matches = master.sample_rate <= master.frames <= master.sample_rate * length
        else:
            matches = master.frames == master.sample_rate * length
        if not matches:
            raise ValueError("WAV length does not match the job")
        alternate = None
        if pcm24 is not None:
            if model == SMALL_MUSIC_24_MODEL:
                pcm24_cap = small_music_byte_limit(length, sample_width=3)
            elif model in ACE_MODELS:
                pcm24_cap = ace_pcm24_byte_limit(model, length)
            else:
                pcm24_cap = length * 48_000 * 6 + 4096
            try:
                alternate = MasterStore(self.master_root).publish(
                    pcm24, cancelled=cancelled, pcm_bits=24, byte_limit=pcm24_cap)
            except MasterCancelled:
                return False
            if (alternate.channels, alternate.sample_rate, alternate.frames) != (
                    master.channels, master.sample_rate, master.frames):
                raise ValueError("24-bit source differs in shape from its playback copy")
        return self._complete_existing_master(job_id, attempt, master, stopping, pcm24=alternate,
                                              publication_guard=publication_guard)

    def _complete_existing_master(self, job_id, attempt, master, stopping, *, pcm24=None, publication_guard=None):
        with self._publication(job_id,attempt,publication_guard) as db:
            current = db.execute("SELECT 1 FROM jobs WHERE id=? AND attempt=? AND status='running'",
                                 (job_id,attempt)).fetchone()
            if current is None or stopping():
                return False
            for entry in (master, pcm24):
                if entry is not None:
                    self._register_master(db, entry)
            ready = db.execute("""
                UPDATE jobs SET status='ready',master_hash=?
                WHERE id=? AND attempt=? AND status='running'
            """, (master.sha256,job_id,attempt)).rowcount == 1
            if ready and pcm24 is not None:
                db.execute("INSERT INTO job_pcm24(job_id,master_hash) VALUES (?,?)", (job_id,pcm24.sha256))
            return ready

    @staticmethod
    def _register_master(db, master):
        descriptor = (master.sha256, master.size, master.channels,master.sample_rate,master.frames)
        db.execute("""
            INSERT INTO audio_masters(sha256,size,channels,sample_rate,frames) VALUES (?,?,?,?,?)
            ON CONFLICT(sha256) DO NOTHING
        """,descriptor)
        stored = db.execute("SELECT sha256,size,channels,sample_rate,frames FROM audio_masters WHERE sha256=?",
                            (master.sha256,)).fetchone()
        if tuple(stored) != descriptor:
            raise ValueError("Conflicting immutable audio descriptor")

    def job_master(self, owner, job_id):
        with closing(self._connect()) as db:
            row = db.execute("""
                SELECT m.sha256,m.size,m.channels,m.sample_rate,m.frames
                FROM visible_jobs j JOIN audio_masters m ON m.sha256=j.master_hash
                WHERE j.owner=? AND j.id=? AND j.status='ready'
            """, (owner,job_id)).fetchone()
            return Master(*row) if row else None

    def defer_private_gpu(self, id, attempt, *, model) -> bool:
        """Requeue lock contention before synthesis; never reuse an attempt fence."""
        if model not in (ACE_MODEL, *ACE_GPU_MODELS, HEART_MODEL, *HEART_RL_VARIANTS, SMALL_OPEN_MODEL, YUE_MODEL):
            return False
        with self._write() as db:
            return db.execute("""
                UPDATE jobs SET status='queued'
                WHERE id=? AND attempt=? AND status='running' AND gpu_count IS NULL
                AND json_extract(recipe,'$.model')=?
            """, (id, attempt, model)).rowcount == 1

    def fail(self, id, attempt) -> bool:
        with self._write() as db:
            return db.execute("""
                UPDATE jobs SET status='failed' WHERE id=? AND attempt=? AND status='running'
            """, (id, attempt)).rowcount == 1

    def fail_interrupted_reserved(self, model, count):
        """Terminalize interrupted work only after the caller fences its native runtime."""
        with self._write() as db:
            return db.execute("""
                UPDATE jobs SET status='failed' WHERE status='running'
                AND gpu_count=? AND json_extract(recipe,'$.model')=?
            """, (count, model)).rowcount

    @staticmethod
    def _fail_interrupted_local_cpu(db, models: frozenset[str]) -> int:
        if not models:
            return 0
        return db.execute("""
            UPDATE jobs SET status='failed' WHERE status='running' AND gpu_count IS NULL
            AND json_extract(recipe,'$.model') IN (SELECT value FROM json_each(?))
        """, (json.dumps(sorted(models)),)).rowcount

    def recover_local_cpu_exact(self, *, models: frozenset[str]) -> int:
        """Fail only the selected local CPU profiles after their renderers retire.

        The caller must hold the owning worker's lifecycle fence and confirm
        no prior renderer can still run. This lookup is not retirement proof.
        """
        if (type(models) is not frozenset or any(type(model) is not str for model in models)
                or not models <= _EXACT_LOCAL_CPU_MODEL_IDS):
            raise ValueError("Expected an explicit frozen set of local CPU profiles")
        with self._write() as db:
            return self._fail_interrupted_local_cpu(db, models)

    def recover(self) -> int:
        with self._write() as db:
            self._fail_interrupted_local_cpu(db, _EXACT_LOCAL_CPU_MODEL_IDS)
            return db.execute("""
                UPDATE jobs SET status='queued' WHERE status='running' AND gpu_count IS NULL
                AND (json_extract(recipe,'$.model') IS NULL OR json_extract(recipe,'$.model')='fixture')
            """).rowcount

    def sound_edit(self, owner, job_id) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute("""
                SELECT sound_edits.recipe, sound_edits.revision FROM visible_jobs jobs
                LEFT JOIN sound_edits ON job_id=jobs.id
                WHERE jobs.owner=? AND jobs.id=? AND jobs.status='ready'
                    AND json_extract(jobs.recipe,'$.kind')='sfx'
            """, (owner, job_id)).fetchone()
        if row is None:
            return None
        return {"revision": row["revision"] or 0,
                "edit": json.loads(row["recipe"]) if row["recipe"] is not None else None}

    def save_sound_edit(self, owner, job_id, revision, edit) -> bool:
        payload = json.dumps(edit, allow_nan=False)
        with self._write() as db:
            return db.execute("""
                INSERT INTO sound_edits(job_id,recipe,revision)
                SELECT id,?,1 FROM visible_jobs jobs WHERE owner=? AND id=? AND status='ready'
                    AND json_extract(jobs.recipe,'$.kind')='sfx'
                    AND (EXISTS(SELECT 1 FROM sound_edits WHERE job_id=jobs.id) OR ?=0)
                ON CONFLICT(job_id) DO UPDATE SET recipe=excluded.recipe, revision=sound_edits.revision+1
                WHERE sound_edits.revision=?
            """, (payload, owner, job_id, revision, revision)).rowcount == 1

    def audio(self, owner, id) -> bytes | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT audio FROM visible_jobs WHERE owner=? AND id=? AND status='ready'", (owner, id)
            ).fetchone()
            return None if row is None else row["audio"]
