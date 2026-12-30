"""Private Stable Audio Open recipe/result identity. This does not enable a model."""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from shutil import rmtree
from tempfile import mkdtemp

from .gpu import Profile
from .sfx_master import (INLINE_SECONDS, STABLE_OPEN_AMBIENCE_MAX, STABLE_OPEN_MODEL,
                         is_long_sfx)


_STAGES = ("conditioning", "denoise", "decode")
PRIVATE_BASE_SECONDS = 5
MAX_DURATION_STUDY_SECONDS = 10
_RUN = re.compile(r"[0-9a-f]{32}")
PRIVATE_PROFILE = Profile("stable-audio-open-private-v1", (7424,))


def artifact_limits(recipe):
    return (420000, 264192, 44 + 4 * 44100 * recipe.seconds)


def _digest(record):
    return sha256(json.dumps(record, ensure_ascii=True, sort_keys=True,
                             separators=(",", ":")).encode("ascii")).hexdigest()


@dataclass(frozen=True)
class Recipe:
    prompt: str
    seconds: int
    seed: int
    steps: int

    def __post_init__(self):
        if (not isinstance(self.prompt, str) or not self.prompt.strip()
                or not self.prompt.isprintable() or len(self.prompt.encode("utf-8")) > 1024
                or type(self.seconds) is not int or not PRIVATE_BASE_SECONDS <= self.seconds <= STABLE_OPEN_AMBIENCE_MAX
                or type(self.seed) is not int or not 0 <= self.seed <= 2**32 - 1
                or type(self.steps) is not int or self.steps not in (4, 32)):
            raise ValueError("Unsupported private Stable Audio Open recipe")

    @property
    def digest(self):
        return _digest(dict(schema="stable-open-recipe-1", prompt=self.prompt,
                            seconds=self.seconds, seed=self.seed, steps=self.steps))


@dataclass(frozen=True)
class Receipt:
    run_id: str
    stage: str
    recipe_sha256: str
    artifact_sha256: str
    prior_receipt_sha256: str | None

    @property
    def digest(self):
        return _digest(dict(schema="stable-open-stage-1", run=self.run_id, stage=self.stage,
                            recipe=self.recipe_sha256, artifact=self.artifact_sha256,
                            prior=self.prior_receipt_sha256))


def _require_run_id(run_id):
    if not isinstance(run_id, str) or not _RUN.fullmatch(run_id):
        raise ValueError("Invalid private Stable Audio Open run ID")


def _verify_stage(recipe_hash, run_id, stage, maximum, receipt, payload, prior_hash):
    if not isinstance(payload, bytes) or not 0 < len(payload) <= maximum:
        raise ValueError("Invalid private Stable Audio Open artifact size")
    actual = sha256(payload).hexdigest()
    expected = Receipt(run_id, stage, recipe_hash, actual, prior_hash)
    if type(receipt) is not Receipt or receipt != expected:
        raise ValueError("Artifact or receipt does not match this run")
    return actual


def verify_chain(recipe: Recipe, run_id: str, receipts, payloads):
    """Verify byte snapshots, supplied by the isolated authorized worker."""
    _require_run_id(run_id)
    if len(receipts) != len(_STAGES) or len(payloads) != len(_STAGES):
        raise ValueError("Incomplete private Stable Audio Open run")
    prior = None
    recipe_hash = recipe.digest
    for stage, maximum, receipt, payload in zip(_STAGES, artifact_limits(recipe), receipts,
                                                payloads, strict=True):
        actual = _verify_stage(recipe_hash, run_id, stage, maximum, receipt, payload, prior)
        prior = receipt.digest
    return actual


class StageCancelled(Exception):
    """The supervisor observed an explicit halt for this attempt."""


class StageRetirementUnconfirmed(RuntimeError):
    """The attempt must not be published, cleaned up, or scheduled over."""

    def __init__(self, stage, directory):
        super().__init__("Private Stable Audio Open worker retirement not confirmed")
        self.stage = stage
        self.directory = directory


@dataclass(frozen=True)
class StageRun:
    receipts: tuple[Receipt, ...]
    payloads: tuple[bytes, ...]

    @property
    def wav(self):
        return self.payloads[-1]


def run_isolated_stages(recipe, run_id, private_root, *, execute, retired,
                        stopping=lambda: False):
    """Join the stages of one reserved attempt without activating any worker.

    The trusted adapter owns process supervision, limits, and stopping an in-flight
    job. The independently supplied retirement probe must check its actual unit
    and children, even on failure. The caller owns exclusive GPU reservation and
    must quarantine it on StageRetirementUnconfirmed. Use a private scratch root.
    """
    _require_run_id(run_id)
    if stopping():
        return None
    recipe_hash = recipe.digest
    directory = Path(mkdtemp(dir=private_root, prefix=f"stable-open-{run_id}-"))
    receipts, payloads = [], []
    # False only while a worker may still be writing to the attempt directory.
    cleanup_safe = True
    try:
        for stage, maximum in zip(_STAGES, artifact_limits(recipe), strict=True):
            if stopping():
                return None
            stage_dir = directory / stage
            stage_dir.mkdir(mode=0o700)
            prior = receipts[-1] if receipts else None
            source = payloads[-1] if payloads else None
            cleanup_safe = False
            try:
                receipt, payload = execute(stage, stage_dir, recipe, run_id, prior,
                                           source, stopping)
            finally:
                try:
                    cleanup_safe = retired(stage, stage_dir) is True
                except Exception as exc:
                    raise StageRetirementUnconfirmed(stage, directory) from exc
                if not cleanup_safe:
                    raise StageRetirementUnconfirmed(stage, directory)
            if stopping():
                return None
            _verify_stage(recipe_hash, run_id, stage, maximum, receipt, payload,
                          prior.digest if prior is not None else None)
            receipts.append(receipt)
            payloads.append(payload)
        # All workers have been independently retired before the WAV is admitted.
        validated_wav(recipe, run_id, receipts, payloads, retired=lambda: cleanup_safe)
        if stopping():
            return None
        return StageRun(tuple(receipts), tuple(payloads))
    finally:
        if cleanup_safe:
            rmtree(directory)


def validated_wav(recipe, run_id, receipts, payloads, *, retired):
    """Return only a complete immutable WAV after an independent retirement check."""
    import wave

    verify_chain(recipe, run_id, receipts, payloads)
    raw = payloads[-1]
    frames = recipe.seconds * 44100
    if (len(raw) != 44 + 4 * frames or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE"
            or int.from_bytes(raw[4:8], "little") != len(raw)-8):
        raise ValueError("Invalid private Stable Audio Open WAV envelope")
    try:
        with wave.open(BytesIO(raw), "rb") as wav:
            if ((wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes())
                    != (2, 2, 44100, frames) or len(wav.readframes(frames)) != 4*frames):
                raise ValueError("Invalid private Stable Audio Open WAV frames")
    except (wave.Error, EOFError) as exc:
        raise ValueError("Invalid private Stable Audio Open WAV") from exc
    if retired() is not True:
        raise ValueError("Private Stable Audio Open worker retirement not confirmed")
    return raw


def job_run_id(job_id, attempt):
    if (not isinstance(job_id, str) or not _RUN.fullmatch(job_id)
            or type(attempt) is not int or attempt <= 0):
        raise ValueError("Invalid private Stable Audio Open job attempt")
    return _digest({"schema": "stable-open-job-run-1", "job": job_id, "attempt": attempt})[:32]


def complete_claimed_sfx(store, job, recipe, run_id, receipts, payloads, *,
                         reserved_count, retired, stopping=lambda: False):
    """Worker-only completion after a trusted one-card reservation and claim."""
    request = job["recipe"]
    if (type(reserved_count) is not int or reserved_count != 1 or stopping()
            or job["status"] != "running" or request.get("model") != STABLE_OPEN_MODEL
            or request.get("kind") != "sfx" or request.get("mode") not in ("ambience", "one-shot")
            or request.get("prompt") != recipe.prompt or request.get("duration") != recipe.seconds
            or (recipe.seconds > INLINE_SECONDS and not is_long_sfx(request))
            or type(request.get("seed")) is not int or request["seed"] != recipe.seed
            or type(request.get("steps")) is not int or request["steps"] != recipe.steps
            or run_id != job_run_id(job["id"], job["attempt"])
            or not store.running(job["id"], job["attempt"])):
        return False
    wav = validated_wav(recipe, run_id, receipts, payloads, retired=retired)
    if stopping():
        return False
    if recipe.seconds > INLINE_SECONDS:
        return store.complete_sfx_master(job["id"], job["attempt"], BytesIO(wav), stopping=stopping)
    return store.complete(job["id"], job["attempt"], wav)


def run_reserved_job(store, broker, app, owner, job_id, lease, private_root, *,
                     execute, retired, seal, stopping=lambda: False, owner_range_claim=None, owner_mcp_claim=None):
    """Dispatch a private claimed attempt without enabling any HTTP/job loop.

    The trusted stage adapter receives the exact lease. Its separate seal
    callback must durably fence that token and verify every worker has exited
    and the assigned GPU is reclaimed. On unknown cleanup the durable broker
    reservation remains started so it cannot be reused until recovery.
    """
    row = store.get(owner, job_id)
    if (row is None or row["status"] != "queued" or row.get("waiting_for_gpus") != 1
            or lease.profile != PRIVATE_PROFILE or len(lease.devices) != 1):
        return False
    attempt = row["attempt"] + 1
    run_id = job_run_id(job_id, attempt)
    if broker.lookup(app, run_id) != (lease.request_id, "reserved", lease):
        return False
    request = row["recipe"]
    if stopping():
        broker.return_unstarted(lease)
        return False
    if (request.get("model") != STABLE_OPEN_MODEL or request.get("kind") != "sfx"
            or request.get("mode") not in ("ambience", "one-shot")):
        broker.cancel(lease.request_id)
        return False
    try:
        recipe = Recipe(request.get("prompt"), request.get("duration"),
                        request.get("seed"), request.get("steps"))
    except ValueError:
        broker.cancel(lease.request_id)
        raise
    if owner_range_claim is not None and owner_mcp_claim is not None:
        raise ValueError("Conflicting owner claim authority")
    options = {}
    if owner_range_claim is not None:
        options["owner_range_claim"] = owner_range_claim
    elif owner_mcp_claim is not None:
        options["owner_mcp_claim"] = owner_mcp_claim
    job = store.claim_reserved(job_id, 1, model=STABLE_OPEN_MODEL, expected_attempt=attempt, **options)
    if job is None:
        # A concurrent claimant may have won the job and own this exact lease.
        # Its start or recovery path is responsible for the reservation.
        return False

    def cancelled():
        return stopping() or not store.running(job_id, attempt)

    try:
        broker.start_intent(lease)
    except Exception:
        store.fail(job_id, attempt)
        raise

    try:
        result = run_isolated_stages(recipe, run_id, private_root,
            execute=lambda *args: execute(lease, *args), retired=retired,
            stopping=cancelled)
    except StageRetirementUnconfirmed:
        raise
    except StageCancelled:
        if not broker.release(lease, seal):
            raise RuntimeError("Private Stable Audio Open lease fence not confirmed")
        if not cancelled():
            store.fail(job_id, attempt)
            raise
        store.fail(job_id, attempt)  # Does not overwrite an explicit cancellation.
        return False
    except BaseException:
        if broker.release(lease, seal):
            store.fail(job_id, attempt)
        raise
    if not broker.release(lease, seal):
        raise RuntimeError("Private Stable Audio Open lease fence not confirmed")
    if result is None or cancelled():
        store.fail(job_id, attempt)
        return False
    return complete_claimed_sfx(store, job, recipe, run_id, result.receipts,
                                result.payloads, reserved_count=len(lease.devices),
                                retired=lambda: True, stopping=cancelled)


def recover_interrupted_sfx(store, broker, app, owner, job_id, *, fence):
    """Settle an abandoned exact private attempt; never requeue or publish it.

    Only an exclusive recovery controller may call this. Its idempotent fence
    must durably stop future launch for this lease and prove all workers and
    owned GPU allocations are gone. Unknown state keeps the broker lease held.
    Persist the failed job before freeing the card so a restart can recover
    the remaining lease without making an abandoned job runnable again.
    """
    row = store.get(owner, job_id)
    if (row is None or row["status"] not in ("running", "failed", "cancelled")
            or row["attempt"] < 1 or row["recipe"].get("model") != STABLE_OPEN_MODEL
            or row["recipe"].get("kind") != "sfx"):
        return "not-applicable"
    attempt = row["attempt"]
    run = job_run_id(job_id, attempt)
    known = broker.lookup(app, run)
    if known is None:
        return "not-applicable"
    _, state, lease = known
    if state == "closed":
        return row["status"] if row["status"] in ("failed", "cancelled") else "held"
    if state != "started" or lease.profile != PRIVATE_PROFILE or len(lease.devices) != 1:
        return "held"

    def fenced_and_terminal(token):
        if token != lease.token or fence(run, lease) is not True:
            return False
        store.fail(job_id, attempt)
        current = store.get(owner, job_id)
        return (current is not None and current["attempt"] == attempt
                and current["status"] in ("failed", "cancelled"))

    if not broker.release(lease, fenced_and_terminal):
        return "held"
    return store.get(owner, job_id)["status"]


@dataclass(frozen=True)
class NativeBinding:
    receipt: Receipt
    native_sha: str
    conditioning_sha: str
    conditioning_receipt_sha: str
    tokens: int


def bind_native_receipt(stage, run_id, recipe, measurement, payload, *, previous=None):
    """Translate a native stage measurement without discarding its exact lineage.

    The caller must independently verify the native executable and worker
    retirement. This function only validates the bounded immutable record.
    """
    _require_run_id(run_id)
    if stage not in _STAGES:
        raise ValueError("Unexpected private Stable Audio Open stage")
    index = _STAGES.index(stage)
    if (not isinstance(measurement, bytes) or not 0 < len(measurement) <= 8192
            or not isinstance(payload, bytes) or not 0 < len(payload) <= artifact_limits(recipe)[index]):
        raise ValueError("Invalid private native audio record size")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate field in private native audio record")
            result[key] = value
        return result

    record = json.loads(measurement, object_pairs_hook=unique)
    if not isinstance(record, dict):
        raise ValueError("Invalid private native audio record")
    native_sha = sha256(measurement).hexdigest()
    payload_sha = sha256(payload).hexdigest()
    expected = dict(seed=recipe.seed, steps=recipe.steps)
    if index == 0:
        if previous is not None:
            raise ValueError("Conditioning cannot reuse another stage")
        conditioning_sha, conditioning_receipt_sha, prior_sha = payload_sha, native_sha, None
        tokens = record.get("mask_tokens")
        if type(tokens) is not int or not 0 < tokens < 128:
            raise ValueError("Invalid native conditioning token count")
        expected.update(schema="stable-open-conditioning-v2", prompt_id=run_id,
            prompt_sha256=sha256(recipe.prompt.encode("utf-8")).hexdigest(),
            seconds=[0, recipe.seconds], guidance=1, bytes=len(payload), sha256=payload_sha,
            dtype="float32")
        if not isinstance(record.get("seconds"), list) or any(
                type(value) is not int for value in record["seconds"]):
            raise ValueError("Invalid native conditioning duration")
    else:
        if (type(previous) is not NativeBinding or previous.receipt.stage != _STAGES[index-1]
                or previous.receipt.run_id != run_id or previous.receipt.recipe_sha256 != recipe.digest):
            raise ValueError("No matching prior native stage")
        conditioning_sha = previous.conditioning_sha
        conditioning_receipt_sha = previous.conditioning_receipt_sha
        tokens, prior_sha = previous.tokens, previous.receipt.digest
        expected.update(run_id=run_id, stage_a_sha256=conditioning_sha,
                        conditioning_receipt_sha256=conditioning_receipt_sha,
                        reclaimed_idle_card=True, process_exit_required=True)
        if recipe.seconds != PRIVATE_BASE_SECONDS:
            expected["duration_seconds"] = recipe.seconds
        if index == 1:
            expected.update(audio=False, latent_sha256=payload_sha, latent_bytes=len(payload),
                            mask_tokens=tokens)
        else:
            expected.update(audio=True, latent_sha256=previous.receipt.artifact_sha256,
                            stage_b_receipt_sha256=previous.native_sha,
                            wav_sha256=payload_sha, wav_bytes=len(payload))
    if any(type(record.get(key)) is not type(value) or record[key] != value
           for key, value in expected.items()):
        raise ValueError("Private native audio result does not match the requested attempt")
    receipt = Receipt(run_id, stage, recipe.digest, payload_sha, prior_sha)
    return NativeBinding(receipt, native_sha, conditioning_sha, conditioning_receipt_sha, tokens)
