"""Candidate persistence for Studio's admin Queue & Defaults; no runtime callers."""

from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3


@dataclass(frozen=True)
class QueueDefaults:
    priority_enabled: bool = False
    guest_active_jobs: int = 1
    member_active_jobs: int = 8
    music_seconds: int = 30
    sfx_seconds: int = 8
    ambience_seconds: int = 30

    def __post_init__(self):
        if type(self.priority_enabled) is not bool:
            raise ValueError("priority_enabled must be a boolean")
        for name, high in (("guest_active_jobs", 8), ("member_active_jobs", 8),
                           ("music_seconds", 240), ("sfx_seconds", 60),
                           ("ambience_seconds", 60)):
            value = getattr(self, name)
            if type(value) is not int or not 1 <= value <= high:
                raise ValueError(f"{name} must be a whole number from 1 to {high}")
        if self.guest_active_jobs > self.member_active_jobs:
            raise ValueError("Guest active job limit cannot exceed member limit")


@dataclass(frozen=True)
class PolicyVersion:
    revision: int
    policy: QueueDefaults


class PolicyConflict(ValueError):
    """The settings changed since this draft was loaded."""


def _encode(policy: QueueDefaults) -> str:
    return json.dumps(asdict(policy), sort_keys=True, separators=(",", ":"))


class QueuePolicyStore:
    """Versioned candidate data only. Actor IDs require upstream authentication."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS studio_queue_policy_draft (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    revision INTEGER NOT NULL CHECK(revision >= 0),
                    settings TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS studio_queue_policy_audit (
                    revision INTEGER PRIMARY KEY CHECK(revision > 0),
                    actor_id TEXT NOT NULL,
                    changed_at TEXT NOT NULL,
                    before_settings TEXT NOT NULL,
                    after_settings TEXT NOT NULL
                );
            """)
            db.execute("INSERT OR IGNORE INTO studio_queue_policy_draft VALUES (1,0,?)",
                       (_encode(QueueDefaults()),))

    def read(self) -> PolicyVersion:
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            revision, settings = db.execute("""
                SELECT revision, settings FROM studio_queue_policy_draft WHERE singleton=1
            """).fetchone()
        return PolicyVersion(revision, QueueDefaults(**json.loads(settings)))

    def save(self, policy: QueueDefaults, *, expected_revision: int, actor_id: str) -> PolicyVersion:
        """Compare and swap. Persist change and audit together; no audit for a no-op."""
        if type(policy) is not QueueDefaults:
            raise ValueError("Expected validated QueueDefaults")
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError("Expected a nonnegative policy revision")
        if not isinstance(actor_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", actor_id):
            raise ValueError("Expected an opaque actor ID")
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            revision, before = db.execute("""
                SELECT revision, settings FROM studio_queue_policy_draft WHERE singleton=1
            """).fetchone()
            if revision != expected_revision:
                raise PolicyConflict("Queue settings changed. Reload before saving.")
            after = _encode(policy)
            if before != after:
                revision += 1
                changed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                db.execute("""
                    INSERT INTO studio_queue_policy_audit VALUES(?,?,?,?,?)
                """, (revision, actor_id, changed_at, before, after))
                db.execute("""
                    UPDATE studio_queue_policy_draft SET revision=?,settings=? WHERE singleton=1
                """, (revision, after))
        return PolicyVersion(revision, policy)

    def recent_changes(self) -> list[dict]:
        """Trusted caller only; return latest 50 changes with no job or account data."""
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            rows = db.execute("""
                SELECT revision, actor_id, changed_at, before_settings, after_settings
                FROM studio_queue_policy_audit ORDER BY revision DESC LIMIT 50
            """).fetchall()
        return [{"revision": rev, "actor_id": actor, "changed_at": at,
                 "before": json.loads(before), "after": json.loads(after)}
                for rev, actor, at, before, after in rows]
