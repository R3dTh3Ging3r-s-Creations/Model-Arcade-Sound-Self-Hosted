"""Bounded storage for immutable private PCM masters.

A worker may publish a master before the job's database commit. The caller must
fence that commit against a stale/cancelled attempt. A failed commit can leave
an unreferenced *complete* master; readers must resolve authorized descriptors
from the database, never serve files simply because their hashes are known.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import stat
import struct
import tempfile
from typing import BinaryIO, Callable, Iterator


MAX_MASTER_BYTES = 48 * 1024 * 1024
MAX_MASTER_SECONDS = 240
MAX_MASTER_RATE = 48000
BLOCK_BYTES = 256 * 1024
_SHA256 = re.compile("[0-9a-f]{64}")


class MasterCancelled(ValueError):
    """Publication was cancelled before the final name was created."""


@dataclass(frozen=True)
class Master:
    sha256: str
    size: int
    channels: int
    sample_rate: int
    frames: int


def _wav_shape(handle: BinaryIO, size: int, *, bits_allowed=(16,)) -> tuple[int, int, int]:
    """Check both RIFF boundaries and actual PCM frame geometry."""
    handle.seek(0)
    header = handle.read(12)
    if (len(header) != 12 or header[:4] != b"RIFF" or header[8:] != b"WAVE"
            or struct.unpack_from("<I", header, 4)[0] != size - 8):
        raise ValueError("Invalid or incomplete WAV container")
    position = 12
    shape = None
    frames = None
    for _ in range(1024):
        if position == size:
            if shape is None or frames is None:
                raise ValueError("WAV has no complete PCM stream")
            return (*shape[:2], frames)
        handle.seek(position)
        chunk = handle.read(8)
        if len(chunk) != 8:
            raise ValueError("Incomplete WAV chunk header")
        kind, length = struct.unpack("<4sI", chunk)
        position += 8 + length + (length & 1)
        if position > size:
            raise ValueError("Incomplete WAV chunk")
        if kind == b"fmt ":
            if shape is not None or length not in (16, 18):
                raise ValueError("Expected one plain PCM format chunk")
            tag, channels, rate, byte_rate, align, bits = struct.unpack("<HHIIHH", handle.read(16))
            if (tag != 1 or bits not in bits_allowed or channels not in (1, 2) or not 1 <= rate <= MAX_MASTER_RATE
                    or align != channels * (bits // 8) or byte_rate != rate * align
                    or (length == 18 and handle.read(2) != bytes(2))):
                raise ValueError("Expected allowed mono or stereo PCM at up to 48 kHz")
            shape = channels, rate, align
        elif kind == b"data":
            if shape is None or frames is not None:
                raise ValueError("Expected one PCM data chunk after format")
            _, rate, align = shape
            frames = length // align
            if length % align or not 0 < frames <= rate * MAX_MASTER_SECONDS:
                raise ValueError(f"Invalid PCM frame count or exceeds {MAX_MASTER_SECONDS} seconds")
    raise ValueError("Too many WAV chunks")


class MasterStore:
    """Private on-disk storage, independent of job and library metadata."""

    def __init__(self, root: Path):
        self._root = Path(root)
        self._root.mkdir(mode=0o700, exist_ok=True)
        info = self._root.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.geteuid():
            raise ValueError("Master storage must be a private directory owned by the service")

    def _path(self, sha256: str) -> Path:
        if not _SHA256.fullmatch(sha256):
            raise ValueError("Invalid master hash")
        return self._root / (sha256 + ".wav")

    def publish(self, source: BinaryIO, *, cancelled: Callable[[], bool] = lambda: False,
                byte_limit: int = MAX_MASTER_BYTES, pcm_bits: int = 16, check_shape: Callable[[int,int,int,int],None] | None = None) -> Master:
        """Stream into a same-directory staging file; never replace an existing master."""
        if type(pcm_bits) is not int or pcm_bits not in (16, 24):
            raise ValueError("Unsupported master depth")
        if type(byte_limit) is not int or not 1 <= byte_limit <= MAX_MASTER_BYTES:
            raise ValueError("Invalid master byte limit")
        def check_cancel() -> None:
            if cancelled():
                raise MasterCancelled("Master publication cancelled")

        with tempfile.NamedTemporaryFile(dir=self._root, prefix=".stage-", mode="w+b") as stage:
            digest = hashlib.sha256()
            size = 0
            while True:
                check_cancel()
                part = source.read(min(BLOCK_BYTES, byte_limit - size + 1))
                if not part:
                    break
                size += len(part)
                if size > byte_limit:
                    raise ValueError("WAV exceeds the master byte limit")
                digest.update(part)
                stage.write(part)
            stage.flush()
            channels, rate, frames = _wav_shape(stage, size, bits_allowed=(pcm_bits,))
            if check_shape is not None:
                check_shape(size, channels, rate, frames)
            master = Master(digest.hexdigest(), size, channels, rate, frames)
            os.fchmod(stage.fileno(), 0o400)
            os.fsync(stage.fileno())
            check_cancel()
            try:
                os.link(stage.name, self._path(master.sha256))
            except FileExistsError:
                if not self.verify(master):
                    raise ValueError("Existing master does not match its identity")
            # The existing name may have been linked by a concurrent writer
            # that has not yet synced the directory. Sync even on reuse.
            fd = os.open(self._root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            return master

    @contextmanager
    def open(self, master: Master) -> Iterator[BinaryIO]:
        """Open a known master without exposing a filesystem path or following a symlink."""
        fd = os.open(self._path(master.sha256), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or not 0 < master.size <= MAX_MASTER_BYTES
                    or master.size != info.st_size):
                raise ValueError("Master file length or type does not match its descriptor")
            yield stream

    def iter_bytes(self, master: Master, *, start: int = 0, stop: int | None = None) -> Iterator[bytes]:
        """Read the requested byte interval [start, stop) in bounded chunks."""
        stop = master.size if stop is None else stop
        if not 0 <= start <= stop <= master.size:
            raise ValueError("Invalid master byte range")
        with self.open(master) as stream:
            stream.seek(start)
            while start < stop:
                part = stream.read(min(BLOCK_BYTES, stop - start))
                if not part:
                    raise ValueError("Master truncated during read")
                start += len(part)
                yield part

    def verify(self, master: Master) -> bool:
        """Check container shape and SHA-256 with bounded reads."""
        try:
            with self.open(master) as stream:
                if _wav_shape(stream, master.size, bits_allowed=(16, 24)) != (master.channels, master.sample_rate, master.frames):
                    return False
                stream.seek(0)
                return hashlib.file_digest(stream, "sha256").hexdigest() == master.sha256
        except (ValueError, OSError):
            return False
