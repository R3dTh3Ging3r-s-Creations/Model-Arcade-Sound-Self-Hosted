"""Host admission simulation. No drivers, subprocesses, or real GPU inventory."""
import itertools
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from uuid import uuid4


@dataclass(frozen=True)
class Device:
    id: str
    mib: int
    healthy: bool = True


@dataclass(frozen=True)
class Profile:
    runtime: str
    per_card_mib: tuple[int, ...]

    def __post_init__(self):
        if (not self.runtime or not 1 <= len(self.per_card_mib) <= 2
                or any(type(n) is not int or n < 1 for n in self.per_card_mib)):
            raise ValueError("Invalid runtime placement profile")


@dataclass(frozen=True)
class Lease:
    request_id: int
    token: str
    devices: tuple[str, ...]
    profile: Profile


class Broker:
    """Single host ledger across participating apps, with strict FIFO admission."""

    def __init__(self, path: Path):
        self.path = path
        with self._tx() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS requests (
                id INTEGER PRIMARY KEY, app TEXT NOT NULL, attempt TEXT NOT NULL,
                runtime TEXT NOT NULL, memory TEXT NOT NULL, state TEXT NOT NULL,
                token TEXT UNIQUE, UNIQUE(app, attempt)
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS assignments (
                device TEXT PRIMARY KEY, request_id INTEGER NOT NULL REFERENCES requests(id),
                slot INTEGER NOT NULL, UNIQUE(request_id, slot)
            )""")
            db.execute("CREATE TABLE IF NOT EXISTS control (id INTEGER PRIMARY KEY CHECK(id=1), paused INTEGER NOT NULL)")
            db.execute("INSERT OR IGNORE INTO control VALUES(1,0)")

    @contextmanager
    def _tx(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def request(self, app: str, attempt: str, profile: Profile) -> int:
        if not app or not attempt or max(len(app), len(attempt)) > 128:
            raise ValueError("Invalid request identity")
        memory = json.dumps(profile.per_card_mib)
        with self._tx() as db:
            row = db.execute("SELECT id,runtime,memory FROM requests WHERE app=? AND attempt=?", (app, attempt)).fetchone()
            if row:
                if row[1:] != (profile.runtime, memory):
                    raise ValueError("Attempt already has a different placement")
                return row[0]
            return db.execute(
                "INSERT INTO requests(app,attempt,runtime,memory,state) VALUES(?,?,?,?,'waiting')",
                (app, attempt, profile.runtime, memory),
            ).lastrowid

    def pause(self, paused: bool):
        with self._tx() as db:
            db.execute("UPDATE control SET paused=? WHERE id=1", (paused,))

    def grant(self, inventory: tuple[Device, ...], *, expected: int | None = None,
              required_devices: tuple[str, ...] | None = None) -> Lease | None:
        """Grant the FIFO request, optionally on precisely the pinned ordered devices."""
        if required_devices is not None and (type(expected) is not int
                or type(required_devices) is not tuple or not required_devices
                or any(not isinstance(device, str) or not device for device in required_devices)
                or len(set(required_devices)) != len(required_devices)):
            raise ValueError("Pinned placement requires an exact request and distinct ordered cards")
        if len({d.id for d in inventory}) != len(inventory):
            raise ValueError("Duplicate device identity")
        with self._tx() as db:
            if db.execute("SELECT paused FROM control WHERE id=1").fetchone()[0]:
                return None
            row = db.execute("SELECT id,runtime,memory FROM requests WHERE state='waiting' ORDER BY id LIMIT 1").fetchone()
            if not row:
                return None
            req, runtime, memory = row
            if expected is not None and req != expected:
                return None
            profile = Profile(runtime, tuple(json.loads(memory)))
            reserved = {row[0] for row in db.execute("SELECT device FROM assignments")}
            available = sorted((d for d in inventory if d.healthy and d.id not in reserved), key=lambda d: d.id)
            if required_devices is None:
                choices = itertools.permutations(available, len(profile.per_card_mib))
            else:
                if len(required_devices) != len(profile.per_card_mib):
                    raise ValueError("Pinned placement does not match the request profile")
                by_id = {d.id: d for d in available}
                if any(device not in by_id for device in required_devices):
                    return None
                choices = (tuple(by_id[device] for device in required_devices),)
            for devices in choices:
                if not all(d.mib >= need for d, need in zip(devices, profile.per_card_mib, strict=True)):
                    continue
                ids = tuple(d.id for d in devices)
                lease = Lease(req, uuid4().hex, ids, profile)
                db.execute("UPDATE requests SET state='reserved', token=? WHERE id=?", (lease.token, req))
                db.executemany(
                    "INSERT INTO assignments VALUES(?,?,?)",
                    [(device, req, slot) for slot, device in enumerate(ids)],
                )
                return lease
            return None  # Never lock one card pending another.

    def lookup(self, app: str, attempt: str) -> tuple[int, str, Lease | None] | None:
        with self._tx() as db:
            row = db.execute(
                "SELECT id,state,token,runtime,memory FROM requests WHERE app=? AND attempt=?",
                (app, attempt),
            ).fetchone()
            if row is None:
                return None
            req, state, token, runtime, memory = row
            lease = None
            if state in ("reserved", "started"):
                lease = Lease(req, token, self._devices(db, req),
                              Profile(runtime, tuple(json.loads(memory))))
            return req, state, lease

    def allocations(self) -> dict[int, tuple[str, ...]]:
        with self._tx() as db:
            found = {}
            for req, device in db.execute("SELECT request_id,device FROM assignments ORDER BY request_id,slot"):
                found.setdefault(req, []).append(device)
            return {req: tuple(devices) for req, devices in found.items()}

    def return_unstarted(self, lease: Lease) -> bool:
        """Return an exact unstarted grant to FIFO with a fresh future token."""
        with self._tx() as db:
            changed = db.execute("""
                UPDATE requests SET state='waiting',token=NULL
                WHERE id=? AND token=? AND state='reserved'
            """, (lease.request_id, lease.token)).rowcount
            if changed:
                db.execute("DELETE FROM assignments WHERE request_id=?", (lease.request_id,))
            return bool(changed)

    def unstarted(self, app: str):
        """Internal pending IDs for cleanup; never returns a started request."""
        with self._tx() as db:
            return tuple(db.execute("""
                SELECT id,attempt FROM requests
                WHERE app=? AND state IN ('waiting','reserved') ORDER BY id
            """, (app,)))

    def recover(self, *, app: str | None = None) -> list[Lease]:
        """List unresolved launches globally, or for a participating app.

        This scopes observation only. All started assignments still block
        conflicting placements, and the app name is not authentication.
        Restart alone never releases a lease.
        """
        if app is not None and (not isinstance(app, str) or not 1 <= len(app) <= 128):
            raise ValueError("Invalid recovery application identity")
        query = "SELECT id,token,runtime,memory FROM requests WHERE state='started'"
        params = ()
        if app is not None:
            query += " AND app=?"
            params = (app,)
        with self._tx() as db:
            return [
                Lease(req, token, self._devices(db, req), Profile(runtime, tuple(json.loads(memory))))
                for req, token, runtime, memory in db.execute(query + " ORDER BY id", params)
            ]

    @staticmethod
    def _devices(db, req):
        return tuple(r[0] for r in db.execute(
            "SELECT device FROM assignments WHERE request_id=? ORDER BY slot", (req,)
        ))

    def start_intent(self, lease: Lease):
        with self._tx() as db:
            row = db.execute("SELECT state,runtime,memory FROM requests WHERE id=? AND token=?",
                             (lease.request_id, lease.token)).fetchone()
            if (row != ("reserved", lease.profile.runtime, json.dumps(lease.profile.per_card_mib))
                    or self._devices(db, lease.request_id) != lease.devices):
                raise ValueError("Stale or modified assignment")
            db.execute("UPDATE requests SET state='started' WHERE id=?", (lease.request_id,))

    def cancel(self, req: int) -> bool:
        with self._tx() as db:
            changed = db.execute("UPDATE requests SET state='closed' WHERE id=? AND state IN ('waiting','reserved')",
                                 (req,)).rowcount
            if changed:
                db.execute("DELETE FROM assignments WHERE request_id=?", (req,))
            return bool(changed)

    def release(self, lease: Lease, fenced_and_empty: Callable[[str], bool]) -> bool:
        """Only a trusted supervisor can confirm a token is fenced and all its processes are gone."""
        with self._tx() as db:
            if (db.execute("SELECT state,runtime,memory FROM requests WHERE id=? AND token=?",
                           (lease.request_id, lease.token)).fetchone()
                    != ("started", lease.profile.runtime, json.dumps(lease.profile.per_card_mib))
                    or self._devices(db, lease.request_id) != lease.devices):
                return False
        if fenced_and_empty(lease.token) is not True:
            return False
        with self._tx() as db:
            changed = db.execute("UPDATE requests SET state='closed' WHERE id=? AND token=? AND state='started'",
                                 (lease.request_id, lease.token)).rowcount
            if changed:
                db.execute("DELETE FROM assignments WHERE request_id=?", (lease.request_id,))
            return bool(changed)


def dispatch(broker: Broker, lease: Lease, launch: Callable[[str, tuple[str, ...], Profile], None]):
    """Pass exactly the leased devices; the supervisor must reject fenced tokens."""
    broker.start_intent(lease)
    launch(lease.token, lease.devices, lease.profile)
