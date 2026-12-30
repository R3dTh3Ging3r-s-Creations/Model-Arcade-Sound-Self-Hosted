"""Guest active-job limits persisted in the jobs admission transaction."""
from dataclasses import dataclass
import re
from time import time

from .admin_queue_policy import PolicyConflict


@dataclass(frozen=True)
class GuestCap:
    revision: int
    active_jobs: int


def ensure_cap_schema(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS native_guest_cap (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1),
            revision INTEGER NOT NULL CHECK(revision >= 0),
            active_jobs INTEGER NOT NULL CHECK(active_jobs BETWEEN 1 AND 8)
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS native_guest_cap_audit (
            revision INTEGER PRIMARY KEY CHECK(revision > 0),
            actor_id TEXT NOT NULL,
            changed_at INTEGER NOT NULL,
            before_active_jobs INTEGER NOT NULL CHECK(before_active_jobs BETWEEN 1 AND 8),
            after_active_jobs INTEGER NOT NULL CHECK(after_active_jobs BETWEEN 1 AND 8)
        )
    """)
    db.execute("INSERT OR IGNORE INTO native_guest_cap VALUES (1,0,1)")


def read_cap(db):
    row = db.execute("SELECT revision,active_jobs FROM native_guest_cap WHERE singleton=1").fetchone()
    if row is None:
        raise RuntimeError("Native guest cap unavailable")
    return GuestCap(*row)


def apply_cap(db, active_jobs, *, expected_revision, actor_id):
    """Called inside the jobs write transaction by a trusted native admin."""
    if type(active_jobs) is not int or not 1 <= active_jobs <= 8:
        raise ValueError("Guest active jobs must be a whole number from 1 to 8")
    if type(expected_revision) is not int or not 0 <= expected_revision < 2**63 - 1:
        raise ValueError("Expected a nonnegative policy revision")
    if not isinstance(actor_id, str) or not re.fullmatch(r"studio-account:[0-9a-f]{32}", actor_id):
        raise ValueError("Expected a trusted native account identity")
    current = read_cap(db)
    if current.revision != expected_revision:
        raise PolicyConflict("Guest limit changed. Reload before saving.")
    if current.active_jobs == active_jobs:
        return current
    revision = current.revision + 1
    db.execute("INSERT INTO native_guest_cap_audit VALUES (?,?,?,?,?)",
               (revision, actor_id, int(time()), current.active_jobs, active_jobs))
    db.execute("UPDATE native_guest_cap SET revision=?,active_jobs=? WHERE singleton=1",
               (revision, active_jobs))
    return GuestCap(revision, active_jobs)
