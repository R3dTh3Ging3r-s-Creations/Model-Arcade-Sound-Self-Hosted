"""Owner-scoped integration credentials and revocation history."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
from time import time
from typing import Callable, Iterable

DEFAULT_SCOPES = frozenset({"generation:create", "generation:read", "artifact:download"})
SCOPES = DEFAULT_SCOPES | {"composer:write", "instruments:write", "generation:cancel", "generation:batch", "generation:retry", "artifact:loop", "artifact:encode", "library:write", "project:write"}
MAX_TTL_SECONDS = 365 * 24 * 3600
_TOKEN_RE = re.compile(r"ezs1\.([0-9a-f]{32})\.[A-Za-z0-9_-]{43}", re.ASCII)
_STORE_SCHEMA = """
CREATE TABLE IF NOT EXISTS studio_integration_keys_v1 (
    key_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    name TEXT NOT NULL,
    scopes TEXT NOT NULL,
    digest BLOB NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL CHECK(expires_at > created_at),
    revoked_at INTEGER,
    integration_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS studio_integration_keys_v1_owner
ON studio_integration_keys_v1 (owner_id, created_at, key_id);
"""


@dataclass(frozen=True)
class KeyInfo:
    key_id: str
    owner_id: str
    name: str
    scopes: frozenset[str]
    created_at: int
    expires_at: int
    revoked_at: int | None
    integration_id: str


@dataclass(frozen=True)
class IssuedKey:
    info: KeyInfo
    secret: str = field(repr=False)


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("ascii")).digest()


def _info(row: sqlite3.Row) -> KeyInfo:
    return KeyInfo(
        row["key_id"], row["owner_id"], row["name"],
        frozenset(json.loads(row["scopes"])), row["created_at"],
        row["expires_at"], row["revoked_at"], row["integration_id"] or row["key_id"],
    )


class IntegrationKeys:
    """Use a private, instance-owned SQLite path, never an in-memory database.

    For management, the caller MUST resolve the signed-in account from a trusted
    session, not the request body or an integration key. Eligibility MUST check
    that the account is an active non-guest who may use integration keys.
    """

    def __init__(
        self, database: str, *, owner_eligible: Callable[[str], bool],
        clock: Callable[[], float] = time,
    ) -> None:
        self._database = database
        self._eligible = owner_eligible
        self._clock = clock
        with self._connection() as conn:
            conn.executescript(_STORE_SCHEMA)
        with self._connection(write=True) as conn:
            columns = {row["name"] for row in conn.execute(
                "PRAGMA table_info(studio_integration_keys_v1)"
            )}
            if "integration_id" not in columns:
                conn.execute("ALTER TABLE studio_integration_keys_v1 ADD COLUMN integration_id TEXT")
                conn.execute("UPDATE studio_integration_keys_v1 SET integration_id = key_id")

    @contextmanager
    def _connection(self, *, write: bool = False):
        conn = sqlite3.connect(self._database, timeout=5)
        try:
            conn.row_factory = sqlite3.Row
            with conn:
                if write:
                    conn.execute("BEGIN IMMEDIATE")
                yield conn
        finally:
            conn.close()

    def _check_owner(self, owner_id: str) -> None:
        if not owner_id or not self._eligible(owner_id):
            raise PermissionError("This account cannot manage integration keys.")

    def issue(
        self, owner_id: str, name: str, *, ttl_seconds: int,
        scopes: Iterable[str] = DEFAULT_SCOPES,
    ) -> IssuedKey:
        self._check_owner(owner_id)
        name = name.strip()
        if not 1 <= len(name) <= 80 or not name.isprintable():
            raise ValueError("Expected a printable key name of 1 to 80 characters.")
        selected = frozenset(scopes)
        if not selected or not selected <= SCOPES:
            raise ValueError("Expected nonempty supported creative scopes.")
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= MAX_TTL_SECONDS:
            raise ValueError("Expected an expiry of 1 second to 365 days.")
        with self._connection(write=True) as conn:
            now = int(self._clock())
            return self._insert(conn, owner_id, name, selected, now, now + ttl_seconds)

    @staticmethod
    def _insert(conn, owner_id, name, scopes, now, expires_at, *, integration_id=None) -> IssuedKey:
        key_id = secrets.token_hex(16)
        integration_id = integration_id or key_id
        if (conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='studio_owner_range_keys_v1'").fetchone()
                and conn.execute("SELECT 1 FROM studio_owner_range_keys_v1 WHERE key_id=? OR integration_id=?",
                                 (key_id, integration_id)).fetchone()):
            raise RuntimeError("Integration key identity collision")
        token = f"ezs1.{key_id}.{secrets.token_urlsafe(32)}"
        conn.execute(
            """INSERT INTO studio_integration_keys_v1
               (key_id, owner_id, name, scopes, digest, created_at, expires_at, integration_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (key_id, owner_id, name, json.dumps(sorted(scopes)), _digest(token), now, expires_at, integration_id),
        )
        return IssuedKey(KeyInfo(key_id, owner_id, name, scopes, now, expires_at, None, integration_id), token)

    def list_for_owner(self, owner_id: str) -> tuple[KeyInfo, ...]:
        self._check_owner(owner_id)
        with self._connection() as conn:
            rows = conn.execute(
                """SELECT key_id, owner_id, name, scopes, created_at, expires_at, revoked_at, integration_id
                   FROM studio_integration_keys_v1 WHERE owner_id = ?
                   ORDER BY created_at DESC, key_id""", (owner_id,),
            )
            return tuple(map(_info, rows))

    def revoke(self, owner_id: str, key_id: str) -> bool:
        self._check_owner(owner_id)
        with self._connection(write=True) as conn:
            return bool(conn.execute(
                """UPDATE studio_integration_keys_v1 SET revoked_at = ?
                   WHERE key_id = ? AND owner_id = ? AND revoked_at IS NULL""",
                (int(self._clock()), key_id, owner_id),
            ).rowcount)

    def rotate(self, owner_id: str, key_id: str) -> IssuedKey | None:
        """Replace an active key atomically without broadening scope or expiry."""
        self._check_owner(owner_id)
        with self._connection(write=True) as conn:
            now = int(self._clock())
            row = conn.execute(
                """SELECT key_id, owner_id, name, scopes, created_at, expires_at, revoked_at, integration_id
                   FROM studio_integration_keys_v1
                   WHERE key_id = ? AND owner_id = ? AND revoked_at IS NULL AND expires_at > ?""",
                (key_id, owner_id, now),
            ).fetchone()
            if row is None:
                return None
            previous = _info(row)
            conn.execute(
                "UPDATE studio_integration_keys_v1 SET revoked_at = ? WHERE key_id = ?",
                (now, key_id),
            )
            return self._insert(
                conn, owner_id, previous.name, previous.scopes, now, previous.expires_at,
                integration_id=previous.integration_id,
            )

    def authenticate(self, token: str, required_scope: str) -> KeyInfo | None:
        if required_scope not in SCOPES or not isinstance(token, str) or len(token) != 81:
            return None
        match = _TOKEN_RE.fullmatch(token)
        if match is None:
            return None
        with self._connection() as conn:
            row = conn.execute(
                """SELECT * FROM studio_integration_keys_v1
                   WHERE key_id = ? AND revoked_at IS NULL AND expires_at > ?""",
                (match.group(1), int(self._clock())),
            ).fetchone()
        supplied = _digest(token)
        if not hmac.compare_digest(supplied, row["digest"] if row is not None else bytes(32)):
            return None
        if row is None:
            return None
        info = _info(row)
        if required_scope not in info.scopes or not self._eligible(info.owner_id):
            return None
        return info
