"""Single-user loopback HTTP interface for the self-hosted studio."""
import argparse
import errno
from contextlib import ExitStack, contextmanager
import stat
import sqlite3
import os
from dataclasses import asdict
import fcntl
import io
import json
from hashlib import sha256
from secrets import SystemRandom
import re
from subprocess import SubprocessError
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .ace_duration import ACE_MAX_SEED, ACE_BASE_MODEL, ACE_SFT_MODEL, ACE_XL_MODEL, ACE_XL_Q6_MODEL, ACE_SFT_Q8_MODEL
from .ace_runtime import AceRuntime
from .ace_worker import run_ace_once
from .audio_ranges import UnsatisfiableRange, audio_range
from .audio_tags import encode_mp3, has_mp3, tagged_wav
from .domain import MODEL, WOOSH_MODEL, capabilities, render, validate
from .exports import EmptyExport, ExportTooLarge, collection_zip
from .export_selection import selection_zip
from .library import Library, StaleTake
from .stable_open_job_contract import MAX_DURATION_STUDY_SECONDS, PRIVATE_BASE_SECONDS, STABLE_OPEN_MODEL
from .master_files import BLOCK_BYTES, MasterStore
from .queue import ExpiredTake, QueueFull, Store, VariationRecipeMismatch, VariationSourceUnavailable
from .sfx_edits import (Edit, RepeatedLoopTooLarge, loop_tile_frames, render_edit,
                        render_repeated_loop_wav, repeated_loop_frames, waveform)
from .sfx_master import (MAX_AUDITION_BYTES, STABLE_OPEN_AMBIENCE_PROBE,
                         AuditionTooLarge, SMALL_SFX_MODEL, SfxMasterStore, is_long_sfx)
from .stable_medium_sfx import MODEL as MEDIUM_SFX_MODEL
from .small_music_24 import MODEL as SMALL_MUSIC_24_MODEL
from .staged_zip import ExportCancelled
from .worker_lanes import running_worker_lanes, worker_lanes

from .preview_launcher import PreviewLauncher

PAGE = Path(__file__).resolve().parent.parent / "web" / "index.html"
JOB = re.compile(r"/api/jobs/([a-zA-Z0-9_-]{1,64})(?:/(audio|cancel))?\Z")
LOOP_REPEAT = re.compile(r"/api/jobs/([a-zA-Z0-9_-]{1,64})/edit-loop-repeat\Z")
BATCH_RETRY = re.compile(r"/api/jobs/([a-f0-9]{32})/retry-batch-take\Z")
EDIT_ROUTE = re.compile(r"/api/jobs/([a-zA-Z0-9_-]{1,64})/edit-(preview|export|loop-tile)\Z")
WAVEFORM_ROUTE = re.compile(r"/api/jobs/([a-zA-Z0-9_-]{1,64})/waveform\Z")
EDIT_STATE = re.compile(r"/api/jobs/([a-zA-Z0-9_-]{1,64})/saved-edit\Z")
TAKE = re.compile(r"/api/library/([a-f0-9]{32})(/audio)?\Z")
KEEP_LOOP = re.compile(r"/api/jobs/([a-f0-9]{32})/keep-loop-tile\Z")
KEEP_EDIT = re.compile(r"/api/jobs/([a-f0-9]{32})/keep-edit\Z")
VERSION_AUDIO = re.compile(r"/api/library/([a-f0-9]{32})/versions/([a-f0-9]{32})/audio\Z")
MEMBERS = re.compile(r"/api/collections/([a-f0-9]{32})/members\Z")
ID = re.compile(r"[a-f0-9]{32}\Z")
COLLECTION_ZIP = re.compile(r"/api/collections/([a-f0-9]{32})/export\.zip\Z")
TAKE_EXPORT = re.compile(r"/api/library/([a-f0-9]{32})(?:/versions/([a-f0-9]{32}))?/export\.(wav|wav24|mp3)\Z")
LYRIC_DRAFT = re.compile(r"/api/lyric-drafts/([a-f0-9]{32})\Z")
KEY = re.compile(r"[A-Za-z0-9._-]{1,128}\Z")


PREVIEW_LAUNCH_RECOVERY = b"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Reopen Model Arcade: Sound &amp; Music</title>
<style>
body { margin: 0 auto; max-width: 36rem; padding: 3rem 1.25rem;
       font: 1rem/1.6 system-ui, sans-serif; background: #141719; color: #f4f5f4; }
h1 { font-size: 1.7rem; line-height: 1.2; }
a { color: #a0e2d1; }
</style>
</head>
<body>
<main>
<h1>Reopen Model Arcade: Sound &amp; Music</h1>
<p>This launch link is no longer valid. It may have expired or already been used.</p>
<p>Open your Windows shortcut again to start a fresh session. Refreshing this page
will not sign you in.</p>
<p><a href="/">Open Studio to sign in manually</a></p>
</main>
</body>
</html>
"""


def run_one(db, *, stopping=lambda: False):
    store = Store(db)
    job = store.claim(local_cpu=False)
    if job is None:
        return False
    try:
        if job["recipe"].get("model") != MODEL:
            raise ValueError("Unexpected local model")
        wav = render(job["recipe"])
        with wave.open(io.BytesIO(wav)) as f:
            if (f.getnframes() != f.getframerate() * job["recipe"]["duration"]
                    or f.getnchannels() not in (1, 2) or f.getsampwidth() != 2
                    or len(f.readframes(f.getnframes())) != f.getnframes() * f.getnchannels() * 2):
                raise ValueError("Invalid PCM WAV")
        if stopping():
            store.fail(job["id"], job["attempt"])
        else:
            store.complete(job["id"], job["attempt"], wav)
    except Exception:
        store.fail(job["id"], job["attempt"])
    return True


PRIVATE_DESK_ROUTE = "/api/private-listening-desk"
PRIVATE_DESK_LIMIT = 112 * 1024 * 1024


@contextmanager
def open_private_desk(path):
    if not path.is_absolute():
        raise ValueError("The private Listening Desk path must be absolute")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or not 0 < info.st_size <= PRIVATE_DESK_LIMIT):
            raise ValueError("Private Listening Desk must be an owner-only bounded regular file")
        yield source, info.st_size


def make_server(port, db, tokens, *, ace_cpu=False, ace_xl_gpu=False, integration_keys=None, sfx_loop_repeat=False, local_admin=False):
    """Single-user browser and MCP listener with an explicit local engine list."""
    _private_native = _named_release_surface = _native_staging = _stable_open_owner_dispatch = None
    launcher_host = loop_keep_guard = saved_loop_authority = mp3_encoder = None
    integration_tls = dedicated = private_listening_desk = sfx_auditions = None
    native_loop_keep = saved_loop_external_issuer = owner_tailnet_demo = integration_api_only = False
    stable_open_ambience_proof = stable_open_ambience_preview = stable_open_owner_range = False
    stable_open_ambience_range = stable_open_private = False
    batch_preview = ace_xl_gpu
    store = Store(db)
    def can_read_dedicated_browser(*args, **kwargs):
        return False

    def request_store():
        return Store(db) if _named_release_surface is None else store
    launcher = PreviewLauncher(tokens)
    model_options = dict(ace_cpu=ace_cpu, ace_xl_gpu=ace_xl_gpu)
    caps = capabilities(**model_options)
    validate_input = validate
    recipe_options = model_options.copy()
    native_guest_model_ids = frozenset()
    GUEST_MAX_SECONDS = 10

    def native_guest(owner):
        return _private_native is not None and owner.startswith("studio-guest:")

    if loop_keep_guard is not None or native_loop_keep:
        caps["sfx_loop_keep"] = True
    if sfx_loop_repeat:
        caps["sfx_loop_repeat"] = True
    batch_models = {ACE_XL_MODEL} if _private_native is not None else {ACE_XL_MODEL, STABLE_OPEN_MODEL}
    if _named_release_surface is not None:
        from .stable_medium_sfx import MODEL as MEDIUM
        batch_models = {ACE_XL_MODEL, ACE_XL_Q6_MODEL, SMALL_SFX_MODEL, MEDIUM}
    if batch_preview:
        for card in caps["models"]:
            if card["id"] in batch_models:
                card["batch_takes_max"] = 3
    from collections import OrderedDict
    waveform_cache = OrderedDict()
    waveform_lock = threading.Lock()
    audition_list, audition_clips = sfx_auditions or ([], {})
    if audition_list:
        caps["sfx_auditions"] = audition_list
    if integration_api_only and (integration_keys is None or _native_staging is not None
                                 or launcher_host is not None or owner_tailnet_demo):
        raise ValueError("The integration-only listener requires local integration keys only")
    if integration_tls is not None:
        from .integration_http import NamedAPITransport
        if not integration_api_only or type(integration_tls) is not NamedAPITransport:
            raise ValueError("Named integration TLS requires the dedicated API-only listener")
    integration = None
    if integration_keys is not None:
        if launcher_host is not None:
            raise ValueError("Studio integrations require a separate native account or local service")
        from .integration_http import IntegrationHTTP
        def integration_recipe(body):
            return validate_input(body, **recipe_options,
                            stable_open_ambience_range=stable_open_ambience_range)
        integration = IntegrationHTTP(integration_keys, store, caps, integration_recipe,
                                      native=_native_staging, transport=integration_tls, mp3_encoder=mp3_encoder, dedicated=dedicated)
    desk_slot = threading.BoundedSemaphore(1)
    export_slot = threading.BoundedSemaphore(1)
    long_render_slot = threading.BoundedSemaphore(1)

    class LongRenderBusy(Exception):
        """Another large immutable SFX source is already being rendered."""

    @contextmanager
    def admit_long_render(master, *, repeated_export=False):
        # A short selection still snapshots its entire source; admit by source
        # size, not output size. Keep the slot through response transmission.
        if not repeated_export and (master is None or master.size <= MAX_AUDITION_BYTES):
            yield
            return
        if not long_render_slot.acquire(blocking=False):
            raise LongRenderBusy
        try:
            yield
        finally:
            long_render_slot.release()

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def integration_route(self):
            if self.path.startswith("/api/v1/admin/"):
                if integration is None or not local_admin:
                    return self.error(404, "Not found")
                host = "127.0.0.1:" + str(self.server.server_port)
                auth = self.headers.get_all("Authorization", [])
                if (self.headers.get_all("Host") != [host] or len(auth) != 1
                        or self.headers.get_all("Origin", []) not in ([], ["http://" + host])
                        or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
                        or not auth[0].startswith("Bearer ")):
                    return self.error(403, "Use the local Studio browser token")
                member = tokens().get(auth[0][7:])
                return integration.manage(self, member[0] if member else None)
            if integration is None or _native_staging is not None:
                return self.error(404, "Not found")
            return integration.serve(self)

        def log_message(self, *_):
            pass  # Never log content or credentials in this fixture.

        def respond(self, status, payload, content_type="application/json", **headers):
            if content_type == "application/json":
                payload = json.dumps(payload).encode()
            self.start_response(status,len(payload),content_type,**headers)
            self.wfile.write(payload)

        def start_response(self, status, size, content_type, **headers):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; img-src 'self'; connect-src 'self'; media-src 'self' blob:; style-src 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'; form-action 'none'")
            for k, v in headers.items():
                self.send_header(k.replace("_", "-"), v)
            self.end_headers()

        def error(self, status, code):
            self.respond(status, {"error": code})

        def resolve_principal(self, *, launcher_feature=False):
            raw = self.headers.get("Authorization", "")
            native, principal = (_native_staging.principal(self)
                                 if _native_staging is not None else (False, None))
            if not native:
                principal = launcher.principal(raw, session_only=True) if (
                    owner_tailnet_demo and launcher_feature) else launcher.principal(raw)
            return native, principal

        def owner_launcher_session(self):
            return launcher.principal(self.headers.get("Authorization", ""), session_only=True)

        def auth(self, scope, *, launcher_feature=False):
            _, principal = self.resolve_principal(launcher_feature=launcher_feature)
            if not principal:
                self.error(401, "Sign-in required")
                return None
            owner, scopes = principal
            if scope not in scopes:
                self.error(403, "Credential lacks required scope")
                return None
            return owner

        def get_private_listening_desk(self):
            if private_listening_desk is None:
                return self.error(404, "Not found")
            owner = self.auth("read")
            if owner is None:
                return
            path, desk_owner = private_listening_desk
            if owner != desk_owner:
                return self.error(404, "Not found")
            if not desk_slot.acquire(blocking=False):
                return self.error(503, "A Listening Desk download is already in progress")
            try:
                with ExitStack() as opened:
                    try:
                        source, size = opened.enter_context(open_private_desk(path))
                    except (OSError, ValueError):
                        return self.error(503, "Listening Desk is unavailable")
                    self.start_response(200, size, "application/octet-stream",
                        Content_Disposition='attachment; filename="Sound Studio Listening Desk.html"')
                    try:
                        remaining = size
                        while remaining:
                            chunk = source.read(min(65536, remaining))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            remaining -= len(chunk)
                    except (BrokenPipeError, ConnectionResetError, TimeoutError):
                        pass
            finally:
                desk_slot.release()

        def do_GET(self):
            if _named_release_surface is not None:
                try:
                    _named_release_surface.require_request_authority()
                except (ValueError,RuntimeError,OSError):
                    return self.error(503,"Private Studio release unavailable")
            if _private_native is not None and not _native_staging._local(self):
                return self.error(421, "This Studio address is not configured")
            path = self.path
            if path.startswith("/api/v1/"):
                return self.integration_route()
            if integration_api_only:
                return self.error(404, "Not found")
            if path == "/api/native/admin/queue" and _private_native is not None:
                return _native_staging.admin_queue_status(
                    self, lambda: Store(db, native_guest_cap=_native_staging.guest_cap_enabled))
            if _native_staging is not None and path.startswith("/api/native/"):
                return _native_staging.get(self)
            if local_admin and path in ("/admin/accounts", "/integrations"):
                name = "native-admin.html" if path == "/admin/accounts" else "integrations.html"
                return self.respond(200, (PAGE.parent / name).read_bytes(), "text/html; charset=utf-8")
            if path == PRIVATE_DESK_ROUTE:
                return self.get_private_listening_desk()
            if path.startswith("/api/sfx-auditions/"):
                if self.auth("read") is None:
                    return
                return self.respond_audio(audition_clips.get(path.removeprefix("/api/sfx-auditions/")))
            if path in {"/api/current-project/items", "/api/current-project/export.zip"}:
                owner = self.auth("read")
                if owner is None:
                    return
                if path.endswith("/items"):
                    return self.respond(200,Library(db).project_items(owner))
                return self.download_zip(owner,"studio-current-project.zip",
                    lambda cancelled: selection_zip(Library(db),owner,cancelled=cancelled,project=True))
            if path in {"/api/current-project", "/api/current-project/audio", "/api/current-project/export.wav"}:
                owner = self.auth("read")
                if owner is None:
                    return
                snapshot = Library(db).current_project(owner)
                if path == "/api/current-project":
                    return self.respond(200,snapshot)
                audio = snapshot["audio"]
                if not audio or not audio["available"]:
                    return self.error(404,"Not found")
                take_id, version_id = audio["take_id"], audio["version_id"]
                if path.endswith("/audio"):
                    return self.play_library_audio(owner,take_id,version_id,project=True)
                return self.download_take(take_id,version_id,"wav",project_owner=owner)
            draft = LYRIC_DRAFT.fullmatch(path)
            if path == "/api/lyric-drafts" or draft:
                owner = self.auth("read")
                if owner is None:
                    return
                from .lyric_drafts import LyricDrafts
                drafts = LyricDrafts(db)
                if not draft:
                    return self.respond(200, {"drafts": drafts.list(owner)})
                saved = drafts.get(owner, draft[1])
                return self.respond(200, saved) if saved is not None else self.error(404, "Not found")
            single = TAKE_EXPORT.fullmatch(path)
            if single:
                return self.download_take(*single.groups())
            download = COLLECTION_ZIP.fullmatch(path)
            if download:
                return self.download_collection(download[1])
            if path == "/api/generations" or path.startswith("/api/generations?"):
                owner = self.auth("read")
                if owner is None:
                    return
                try:
                    query = parse_qs(urlsplit(path).query, keep_blank_values=True,
                                     strict_parsing=True, max_num_fields=2)
                    if set(query) - {"before", "kind"} or any(len(values) != 1 for values in query.values()):
                        raise ValueError("Invalid generations page")
                    kind = query.get("kind", [None])[0]
                    if kind not in (None, "music", "sfx"):
                        raise ValueError("Invalid generations kind")
                    before = query.get("before", [None])[0]
                    if before is not None:
                        if kind is not None:
                            prefix = kind + "."
                            if not before.startswith(prefix):
                                raise ValueError("Cursor belongs to another filter")
                            before = before[len(prefix):]
                        if not ID.fullmatch(before):
                            raise ValueError("Invalid generations cursor")
                except ValueError:
                    return self.error(400, "Invalid generations page")
                page = request_store().generations(owner,before,kind=kind,
                    include_dedicated=can_read_dedicated_browser(_native_staging,self,owner))
                if page is None:
                    return self.error(404, "Not found")
                if kind and page["next_before"]:
                    page["next_before"] = kind + "." + page["next_before"]
                return self.respond(200,page)
            if path == "/api/export-formats":
                owner = self.auth("read")
                if owner is not None:
                    return self.respond(200, {"formats":["wav","mp3"] if mp3_encoder else ["wav"]})
                return
            if path == "/api/collections":
                owner = self.auth("read")
                if owner is not None:
                    return self.respond(200, {"collections": Library(db).collections(owner)})
                return
            if path == "/api/library" or path.startswith("/api/library?"):
                return self.search_takes(path)
            version = VERSION_AUDIO.fullmatch(path)
            if version:
                owner = self.auth("read")
                if owner is not None:
                    return self.play_library_audio(owner,*version.groups())
                return
            take = TAKE.fullmatch(path)
            if take and take[2]:
                owner = self.auth("read")
                if owner is not None:
                    return self.play_library_audio(owner,take[1])
                return
            if path == "/":
                html = PAGE.read_bytes()
                if local_admin:
                    html = html.replace(b'id="local-settings" hidden', b'id="local-settings"', 1)
                if _native_staging is not None:
                    marker = b'<meta charset="utf-8">'
                    native_markers = b'<meta name="studio-native-staging" content="enabled">'
                    if _native_staging.guest_enabled:
                        native_markers += b'<meta name="studio-native-guest" content="enabled">'
                    if integration is not None:
                        native_markers += b'<meta name="studio-integrations" content="enabled">'
                    html = html.replace(marker, marker + native_markers, 1)
                return self.respond(200, html, "text/html; charset=utf-8")
            if path in {"/assets/composer.mjs", "/assets/composer-live.mjs", "/assets/composer-timeline.mjs",
                        "/assets/composer-clock.mjs", "/assets/composer-writing.mjs", "/assets/composer-notation.mjs",
                        "/assets/composer-panels.mjs", "/assets/composer-library.mjs", "/assets/composer-audition.mjs",
                        "/assets/composer-editor.mjs","/assets/composer-master.mjs",
                        "/assets/composer-library-hub.mjs", "/assets/composer-market.mjs"}:
                return self.respond(200, (PAGE.parent / path.split("/")[-1]).read_bytes(),
                                    "text/javascript; charset=utf-8")
            if path == "/assets/studio-transport.mjs":
                return self.respond(200, (PAGE.parent / "studio-transport.mjs").read_bytes(),
                                    "text/javascript; charset=utf-8")
            if path == "/studio-mark.svg":
                return self.respond(200, (PAGE.parent / "assets" / "studio-mark.svg").read_bytes(),
                                    "image/svg+xml")
            if path == "/health":
                return self.respond(200, {"status": "ok", "mode": "local"})
            meter = re.fullmatch(r"/api/jobs/([a-f0-9]{32})/quality", path)
            if meter:
                from .integration_audio import audio_quality
                owner = self.auth("read")
                if owner is None:
                    return
                quality = audio_quality(request_store(), owner, meter[1], mp3_encoder)
                return self.error(404, "Not found") if quality is None else self.respond(200, quality)
            history = re.fullmatch(r"/api/takes/(page|archive|state)(?:/([a-f0-9]{32}))?", path)
            if history and _named_release_surface is not None:
                owner = self.auth("read")
                if owner is None:
                    return
                page = request_store().take_page(owner, before=history[2], archived=history[1]=="archive",
                                       summary=history[1]=="state",
                                       dedicated=can_read_dedicated_browser(_native_staging,self,owner))
                return self.respond(200,page) if page is not None else self.error(404,"Not found")
            peaks = WAVEFORM_ROUTE.fullmatch(path)
            if peaks:
                owner = self.auth("read")
                if owner is None:
                    return
                store = request_store()
                if store.dedicated_origin(peaks[1]):
                    return self.error(404, "Not found")
                if store.sound_edit(owner, peaks[1]) is None:
                    return self.error(404, "Not found")
                try:
                    from .sfx_edits import suggested_joins
                    from .media_guard import hold_media
                    with waveform_lock, hold_media(store.master_root):
                        job = store.get(owner, peaks[1])
                        if not job or job["status"] != "ready":
                            return self.error(404, "Not found")
                        master = store.job_master(owner, peaks[1])
                        cache_key = (owner, job["id"], job["attempt"], master)
                        if cache_key not in waveform_cache:
                            raw = (SfxMasterStore(MasterStore(store.master_root))._snapshot(master)
                                   if master else store.audio(owner, peaks[1]))
                            result = waveform(raw)
                            if job["recipe"]["mode"] == "ambience":
                                result["joins"] = suggested_joins(raw)
                            waveform_cache[cache_key] = result
                            if len(waveform_cache) > 128:
                                waveform_cache.popitem(last=False)
                        result = waveform_cache[cache_key]
                    return self.respond(200, result)
                except (TypeError, ValueError, wave.Error, EOFError, OSError):
                    return self.error(422, "The take waveform could not be read")
            saved = EDIT_STATE.fullmatch(path)
            if saved:
                owner = self.auth("read")
                if owner is None:
                    return
                store=request_store()
                if store.dedicated_origin(saved[1]):
                    return self.error(404, "Not found")
                edit = store.sound_edit(owner, saved[1])
                return self.respond(200, edit) if edit is not None else self.error(404, "Not found")
            match = JOB.fullmatch(path)
            if path not in ("/api/jobs", "/api/capabilities") and not (match and match[2] != "cancel"):
                return self.error(404, "Not found")
            owner = self.auth("read")
            if owner is None:
                return
            store = request_store()
            if path == "/api/capabilities":
                visible_caps = caps
                if owner_tailnet_demo and (batch_preview or sfx_loop_repeat) and not launcher.principal(
                        self.headers.get("Authorization", ""), session_only=True):
                    visible_caps = {key: val for key, val in caps.items() if key != "sfx_loop_repeat"}
                    visible_caps["models"] = [
                        {key: val for key, val in card.items() if key != "batch_takes_max"}
                        for card in caps["models"]
                    ]
                if owner_tailnet_demo and batch_preview:
                    # This digest only namespaces browser retry bookkeeping.
                    # It is never accepted as proof of identity or permission.
                    session = self.owner_launcher_session()
                    if session and session[0] == owner and "submit" in session[1]:
                        replay_scope = sha256(("studio.batch.intent.v2:" + owner).encode("utf-8")).hexdigest()
                        visible_caps = {**visible_caps, "batch_replay_scope": replay_scope}
                if stable_open_owner_range and not self.owner_launcher_session():
                    visible_caps = {**visible_caps, "models": [
                        ({**card, "mode_duration_seconds": {"ambience": {
                            "min": STABLE_OPEN_AMBIENCE_PROBE, "max": STABLE_OPEN_AMBIENCE_PROBE,
                            "default": STABLE_OPEN_AMBIENCE_PROBE}}}
                         if card["id"] == STABLE_OPEN_MODEL else card)
                        for card in visible_caps["models"]]}
                if native_guest(owner):
                    visible_caps = {key: value for key, value in visible_caps.items()
                                    if key not in ("sfx_loop_repeat", "sfx_loop_keep")}
                    visible_caps = {**visible_caps, "models": [
                        {**card, "duration_seconds": {**card["duration_seconds"], "max": min(
                            card["duration_seconds"]["max"], GUEST_MAX_SECONDS)},
                         **({"mode_duration_max": {mode: min(limit, GUEST_MAX_SECONDS)
                                                    for mode, limit in card["mode_duration_max"].items()}}
                            if "mode_duration_max" in card else {})}
                        for card in visible_caps["models"] if card["id"] in native_guest_model_ids]}
                if _named_release_surface is not None:
                    visible_caps=_named_release_surface.authority._browser.capabilities_for(self,visible_caps,owner=owner)
                return self.respond(200, {**visible_caps, "private_listening_desk": True}
                    if private_listening_desk is not None and owner == private_listening_desk[1] else visible_caps)
            if path == "/api/jobs":
                return self.respond(200, {"jobs": store.list(owner,
                    include_dedicated=can_read_dedicated_browser(_native_staging,self,owner))})
            if store.dedicated_origin(match[1]) and not can_read_dedicated_browser(
                    _native_staging,self,owner,job_id=match[1]):
                return self.error(404,"Not found")
            if match[2] == "audio":
                master = store.job_master(owner,match[1])
                if master is not None:
                    return self.respond_master(store,master)
                return self.respond_audio(store.audio(owner, match[1]))
            else:
                job = store.get(owner, match[1])
                if job is not None:
                    return self.respond(200, job)
            return self.error(404, "Not found")

        def requested_range(self, size):
            ranges = self.headers.get_all("Range") or []
            if len(ranges) > 1:
                raise UnsatisfiableRange("Expected one range header")
            return audio_range(ranges[0] if ranges else None,size)

        def unavailable_range(self, size):
            return self.respond(416, {"error":"Requested audio range is unavailable"},
                                Content_Range=f"bytes */{size}",Accept_Ranges="bytes")

        def respond_master(self, store, master):
            try:
                part = self.requested_range(master.size)
            except UnsatisfiableRange:
                return self.unavailable_range(master.size)
            # Open before sending status so missing bytes cannot appear successful.
            with ExitStack() as opened:
                try:
                    stream = opened.enter_context(MasterStore(store.master_root).open(master))
                    stream.seek(part.start)
                except (OSError,ValueError):
                    return self.error(503, "Audio storage is unavailable.")
                headers = {"Content_Range":part.content_range} if part.partial else {}
                self.start_response(206 if part.partial else 200,part.length,"audio/wav",
                                    Accept_Ranges="bytes",X_Audio_Frames=str(master.frames),
                                    X_Audio_Sample_Rate=str(master.sample_rate),
                                    Content_Disposition='inline; filename="studio-take.wav"',**headers)
                remaining = part.length
                while remaining:
                    try:
                        block = stream.read(min(remaining,BLOCK_BYTES))
                        if not block:
                            return
                        self.wfile.write(block)
                    except (OSError,TimeoutError):
                        return
                    remaining -= len(block)

        def respond_audio(self, audio):
            if audio is None:
                return self.error(404, "Not found")
            headers = {"Accept_Ranges":"bytes"}
            try:
                part = self.requested_range(len(audio))
            except UnsatisfiableRange:
                return self.unavailable_range(len(audio))
            if part.partial:
                headers["Content_Range"] = part.content_range
            with wave.open(io.BytesIO(audio)) as source:
                return self.respond(206 if part.partial else 200,
                                    audio[part.start:part.stop], "audio/wav",
                                    X_Audio_Frames=str(source.getnframes()),
                                    X_Audio_Sample_Rate=str(source.getframerate()),
                                    Content_Disposition='inline; filename="studio-take.wav"', **headers)

        def project_media_allowed(self, library, owner, take_id, version_id):
            current = self.auth("read")
            if current is None:
                return False
            if current != owner:
                self.error(403,"Credential changed during playback")
                return False
            if not library.current_project_matches(owner,take_id,version_id):
                self.error(404,"Not found")
                return False
            return True

        def play_library_audio(self, owner, take_id, version_id=None, *, project=False):
            library = Library(db)
            master = library.take_master(owner,take_id,version_id=version_id)
            if version_id is None:
                audio = None if master else library.take_audio(owner,take_id)
                if project and not self.project_media_allowed(library,owner,take_id,version_id):
                    return
                return self.respond_master(library,master) if master else self.respond_audio(audio)
            try:
                with admit_long_render(master):
                    try:
                        source = library.version_source(owner,take_id,version_id)
                        audio = (render_edit(*source) if source[1] is not None else source[0]) if source else None
                    except (ValueError, OSError):
                        return self.error(422, "The kept sound could not be read")
                    if project and not self.project_media_allowed(library,owner,take_id,version_id):
                        return
                    return self.respond_audio(audio)
            except LongRenderBusy:
                return self.error(429, "Another long sound is being edited. Try again shortly.")

        def download_take(self, take_id, version_id, format, *, project_owner=None):
            owner = self.auth("read")
            if owner is None:
                return
            if project_owner is not None and project_owner != owner:
                return self.error(403,"Credential changed during export")
            if not export_slot.acquire(blocking=False):
                return self.error(429, "An export is already running. Try again shortly.")
            try:
                try:
                    library = Library(db)
                    source = ((library.export_pcm24(owner,take_id) if version_id is None else None)
                              if format == "wav24" else library.export_source(owner,take_id,version_id))
                except (OSError,ValueError):
                    return self.error(503, "Audio storage is unavailable.")
                if source is None:
                    return self.error(404, "Not found")
                if format == "mp3" and mp3_encoder is None:
                    return self.error(503, "MP3 export is not enabled on this server.")
                audio,meta,edit = source
                try:
                    wav = tagged_wav(render_edit(audio,edit) if edit else audio,meta,
                                     sample_bytes=3 if format == "wav24" else 2)
                    payload = encode_mp3(mp3_encoder,wav) if format == "mp3" else wav
                except ValueError:
                    return self.error(422, "This audio could not be exported.")
                current = self.auth("read")
                if current is None:
                    return
                if current != owner:
                    return self.error(403, "Credential changed during export")
                if project_owner is not None and not Library(db).current_project_matches(owner,take_id,version_id):
                    return self.error(404,"Not found")
                identity = version_id or take_id
                suffix = "-24bit.wav" if format == "wav24" else "." + format
                return self.respond(200,payload,"audio/mpeg" if format=="mp3" else "audio/wav",
                                    Content_Disposition=f'attachment; filename="studio-{identity}{suffix}"')
            finally:
                export_slot.release()

        def download_collection(self, collection_id):
            owner = self.auth("read")
            if owner is None:
                return
            return self.download_zip(owner, "studio-collection.zip",
                lambda cancelled: collection_zip(Library(db),owner,collection_id,cancelled=cancelled))

        def download_selection(self):
            owner = self.auth("read")
            if owner is None:
                return
            if self.headers.get_content_type() != "application/json":
                return self.error(415, "Expected application/json")
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 1 <= size <= 8192:
                    return self.error(413, "Invalid request size")
                raw = self.rfile.read(size)
                body = json.loads(raw)
                if len(raw) != size or not isinstance(body, dict):
                    raise ValueError("Invalid request")
                if body == {"all_active": True} and body["all_active"] is True:
                    items = None
                    filename = "studio-library.zip"
                elif body.keys() == {"items"} and isinstance(body["items"], list) and body["items"]:
                    items = body["items"]
                    filename = "studio-selection.zip"
                else:
                    raise ValueError("Invalid selection")
            except (ValueError, TimeoutError, RecursionError):
                return self.error(400, "Select library items or explicitly request all active originals.")
            return self.download_zip(owner, filename,
                lambda cancelled: selection_zip(Library(db),owner,items,cancelled=cancelled))

        def download_zip(self, owner, filename, open_bundle):
            if not export_slot.acquire(blocking=False):
                return self.error(429, "An export is already running. Try again shortly.")
            try:
                # Resolve again without writing a second response from the staging
                # callbacks or transfer loop. Honor native no-fallback behavior
                # and require the same mode, owner and scope throughout.
                native, _ = self.resolve_principal()
                def allowed():
                    mode, principal = self.resolve_principal()
                    return (mode == native and principal is not None
                            and principal[0] == owner and "read" in principal[1])
                with ExitStack() as opened:
                    try:
                        bundle = opened.enter_context(open_bundle(lambda:not allowed()))
                    except ExportCancelled:
                        if self.auth("read") is not None:
                            return self.error(403, "Credential changed during export")
                        return
                    except EmptyExport as exc:
                        return self.error(409, str(exc))
                    except ExportTooLarge as exc:
                        return self.error(413, str(exc))
                    except OSError as exc:
                        if exc.errno in (errno.ENOSPC,errno.EDQUOT):
                            return self.error(507, "Not enough temporary storage. No ZIP was sent.")
                        return self.error(422, "A saved version could not be read. No ZIP was sent.")
                    except (ValueError,wave.Error,EOFError):
                        return self.error(422, "A saved version could not be read or rendered. No ZIP was sent.")
                    current = self.auth("read")
                    if current is None:
                        return
                    if current != owner or not allowed():
                        return self.error(403, "Credential changed during export")
                    if bundle is None:
                        return self.error(404, "Not found")
                    self.start_response(200,os.fstat(bundle.fileno()).st_size,"application/zip",
                                        Content_Disposition=f'attachment; filename="{filename}"')
                    try:
                        for chunk in iter(lambda:bundle.read(BLOCK_BYTES),b""):
                            if not allowed():
                                self.close_connection = True
                                return
                            self.wfile.write(chunk)
                    except OSError:
                        return
            finally:
                export_slot.release()

        def search_takes(self, path):
            owner = self.auth("read")
            if owner is None:
                return
            try:
                if len(path) > 2048:
                    raise ValueError("Invalid search")
                query = parse_qs(urlsplit(path).query, keep_blank_values=True,
                                 max_num_fields=5, errors="strict")
                if (query.keys() - {"q", "favorite", "archived", "collection", "kind"}
                        or any(len(values) != 1 for values in query.values())
                        or any(query.get(key, ["0"])[0] not in {"0", "1"}
                               for key in ("favorite", "archived"))):
                    raise ValueError("Invalid search")
                kind = query.get("kind", [None])[0]
                if kind not in {None, "sfx", "music"}:
                    raise ValueError("Invalid take type")
                collection = query.get("collection", [None])[0]
                if collection is not None and not ID.fullmatch(collection):
                    raise ValueError("Invalid collection")
                results = Library(db).search(owner, query.get("q", [""])[0],
                                             query.get("favorite") == ["1"],
                                             query.get("archived") == ["1"], collection, kind=kind)
            except ValueError:
                return self.error(400, "Invalid library search")
            return self.respond(200, {"takes": results}) if results is not None else self.error(404, "Not found")

        def write_take(self, take_id):
            owner = self.auth("submit")
            if owner is None:
                return
            if self.headers.get_content_type() != "application/json":
                return self.error(415, "Expected application/json")
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 4096:
                    return self.error(413, "Invalid request size")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("Invalid body")
                if take_id is None:
                    job_id = body.pop("job_id", None)
                    if (not isinstance(job_id, str) or not re.fullmatch(r"[a-f0-9]{32}", job_id)
                            or "title" not in body or "archived" in body):
                        raise ValueError("Invalid source or title")
                    if request_store().dedicated_origin(job_id):
                        return self.error(404,"Not found")
                    result = Library(db).keep(owner, job_id, body)
                    if result is None:
                        return self.error(404, "Not found")
                    made, take = result
                    return self.respond(201 if made else 200, take)
                revision = body.pop("revision", None)
                if type(revision) is not int or not 1 <= revision < 2**63 - 1 or not body:
                    raise ValueError("Missing revision or changes")
                take = Library(db).update(owner, take_id, revision, body)
                return self.respond(200, take) if take else self.error(404, "Not found")
            except StaleTake as exc:
                return self.error(409, str(exc))
            except QueueFull as exc:
                return self.error(429, str(exc))
            except (ValueError, TypeError, TimeoutError, RecursionError):
                return self.error(400, "Invalid take metadata")

        def post_edit(self, job_id, action):
            owner = self.auth("read")
            if owner is None:
                return
            store = request_store()
            job = store.get(owner, job_id)
            if not job or job["recipe"]["kind"] != "sfx":
                return self.error(404, "Not found")
            master = store.job_master(owner, job_id)
            source = None if master else store.audio(owner, job_id)
            if source is None and master is None:
                return self.error(404, "Not found")
            if self.headers.get_content_type() != "application/json":
                return self.error(415, "Expected application/json")
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > 1024:
                    return self.error(413, "Invalid request size")
                edit = json.loads(self.rfile.read(length))
                repeats, overlap_frames = 1, 0
                if isinstance(edit, dict):
                    if action == "preview":
                        repeats = edit.pop("repeats", 1)
                    if action in ("preview", "loop-tile"):
                        overlap_frames = edit.pop("overlap_frames", 0)
            except (ValueError, TypeError, TimeoutError, RecursionError, OSError):
                return self.error(400, "Invalid sound edit")
            try:
                with admit_long_render(master):
                    try:
                        if master:
                            audio = SfxMasterStore(MasterStore(store.master_root)).edit(
                                master, edit, repeats=repeats, overlap_frames=overlap_frames,
                                loop_tile=action == "loop-tile")
                        else:
                            audio = render_edit(source, edit, repeats=repeats, overlap_frames=overlap_frames,
                                                loop_tile=action == "loop-tile")
                    except AuditionTooLarge:
                        return self.error(413, "Trim to a shorter segment or preview once; the repeated audition is too large.")
                    except (ValueError, TypeError, OSError):
                        return self.error(400, "Invalid sound edit")
                    disposition = "inline" if action == "preview" else "attachment"
                    filename = "studio-loop-tile.wav" if action == "loop-tile" else "studio-sfx-edit.wav"
                    return self.respond(200, audio, "audio/wav",
                                        Content_Disposition=f'{disposition}; filename="{filename}"')
            except LongRenderBusy:
                return self.error(429, "Another long sound is being edited. Try again shortly.")

        def post_repeated_loop(self, job_id):
            if not sfx_loop_repeat:
                return self.error(404, "Not found")
            owner = self.auth("read", launcher_feature=True)
            if owner is None:
                return
            if native_guest(owner):
                return self.error(404, "Not found")
            store = request_store()
            job = store.get(owner, job_id)
            if not job or job["status"] != "ready" or job["recipe"]["kind"] != "sfx":
                return self.error(404, "Not found")
            if self.headers.get_content_type() != "application/json":
                return self.error(415, "Expected application/json")
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 1024:
                    return self.error(413, "Invalid request size")
                raw = self.rfile.read(length)
                body = json.loads(raw)
                required = {"start_frame", "end_frame", "overlap_frames"}
                if (len(raw) != length or not isinstance(body, dict)
                        or body.keys() not in (required | {"count"}, required | {"target_frames"})
                        or any(type(value) is not int for value in body.values())):
                    raise ValueError("Invalid repeated loop request")
                positions = {key: body[key] for key in ("start_frame", "end_frame")}
                overlap = body["overlap_frames"]
                repeat = {key: body[key] for key in ("count", "target_frames") if key in body}
            except (ValueError, TypeError, TimeoutError, RecursionError, OSError):
                return self.error(400, "Invalid repeated loop edit")

            try:
                # Even a tiny source can produce a large repeated output.
                # Hold the same media slot through reading, rendering and delivery.
                with admit_long_render(None, repeated_export=True):
                    try:
                        master = store.job_master(owner, job_id)
                        if master:
                            edit = Edit.parse(positions, master.frames)
                            frames = loop_tile_frames(edit.end_frame - edit.start_frame,
                                                      master.sample_rate, overlap)
                            repeated_loop_frames(frames, master.sample_rate, master.channels, **repeat)
                            tile = SfxMasterStore(MasterStore(store.master_root)).edit(
                                master, positions, overlap_frames=overlap, loop_tile=True)
                        else:
                            source = store.audio(owner, job_id)
                            if source is None:
                                return self.error(404, "Not found")
                            with wave.open(io.BytesIO(source), "rb") as wav:
                                edit = Edit.parse(positions, wav.getnframes())
                                frames = loop_tile_frames(edit.end_frame - edit.start_frame,
                                                          wav.getframerate(), overlap)
                                repeated_loop_frames(frames, wav.getframerate(), wav.getnchannels(), **repeat)
                            tile = render_edit(source, positions, overlap_frames=overlap, loop_tile=True)
                        audio = render_repeated_loop_wav(tile, **repeat)
                    except RepeatedLoopTooLarge:
                        return self.error(413, "The repeated loop exceeds the download size or duration limit.")
                    except (ValueError, TypeError, OSError, wave.Error, EOFError):
                        return self.error(400, "Invalid repeated loop edit")
                    current = self.auth("read", launcher_feature=True)
                    if current is None:
                        return
                    if current != owner:
                        return self.error(403, "Credential changed during export")
                    if store.get(owner, job_id) != job:
                        return self.error(404, "Not found")
                    try:
                        return self.respond(200, audio, "audio/wav",
                                            Content_Disposition='attachment; filename="studio-loop-repeat.wav"')
                    except (BrokenPipeError, ConnectionResetError, TimeoutError):
                        return
            except LongRenderBusy:
                return self.error(429, "Another long sound is being edited. Try again shortly.")

        def save_edit(self, job_id):
            owner = self.auth("submit")
            if owner is None:
                return
            store = request_store()
            previous = store.sound_edit(owner, job_id)
            if previous is None:
                return self.error(404, "Not found")
            if self.headers.get_content_type() != "application/json":
                return self.error(415, "Expected application/json")
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 1024:
                    return self.error(413, "Invalid request size")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict) or body.keys() != {"revision", "edit"}:
                    raise ValueError("Invalid edit body")
                revision = body["revision"]
                if type(revision) is not int or not 0 <= revision < 2**63 - 1:
                    raise ValueError("Invalid revision")
                master = store.job_master(owner, job_id)
                if master:
                    frames = master.frames
                else:
                    with wave.open(io.BytesIO(store.audio(owner, job_id))) as source:
                        frames = source.getnframes()
                edit = asdict(Edit.parse(body["edit"], frames))
            except (ValueError, TypeError, TimeoutError, RecursionError, wave.Error, EOFError):
                return self.error(400, "Invalid sound edit")
            if not store.save_sound_edit(owner, job_id, revision, edit):
                return self.error(409, "Saved edit changed. Reopen this sound to load the latest version.")
            return self.respond(200, {"revision": revision + 1, "edit": edit})

        def keep_loop_tile(self, job_id):
            if loop_keep_guard is None and not native_loop_keep:
                return self.error(404, "Not found")
            owner = self.auth("submit", launcher_feature=True)
            if owner is None:
                return
            if self.headers.get_content_type() != "application/json":
                return self.error(415, "Expected application/json")
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 256:
                    return self.error(413, "Invalid request size")
                body = json.loads(self.rfile.read(length))
                if (not isinstance(body,dict) or body.keys() != {"start_frame","end_frame","overlap_frames"}
                        or any(type(value) is not int for value in body.values())):
                    raise ValueError("Invalid loop positions")
                credential = self.headers.get("Authorization", "")
                library = Library(db)
                candidate = library.get(owner, job_id)
                if not candidate or candidate["status"] != "ready" or candidate["recipe"]["kind"] != "sfx":
                    return self.error(404, "Not found")
                if native_loop_keep:
                    # auth() above admitted this exact cookie with same-origin
                    # and session-bound CSRF, never a bearer or guest.
                    token = _native_staging._cookie(self)
                    def authorize_commit(expected):
                        return _native_staging.accounts.loop_commit_for_member(token, expected)
                else:
                    def authorize_commit(expected):
                        return loop_keep_guard(credential, expected)
                with admit_long_render(None, repeated_export=True):
                    result = library.keep_loop(owner, job_id, body, authorize_commit=authorize_commit)
                if result is None:
                    return self.error(404, "Not found")
                created,item = result
                return self.respond(201 if created else 200, item)
            except PermissionError:
                return self.error(403, "Credential changed during loop keep")
            except sqlite3.OperationalError:
                return self.error(503, "Loop storage is temporarily unavailable")
            except StaleTake as exc:
                return self.error(409, str(exc))
            except (QueueFull, LongRenderBusy):
                return self.error(429, "Loop storage or processing limit reached. Try again shortly.")
            except (ValueError, TypeError, TimeoutError, RecursionError, OSError, wave.Error):
                return self.error(400, "Invalid or unavailable loop tile")

        def keep_saved_edit(self, job_id):
            owner = self.auth("submit")
            if owner is None:
                return
            if self.headers.get_content_type() != "application/json":
                return self.error(415, "Expected application/json")
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 128:
                    return self.error(413, "Invalid request size")
                body = json.loads(self.rfile.read(length))
                if (not isinstance(body, dict) or body.keys() != {"revision"}
                        or type(body["revision"]) is not int or not 1 <= body["revision"] < 2**63 - 1):
                    raise ValueError("Invalid saved revision")
                result = Library(db).keep_edit(owner, job_id, body["revision"])
            except StaleTake as exc:
                return self.error(409, str(exc))
            except QueueFull as exc:
                return self.error(429, str(exc))
            except (ValueError, TypeError, TimeoutError, RecursionError):
                return self.error(400, "Invalid saved revision")
            if result is None:
                return self.error(404, "Not found")
            made, item = result
            return self.respond(201 if made else 200, item)

        def write_collection(self, collection_id):
            owner = self.auth("submit")
            if owner is None:
                return
            if self.headers.get_content_type() != "application/json":
                return self.error(415, "Expected application/json")
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 1024:
                    return self.error(413, "Invalid request size")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("Invalid request")
                library = Library(db)
                if collection_id is None and body.keys() == {"name"}:
                    made, group = library.create_collection(owner, body["name"])
                    return self.respond(201 if made else 200, group)
                if (collection_id is not None and body.keys() == {"take_id","included"}
                        and isinstance(body["take_id"],str) and ID.fullmatch(body["take_id"])
                        and type(body["included"]) is bool):
                    if library.set_membership(owner, collection_id, body["take_id"], body["included"]):
                        return self.respond(200, body)
                    return self.error(404, "Not found")
                raise ValueError("Invalid request")
            except QueueFull as exc:
                return self.error(429, str(exc))
            except (ValueError, TypeError, TimeoutError, RecursionError):
                return self.error(400, "Invalid collection request")

        def write_lyric_draft(self, draft_id):
            owner = self.auth("submit")
            if owner is None:
                return
            if self.headers.get_content_type() != "application/json":
                return self.error(415, "Expected application/json")
            from .lyric_drafts import LyricDrafts, StaleDraft
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 32_768:
                    return self.error(413, "Invalid request size")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("Invalid lyric draft")
                drafts = LyricDrafts(db)
                if draft_id is None and body.keys() <= {"lyrics"}:
                    return self.respond(201, drafts.create(owner, body.get("lyrics", "")))
                if draft_id and body.keys() == {"revision", "lyrics"}:
                    result = drafts.save(owner, draft_id, body["revision"], body["lyrics"])
                    return self.respond(200, result) if result is not None else self.error(404, "Not found")
                raise ValueError("Invalid lyric draft")
            except StaleDraft:
                return self.error(409, "Draft changed. Reopen the latest version before saving.")
            except QueueFull:
                return self.error(429, "Lyric draft storage limit reached")
            except (ValueError, TypeError, TimeoutError, RecursionError):
                return self.error(400, "Invalid lyric draft")

        def submit_recipe(self, owner, body):
            if not isinstance(body, dict) or "lyric_draft" not in body:
                return body, None
            from .lyric_drafts import LyricDrafts
            reference = body["lyric_draft"]
            if (not isinstance(reference, dict) or reference.keys() != {"id", "revision"}
                    or not isinstance(reference["id"], str) or not ID.fullmatch(reference["id"])
                    or type(reference["revision"]) is not int or not 1 <= reference["revision"] < 2**63):
                raise ValueError("Invalid lyric draft reference")
            recipe = {k: v for k, v in body.items() if k != "lyric_draft"}
            resolved = LyricDrafts(db).snapshot(owner, reference["id"], reference["revision"], recipe)
            if resolved is None:
                raise LookupError("Lyric draft not found")
            return resolved, (reference["id"], reference["revision"])

        def write_current_project(self, *, items=False):
            owner = self.auth("submit")
            if owner is None:
                return
            if self.headers.get_content_type() != "application/json":
                return self.error(415,"Expected application/json")
            try:
                size=int(self.headers.get("Content-Length","0"))
                if not 1 <= size <= 256:
                    return self.error(413,"Invalid request size")
                raw=self.rfile.read(size)
                project=json.loads(raw)
                keys = {"take_id","version_id","action"} if items else {"take_id","version_id"}
                if len(raw) != size or not isinstance(project,dict) or project.keys() != keys:
                    raise ValueError("Invalid project reference")
                take_id,version_id=project["take_id"],project["version_id"]
                action=project.get("action")
                if items and (take_id is None or action not in ("add","remove")):
                    raise ValueError("Invalid project action")
                if ((take_id is None and version_id is not None) or
                    any(item is not None and (not isinstance(item,str) or not ID.fullmatch(item))
                        for item in (take_id,version_id))):
                    raise ValueError("Invalid project reference")
            except (ValueError,TypeError,TimeoutError,RecursionError):
                return self.error(400,"Invalid project reference")
            library=Library(db)
            try:
                result=(library.change_project_item(owner,action,take_id,version_id) if items else
                    library.set_current_project(owner,take_id,version_id))
            except QueueFull as exc:
                return self.error(429,str(exc))
            if result is None:
                return self.error(404,"Not found")
            return self.respond(200,result)

        def preview_launch(self):
            if not launcher_host:
                return self.error(404, "Not found")
            hosts = self.headers.get_all("Host", [])
            origins = self.headers.get_all("Origin", [])
            if self.path == "/api/preview-launcher/grant":
                if saved_loop_external_issuer:
                    return self.error(404, "Not found")
                if hosts != [f"127.0.0.1:{self.server.server_port}"] or origins:
                    return self.error(403, "Private launcher request required")
                raw = self.headers.get("Authorization", "")
                grant = launcher.issue(raw[7:] if raw.startswith("Bearer ") else "")
                if not grant:
                    return self.error(401, "Private launcher authorization required")
                return self.respond(200, {"grant": grant})
            if hosts != [launcher_host] or origins != ["null"]:
                return self.error(403, "Private launcher request required")
            sizes = self.headers.get_all("Content-Length", [])
            if sizes != ["49"] or self.headers.get_content_type() != "application/x-www-form-urlencoded":
                return self.error(400, "Invalid launcher request")
            try:
                payload = self.rfile.read(49).decode("ascii")
            except (UnicodeError, OSError):
                return self.error(400, "Invalid launcher request")
            marker = b'<input id="token"'
            page = PAGE.read_bytes()
            if page.count(marker) != 1 or not payload.startswith("grant="):
                return self.error(400, "Invalid launcher request")
            grant = payload[6:]
            if not re.fullmatch(r"[A-Za-z0-9_-]{43}", grant):
                return self.error(401, "Private launch expired. Open the launcher again.")
            session = launcher.exchange(grant)
            if not session:
                return self.respond(401, PREVIEW_LAUNCH_RECOVERY, "text/html; charset=utf-8",
                                    Referrer_Policy="no-referrer")
            page = page.replace(marker, marker + b' data-preview-launch value="' + session.encode("ascii") + b'"', 1)
            return self.respond(200, page, "text/html; charset=utf-8", Referrer_Policy="no-referrer")

        def do_POST(self):
            if _named_release_surface is not None:
                try:
                    _named_release_surface.require_request_authority()
                except (ValueError,RuntimeError,OSError):
                    return self.error(503,"Private Studio release unavailable")
            if _private_native is not None and not _native_staging._local(self):
                return self.error(421, "This Studio address is not configured")
            if self.path.startswith("/api/v1/"):
                return self.integration_route()
            if integration_api_only:
                return self.error(404, "Not found")
            if self.path == "/api/native/admin/guest-cap" and _private_native is not None:
                return _native_staging.update_guest_cap(self, lambda: Store(db, native_guest_cap=True))
            if _native_staging is not None and self.path.startswith("/api/native/"):
                return _native_staging.post(self)
            if self.path == "/api/composer":
                _, principal = self.resolve_principal()
                if not principal:
                    return self.error(401, "Sign-in required")
                owner, scopes = principal
                if not {"submit", "read"}.issubset(scopes):
                    return self.error(403, "Composer requires read and submit access")
                from .integration_http import serve_composer
                return serve_composer(self, request_store(), owner, "Studio",
                                      lambda: self.resolve_principal()[1] == principal)
            membership = re.fullmatch(r"/api/takes/([a-f0-9]{32})/(archive|restore)",self.path)
            if membership and _named_release_surface is not None:
                owner = self.auth("submit")
                if owner is None:
                    return
                if native_guest(owner) or self.headers.get("Content-Length","0")!="0" or self.headers.get("Transfer-Encoding"):
                    return self.error(400,"Expected an empty member request")
                try:
                    if not request_store().archive_take(owner,membership[1],membership[2]=="archive"):
                        return self.error(404,"Not found")
                except ValueError as exc:
                    return self.error(409,str(exc))
                return self.respond(200,{"id":membership[1]})
            retry = BATCH_RETRY.fullmatch(self.path)
            if retry and batch_preview:
                owner = self.auth("submit", launcher_feature=True)
                if owner is None:
                    return
                if native_guest(owner):
                    return self.error(403, "Batch takes require a Studio account.")
                if self.headers.get_content_type() != "application/json":
                    return self.error(415, "Expected application/json")
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 1 <= length <= 128:
                        return self.error(413, "Invalid request size")
                    body = json.loads(self.rfile.read(length))
                    if (not isinstance(body, dict) or body.keys() != {"attempt"}
                            or type(body["attempt"]) is not int or not 0 <= body["attempt"] < 2**63):
                        raise ValueError()
                except (ValueError, TypeError, TimeoutError, RecursionError):
                    return self.error(400, "Invalid take attempt")
                try:
                    enabled = {card["id"] for card in caps["models"] if card.get("batch_takes_max")}
                    job = request_store().retry_batch_take(owner, retry[1], body["attempt"], enabled)
                except QueueFull as exc:
                    return self.error(429, str(exc))
                except ValueError as exc:
                    return self.error(409, str(exc))
                return self.respond(200, job) if job is not None else self.error(404, "Not found")
            if self.path in {"/", "/api/preview-launcher/grant"}:
                return self.preview_launch()
            if self.path == "/api/current-project":
                return self.write_current_project()
            if self.path == "/api/current-project/items":
                return self.write_current_project(items=True)
            if self.path == "/api/library/export.zip":
                return self.download_selection()
            draft = LYRIC_DRAFT.fullmatch(self.path)
            if self.path == "/api/lyric-drafts" or draft:
                return self.write_lyric_draft(draft[1] if draft else None)
            if self.path == "/api/collections":
                return self.write_collection(None)
            members = MEMBERS.fullmatch(self.path)
            if members:
                return self.write_collection(members[1])
            for unresolved in (KEEP_LOOP,KEEP_EDIT,EDIT_STATE,LOOP_REPEAT,EDIT_ROUTE):
                candidate_edit=unresolved.fullmatch(self.path)
                if candidate_edit and request_store().dedicated_origin(candidate_edit[1]):
                    if self.auth("read") is None:
                        return
                    return self.error(404,"Not found")
            keep_loop = KEEP_LOOP.fullmatch(self.path)
            if keep_loop:
                return self.keep_loop_tile(keep_loop[1])
            keep_edit = KEEP_EDIT.fullmatch(self.path)
            if keep_edit:
                return self.keep_saved_edit(keep_edit[1])
            if self.path == "/api/library":
                return self.write_take(None)
            take = TAKE.fullmatch(self.path)
            if take and not take[2]:
                return self.write_take(take[1])
            saved = EDIT_STATE.fullmatch(self.path)
            if saved:
                return self.save_edit(saved[1])
            repeated = LOOP_REPEAT.fullmatch(self.path)
            if repeated:
                return self.post_repeated_loop(repeated[1])
            edit = EDIT_ROUTE.fullmatch(self.path)
            if edit:
                return self.post_edit(*edit.groups())
            match = JOB.fullmatch(self.path)
            if match and match[2] == "cancel":
                owner = self.auth("cancel")
                if owner is None:
                    return
                store = request_store()
                if owner_tailnet_demo and batch_preview:
                    candidate = store.get(owner, match[1])
                    if candidate is not None and "batch_id" in candidate:
                        current = self.auth("cancel", launcher_feature=True)
                        if current is None:
                            return
                        if current != owner:
                            return self.error(403, "Credential changed")
                if store.dedicated_origin(match[1]):
                    return self.error(404, "Not found")
                else:
                    job = store.cancel(owner, match[1])
                return self.respond(200, job) if job is not None else self.error(404, "Not found")
            batch = self.path == "/api/job-batches" and batch_preview
            if self.path != "/api/jobs" and not batch:
                return self.error(404, "Not found")
            owner = self.auth("submit", launcher_feature=batch)
            if owner is None:
                return
            if batch and native_guest(owner):
                return self.error(403, "Batch takes require a Studio account.")
            key = self.headers.get("Idempotency-Key", "")
            if not KEY.fullmatch(key):
                return self.error(400, "Valid Idempotency-Key required")
            if self.headers.get_content_type() != "application/json":
                return self.error(415, "Expected application/json")
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > 8192:
                    return self.error(413, "Invalid request size")
                body = json.loads(self.rfile.read(length))
                if batch:
                    if (not isinstance(body, dict) or body.keys() != {"count", "recipe"}
                            or type(body["count"]) is not int or body["count"] not in (2, 3)
                            or not isinstance(body["recipe"], dict)
                            or body["recipe"].get("model") not in batch_models
                            or "seed" in body["recipe"] or "variation_of" in body["recipe"]):
                        return self.error(400, "Choose two or three takes with a supported engine and no fixed seed.")
                    fingerprint = sha256(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                                   allow_nan=False).encode("ascii")).hexdigest()
                    count, body = body["count"], body["recipe"]
                    try:
                        replay = request_store().replay_batch(owner, key, fingerprint)
                    except ValueError:
                        return self.error(409, "Idempotency key already used for a different recipe")
                    if replay is not None:
                        return self.respond(202, replay)
                variation_of = None
                lyric_reference = None
                if isinstance(body, dict) and "variation_of" in body:
                    variation_of = body.pop("variation_of")
                    if not isinstance(variation_of, str) or not ID.fullmatch(variation_of):
                        raise ValueError("Invalid source take identifier")
                if isinstance(body, dict) and "lyric_draft" in body:
                    from .lyric_drafts import StaleDraft
                    try:
                        body, lyric_reference = self.submit_recipe(owner, body)
                    except StaleDraft:
                        return self.error(409, "Lyric draft revision not found")
                    except LookupError:
                        return self.error(404, "Not found")
                expanded=None
                if _named_release_surface is not None:
                    expanded=_named_release_surface.authority._browser.prepare_submission(
                        self,body,owner=owner,batch=batch,variation_of=variation_of,lyric_reference=lyric_reference)
                recipe = expanded.recipe if expanded is not None else validate_input(body, **recipe_options,
                                  stable_open_ambience_range=(stable_open_ambience_range or
                                      (stable_open_owner_range and bool(self.owner_launcher_session()))))
            except (PermissionError,RuntimeError):
                return self.error(403,"Designated owner authorization is required")
            except (ValueError, TypeError, TimeoutError, RecursionError):
                return self.error(400, "Invalid or unsupported recipe")
            try:
                if _named_release_surface is not None and recipe["model"]==MODEL:
                    return self.error(400,"Synthetic fixture is not a real-model release engine")
                reserve_gpus = 1 if recipe["model"] == STABLE_OPEN_MODEL else None
                if batch:
                    seeds = SystemRandom().sample(range(1, ACE_MAX_SEED + 1), count)
                    recipes = [dict(recipe, seed=seed) for seed in seeds]
                    return self.respond(202, request_store().submit_batch(owner, key, fingerprint, recipes, reserve_gpus=reserve_gpus, lyric_reference=lyric_reference))
                guest = native_guest(owner)
                if guest and recipe["model"] not in native_guest_model_ids:
                    return self.error(403, "This model requires a Studio account.")
                if guest and recipe["duration"] > GUEST_MAX_SECONDS:
                    return self.error(400, f"Guest takes can be at most {GUEST_MAX_SECONDS} seconds.")
                submission_store = (Store(db, active_limit=1, stored_limit=100,
                                          native_guest_cap=_native_staging.guest_cap_enabled)
                                    if guest else request_store())
                return self.respond(202, submission_store.submit(owner, key, recipe,
                                                          reserve_gpus=reserve_gpus, variation_of=variation_of,
                                                          lyric_reference=lyric_reference,
                                                          **({} if expanded is None else {"owner_range_admission":expanded.admission})))
            except (PermissionError,RuntimeError):
                return self.error(403,"Designated owner authorization is required")
            except VariationSourceUnavailable:
                return self.error(404, "Variation source not found")
            except VariationRecipeMismatch as exc:
                return self.error(422, str(exc))
            except QueueFull as exc:
                return self.error(429, str(exc))
            except ExpiredTake as exc:
                return self.error(410, str(exc))
            except ValueError:
                return self.error(409, "Idempotency key already used for a different recipe")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    from .self_hosted import main
    main()
