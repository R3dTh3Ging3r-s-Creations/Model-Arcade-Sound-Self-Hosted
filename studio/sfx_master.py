"""Immutable short SFX masters. Callers resolve owner-authorized descriptors."""
from hashlib import sha256
from io import BytesIO
from typing import BinaryIO, Callable, Iterator
import wave

from studio.audio_ranges import ByteRange, audio_range
from studio.master_files import BLOCK_BYTES, Master, MasterCancelled, MasterStore
from studio.sfx_edits import (MAX_AUDITION_BYTES, RIFF_HEADER_BYTES, Edit, audition_frames,
                             loop_tile_frames, render_edit, waveform)

LEGACY_SFX_BYTES = 4 * 1024 * 1024
SFX_RATE = 44_100
SFX_CHANNELS = 2
MAX_SFX_FRAMES = 120 * SFX_RATE
FRAME_BYTES = SFX_CHANNELS * 2
RIFF_CONTAINER_ALLOWANCE = 4096
SMALL_SFX_MODEL = "small-sfx-cpu"
STABLE_OPEN_MODEL = "stable-audio-open-private"
STABLE_OPEN_AMBIENCE_PROBE = 23
STABLE_OPEN_AMBIENCE_MAX = 47
INLINE_SECONDS = 10
MAX_SFX_SECONDS = MAX_SFX_FRAMES // SFX_RATE


def is_long_sfx(recipe: dict) -> bool:
    duration = recipe.get("duration")
    if recipe.get("kind") != "sfx" or recipe.get("mode") != "ambience" or type(duration) is not int:
        return False
    model = recipe.get("model")
    return ((model == SMALL_SFX_MODEL and INLINE_SECONDS < duration <= MAX_SFX_SECONDS)
            or (model == STABLE_OPEN_MODEL and INLINE_SECONDS < duration <= STABLE_OPEN_AMBIENCE_MAX))


def sfx_byte_limit(frames: int) -> int:
    """Preserve the original 4 MiB cap, then allow only actual PCM plus RIFF overhead."""
    if type(frames) is not int or not 1 <= frames <= MAX_SFX_FRAMES:
        raise ValueError("Invalid SFX frame count")
    if frames <= 23 * SFX_RATE:
        return LEGACY_SFX_BYTES
    return frames * FRAME_BYTES + RIFF_CONTAINER_ALLOWANCE


MAX_SFX_BYTES = sfx_byte_limit(MAX_SFX_FRAMES)


def _check_profile(size: int, channels: int, rate: int, frames: int) -> None:
    if (channels != SFX_CHANNELS or rate != SFX_RATE
            or not 1 <= frames <= MAX_SFX_FRAMES
            or not FRAME_BYTES * frames + RIFF_HEADER_BYTES <= size <= sfx_byte_limit(frames)):
        raise ValueError(f"SFX masters require up to {MAX_SFX_SECONDS} seconds of stereo 44.1 kHz PCM16")


class AuditionTooLarge(ValueError):
    """Selected segment multiplied by repetitions exceeds the audition budget."""


class SfxMasterStore:
    """Use the normal master store without broadening music or inline policy."""

    def __init__(self, masters: MasterStore):
        self._masters = masters

    def publish(self, source: BinaryIO, *, cancelled: Callable[[], bool] = lambda: False, expected_frames: int | None = None) -> Master:
        """Validate profile on the same byte snapshot that is published."""
        limit = MAX_SFX_BYTES if expected_frames is None else sfx_byte_limit(expected_frames)
        raw = bytearray()
        while len(raw) <= limit:
            if cancelled():
                raise MasterCancelled("SFX master publication cancelled")
            part = source.read(min(BLOCK_BYTES, limit + 1 - len(raw)))
            if not part:
                break
            raw.extend(part)
        if len(raw) > limit:
            raise ValueError("SFX master exceeds its duration-scoped byte limit")
        payload = BytesIO(raw)
        try:
            with wave.open(payload, "rb") as wav:
                if wav.getsampwidth() != 2:
                    raise ValueError("SFX masters require PCM16")
                _check_profile(len(raw), wav.getnchannels(), wav.getframerate(), wav.getnframes())
                if expected_frames is not None and wav.getnframes() != expected_frames:
                    raise ValueError("WAV length does not match the SFX job")
        except (wave.Error, EOFError) as exc:
            raise ValueError("Invalid SFX WAV") from exc
        # Shared publication checks all RIFF chunks, physical frame length and
        # storage integrity before making a hash-addressed file visible.
        payload.seek(0)
        return self._masters.publish(payload, cancelled=cancelled)

    def ranged(self, master: Master, header: str | None = None) -> tuple[ByteRange, Iterator[bytes]]:
        """Resolve one byte range; payload remains streamed by MasterStore."""
        _check_profile(master.size, master.channels, master.sample_rate, master.frames)
        interval = audio_range(header, master.size)
        return interval, self._masters.iter_bytes(master, start=interval.start, stop=interval.stop)

    def _snapshot(self, master: Master) -> bytes:
        _check_profile(master.size, master.channels, master.sample_rate, master.frames)
        with self._masters.open(master) as wav:
            data = wav.read(master.size + 1)
        if len(data) != master.size or sha256(data).hexdigest() != master.sha256:
            raise ValueError("SFX master no longer matches its identity")
        return data

    def edit(self, master: Master, recipe: object, *, repeats: int = 1,
             overlap_frames: int = 0, loop_tile: bool = False) -> bytes:
        """Render a single edit, repeated audition, or one cyclic WAV."""
        _check_profile(master.size, master.channels, master.sample_rate, master.frames)
        edit = Edit.parse(recipe, master.frames)
        count = edit.end_frame - edit.start_frame
        frames = (loop_tile_frames(count, master.sample_rate, overlap_frames) if loop_tile else
                  audition_frames(count, master.sample_rate, repeats, overlap_frames))
        output = RIFF_HEADER_BYTES + frames * FRAME_BYTES
        # A single render cannot exceed its validated source's PCM duration;
        # keep the independent 16 MiB limit for repeated auditions only.
        limit = RIFF_HEADER_BYTES + master.frames * FRAME_BYTES if repeats == 1 else MAX_AUDITION_BYTES
        if output > limit:
            raise AuditionTooLarge("Audition exceeds its byte limit")
        return render_edit(self._snapshot(master), recipe, repeats=repeats,
                           overlap_frames=overlap_frames, loop_tile=loop_tile)

    def waveform(self, master: Master, *, columns: int = 96) -> dict:
        return waveform(self._snapshot(master), columns=columns)
