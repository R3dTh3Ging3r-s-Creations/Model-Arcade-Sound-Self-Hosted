"""Opt-in local ACE-Step runtime with pinned binaries and weights."""
from contextlib import contextmanager
from dataclasses import dataclass
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import subprocess
import sys
import tempfile
from time import monotonic,sleep

BUNDLES = Path(__file__).resolve().parents[1]/".venv"
ROOT = BUNDLES/"ace-step"
GPU_BUILD = BUNDLES/"ace-gpu"
XL_WEIGHT = BUNDLES/"ace-xl"/"acestep-v15-xl-turbo-Q4_K_M.gguf"
SFT_WEIGHT = BUNDLES/"ace-sft-candidate-666ac702"/"acestep-v15-sft-Q4_K_M.gguf"
BASE_WEIGHT = BUNDLES/"ace-base-candidate-666ac702"/"acestep-v15-base-Q4_K_M.gguf"
BASE_DIGEST = "942ec6a7bc11a40809af5f337063f2af2acc63e4fcd4a92b0cb42dc2bc7c41e8"
SFT_DIGEST = "2531bb61b9e5017fbc8875446e02f54b052eeec41ba3200dd72c6061b59b33d0"
if __package__:
    from . import ace_diagnostics as _postnative
    from .native_pcm24 import convert_float32_pcm24
    from .ace_duration import ACE_BASE_MODEL, ACE_FULL_STEP_MODELS, supports_ace_pcm24, ACE_XL_Q6_MODEL, ACE_SFT_Q8_MODEL, ACE_DEFAULT_SEED, ACE_FIXED_MUSIC, ACE_MODEL, ACE_SFT_MODEL, ACE_XL_MODEL, ace_pcm24_byte_limit, audio_limits, expected_frames
    from .gpu_contention import SharedGpuLockBusy, can_try_shared_gpu, check_gpu_contention, run_gpu_worker, shared_gpu_lock
else:
    import ace_diagnostics as _postnative
    from native_pcm24 import convert_float32_pcm24
    from ace_duration import ACE_BASE_MODEL, ACE_FULL_STEP_MODELS, supports_ace_pcm24, ACE_XL_Q6_MODEL, ACE_SFT_Q8_MODEL, ACE_DEFAULT_SEED, ACE_FIXED_MUSIC, ACE_MODEL, ACE_SFT_MODEL, ACE_XL_MODEL, ace_pcm24_byte_limit, audio_limits, expected_frames
    from gpu_contention import SharedGpuLockBusy, can_try_shared_gpu, check_gpu_contention, run_gpu_worker, shared_gpu_lock
PINS = {
    "build/ace-synth":"3eddc5aae70b62b02b892c5d0b3bf8f5aab21b13b76978042d26976723280199",
    "build/libggml-base.so.1.0.0":"e44a48cdd385ac51f6934f34903ece5987f0b39f9bac0ccc6cc305ae44fd1ec0",
    "build/libggml-cpu.so.1.0.0":"a8105c476627326f85bd200ecb1c36f6ba5750eed2bd46e5b25c68a34cc3aa6f",
    "build/libggml.so.1.0.0":"138432503369725f2fa074dc64f8a9b4ff9c27bb79a1723b8b2b44e98fedf5fb",
    "models/acestep-v15-turbo-Q4_K_M.gguf":"55b4d8514850f3d0f82536f37e99673aaf48df802b5ae5b153eea32a2e2daa5e",
    "models/Qwen3-Embedding-0.6B-Q8_0.gguf":"972f23255e46adfe744a0eb9a0039f3c63988f65753b0968d776e8b27168c321",
    "models/vae-BF16.gguf":"0599862ac5d15cd308e1d2e368373aea6c02e25ebd1737ad4a4562a0901b0ef8",
}
GPU_PINS = {
    "ace-synth":"e42cde883f8acdd9ab4f21f6c6c8b72cec3a1e50039cef14aabc436b28a99766",
    "libggml-base.so.1.0.0":"44fc8249a25749c5dbfad37d1977c626d0b4a85ad65dc88163d5c5972270adba",
    "libggml-cpu.so.1.0.0":"b2f2ba3987b18439dc95ab7d00b4b37fb6a295935b9e556cf97688d5dece6bb8",
    "libggml-cuda.so.1.0.0":"0d769a7bfab1fa01312249b0263e307494402d08eaeb046595545fd0e56b5c4f",
    "libggml.so.1.0.0":"e1f880794ac198c25de85c23c4b3b307bb158d00d58c6668d17db105bcc4e2b7",
}
XL_DIGEST = "475e60e8644b1f91eebc0cd25f24c060bed06e64a862b4e60ffafe634c740478"
GPU_WEIGHTS = {ACE_XL_MODEL:(XL_WEIGHT,XL_DIGEST), ACE_SFT_MODEL:(SFT_WEIGHT,SFT_DIGEST),
               ACE_BASE_MODEL:(BASE_WEIGHT,BASE_DIGEST),
               ACE_XL_Q6_MODEL:(BUNDLES/"ace-xl-q6-candidate-666ac702"/"acestep-v15-xl-turbo-Q6_K.gguf",
                                "e1f6665567e9bc0331b8dfd95c2b43a84e8bf114075c9b16abdd25ae97dc58fe"),
               ACE_SFT_Q8_MODEL:(BUNDLES/"ace-sft-q8-candidate-666ac702"/"acestep-v15-sft-Q8_0.gguf",
                                 "17f1984e48aaab27b3eb8ccbf0b754a6656e677884c60ea7003845cfc0059b70")}
SHARED_WEIGHTS = ("models/Qwen3-Embedding-0.6B-Q8_0.gguf", "models/vae-BF16.gguf")


def _external_gpu_components(root, model):
    if (root.name != ROOT.name or not root.is_absolute() or type(model) is not str
            or model not in GPU_WEIGHTS):
        raise ValueError("An external ACE bundle may only select a pinned GPU profile")
    weight, digest = GPU_WEIGHTS[model]
    return root.parent / GPU_BUILD.name, (root.parent / weight.parent.name / weight.name, digest)


def _gpu_components(root, model):
    if root == ROOT:
        return GPU_BUILD, GPU_WEIGHTS[model]
    return _external_gpu_components(root, model)


def _protected_path(path, kind):
    info = path.lstat()
    if (not kind(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_mode & 0o022):
        raise ValueError("ACE runtime requires owned, protected directories and pinned files")


def _verify_gpu_components(root, model):
    build, weights = _gpu_components(root, model)
    if build.is_symlink() or not os.access(build / "ace-synth", os.X_OK):
        raise ValueError("ACE-Step GPU executable is missing")
    for relative, digest in GPU_PINS.items():
        _verify_file(build / relative, digest)
    for relative in SHARED_WEIGHTS:
        _verify_file(root / relative, PINS[relative])
    _verify_file(*weights)
    for relative in GPU_PINS:
        if relative.endswith(".so.1.0.0"):
            library = build / relative
            stem = relative.removesuffix(".1.0.0")
            for alias in (stem, stem + ".1"):
                if (build / alias).resolve() != library.resolve():
                    raise ValueError("Unverified ACE-Step shared library alias")


def _verify_file(path,digest):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing pinned ACE-Step component")
    with path.open("rb") as handle:
        if hashlib.file_digest(handle,"sha256").hexdigest()!=digest:
            raise ValueError("Unverified ACE-Step component")


def _gpu_info(selector):
    result=subprocess.run(["/usr/bin/nvidia-smi","-i",str(selector),
                           "--query-gpu=uuid,name,memory.total,memory.used",
                           "--format=csv,noheader,nounits"],text=True,capture_output=True,timeout=5)
    if result.returncode!=0:
        raise ValueError("The qualified GTX 1080 is not available")
    uuid,name,total,used=map(str.strip,result.stdout.strip().split(","))
    if not re.fullmatch(r"GPU-[0-9a-fA-F-]{36}",uuid) or name!="NVIDIA GeForce GTX 1080" or int(total)!=8192:
        raise ValueError("Unknown ACE-Step GPU")
    return uuid,int(used)


def _native_request(recipe):
    # The pinned engine's RequestForm instrumental toggle sets both fields.
    instrumental = recipe["mode"] == "instrumental"
    return {"caption": recipe["prompt"],
            "lyrics": "[Instrumental]" if instrumental else recipe["lyrics"],
            "vocal_language": "unknown" if instrumental else recipe.get("vocal_language", "en"),
            "keyscale": recipe.get("keyscale", ACE_FIXED_MUSIC["keyscale"]),
            "timesignature": recipe.get("timesignature", ACE_FIXED_MUSIC["timesignature"]),
            "bpm": recipe.get("bpm", ACE_FIXED_MUSIC["bpm"]), "duration": recipe["duration"], "seed": recipe.get("seed", ACE_DEFAULT_SEED), "inference_steps": 50 if recipe.get("model") in ACE_FULL_STEP_MODELS else 8,
            "synth_batch_size": 1, "output_format": "wav32"}


_PEAK = re.compile(r"Peak:\s*(-?[0-9]+(?:\.[0-9]+)?)\s+dBFS")


def _disable_internet_check():
    for family in (socket.AF_INET,socket.AF_INET6):
        try:
            with socket.socket(family):
                raise RuntimeError("Offline policy is not enforced")
        except OSError as exc:
            if exc.errno not in (errno.EAFNOSUPPORT,errno.EPERM):
                raise


class NativeStopUnconfirmed(RuntimeError):
    """A failed launch has no confirmed stop; not a retirement receipt."""


def _stop(unit):
    try:
        subprocess.run(["/usr/bin/systemctl","--user","stop",unit],check=True,timeout=8,
                       stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        # Reaping the systemd-run client below does not prove the unit stopped.
        raise NativeStopUnconfirmed("Native worker unit stop unconfirmed") from exc


def _stop_failed_client(unit, process):
    """Attempt exact-unit containment even if the manager client already exited.

    This is best effort. A lost manager acknowledgement can race submission;
    even a successful stop is not a durable retirement receipt.
    """
    try:
        _stop(unit)
    finally:
        if process.poll() is None:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


@dataclass(frozen=True)
class AceRuntime:
    root: Path
    gpu_uuid: str | None = None
    gpu_model: str = ACE_XL_MODEL
    scratch: Path | None = None

    @property
    def model(self):
        return self.gpu_model if self.gpu_uuid else ACE_MODEL

    @classmethod
    def verified(cls, *, gpu_index=None, sft=False, base=False, precision_model=None):
        if (type(sft) is not bool or type(base) is not bool or (sft and base)
                or ((sft or base) and gpu_index is None)):
            raise ValueError("Private ACE-Step comparisons require one profile and a qualified GPU")
        model = ACE_SFT_MODEL if sft else ACE_BASE_MODEL if base else ACE_XL_MODEL
        if precision_model is not None:
            if precision_model not in (ACE_XL_Q6_MODEL, ACE_SFT_Q8_MODEL) or sft or base or gpu_index is None:
                raise ValueError("Unknown private ACE-Step precision profile")
            model = precision_model
        if gpu_index is not None:
            if type(gpu_index) is not int or gpu_index not in (0,1):
                raise ValueError("Unknown ACE-Step GPU")
            uuid,_ = _gpu_info(gpu_index)
            _verify_gpu_components(ROOT, model)
            return cls(ROOT,uuid,model)
        if not os.access(ROOT/"build/ace-synth",os.X_OK):
            raise ValueError("ACE-Step CPU executable is missing")
        for relative,digest in PINS.items():
            _verify_file(ROOT/relative,digest)
        for lib in ("libggml","libggml-base","libggml-cpu"):
            alias=ROOT/"build"/(lib+".so.1")
            if alias.resolve()!=(ROOT/"build"/(lib+".so.1.0.0")).resolve():
                raise ValueError("Unverified ACE-Step shared library alias")
        return cls(ROOT)

    def can_claim(self):
        return not self.gpu_uuid or can_try_shared_gpu(self.root / "private-worker.lock")

    def recover_queue(self, store):
        with (self.root/"private-worker.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            return store.recover_ace(model=self.model)

    @contextmanager
    def render(self,recipe,cancelled):
        if cancelled():
            raise ValueError("ACE-Step cancelled")
        duration=recipe["duration"]
        output_limit,file_limit=audio_limits(self.model,duration)
        unit="model-arcade-studio-ace-"+secrets.token_hex(16)+".service"
        with tempfile.TemporaryDirectory(dir=self.scratch or self.root,prefix="private-job.") as tmp:
            stage=Path(tmp)
            request=stage/"take.json"
            fd=os.open(request,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,"w",encoding="utf-8") as handle:
                json.dump(_native_request(recipe), handle)
            command=["/usr/bin/systemd-run","--user","--quiet","--wait","--collect","--unit="+unit,
                     "-p","RestrictAddressFamilies=AF_UNIX","-p","NoNewPrivileges=yes",
                     "-p","CPUQuota=150%","-p","MemoryMax=5G","-p","MemorySwapMax=0",
                     "-p","RuntimeMaxSec=390","-p","TimeoutStopSec=3","-p","KillMode=control-group",
                     "-p",f"LimitFSIZE={file_limit}M","/usr/bin/env","-i","PATH=/usr/bin:/bin",
                     f"HOME={stage}","OMP_NUM_THREADS=2","PYTHONDONTWRITEBYTECODE=1",
                     "/usr/bin/python3",str(Path(__file__).resolve()),str(self.root),str(stage)]
            if self.gpu_uuid:
                command.append(self.gpu_uuid)
                if self.gpu_model != ACE_XL_MODEL:
                    command.append(self.gpu_model)
            with subprocess.Popen(command,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as process:
                deadline=monotonic()+410
                completed = False
                lock_busy = False
                try:
                    while process.poll() is None:
                        if cancelled() or monotonic()>deadline:
                            raise TimeoutError("ACE-Step stopped or exceeded its time budget")
                        sleep(.20)
                    was_cancelled = cancelled()
                    completed = process.returncode == 0 and not was_cancelled
                    if (self.gpu_uuid) and not was_cancelled:
                        check_gpu_contention(process.returncode, stage)
                except SharedGpuLockBusy:
                    # A known child exited before rendering. Preserve the
                    # retry signal; this is not a cleanup retirement receipt.
                    lock_busy = True
                    raise
                finally:
                    if not (completed or lock_busy):
                        _stop_failed_client(unit, process)
                if not completed:
                    raise ValueError("ACE-Step did not complete")
            target=stage/"take-validated.wav"
            info=target.lstat()
            if not stat.S_ISREG(info.st_mode) or not 0<info.st_size<output_limit*1024*1024:
                raise ValueError("Invalid ACE-Step staged PCM")
            with target.open("rb") as result:
                if supports_ace_pcm24(self.model, duration):
                    alternate=stage/"take-native-24.wav"
                    info=alternate.lstat()
                    if not stat.S_ISREG(info.st_mode) or not 0<info.st_size<=ace_pcm24_byte_limit(self.model, duration):
                        raise ValueError("Invalid ACE-Step staged PCM24")
                    with alternate.open("rb") as native24:
                        result.native_pcm24=native24
                        yield result
                else:
                    yield result


def _measure(file):
    proc=subprocess.run(["/usr/bin/ffmpeg","-nostdin","-hide_banner","-i",str(file),
                         "-af","ebur128=peak=true","-f","null","-"],timeout=12,check=True,
                        stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True)
    return _postnative.parse_measure_peak(proc.stderr)


def _convert_wav(source, output, gain, codec):
    subprocess.run(["/usr/bin/ffmpeg","-nostdin","-hide_banner","-loglevel","error",
                    "-i",str(source),"-map","0:a:0","-map_metadata","-1",
                    "-af",f"volume={gain:.3f}dB","-fflags","+bitexact","-flags:a","+bitexact","-c:a",codec,str(output)],
                   timeout=12,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)


def _convert_ace_pcm24(source, output, gain, frames):
    convert_float32_pcm24(source, output, gain, frames, measure=_measure, label="ACE-Step")



# Native ACE request_dump writes captions/lyrics to stderr. Never save the
# stream, even for a private worker. This diagnostic only records a bounded
# allowlisted hint, not a trusted failure/retirement or publication witness.
_NATIVE_FAILURE_FILE = "ace-native-failure.json"
_NATIVE_LINE_LIMIT = 512
_NATIVE_HINTS = (
    ("backend-device-unavailable", (b"--device CUDA0 not found. Available:",)),
    ("dynamic-loader", (b"error while loading shared libraries:",)),
    ("request-parse", (b"[Ace-Synth] FATAL: failed to parse ", b"[Request] ERROR: malformed JSON in ", b"[Request] ERROR: cannot read ")),
    ("registry-missing", (b"[Ace-Synth] FATAL: cannot scan --models ", b"[Ace-Synth] FATAL: registry needs DiT, text-encoder and VAE models")),
    ("backend-init", (b"[Load] FATAL: no backend available", b"[Load] FATAL: failed to init CPU backend")),
    ("allocation", (b"CUDA error: out of memory", b"CUDA error: CUDA_ERROR_OUT_OF_MEMORY")),
)


class _NativeFailureHints:
    """Bounded streaming classifier; never retains a complete native log."""

    def __init__(self):
        self.pending = bytearray()
        self.discard = False
        self.hints = set()

    def _line(self):
        if not self.discard:
            line = bytes(self.pending).rstrip(b"\r")
            for category, prefixes in _NATIVE_HINTS:
                # Loader's diagnostic starts with the executable name. All
                # other hints require an exact native prefix at line start.
                if any((token in line if category == "dynamic-loader" else line.startswith(token)) for token in prefixes):
                    self.hints.add(category)
        self.pending.clear()
        self.discard = False

    def feed(self, chunk):
        # Only fixed-size reads from the pipe are supplied. Do not allocate a
        # giant splitlines list or accumulate unterminated user-controlled text.
        for byte in chunk:
            if byte == 10:
                self._line()
            elif not self.discard:
                if len(self.pending) < _NATIVE_LINE_LIMIT:
                    self.pending.append(byte)
                else:
                    self.pending.clear()
                    self.discard = True

    def finish(self):
        if self.pending or self.discard:
            self._line()
        if len(self.hints) == 1:
            return next(iter(self.hints))
        return "multiple-known-failure-hints" if self.hints else "unknown"


def _write_native_failure(stage, returncode, category):
    # Failure-only, private stage-local create; never create a sidecar on a
    # successful render. No arbitrary string or raw native data reaches disk.
    allowed = {"unknown", "multiple-known-failure-hints", *(k for k, _ in _NATIVE_HINTS)}
    if type(returncode) is not int or returncode == 0 or category not in allowed:
        raise ValueError("Invalid ACE native failure hint")
    stage = Path(stage)
    info = stage.lstat()
    if (stage.resolve(strict=True) != stage or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError("Exact private ACE failure stage required")
    fd = os.open(stage, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        current = os.fstat(fd)
        if (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino):
            raise ValueError("ACE failure stage replaced")
        raw = json.dumps({"format":"ace-native-failure-class-v1", "returncode":returncode, "category":category},
                         sort_keys=True, separators=(",",":")).encode("ascii") + b"\n"
        out = os.open(_NATIVE_FAILURE_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                      0o600, dir_fd=fd)
        with os.fdopen(out, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
            made = os.fstat(handle.fileno())
        os.fsync(fd)
        named = os.stat(_NATIVE_FAILURE_FILE, dir_fd=fd, follow_symlinks=False)
        after = stage.lstat()
        if ((named.st_dev, named.st_ino, named.st_size, named.st_mode, named.st_uid, named.st_nlink)
                != (made.st_dev, made.st_ino, len(raw), stat.S_IFREG | 0o600, os.geteuid(), 1)
                or (after.st_dev, after.st_ino) != (info.st_dev, info.st_ino)):
            raise ValueError("ACE failure receipt identity changed")
    finally:
        os.close(fd)


def _run_native_ace(command, stage, environment):
    # Same lifetime as prior subprocess.run(check=True): the systemd worker
    # still owns the native process timeout/cancel/containment. Drain stderr
    # continuously so the child cannot block on a full pipe. Never expose it.
    hints = _NativeFailureHints()
    with subprocess.Popen(command, cwd=stage, env=environment, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, close_fds=True) as process:
        while True:
            chunk = process.stderr.read(4096)
            if not chunk:
                break
            hints.feed(chunk)
        rc = process.wait()
    category = hints.finish()
    if rc != 0:
        _write_native_failure(stage, rc, category)
        raise subprocess.CalledProcessError(rc, command)


def worker(root,stage,gpu_uuid=None,gpu_model=ACE_XL_MODEL,shared_lock_path=None,*lock_identity):
    root,stage=Path(root),Path(stage)
    if shared_lock_path is not None or lock_identity:
        raise ValueError("External worker lock arguments are unavailable")
    if gpu_uuid:
        if gpu_model not in GPU_WEIGHTS:
            raise ValueError("Unsupported private ACE-Step GPU worker profile")
    elif gpu_model != ACE_XL_MODEL:
        raise ValueError("Unsupported legacy ACE-Step worker profile")
    components = _gpu_components(root, gpu_model) if gpu_uuid else None
    _disable_internet_check()
    with shared_gpu_lock(root / "private-worker.lock"):
        executable,models,device = root/"build/ace-synth",root/"models","CPU"
        environment=os.environ.copy()
        if gpu_uuid:
            uuid,used=_gpu_info(gpu_uuid)
            if uuid!=gpu_uuid or used:
                raise ValueError("ACE-Step GPU is busy")
            with open("/proc/meminfo") as mem:
                available=next(int(line.split()[1]) for line in mem if line.startswith("MemAvailable:"))
            if available<7*1024*1024:
                raise ValueError("Not enough available RAM for ACE-Step GPU trial")
            build, (model_weight, _) = components
            executable,models,device=build/"ace-synth",stage/"models","CUDA0"
            models.mkdir()
            for weight in (model_weight, *(root/relative for relative in SHARED_WEIGHTS)):
                (models/weight.name).symlink_to(weight)
            environment.update(CUDA_VISIBLE_DEVICES=gpu_uuid,GGML_BACKEND_PATH=str(build))
        # Prefer the verified libraries beside this installation's binary,
        # not the original build directory embedded in its ELF RUNPATH.
        environment["LD_LIBRARY_PATH"] = str(executable.parent)
        with (stage/"take.json").open(encoding="utf-8") as request:
            duration=json.load(request)["duration"]
        _,source_limit=audio_limits(gpu_model if gpu_uuid else ACE_MODEL,duration)
        options=["--no-fa"] if gpu_uuid else []
        command=[executable,"--models",models,"--request",stage/"take.json","--device",device,*options]
        diagnostic_stage = _postnative.pin_stage(stage)
        _run_native_ace(command,stage,environment)
        with _postnative.observed_stage(stage,_postnative.Stage.SOURCE_WAV,expected_stage=diagnostic_stage):
            source,=stage.glob("*.wav")
            if source.is_symlink() or not source.is_file() or not 0<source.stat().st_size<source_limit*1024*1024:
                raise ValueError("Unexpected float WAV")
        with _postnative.observed_stage(stage,_postnative.Stage.MEASURE_INPUT,expected_stage=diagnostic_stage):
            gain=min(0.,-2.1-_measure(source))
        output=stage/"take-validated.wav"
        with _postnative.observed_stage(stage,_postnative.Stage.CONVERT_PCM16,expected_stage=diagnostic_stage):
            _convert_wav(source,output,gain,"pcm_s16le")
        if supports_ace_pcm24(gpu_model, duration):
            with _postnative.observed_stage(stage,_postnative.Stage.CONVERT_PCM24,expected_stage=diagnostic_stage):
                _convert_ace_pcm24(source,stage/"take-native-24.wav",gain,expected_frames(gpu_model,duration))
        with _postnative.observed_stage(stage,_postnative.Stage.MEASURE_OUTPUT,expected_stage=diagnostic_stage):
            measured=_measure(output)
        with _postnative.observed_stage(stage,_postnative.Stage.FINAL_PEAK,expected_stage=diagnostic_stage):
            if measured>-1.8:
                raise ValueError("PCM16 true peak exceeds its acceptance limit")


if __name__=="__main__":
    run_gpu_worker(worker, sys.argv[1:])
