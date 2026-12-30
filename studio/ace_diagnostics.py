"""Source-only candidate: classified post-native errors; no raw output or recovery."""
from __future__ import annotations

from contextlib import contextmanager
from enum import Enum
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from typing import Callable, TypeVar

T = TypeVar("T")
FILENAME = "ace-postnative-failure.json"
FORMAT = "ace-postnative-failure-v1"


class Stage(str, Enum):
    POST_CHILD_CONTAINMENT = "POST_CHILD_CONTAINMENT"
    SOURCE_WAV = "SOURCE_WAV"
    MEASURE_INPUT = "MEASURE_INPUT"
    CONVERT_PCM16 = "CONVERT_PCM16"
    CONVERT_PCM24 = "CONVERT_PCM24"
    MEASURE_OUTPUT = "MEASURE_OUTPUT"
    FINAL_PEAK = "FINAL_PEAK"


class Category(str, Enum):
    TIMEOUT = "TIMEOUT"
    PROCESS_EXIT = "PROCESS_EXIT"
    PEAK_NONFINITE = "PEAK_NONFINITE"
    SUMMARY_INVALID = "SUMMARY_INVALID"
    PEAK_RANGE = "PEAK_RANGE"
    POST_CHILD_CONTAINMENT = "POST_CHILD_CONTAINMENT"
    STAGE_FAILURE = "STAGE_FAILURE"


class MeasurementError(ValueError):
    def __init__(self, category: Category):
        if category not in (Category.PEAK_NONFINITE, Category.SUMMARY_INVALID, Category.PEAK_RANGE):
            raise ValueError("invalid fixed measurement category")
        self.category = category
        super().__init__("Unexpected audio peak" if category is Category.PEAK_RANGE else "Unmeasurable audio peak")


def parse_measure_peak(stderr: str) -> float:
    """Keep existing V4 success regex, last-match and numeric bounds exactly."""
    found = re.findall(r"Peak:\s*(-?[0-9]+(?:\.[0-9]+)?)\s+dBFS", stderr)
    if not found:
        # This classification does NOT accept silence or change the V4 result.
        summaries = stderr.rsplit("Summary:", 1)
        if len(summaries) == 2 and re.search(r"\bPeak:\s*-inf\s+dBFS\b", summaries[1]):
            raise MeasurementError(Category.PEAK_NONFINITE)
        raise MeasurementError(Category.SUMMARY_INVALID)
    peak = float(found[-1])
    if not -90 < peak <= 18:
        raise MeasurementError(Category.PEAK_RANGE)
    return peak


def failure_bytes(stage: Stage, category: Category) -> bytes:
    if type(stage) is not Stage or type(category) is not Category:
        raise ValueError("unknown diagnostic enum")
    return (json.dumps(dict(format=FORMAT, stage=stage.value, category=category.value),
                       sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _identity(s):
    return s.st_dev, s.st_ino, s.st_mode, s.st_uid, s.st_gid, s.st_nlink


def _stamp(s):
    return (*_identity(s), s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def _stage_key(s):
    # Native output may legitimately add/remove child directories, so only
    # bind the private root object, not its mutable child roster or link count.
    return s.st_dev, s.st_ino, s.st_mode, s.st_uid, s.st_gid


def pin_stage(stage_path: Path):
    """Best-effort diagnostic-only pre-native identity; never gates execution."""
    try:
        info = stage_path.lstat()
        if (stage_path.is_absolute() and stage_path.resolve(strict=True) == stage_path
                and stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o700
                and info.st_uid == os.geteuid()):
            return _stage_key(info)
    except (ValueError, OSError, RuntimeError):
        pass
    return None


def write_failure(stage_path: Path, stage: Stage, category: Category, *, expected_stage) -> None:
    """Create only an exact bounded failure record inside the owned private stage."""
    data = failure_bytes(stage, category)
    if len(data) > 256 or not stage_path.is_absolute() or stage_path.resolve(strict=True) != stage_path:
        raise ValueError("private diagnostic stage")
    uid = os.geteuid()
    initial = stage_path.lstat()
    if (not stat.S_ISDIR(initial.st_mode) or stat.S_IMODE(initial.st_mode) != 0o700
            or initial.st_uid != uid or expected_stage != _stage_key(initial)):
        raise ValueError("private diagnostic stage")
    dfd = os.open(stage_path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if _identity(os.fstat(dfd)) != _identity(initial) or _identity(stage_path.lstat()) != _identity(initial):
            raise ValueError("diagnostic stage changed")
        fd = os.open(FILENAME, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=dfd)
        try:
            original = os.fstat(fd)
            if not stat.S_ISREG(original.st_mode) or stat.S_IMODE(original.st_mode) != 0o600 or original.st_uid != uid or original.st_nlink != 1:
                raise ValueError("diagnostic file identity")
            if os.write(fd, data) != len(data):
                raise OSError("short diagnostic write")
            os.fsync(fd)
            written = os.fstat(fd)
            if (_identity(written) != _identity(original) or written.st_size != len(data)
                    or os.pread(fd, len(data) + 1, 0) != data
                    or _stamp(os.fstat(fd)) != _stamp(written)
                    or _stamp(os.stat(FILENAME, dir_fd=dfd, follow_symlinks=False)) != _stamp(written)):
                raise ValueError("diagnostic readback")
            os.fsync(dfd)
            if (_identity(os.fstat(dfd)) != _identity(initial)
                    or _identity(stage_path.lstat()) != _identity(initial)
                    or _stamp(os.fstat(fd)) != _stamp(written)
                    or _stamp(os.stat(FILENAME, dir_fd=dfd, follow_symlinks=False)) != _stamp(written)):
                raise ValueError("diagnostic custody changed")
        finally:
            os.close(fd)
    finally:
        os.close(dfd)


def _category(stage: Stage, exception: Exception) -> Category:
    if stage is Stage.POST_CHILD_CONTAINMENT:
        return Category.POST_CHILD_CONTAINMENT
    if isinstance(exception, MeasurementError):
        return exception.category
    if isinstance(exception, subprocess.TimeoutExpired):
        return Category.TIMEOUT
    if isinstance(exception, subprocess.CalledProcessError):
        return Category.PROCESS_EXIT
    return Category.STAGE_FAILURE


@contextmanager
def observed_stage(stage_path: Path, stage: Stage, *, expected_stage):
    """Apply ONLY at specific already-approved failure boundaries. Never alter behavior."""
    if type(stage) is not Stage:
        raise ValueError("unknown diagnostic stage")
    try:
        yield
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as original:
        try:
            write_failure(stage_path, stage, _category(stage, original), expected_stage=expected_stage)
        except (ValueError, OSError, RuntimeError):
            # A failed/partial diagnostic must not replace the original failure
            # or create a second record. Do not delete, chmod, replay or publish.
            pass
        raise

def observed(stage_path: Path, stage: Stage, operation: Callable[[], T], *, expected_stage) -> T:
    with observed_stage(stage_path, stage, expected_stage=expected_stage):
        return operation()
