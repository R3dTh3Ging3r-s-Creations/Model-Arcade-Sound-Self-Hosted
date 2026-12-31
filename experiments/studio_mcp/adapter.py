"""Local Studio MCP stdio adapter for the versioned integration API."""
import http.client
import hashlib
import json
from pathlib import Path
import os
import re
import ssl
import socket
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

MAX_MESSAGE = 65536
MAX_WAV_BYTES = 192 * 1024 * 1024
PROTOCOL = "2025-06-18"
PREFIX = "/api/v1"
IDENT = r"[A-Za-z0-9_-]{1,128}"
DNS_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
                      r"(?:[.][a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+", re.ASCII)


def object_schema(properties, required):
    return {"type": "object", "properties": properties, "required": required,
            "additionalProperties": False}


def bounded(minimum, maximum):
    return {"type": "string", "minLength": minimum, "maxLength": maximum}


TOOLS = {
    "list_models": ("List available Studio audio models.", object_schema({}, [])),
    "generate_sound": (
        "Queue one basic audio take (sound effects/ambience up to 60 seconds). For full model-specific modes and duration limits use generate_recipe after list_models. Returns a job ID; reuse the same idempotency key to retry the same request.",
        object_schema({
            "model": {**bounded(1, 128), "pattern": f"^{IDENT}$"},
            "mode": {"type": "string", "enum": ["music", "ambience", "sfx"]},
            "prompt": bounded(1, 4000),
            "duration_seconds": {"type": "integer", "minimum": 1, "maximum": 240},
            "idempotency_key": {**bounded(1, 128), "pattern": f"^{IDENT}$"},
        }, ["model", "mode", "prompt", "duration_seconds", "idempotency_key"])),
    "generate_recipe": (
        "Preferred for full model parity: call list_models, then queue a supported Studio recipe with the advertised mode and duration (including long ambience where supported). Supports lyrics, BPM, seed and negative prompt when the model accepts them.",
        object_schema({
            "model": {**bounded(1, 128), "pattern": f"^{IDENT}$"},
            "kind": {"type": "string", "enum": ["music", "sfx"]},
            "mode": {"type": "string", "enum": ["instrumental", "lyrics", "one-shot", "ambience", "loop"]},
            "prompt": bounded(1, 4000), "lyrics": bounded(1, 4000),
            "negative_prompt": bounded(1, 240),
            "duration": {"type": "integer", "minimum": 1, "maximum": 240},
            "seed": {"type": "integer", "minimum": 0, "maximum": 4294967295},
            "label": {**bounded(1,64), "pattern":"^[a-zA-Z0-9 ._-]{1,64}$"},
            "keyscale": bounded(1, 12), "timesignature": bounded(1, 1),
            "vocal_language": bounded(2, 7),
            "bpm": {"type": "integer", "minimum": 30, "maximum": 300},
            "idempotency_key": {**bounded(1, 128), "pattern": "^[A-Za-z0-9._-]{1,128}$"},
        }, ["model", "kind", "mode", "prompt", "duration", "idempotency_key"])),
    "get_job_status": ("Read an owned job's current state.",
                       object_schema({"job_id": {**bounded(1, 128), "pattern": f"^{IDENT}$"}},
                                     ["job_id"])),
    "save_to_library": ("Save the original WAV of a ready take submitted by this integration.",
                        object_schema({"job_id": {**bounded(32, 32), "pattern":"^[0-9a-f]{32}$"},
                                       "title": bounded(1, 120)}, ["job_id", "title"])),
    "add_to_current_project": ("Add this integration's already saved take to the member's Current Project.",
                               object_schema({"job_id": {**bounded(32, 32), "pattern":"^[0-9a-f]{32}$"}},
                                             ["job_id"])),
    "retry_batch_take": ("Retry one of this integration’s failed or cancelled batch takes without replacing the other take.",
                         object_schema({"job_id": {**bounded(32, 32), "pattern":"^[0-9a-f]{32}$"},
                                        "attempt": {"type":"integer", "minimum":0, "maximum":9007199254740991}},
                                       ["job_id", "attempt"])),
    "cancel_job": ("Cancel an active take submitted by this integration; completed audio is unchanged.",
                   object_schema({"job_id": {**bounded(32, 32), "pattern": "^[0-9a-f]{32}$"}},
                                 ["job_id"])),
    "render_loop": ("Export a non-destructive preview, reusable tile, or exact repeated WAV from a ready sound.",
                   object_schema({"job_id": {**bounded(32, 32), "pattern":"^[0-9a-f]{32}$"},
                       "mode":{"type":"string","enum":["preview","tile","repeat"]},
                       **{field:{"type":"integer","minimum":0,"maximum":11520000}
                          for field in ("start_frame","end_frame","overlap_frames","repeats","count","target_frames")}},
                       ["job_id","mode","start_frame","end_frame","overlap_frames"])),
    "download_mp3": ("Encode a ready take from this integration with Studio’s local MP3 encoder.",
                     object_schema({"job_id": {**bounded(32, 32), "pattern":"^[0-9a-f]{32}$"}}, ["job_id"])),
    "download_wav": ("Download a finished owned take to Studio's configured local download directory.",
                     object_schema({"job_id": {**bounded(32, 32), "pattern": "^[0-9a-f]{32}$"}},
                                   ["job_id"])),
}


_recipe_props = {key: value for key, value in TOOLS["generate_recipe"][1]["properties"].items()
                 if key not in {"idempotency_key", "seed", "label"}}
TOOLS["generate_batch"] = (
    "Queue two takes, or three on supported effects engines, with distinct automatic seeds.",
    object_schema({"count":{"type":"integer","minimum":2,"maximum":3},
                   "recipe":object_schema(_recipe_props, ["model", "kind", "mode", "prompt", "duration"]),
                   "idempotency_key":{**bounded(1,128), "pattern":"^[A-Za-z0-9._-]{1,128}$"}},
                  ["recipe", "idempotency_key"]),
)


class ToolError(Exception):
    pass


def validate(name, args):
    _validate_object(TOOLS[name][1], args)
    if name == "generate_sound" and args["mode"] != "music" and args["duration_seconds"] > 60:
        raise ToolError("Sound effects and ambience cannot exceed 60 seconds.")


def _validate_object(schema, args):
    if (not isinstance(args, dict) or set(schema["required"]) - args.keys()
            or args.keys() - schema["properties"].keys()):
        raise ToolError("Invalid tool arguments.")
    for field, value in args.items():
        rules = schema["properties"][field]
        if rules["type"] == "object":
            _validate_object(rules, value)
        elif rules["type"] == "string":
            if (not isinstance(value, str) or not value.strip() or
                    not rules.get("minLength", 1) <= len(value) <= rules.get("maxLength", 9999) or
                    ("enum" in rules and value not in rules["enum"]) or
                    ("pattern" in rules and not re.fullmatch(rules["pattern"], value))):
                raise ToolError("Invalid tool arguments.")
        elif type(value) is not int or not rules["minimum"] <= value <= rules["maximum"]:
            raise ToolError("Invalid tool arguments.")



class _PrivateForwardHTTPSConnection(http.client.HTTPSConnection):
    """Resolve only the TCP hop locally; retain native HTTPS DNS authority."""
    def __init__(self, host, port, *, timeout, context):
        super().__init__(host, port, timeout=timeout, context=context)
        self._create_connection = self._loopback_connection

    def _loopback_connection(self, address, timeout, source_address):
        if address != (self.host, self.port) or self.host != "sound-api.localhost":
            raise OSError("Private Studio forward authority changed")
        return socket.create_connection(("127.0.0.1", self.port), timeout, source_address)


class Studio:
    def __init__(self, origin, key, download_dir=None, ca_file=None, connect_address=None):
        parsed = urlsplit(origin)
        name = parsed.hostname
        https = parsed.scheme == "https"
        if (parsed.scheme not in {"http", "https"} or not name or
                (not https and (name != "127.0.0.1" or ca_file is not None)) or
                (https and (len(name) > 253 or not DNS_NAME.fullmatch(name)
                            or name.rsplit(".", 1)[-1].isdigit())) or
                parsed.username is not None or parsed.password is not None or
                parsed.path not in {"", "/"} or parsed.query or parsed.fragment or not parsed.port):
            raise ValueError("Use explicit-port loopback HTTP or a named, verified HTTPS Studio origin.")
        if connect_address is not None and (connect_address != "127.0.0.1" or not https
                                            or name != "sound-api.localhost" or not ca_file):
            raise ValueError("Private Studio forward requires exact loopback, named HTTPS and explicit CA")
        self.private_forward = connect_address is not None
        self.tls = ssl.create_default_context(cafile=ca_file) if https else None
        if self.tls is not None:
            self.tls.minimum_version = ssl.TLSVersion.TLSv1_2
        if not isinstance(key, str) or not re.fullmatch(r"ezs1\.[a-f0-9]{32}\.[A-Za-z0-9_-]{43}", key):
            raise ValueError("Studio API key must be supplied in the process environment.")
        self.host, self.port, self.key = parsed.hostname, parsed.port, key
        self.download_dir = Path(download_dir).expanduser() if download_dir else None
        if self.download_dir is not None and (not self.download_dir.is_absolute()
                                               or not self.download_dir.is_dir()):
            raise ValueError("Configure an existing absolute Studio download folder.")

    def connect(self, timeout):
        if self.private_forward:
            return _PrivateForwardHTTPSConnection(self.host, self.port, timeout=timeout, context=self.tls)
        if self.tls is not None:
            return http.client.HTTPSConnection(self.host, self.port, timeout=timeout, context=self.tls)
        return http.client.HTTPConnection(self.host, self.port, timeout=timeout)

    def download(self, job, *, route="artifact", body=None, extension="wav"):
        if self.download_dir is None:
            raise ToolError("Set STUDIO_DOWNLOAD_DIR to enable local audio downloads.")
        conn = self.connect(30 if route != "artifact" else 5)
        temporary = None
        try:
            mp3 = extension == "mp3"
            media_type = "audio/mpeg" if mp3 else "audio/wav"
            headers = {"Authorization": "Bearer " + self.key, "Accept": media_type}
            if body is not None:
                headers["Content-Type"] = "application/json"
            conn.request("GET" if body is None else "POST", f"{PREFIX}/jobs/{job}/{route}",
                         json.dumps(body) if body is not None else None, headers=headers)
            rsp = conn.getresponse()
            messages = {
                400: "Studio rejected these audio export settings.",
                401: "Studio authorization failed.", 403: "Studio authorization failed.",
                404: "Studio take was not found or that export is unavailable.",
                413: "The loop exceeds Studio’s duration or WAV download limit.",
                422: "Studio could not encode this audio.",
                429: "Another Studio export is running. Try again shortly.",
            }
            if rsp.status in messages:
                raise ToolError(messages[rsp.status])
            lengths = [v for k, v in rsp.getheaders() if k.lower() == "content-length"]
            if (rsp.status != 200 or rsp.getheader("Content-Type") != media_type
                    or len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,9}", lengths[0])
                    or not (3 if mp3 else 44) <= (length := int(lengths[0])) <= MAX_WAV_BYTES):
                raise ToolError("Studio did not provide bounded audio.")
            digest, received = hashlib.sha256(), 0
            with NamedTemporaryFile("wb", dir=self.download_dir,
                                    prefix=f"studio-{job}-", suffix=".part", delete=False) as file:
                temporary = Path(file.name)
                while received < length:
                    block = rsp.read(min(65536, length - received))
                    if not block:
                        raise ToolError("Studio did not provide complete audio.")
                    if received == 0:
                        valid_header = (block.startswith(b"ID3") if mp3 else
                            block[:4] in (b"RIFF", b"RF64") and block[8:12] == b"WAVE")
                        if not valid_header:
                            raise ToolError("Studio did not provide the requested audio format.")
                    digest.update(block)
                    received += len(block)
                    file.write(block)
            # A second unique tempfile reserves the final path without
            # clobbering an earlier download or using a server-supplied filename.
            with NamedTemporaryFile("wb", dir=self.download_dir, prefix=f"studio-{job}-",
                                    suffix="." + extension, delete=False) as file:
                final = Path(file.name)
            try:
                temporary.replace(final)
            except OSError:
                final.unlink(missing_ok=True)
                raise
            result = {"job_id": job, "path": str(final), "bytes": received, "sha256": digest.hexdigest()}
            for field, header in (("frames", "X-Audio-Frames"), ("sample_rate", "X-Audio-Sample-Rate")):
                val = rsp.getheader(header, "")
                if re.fullmatch(r"[0-9]{1,9}", val):
                    result[field] = int(val)
            return result
        except (OSError, ValueError, http.client.HTTPException):
            raise ToolError("Studio download failed.") from None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
            conn.close()

    def request(self, method, path, payload=None, idempotency_key=None):
        # A busy renderer can stall the first status poll. Only this read is
        # replayable. A missing response to a write leaves its outcome unknown.
        status_read = method == "GET" and re.fullmatch(rf"/jobs/{IDENT}", path)
        try:
            try:
                return self._request_once(method, path, payload, idempotency_key, timeout=3)
            except (TimeoutError, ConnectionResetError, http.client.RemoteDisconnected):
                if not status_read:
                    raise
                return self._request_once(method, path, payload, idempotency_key, timeout=10)
        except (OSError, ValueError, http.client.HTTPException):
            raise ToolError("Studio request failed.") from None

    def _request_once(self, method, path, payload, idempotency_key, *, timeout):
        conn = self.connect(timeout)
        headers = {"Authorization": "Bearer " + self.key, "Accept": "application/json"}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        if idempotency_key is not None:
            headers["Idempotency-Key"] = idempotency_key
        try:
            conn.request(method, PREFIX + path, None if payload is None else json.dumps(payload), headers)
            rsp = conn.getresponse()
            if rsp.status == 429:
                try:
                    error = json.loads(rsp.read(2048))
                except (ValueError, UnicodeError):
                    error = {}
                code = error.get("code") if isinstance(error,dict) else None
                messages = {
                    "active_limit": "Studio active job limit reached. Wait for a take to finish.",
                    "workspace_full": "Studio working storage is full. Archive unused takes.",
                    "storage_full": "Studio retained audio budget is full. Review storage before retrying.",
                    "history_full": "Studio history is full. Review stored takes before retrying.",
                    "library_limit": "Studio library or project limit reached.",
                }
                raise ToolError(messages.get(code, "Studio rate limit reached.") if isinstance(code,str)
                                else "Studio rate limit reached.")
            if not 200 <= rsp.status < 300:
                rsp.close()
                raise ToolError({
                    400: "Studio rejected the request.", 401: "Studio authorization failed.",
                    403: "Studio authorization failed.", 404: "Studio object not found.",
                    409: "Studio reported a request conflict.",
                    410: "The original take expired. This retry did not start a new take.",
                    429: "Studio rate limit reached.",
                }.get(rsp.status, "Studio returned an unexpected response."))
            data = rsp.read(MAX_MESSAGE + 1)
            if len(data) > MAX_MESSAGE or self.key.encode("ascii") in data:
                raise ToolError("Studio returned an unexpected response.")
            result = json.loads(data)
            if not isinstance(result, dict):
                raise ToolError("Studio returned an unexpected response.")
            return result
        finally:
            conn.close()

    def call(self, name, args):
        validate(name, args)
        if name in {"save_to_library", "add_to_current_project"}:
            job = args["job_id"]
            keeping = name == "save_to_library"
            operation = "keep" if keeping else "add-to-project"
            out = self.request("POST", f"/jobs/{job}/{operation}", {"title": args["title"]} if keeping else {})
            take = out.get("take_id")
            if (out.get("id") != job or not isinstance(take, str) or not re.fullmatch(r"[a-f0-9]{32}", take)
                    or (keeping and not isinstance(out.get("title"), str))
                    or (not keeping and out.get("added") is not True)):
                raise ToolError("Studio returned an unexpected response.")
            return {"job_id": job, "take_id": take, **({"title": out["title"]} if keeping else {"added": True})}
        if name == "download_wav":
            return self.download(args["job_id"])
        if name == "download_mp3":
            return self.download(args["job_id"], route="encoded.mp3", extension="mp3")
        if name == "render_loop":
            body = {key: value for key, value in args.items() if key != "job_id"}
            return self.download(args["job_id"], route="loop", body=body)
        if name == "list_models":
            output = self.request("GET", "/capabilities")
            items = output.get("models")
            if not isinstance(items, list) or len(items) > 128:
                raise ToolError("Studio returned an unexpected response.")
            public = []
            for item in items:
                if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not re.fullmatch(IDENT, item["id"]):
                    raise ToolError("Studio returned an unexpected response.")
                supported = item.get("modes")
                if not isinstance(supported, dict):
                    raise ToolError("Studio returned an unexpected response.")
                music, sfx = supported.get("music", []), supported.get("sfx", [])
                if (not isinstance(music, list) or not isinstance(sfx, list)
                        or supported.keys() - {"music", "sfx"}
                        or any(type(mode) is not str or mode not in ("instrumental", "lyrics") for mode in music)
                        or any(type(mode) is not str or mode not in ("one-shot", "ambience", "loop") for mode in sfx)
                        or len(set(music)) != len(music) or len(set(sfx)) != len(sfx)):
                    raise ToolError("Studio returned an unexpected response.")
                modes = (["music"] if "instrumental" in music else [])
                modes += (["ambience"] if "ambience" in sfx else [])
                modes += (["sfx"] if "one-shot" in sfx else [])
                modes += (["lyrics"] if "lyrics" in music else [])
                modes += (["loop"] if "loop" in sfx else [])
                if modes:
                    details = {key: item[key] for key in ("label", "device", "duration_seconds",
                        "mode_duration_seconds", "mode_duration_max", "fixed_music", "bpm_target",
                        "seed_max", "music_controls", "seed_variation", "fixture_only", "preview_only", "prompt_max_length",
                        "negative_prompt_max_seconds", "batch_takes_max", "tempo_prompt_hint") if key in item}
                    # Preserve the original kind/mode contract for generate_recipe.
                    # Keep the legacy flat shorthand modes for existing clients.
                    recipe_modes = {kind: list(values) for kind, values in supported.items()}
                    public.append({"id": item["id"], "modes": modes,
                                   "recipe_modes": recipe_modes, **details})
            visible = {"models": public}
            exports = output.get("exports")
            if isinstance(exports, dict):
                visible["exports"] = {key: exports.get(key) is True for key in ("wav", "loop", "mp3")}
            return visible
        if name == "generate_batch":
            count = args.get("count", 2)
            data = self.request("POST", "/batches", {"count": count, "recipe": args["recipe"]},
                                args["idempotency_key"])
            batch, jobs = data.get("batch_id"), data.get("jobs")
            if (not isinstance(batch, str) or not re.fullmatch(r"[a-f0-9]{32}", batch)
                    or not isinstance(jobs, list) or len(jobs) != count):
                raise ToolError("Studio returned an unexpected response.")
            takes = [self.job_result(job) for job in jobs]
            if any(take.get("batch_id") != batch or take.get("take_number") != i
                   for i, take in enumerate(takes, 1)):
                raise ToolError("Studio returned an unexpected response.")
            return {"batch_id": batch, "jobs": takes}
        if name == "generate_sound":
            body = {"model": args["model"], "prompt": args["prompt"],
                    "duration": args["duration_seconds"],
                    "kind": "music" if args["mode"] == "music" else "sfx"}
            body["mode"] = {"music": "instrumental", "ambience": "ambience", "sfx": "one-shot"}[args["mode"]]
            output = self.request("POST", "/jobs", body, args["idempotency_key"])
        elif name == "generate_recipe":
            output = self.request("POST", "/jobs",
                                  {k: v for k, v in args.items() if k != "idempotency_key"},
                                  args["idempotency_key"])
        elif name == "cancel_job":
            output = self.request("POST", "/jobs/" + args["job_id"] + "/cancel", {})
        elif name == "retry_batch_take":
            output = self.request("POST", "/jobs/" + args["job_id"] + "/retry", {"attempt": args["attempt"]})
        else:
            output = self.request("GET", "/jobs/" + args["job_id"])
        return self.job_result(output, args.get("job_id"))

    @staticmethod
    def job_result(output, job_id=None):
        if not isinstance(output, dict):
            raise ToolError("Studio returned an unexpected response.")
        job, status = output.get("id"), output.get("status")
        if (not isinstance(job, str) or not re.fullmatch(IDENT, job) or
                status not in ("queued", "running", "ready", "failed", "canceled", "cancelled", "expired") or
                (job_id is not None and job != job_id)):
            raise ToolError("Studio returned an unexpected response.")
        result = {"job_id": job, "status": status}
        render = output.get("render")
        if type(render) is dict and re.fullmatch("[a-f0-9]{64}", str(render.get("build"))):
            info = {k: v for k, v in render.items() if
                    (k in ("model", "label", "build", "keyscale", "timesignature", "vocal_language")
                     and type(v) is str and re.fullmatch(r"[a-zA-Z0-9 #._-]{1,128}", v))
                    or (k in ("seed", "steps", "bpm") and type(v) is int and 0 <= v < 2**31)}
            result["render"] = info
            if type(output.get("attempt")) is int:
                result["attempt"] = output["attempt"]
        meter = output.get("quality")
        if status == "ready" and type(meter) is dict and meter.get("verdict") in (
                "clear", "review", "unusable", "pending", "unavailable"):
            import math
            quality = {"verdict": meter["verdict"]}
            for key in ("peak_dbfs", "true_peak_dbtp", "lufs", "rms_dbfs", "leading_ms",
                        "trailing_ms", "balance_db", "join_dbfs"):
                v = meter.get(key)
                if v is None or (type(v) in (float, int) and -1000 <= v <= 240000 and math.isfinite(v)):
                    quality[key] = v
            flags = meter.get("flags")
            if type(flags) is list:
                quality["flags"] = [flag for flag in flags[:12] if type(flag) is str and flag in
                    ("near_silence", "digital_silence", "sustained_clipping", "over_true_peak",
                     "channel_imbalance", "late_attack", "long_quiet_edges", "check_loop_join")]
            quality["clipping"] = meter.get("clipping") is True
            result["quality"] = quality
        if "batch_id" in output:
            batch = output["batch_id"]
            slot, size = output.get("take_number"), output.get("batch_size")
            if (not isinstance(batch, str) or not re.fullmatch(r"[a-f0-9]{32}", batch)
                    or type(slot) is not int or type(size) is not int or not 1 <= slot <= size <= 3):
                raise ToolError("Studio returned an unexpected response.")
            result.update(batch_id=batch, take_number=slot, batch_size=size)
            attempt = output.get("attempt")
            if type(attempt) is int and 0 <= attempt <= 9007199254740991:
                result["attempt"] = attempt
        return result


class Session:
    def __init__(self, studio):
        self.studio = studio
        self.initializing = False
        self.ready = False

    def receive(self, req):
        rid = req.get("id") if isinstance(req, dict) else None
        def err(code, message):
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}

        if (not isinstance(req, dict) or req.get("jsonrpc") != "2.0" or
                not isinstance(req.get("method"), str) or
                ("id" in req and type(rid) not in {int, str})):
            rid = None
            return err(-32600, "Invalid Request")
        method = req["method"]
        if "id" not in req:
            if method == "notifications/initialized" and self.initializing:
                self.ready = True
            return None
        params = req.get("params", {})
        if not isinstance(params, dict):
            return err(-32602, "Invalid params")
        if method == "initialize" and not self.initializing:
            if not isinstance(params.get("protocolVersion"), str):
                return err(-32602, "Invalid params")
            self.initializing = True
            # Existing clients pin the machine name. Use title for display.
            result = {"protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
                      "serverInfo": {"name": "model-arcade-studio-local",
                                     "title": "Model Arcade: Sound & Music", "version": "0.2.0"}}
        elif method == "ping":
            result = {}
        elif not self.ready:
            return err(-32002, "Not initialized")
        elif method == "tools/list":
            result = {"tools": [{"name": name, "description": description, "inputSchema": schema,
                      "annotations": {"readOnlyHint": name in {"list_models", "get_job_status"}, "destructiveHint": name == "cancel_job"}}
                      for name, (description, schema) in TOOLS.items()]}
        elif method == "tools/call":
            name = params.get("name")
            if not isinstance(name, str) or name not in TOOLS:
                return err(-32602, "Unknown tool")
            try:
                result = {"content": [{"type": "text", "text": json.dumps(
                    self.studio.call(name, params.get("arguments", {})), ensure_ascii=True)}]}
            except ToolError as exc:
                result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
        else:
            return err(-32601, "Method not found")
        return {"jsonrpc": "2.0", "id": rid, "result": result}


def main():
    try:
        studio = Studio(os.environ.get("STUDIO_API_ORIGIN", ""), os.environ.get("STUDIO_API_KEY", ""),
                        os.environ.get("STUDIO_DOWNLOAD_DIR"), os.environ.get("STUDIO_API_CA_FILE"),
                        os.environ.get("STUDIO_API_CONNECT_ADDRESS"))
    except (OSError, ValueError):
        print("Set STUDIO_API_ORIGIN to loopback HTTP or trusted named HTTPS with port; inject STUDIO_API_KEY.", file=sys.stderr)
        return 2
    session = Session(studio)
    while line := sys.stdin.buffer.readline(MAX_MESSAGE + 1):
        if len(line) > MAX_MESSAGE or not line.endswith(b"\n"):
            return 2
        try:
            response = session.receive(json.loads(line.decode("utf-8")))
        except (ValueError, RecursionError):
            response = {"jsonrpc": "2.0", "id": None,
                        "error": {"code": -32700, "message": "Parse error"}}
        if response is not None:
            print(json.dumps(response, ensure_ascii=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
