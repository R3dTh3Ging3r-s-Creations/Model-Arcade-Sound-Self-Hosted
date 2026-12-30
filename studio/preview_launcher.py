"""Ephemeral, opt-in preview credentials. No cookies or persistent grants."""
import hashlib
import re
import secrets
import threading
import time

_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


class PreviewLauncher:
    def __init__(self, tokens, clock=time.monotonic):
        self.tokens = tokens
        self.clock = clock
        self.lock = threading.Lock()
        self.grants = {}
        self.sessions = {}

    @staticmethod
    def digest(token):
        return hashlib.sha256(token.encode("ascii")).digest()

    def _fresh(self, entries, now):
        for key, (_, _, expiry) in list(entries.items()):
            if expiry <= now:
                del entries[key]

    def issue(self, parent):
        with self.lock:
            owner, scopes = self.tokens().get(parent, (None, ()))
            if not owner or "read" not in scopes:
                return None
            now = self.clock()
            self._fresh(self.grants, now)
            if len(self.grants) >= 32:
                return None
            token = secrets.token_urlsafe(32)
            self.grants[self.digest(token)] = (parent, owner, now + 45)
            return token

    def exchange(self, token):
        if not _TOKEN.fullmatch(token):
            return None
        with self.lock:
            now = self.clock()
            self._fresh(self.grants, now)
            self._fresh(self.sessions, now)
            entry = self.grants.pop(self.digest(token), None)
            if not entry or len(self.sessions) >= 16:
                return None
            parent, owner, _ = entry
            current_owner, scopes = self.tokens().get(parent, (None, ()))
            if current_owner != owner or "read" not in scopes:
                return None
            session = secrets.token_urlsafe(32)
            self.sessions[self.digest(session)] = (parent, owner, now + 1800)
            return session

    def principal(self, raw, *, session_only=False):
        if not raw.startswith("Bearer "):
            return None
        credential = raw[7:]
        principal = None if session_only else self.tokens().get(credential)
        if principal or not _TOKEN.fullmatch(credential):
            return principal
        with self.lock:
            self._fresh(self.sessions, self.clock())
            entry = self.sessions.get(self.digest(credential))
        if not entry:
            return None
        parent, owner, _ = entry
        live = self.tokens().get(parent)
        return live if live and live[0] == owner and "read" in live[1] else None
