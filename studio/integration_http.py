"""Opt-in local versioned API over the real Studio job catalog."""
from contextlib import ExitStack, closing
from dataclasses import dataclass
from hashlib import sha256
from http.server import ThreadingHTTPServer
import json
import re
from secrets import SystemRandom
import sqlite3
from ssl import SSLContext, SSLSocket, TLSVersion
import threading
from time import time
import wave

from .ace_duration import ACE_MAX_SEED, ACE_XL_MODEL
from .integration_audio import AudioUnavailable, parse_loop, playback_shape, render_loop, render_mp3
from .integration_keys import DEFAULT_SCOPES
from .job_origin import has_dedicated_origin
from .library import Library
from .media_guard import hold_media
from .queue import ExpiredTake, QueueFull
from .sfx_edits import RepeatedLoopTooLarge
from .sfx_master import AuditionTooLarge
from .stable_open_job_contract import STABLE_OPEN_MODEL

_ROUTE = re.compile(r"/api/v1/jobs/([0-9a-f]{32})(/artifact)?")
_MUTATION = re.compile(r"/api/v1/jobs/([0-9a-f]{32})/(cancel|retry|keep|add-to-project)")
_WRITE_SCOPES = {"cancel": "generation:cancel", "retry": "generation:retry",
                 "keep": "library:write", "add-to-project": "project:write"}
_MANAGEMENT_SCOPES = DEFAULT_SCOPES | set(_WRITE_SCOPES.values()) | {"generation:batch", "artifact:loop", "artifact:encode", "composer:write", "instruments:write"}
_AUDIO_EXPORT = re.compile(r"/api/v1/jobs/([0-9a-f]{32})/(loop|encoded[.]mp3)")
_KEY_ROUTE = re.compile(r"/api/v1/admin/keys/([0-9a-f]{32})/(rotate|revoke)")
_KEY = re.compile(r"[A-Za-z0-9._-]{1,128}")
_MAX_BODY = 24 * 1024
_PREFIX = "studio:v1:"
_BATCH_PREFIX = "studio:v1-batch:"
_CONFLICT = "Idempotency key already used for a different recipe"
_BUSY = "Integration admission limit reached"
_SCHEMA = ("""
CREATE TABLE IF NOT EXISTS studio_api_create_v1 (
    owner TEXT NOT NULL, namespace TEXT NOT NULL, recipe_digest TEXT NOT NULL,
    job_id TEXT NOT NULL, accepted INTEGER NOT NULL,
    PRIMARY KEY (owner, namespace)
);""", """
CREATE INDEX IF NOT EXISTS studio_api_create_v1_time ON studio_api_create_v1(owner, accepted);
""", """CREATE TRIGGER IF NOT EXISTS studio_api_capture_create_v1
AFTER INSERT ON jobs WHEN NEW.request_key GLOB 'studio:v1:*'
BEGIN
    INSERT INTO studio_api_create_v1 VALUES (
        NEW.owner,
        substr(NEW.request_key, 1, length(NEW.request_key)-65),
        substr(NEW.request_key, -64),
        NEW.id,
        CAST(strftime('%s', 'now') AS INTEGER)
    );
END;
""", """
CREATE TRIGGER IF NOT EXISTS studio_api_capture_batch_v1
AFTER INSERT ON job_batch_takes
BEGIN
    INSERT INTO studio_api_create_v1
    SELECT owner, request_key || '/' || NEW.take_number, fingerprint, NEW.job_id,
           CAST(strftime('%s', 'now') AS INTEGER)
    FROM job_batches
    WHERE id=NEW.batch_id AND request_key GLOB 'studio:v1-batch:*';
END;
""", """
CREATE TABLE IF NOT EXISTS studio_api_retry_v1 (
    owner TEXT NOT NULL, job_id TEXT NOT NULL, attempt INTEGER NOT NULL,
    accepted INTEGER NOT NULL, PRIMARY KEY(owner, job_id, attempt)
);
""", """
CREATE INDEX IF NOT EXISTS studio_api_retry_v1_time ON studio_api_retry_v1(owner, accepted);
""")


_DNS_NAME = re.compile(
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:[.][a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+", re.ASCII)


def valid_dns_name(host):
    return (isinstance(host, str) and len(host) <= 253 and _DNS_NAME.fullmatch(host)
            and not host.rsplit(".", 1)[-1].isdigit())


@dataclass(frozen=True)
class NamedAPITransport:
    hostname: str
    context: SSLContext

    def __post_init__(self):
        if (not valid_dns_name(self.hostname) or not isinstance(self.context, SSLContext)
                or self.context.minimum_version < TLSVersion.TLSv1_2):
            raise ValueError("One exact DNS hostname and TLS 1.2 or newer are required")


class LocalIntegrationServer(ThreadingHTTPServer):
    """Bound anonymous connection cost on the private machine listener."""
    request_queue_size = 16
    daemon_threads = False

    def __init__(self, address, handler):
        if address[0] != "127.0.0.1":
            raise ValueError("The Studio API listener is local only")
        self._threads_available = threading.BoundedSemaphore(12)
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        if not self._threads_available.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._threads_available.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._threads_available.release()


class AdmissionLimited(Exception):
    def __init__(self, code):
        self.code = code


def serve_composer(handler, store, owner, author, authorized, library_write=None, instrument_access=None):
    from .composer import command, ScoreError

    try:
        body = _body(handler, maximum=1800000)
        if not authorized():
            return handler.error(403, "Composer access changed")
        if isinstance(body,dict) and body.get("action") in ("import_audio","keep_mix"):
            can_keep = library_write or authorized
            if not can_keep():
                return handler.error(403,"Library write access required")
            result = command(store, owner, author, body, authorized=can_keep)
        elif isinstance(body, dict) and (body.get("action") == "status" or str(body.get("action")).startswith("instrument_")):
            result = command(store, owner, author, body, authorized=authorized,
                             instrument_access=instrument_access)
        else:
            result = command(store, owner, author, body)
        headers = {}
        if body["action"] == "render":
            from .composer_audio import levels

            headers = levels(result)
        if body["action"] in ("render", "bank", "transcribe", "source","instrument_preview","preview_clip","analyze","keep_mix","import_audio") and not authorized():
            return handler.error(403, "Composer access changed during rendering")
    except ScoreError as error:
        return handler.error(error.status, str(error))
    except (ValueError, TypeError, RecursionError, TimeoutError):
        return handler.error(400, "Invalid Composer request")
    except (OSError, sqlite3.Error, ImportError):
        return handler.error(503, "Composer storage or audio runtime unavailable")
    if isinstance(result, bytes):
        midi = body["action"] == "midi"
        extension = "mid" if midi else "wav"
        try:
            return handler.respond(
                200,
                result,
                "audio/midi" if midi else "audio/wav",
                Content_Disposition=f'attachment; filename="composer.{extension}"',
                **headers,
            )
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
    return handler.respond(200, result)


def limit_response(handler, exc):
    return handler.respond(429, {"error":str(exc) if isinstance(exc, QueueFull) else _BUSY,
                                 "code":exc.code})


def job_view(job):
    item = {"id": job["id"], "status": job["status"]}
    if job.get("render"):
        item.update(render=job["render"], attempt=job["attempt"])
    if "batch_id" in job:
        item.update(batch_id=job["batch_id"], take_number=job["take_number"],
                    batch_size=job["batch_size"])
        if "attempt" in job:
            item["attempt"] = job["attempt"]
    return item


def _metadata(info):
    return {"id": info.key_id, "name": info.name, "scopes": sorted(info.scopes),
            "created_at": info.created_at, "expires_at": info.expires_at,
            "revoked_at": info.revoked_at}


def _body(handler, *, maximum=_MAX_BODY):
    lengths = handler.headers.get_all("Content-Length", [])
    types = handler.headers.get_all("Content-Type", [])
    if (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,7}" if maximum>999999 else r"[0-9]{1,6}", lengths[0])
            or not 1 <= (size := int(lengths[0])) <= maximum
            or types != ["application/json"] or handler.headers.get_all("Transfer-Encoding")):
        raise ValueError("Expected a bounded JSON request")
    data = handler.rfile.read(size)
    if len(data) != size:
        raise ValueError("Incomplete JSON request")
    return json.loads(data.decode("utf-8"), object_pairs_hook=_unique_fields)


class IntegrationHTTP:
    def __init__(self, keys, store, catalog, validate_recipe, *, native=None, transport=None, mp3_encoder=None, dedicated=None):
        self.keys, self.store, self.validate_recipe, self.native = keys, store, validate_recipe, native
        self.transport = transport
        if dedicated is not None:
            raise ValueError("Dedicated server routes are unavailable in local mode")
        self.dedicated = dedicated
        self.mp3_encoder = mp3_encoder
        self._media_slot = threading.BoundedSemaphore(1)
        self.library = Library(store.path)
        self.catalog = [
            {key: value for key, value in card.items() if key != "batch_takes_max"}
            for card in catalog["models"]
        ]
        self.models = {card["id"] for card in self.catalog}
        from .stable_medium_sfx import MODEL as MEDIUM
        from .sfx_master import SMALL_SFX_MODEL
        from .ace_duration import ACE_XL_Q6_MODEL
        self.batch_models = self.models & {ACE_XL_MODEL}
        self.effects = self.models & store.render_builds.keys() & {SMALL_SFX_MODEL, MEDIUM}
        self.batch_models |= self.effects | (store.render_builds.keys() & self.models & {ACE_XL_Q6_MODEL})
        for card in self.catalog:
            if card["id"] in self.batch_models:
                card["batch_takes_max"] = 3 if card["id"] in self.effects else 2
        with store._write() as db:
            for statement in _SCHEMA:
                db.execute(statement)

    def serve(self, handler):
        path, method = handler.path, handler.command
        # The API is a private loopback service, including when a browser UI is
        # reachable through an independent route. Do not accept forwarded authority.
        if self.native is not None and path.startswith("/api/v1/admin/"):
            return self.manage(handler)
        named = self.transport is not None
        name = self.transport.hostname if named else "127.0.0.1"
        expected_host = f"{name}:{handler.server.server_port}"
        if (handler.headers.get_all("Host") != [expected_host]
                or isinstance(handler.connection, SSLSocket) != named
                or any(handler.headers.get_all(h) for h in
                       ("Cookie", "Origin", "Forwarded", "X-Forwarded-Host", "X-Forwarded-Proto"))):
            return handler.error(403, "The configured Studio API authority is required")
        if self.dedicated is not None:
            handled,result=self.dedicated.serve(handler,self)
            if handled:
                return result
        match = _ROUTE.fullmatch(path)
        mutation = _MUTATION.fullmatch(path)
        media_match = _AUDIO_EXPORT.fullmatch(path)
        if method == "POST" and path == "/api/v1/composer":
            scope = "artifact:download"
        elif method == "POST" and path == "/api/v1/jobs":
            scope = "generation:create"
        elif method == "POST" and path == "/api/v1/batches":
            scope = "generation:batch"
        elif method == "POST" and media_match and media_match[2] == "loop":
            scope = "artifact:loop"
        elif method == "GET" and media_match and media_match[2] == "encoded.mp3" and self.mp3_encoder:
            scope = "artifact:encode"
        elif method == "POST" and mutation:
            scope = _WRITE_SCOPES[mutation[2]]
        elif method == "GET" and (path == "/api/v1/capabilities" or match is not None):
            scope = "artifact:download" if match and match[2] else "generation:read"
        else:
            return handler.error(404, "Not found")
        auth = handler.headers.get_all("Authorization", [])
        principal = self.keys.authenticate(auth[0][7:], scope) if len(auth) == 1 and auth[0].startswith("Bearer ") else None
        if principal is None:
            return handler.error(401, "Invalid or insufficient integration key")
        if path == "/api/v1/composer":
            writer = self.keys.authenticate(auth[0][7:], "composer:write")
            if writer is None or writer.integration_id != principal.integration_id:
                return handler.error(403, "Composer requires project editing and audio download access")

            def current():
                return all(
                    self.keys.authenticate(auth[0][7:], scope) == principal
                    for scope in ("composer:write", "artifact:download")
                )

            def library_access():
                return current() and self.keys.authenticate(auth[0][7:],"library:write")==principal
            def instrument_access():
                return current() and self.keys.authenticate(auth[0][7:], "instruments:write") == principal
            return serve_composer(handler, self.store, principal.owner_id, "MCP", current,
                                  library_access, instrument_access)
        addressed = media_match or mutation or match
        if addressed is not None:
            with closing(self.store._connect()) as origin_db:
                if has_dedicated_origin(origin_db,addressed[1]):
                    return handler.error(404, "Not found")
        if scope == "generation:create":
            return self.submit(handler, principal)
        if scope == "generation:batch":
            return self.batch(handler, principal)
        if media_match:
            return self.export_media(handler, principal, auth[0][7:], scope, media_match[1])
        if mutation:
            return self.mutate(handler, principal, *mutation.groups())
        if path == "/api/v1/capabilities":
            return handler.respond(200, {"models": self.catalog,
                                         "exports": {"wav": True, "loop": True, "mp3": bool(self.mp3_encoder)}})
        owner, job_id = principal.owner_id, match[1]
        if scope == "generation:read":
            job = self.store.get(owner, job_id)
            if job is None:
                return handler.error(404, "Not found")
            item = job_view(job)
            if job["status"] == "ready" and self.mp3_encoder:
                from .integration_audio import audio_quality
                quality = audio_quality(self.store, owner, job_id, self.mp3_encoder)
                if quality is None:
                    return handler.error(404, "Not found")
                item["quality"] = quality
            return handler.respond(200, item)
        with ExitStack() as lease:
            if not self._enter_media(lease, handler):
                return
            with closing(self.store._connect()) as origin_db:
                if has_dedicated_origin(origin_db,job_id):
                    return handler.error(404, "Not found")
            master = self.store.job_master(owner, job_id)
            if master is not None:
                return handler.respond_master(self.store, master)
            return handler.respond_audio(self.store.audio(owner, job_id))

    def _enter_media(self, stack, handler):
        # Match the Studio retention pilot's inode contract. Acquire before
        # fetching any master descriptor and keep through the response write.
        try:
            stack.enter_context(hold_media(self.store.master_root))
        except (OSError, ValueError):
            handler.error(503, "Audio storage is busy or unavailable. Try again shortly.")
            return False
        return True

    def export_media(self, handler, principal, secret, scope, job_id):
        looping = scope == "artifact:loop"
        try:
            params = parse_loop(_body(handler)) if looping else None
        except (ValueError, TypeError, RecursionError, TimeoutError):
            return handler.error(400, "Invalid loop settings")
        if not self._media_slot.acquire(blocking=False):
            return handler.error(429, "Another Studio audio export is running. Try again shortly.")
        try:
            with ExitStack() as lease:
                if not self._enter_media(lease, handler):
                    return
                return self._export_media_under_lease(handler, principal, secret, scope, job_id, params)
        finally:
            self._media_slot.release()

    def _export_media_under_lease(self, handler, principal, secret, scope, job_id, params):
        owner = principal.owner_id
        looping = scope == "artifact:loop"
        with closing(self.store._connect()) as db:
            if self._owned_integration_job(db, principal, job_id) is None:
                return handler.error(404, "Not found")
        job = self.store.get(owner, job_id)
        if job is None or job["status"] != "ready" or (looping and job["recipe"]["kind"] != "sfx"):
            return handler.error(404, "Not found")
        try:
            payload = (render_loop(self.store, owner, job_id, params) if looping else
                       render_mp3(self.store, owner, job_id, self.mp3_encoder))
            frames, rate, _ = playback_shape(payload) if looping else (None, None, None)
        except AudioUnavailable:
            return handler.error(404, "Not found")
        except (RepeatedLoopTooLarge, AuditionTooLarge):
            return handler.error(413, "Output exceeds Studio's loop duration or WAV download limit")
        except (ValueError, TypeError, OSError, wave.Error, EOFError):
            return handler.error(400 if looping else 422, "This audio could not be exported")
        current = self.keys.authenticate(secret, scope)
        if current is None or (current.owner_id, current.integration_id) != (owner, principal.integration_id):
            return handler.error(403, "Integration key changed during export")
        if self.store.get(owner, job_id) != job:
            return handler.error(404, "Not found")
        if looping:
            mode = params[0]
            disposition = "inline" if mode == "preview" else "attachment"
            filename = {"preview": "studio-sfx-edit.wav", "tile": "studio-loop-tile.wav",
                        "repeat": "studio-loop-repeat.wav"}[mode]
            return handler.respond(200, payload, "audio/wav",
                                   Content_Disposition=f'{disposition}; filename="{filename}"',
                                   X_Audio_Frames=str(frames), X_Audio_Sample_Rate=str(rate))
        return handler.respond(200, payload, "audio/mpeg",
                               Content_Disposition=f'attachment; filename="studio-{job_id}.mp3"')

    def _owned_integration_job(self, db, principal, job_id):
        if has_dedicated_origin(db,job_id):
            return None
        return db.execute("""
            SELECT 1 FROM studio_api_create_v1
            WHERE owner=? AND job_id=? AND (namespace GLOB ? OR namespace GLOB ?)
        """, (principal.owner_id, job_id, f"{_PREFIX}{principal.integration_id}:*",
              f"{_BATCH_PREFIX}{principal.integration_id}:*")).fetchone()

    def mutate(self, handler, principal, job_id, operation):
        try:
            body = _body(handler)
            if operation == "keep":
                permitted = {"title", "description", "tags"}
                if not isinstance(body, dict) or "title" not in body or set(body) - permitted:
                    raise ValueError
            elif operation == "retry":
                if (not isinstance(body, dict) or set(body) != {"attempt"} or type(body["attempt"]) is not int
                        or not 0 <= body["attempt"] < 2**63 - 2):
                    raise ValueError
            elif body != {}:
                raise ValueError
        except (ValueError, TypeError, RecursionError, TimeoutError):
            return handler.error(400, "Invalid take action settings")
        owner = principal.owner_id
        # A scoped key can edit only jobs published by its own integration,
        # including pre-rotation receipts; arbitrary same-owner IDs are not enough.
        with closing(self.store._connect()) as db:
            if self._owned_integration_job(db, principal, job_id) is None:
                return handler.error(404, "Not found")
            if operation == "add-to-project":
                kept = db.execute("SELECT id FROM kept_takes WHERE owner=? AND job_id=?",
                                  (owner, job_id)).fetchone()
                if kept is None:
                    return handler.error(404, "Save this take to Library before adding it to Current Project")
                take_id = kept["id"]
        try:
            if operation == "cancel":
                job = self.store.cancel(owner, job_id)
                if job is not None:
                    return handler.respond(200, job_view(job))
            elif operation == "retry":
                def charge_retry(db):
                    self.admit(db, owner, count=1)
                    db.execute("INSERT INTO studio_api_retry_v1 VALUES (?,?,?,?)",
                               (owner, job_id, body["attempt"], int(time())))
                job = self.store.retry_batch_take(owner, job_id, body["attempt"], self.batch_models,
                                                  before_requeue=charge_retry)
                if job is not None:
                    return handler.respond(200, job_view(job))
            elif operation == "keep":
                kept = self.library.keep(owner, job_id, body)
                if kept is not None:
                    created, take = kept
                    return handler.respond(201 if created else 200,
                                           {"id": job_id, "take_id": take["id"], "title": take["title"]})
            elif self.library.change_project_item(owner, "add", take_id, None) is not None:
                return handler.respond(200, {"id": job_id, "take_id": take_id, "added": True})
        except (AdmissionLimited, QueueFull) as exc:
            return limit_response(handler, exc)
        except (ValueError, TypeError):
            return handler.error(400, "Invalid take metadata")
        return handler.error(404, "Not found")

    @staticmethod
    def admit(db, owner, *, count):
        cutoff = int(time()) - 60
        recent = db.execute("""
            SELECT (SELECT COUNT(*) FROM studio_api_create_v1 WHERE owner=? AND accepted>=?)
                 + (SELECT COUNT(*) FROM studio_api_retry_v1 WHERE owner=? AND accepted>=?)
        """, (owner, cutoff, owner, cutoff)).fetchone()[0]
        active = db.execute("""
            SELECT COUNT(*) FROM studio_api_create_v1 r JOIN jobs j
            ON j.id=r.job_id AND j.owner=r.owner
            WHERE r.owner=? AND j.status IN ('queued','running')
        """, (owner,)).fetchone()[0]
        if recent + count > 12:
            raise AdmissionLimited("rate_limit")
        if active + count > (3 if count == 3 else 2):
            raise AdmissionLimited("active_limit")

    def batch(self, handler, principal):
        keys = handler.headers.get_all("Idempotency-Key", [])
        try:
            if len(keys) != 1 or not _KEY.fullmatch(keys[0]):
                raise ValueError
            body = _body(handler)
            if (not isinstance(body, dict) or set(body) != {"count", "recipe"} or type(body["count"]) is not int
                    or body["count"] not in (2, 3) or not isinstance(body["recipe"], dict) or "seed" in body["recipe"]):
                raise ValueError
            recipe = self.validate_recipe(body["recipe"])
            count = body["count"]
            if recipe["model"] not in self.batch_models or count == 3 and recipe["model"] not in self.effects:
                raise ValueError
        except (ValueError, TypeError, RecursionError, TimeoutError):
            return handler.error(400, "A configured batch-capable model, a supported count, and a valid idempotency key are required")
        ns = f"{_BATCH_PREFIX}{principal.integration_id}:{sha256(keys[0].encode('ascii')).hexdigest()}"
        digest = sha256(json.dumps({"count": count, "recipe": recipe}, sort_keys=True,
                                 separators=(",", ":"), allow_nan=False).encode("ascii")).hexdigest()
        owner = principal.owner_id
        # The canonical Store replays the original IDs before charging and
        # inserts both child jobs plus receipts in a single transaction.
        seeds = SystemRandom().sample(range(1, ACE_MAX_SEED + 1), count)
        recipes = [dict(recipe, seed=seed) for seed in seeds]
        try:
            result = self.store.submit_batch(owner, ns, digest, recipes,
                                             before_insert=lambda db: self.admit(db, owner, count=count))
        except (QueueFull, AdmissionLimited) as exc:
            return limit_response(handler, exc)
        except ValueError:
            return handler.error(409, _CONFLICT)
        except sqlite3.IntegrityError:
            return handler.error(503, "Batch could not be committed. No takes were queued.")
        return handler.respond(202, {"batch_id": result["batch_id"],
                                     "jobs": [job_view(job) for job in result["jobs"]]})

    def submit(self, handler, principal):
        keys = handler.headers.get_all("Idempotency-Key", [])
        try:
            if len(keys) != 1 or not _KEY.fullmatch(keys[0]):
                raise ValueError
            body = _body(handler)
            if type(body) is not dict:
                raise ValueError
            label = body.pop("label",None)
            recipe = self.validate_recipe(body)
            if label is not None and (recipe["model"] not in self.store.render_builds
                    or type(label) is not str or not re.fullmatch(r"[a-zA-Z0-9 ._-]{1,64}",label)):
                raise ValueError
            if recipe["model"] not in self.models:
                raise ValueError
        except (ValueError, TypeError, RecursionError, TimeoutError):
            return handler.error(400, "A valid idempotency key and supported JSON recipe are required")
        ns = f"{_PREFIX}{principal.integration_id}:{sha256(keys[0].encode('ascii')).hexdigest()}"
        digest = sha256(json.dumps(dict(recipe,label=label) if label else recipe, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")).hexdigest()
        owner = principal.owner_id
        def replay():
            with closing(self.store._connect()) as db:
                return db.execute("""
                    SELECT r.recipe_digest, r.job_id, j.status
                      FROM studio_api_create_v1 r LEFT JOIN visible_jobs j
                        ON j.id=r.job_id AND j.owner=r.owner
                     WHERE r.owner=? AND r.namespace=?
                """, (owner, ns)).fetchone()
        def respond_replay(row):
            if row["recipe_digest"] != digest:
                return handler.error(409, _CONFLICT)
            status = row["status"]
            return handler.respond(202 if status else 410, {"id": row["job_id"], "status": status or "expired"})
        previous = replay()
        if previous is not None:
            return respond_replay(previous)
        try:
            job = self.store.submit(owner, f"{ns}:{digest}", recipe, label=label,
                reserve_gpus=1 if recipe["model"] == STABLE_OPEN_MODEL else None, before_insert=lambda db: self.admit(db, owner, count=1))
        except (AdmissionLimited, QueueFull, ExpiredTake, sqlite3.IntegrityError) as exc:
            previous = replay()
            if previous is not None:
                return respond_replay(previous)
            if isinstance(exc,(AdmissionLimited,QueueFull)):
                return limit_response(handler,exc)
            return handler.error(409, _CONFLICT)
        return handler.respond(202, {"id": job["id"], "status": job["status"]})

    def manage(self, handler, owner=None):
        # The caller authenticates the local owner with the private browser token.
        if owner != "local":
            return handler.error(403, "Use the local Studio browser token")
        match = _KEY_ROUTE.fullmatch(handler.path)
        try:
            if handler.path == "/api/v1/admin/keys" and handler.command == "GET":
                return handler.respond(200, {"keys": list(map(_metadata, self.keys.list_for_owner(owner)))})
            if handler.command == "POST" and handler.path == "/api/v1/admin/keys":
                params = _body(handler)
                if (not isinstance(params, dict) or set(params) != {"name", "expires_days", "scopes"}
                        or not isinstance(params["name"], str) or type(params["expires_days"]) is not int
                        or not 1 <= params["expires_days"] <= 90 or not isinstance(params["scopes"], list)
                        or not all(isinstance(s, str) and s in _MANAGEMENT_SCOPES for s in params["scopes"])):
                    raise ValueError
                issued = self.keys.issue(owner, params["name"], ttl_seconds=params["expires_days"] * 86400,
                                         scopes=params["scopes"])
                return handler.respond(201, {"key": _metadata(issued.info), "secret": issued.secret})
            if handler.command == "POST" and match:
                if _body(handler) != {}:
                    raise ValueError
                if match[2] == "rotate":
                    issued = self.keys.rotate(owner, match[1])
                    if issued:
                        return handler.respond(201, {"key": _metadata(issued.info), "secret": issued.secret})
                elif self.keys.revoke(owner, match[1]):
                    return handler.respond(200, {"revoked": True})
        except (ValueError, TypeError, RecursionError, TimeoutError):
            return handler.error(400, "Invalid integration settings")
        except PermissionError:
            return handler.error(403, "An active Studio member session is required")
        return handler.error(404, "Not found")


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate recipe fields")
    return result
