"""Non-destructive, frame-addressed edits for validated 16-bit PCM takes."""

from dataclasses import dataclass
from io import BytesIO
from struct import pack_into, unpack_from
import wave
import sys
from array import array

_MAX_SECONDS = 120
_MAX_RATE = 48_000
MAX_AUDITION_BYTES = 16 * 1024 * 1024
RIFF_HEADER_BYTES = 44


@dataclass(frozen=True)
class Edit:
    """Source frames [start_frame, end_frame); fades are relative to the trim."""

    start_frame: int
    end_frame: int
    fade_in_frames: int = 0
    fade_out_frames: int = 0

    @classmethod
    def parse(cls, recipe: object, frames: int) -> "Edit":
        fields = {"start_frame", "end_frame", "fade_in_frames", "fade_out_frames"}
        if (not isinstance(recipe, dict) or recipe.keys() - fields
                or not {"start_frame", "end_frame"} <= recipe.keys()
                or any(type(value) is not int for value in recipe.values())):
            raise ValueError("Expected integer frame positions and fade lengths")
        edit = cls(**recipe)
        if not 0 <= edit.start_frame < edit.end_frame <= frames:
            raise ValueError("Trim must be within the source take")
        if (min(edit.fade_in_frames, edit.fade_out_frames) < 0
                or edit.fade_in_frames + edit.fade_out_frames > edit.end_frame - edit.start_frame):
            raise ValueError("Fades must fit within the trim without overlap")
        return edit


def _fade(pcm: bytearray, frame: int, channels: int, gain: float) -> None:
    for channel in range(channels):
        offset = (frame * channels + channel) * 2
        value, = unpack_from("<h", pcm, offset)
        pack_into("<h", pcm, offset, round(value * gain))


def audition_frames(count: int, rate: int, repeats: int, overlap_frames: int) -> int:
    """Validate preview parameters shared by inline and file-backed audio."""
    if type(repeats) is not int or not 1 <= repeats <= 3:
        raise ValueError("Audition repeat count must be 1 to 3")
    if type(overlap_frames) is not int or (overlap_frames != 0 and
            (repeats == 1 or not 2 <= overlap_frames <= min(count // 2, 2 * rate))):
        raise ValueError("Overlap must fit the trim, be at most two seconds, and use repeats")
    return count * repeats - (repeats - 1) * overlap_frames


def _overlap(pcm: bytearray, frames: int, channels: int) -> bytearray:
    """Blend tail into head using complementary gains without clipping."""
    blend = bytearray(frames * channels * 2)
    last = frames - 1
    tail = len(pcm) - len(blend)
    for frame in range(frames):
        for channel in range(channels):
            offset = (frame * channels + channel) * 2
            head_sample, = unpack_from("<h", pcm, offset)
            tail_sample, = unpack_from("<h", pcm, tail + offset)
            sample = round((tail_sample * (last - frame) + head_sample * frame) / last)
            pack_into("<h", blend, offset, sample)
    return blend


def loop_tile_frames(count: int, rate: int, overlap_frames: int) -> int:
    """A baked circular join consumes exactly one overlap."""
    if type(overlap_frames) is not int or not 2 <= overlap_frames <= min(count // 2, 2 * rate):
        raise ValueError("Use a crossfade of at least two frames, within half the trim and at most two seconds")
    return count - overlap_frames


def render_edit(source: bytes, recipe: object, *, repeats: int = 1, overlap_frames: int = 0,
                loop_tile: bool = False) -> bytes:
    """Render an edit, repeated audition or one independently repeatable WAV."""
    try:
        with wave.open(BytesIO(source), "rb") as take:
            channels, rate, frames = take.getnchannels(), take.getframerate(), take.getnframes()
            if (channels not in (1, 2) or take.getsampwidth() != 2 or not 1 <= rate <= _MAX_RATE
                    or not 1 <= frames <= rate * _MAX_SECONDS):
                raise ValueError("Expected bounded mono or stereo 16-bit PCM WAV")
            edit = Edit.parse(recipe, frames)
            count = edit.end_frame - edit.start_frame
            if loop_tile:
                if repeats != 1 or edit.fade_in_frames or edit.fade_out_frames:
                    raise ValueError("A loop tile uses the trim and seam crossfade without end fades")
                output_frames = loop_tile_frames(count, rate, overlap_frames)
            else:
                output_frames = audition_frames(count, rate, repeats, overlap_frames)
            if output_frames > rate * _MAX_SECONDS:
                raise ValueError("Audition is too long")
            # Validate even the unselected tail so a truncated source cannot pass.
            take.setpos(frames - 1)
            if len(take.readframes(1)) != channels * 2:
                raise ValueError("Truncated source take")
            take.setpos(edit.start_frame)
            pcm = bytearray(take.readframes(count))
            if len(pcm) != count * channels * 2:
                raise ValueError("Truncated source take")
    except (wave.Error, EOFError) as exc:
        raise ValueError("Invalid WAV source") from exc

    for i in range(edit.fade_in_frames):
        _fade(pcm, i, channels, i / max(1, edit.fade_in_frames - 1))
    for i in range(edit.fade_out_frames):
        _fade(pcm, count - 1 - i, channels, i / max(1, edit.fade_out_frames - 1))

    buffer = BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setparams((channels, 2, rate, output_frames, "NONE", "not compressed"))
        if loop_tile:
            join = _overlap(pcm, overlap_frames, channels)
            edge = len(join)
            # Start in the untouched middle and put the blended original
            # tail→head at the end. The file boundary is original adjacent
            # frames (head[overlap - 1]→head[overlap]), not the source join.
            wav.writeframesraw(memoryview(pcm)[edge:-edge])
            wav.writeframesraw(join)
        elif not overlap_frames:
            for _ in range(repeats):
                wav.writeframesraw(pcm)
        else:
            join = _overlap(pcm, overlap_frames, channels)
            edge = len(join)
            view = memoryview(pcm)
            wav.writeframesraw(view[:-edge])
            for repetition in range(1, repeats):
                wav.writeframesraw(join)
                wav.writeframesraw(view[edge:] if repetition == repeats - 1 else view[edge:-edge])
    return buffer.getvalue()


class RepeatedLoopTooLarge(ValueError):
    """A repeated loop does not fit its output byte or duration budget."""


def repeated_loop_frames(tile_frames: int, rate: int, channels: int, *, count: int | None = None,
                         target_frames: int | None = None) -> int:
    """Preflight a repeated WAV against the shared byte and duration ceilings."""
    request = count if target_frames is None else target_frames
    if ((count is None) == (target_frames is None)
            or type(request) is not int or request < 1):
        raise ValueError("Choose exactly one positive integer count or target frame count")
    if channels not in (1, 2) or not 1 <= rate <= _MAX_RATE or not 1 <= tile_frames <= rate * _MAX_SECONDS:
        raise ValueError("Expected a bounded mono or stereo loop tile")
    max_frames = min(rate * _MAX_SECONDS, (MAX_AUDITION_BYTES - RIFF_HEADER_BYTES) // (channels * 2))
    if count is not None:
        if count <= max_frames // tile_frames:
            return count * tile_frames
    elif request <= max_frames:
        return request
    raise RepeatedLoopTooLarge("Repeated loop exceeds the WAV transfer or duration limit")


def render_repeated_loop_wav(tile: bytes, *, count: int | None = None,
                             target_frames: int | None = None) -> bytes:
    """Repeat an already-baked PCM16 tile, without changing its samples or seam.

    Count emits only full tiles; an exact target may end partway through the
    final tile. The shared transfer cap includes the canonical WAV header.
    """
    try:
        with wave.open(BytesIO(tile), "rb") as source:
            channels, rate, tile_frames = source.getnchannels(), source.getframerate(), source.getnframes()
            if source.getsampwidth() != 2:
                raise ValueError("Expected a PCM16 loop tile")
            output_frames = repeated_loop_frames(tile_frames, rate, channels, count=count,
                                                 target_frames=target_frames)
            frame_bytes = channels * 2

            # An extra frame read detects a malformed trailing partial frame.
            pcm = source.readframes(tile_frames + 1)
            if len(pcm) != tile_frames * frame_bytes:
                raise ValueError("Loop tile data is truncated or not frame-aligned")
    except (wave.Error, EOFError) as exc:
        raise ValueError("Invalid loop tile WAV") from exc

    whole_tiles, tail_frames = divmod(output_frames, tile_frames)
    buffer = BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setparams((channels, 2, rate, output_frames, "NONE", "not compressed"))
        # Group small tiles in bounded chunks so a one-frame tile does not
        # require millions of writes. Large tiles are reused without copying.
        group = min(whole_tiles, max(1, (64 * 1024) // len(pcm))) if whole_tiles else 1
        groups, remaining = divmod(whole_tiles, group)
        block = pcm * group
        for _ in range(groups):
            output.writeframesraw(block)
        if remaining:
            output.writeframesraw(pcm * remaining)
        if tail_frames:
            output.writeframesraw(memoryview(pcm)[:tail_frames * frame_bytes])
    return buffer.getvalue()


def waveform(source: bytes, *, columns: int = 96) -> dict:
    """Return frame-aligned signed peaks across all channels, without decoding in UI."""

    if type(columns) is not int or not 1 <= columns <= 128:
        raise ValueError("Invalid waveform resolution")
    with wave.open(BytesIO(source), "rb") as take:
        channels, rate, frames = take.getnchannels(), take.getframerate(), take.getnframes()
        if (channels not in (1, 2) or take.getsampwidth() != 2 or not 1 <= rate <= _MAX_RATE
                or not 1 <= frames <= rate * _MAX_SECONDS):
            raise ValueError("Expected bounded mono or stereo PCM16")
        columns = min(frames, columns)
        peaks = []
        for col in range(columns):
            size = (col+1)*frames//columns - col*frames//columns
            data = take.readframes(size)
            if len(data) != size * channels * 2:
                raise ValueError("Truncated source take")
            if sys.byteorder == "little":
                samples = memoryview(data).cast("h")
            else:
                samples = array("h", data)
                samples.byteswap()
            peaks.append([min(samples), max(samples)])
        return {"frames": frames, "rate": rate, "peaks": peaks}


def suggested_joins(source):
    """Rank nearby loop cuts by boundary and slope continuity in both channels."""
    with wave.open(BytesIO(source), "rb") as wav:
        rate, frames, channels = wav.getframerate(), wav.getnframes(), wav.getnchannels()
        if (channels not in (1, 2) or wav.getsampwidth()!=2 or not 8000 <= rate <= _MAX_RATE
                or not rate <= frames <= rate*_MAX_SECONDS):
            return []
        # Three repeats must fit the same preview budget as manual selections.
        end = min(frames, (MAX_AUDITION_BYTES-RIFF_HEADER_BYTES)//(6*channels))
        margin = min(rate//2, end//6)
        head = wav.readframes(margin+2)
        wav.setpos(end-margin-2)
        tail = wav.readframes(margin+2)
        if min(len(head),len(tail)) < (margin+2)*2*channels:
            raise ValueError("Truncated loop")
    def boundary(data, frame):
        group = unpack_from("<"+"h"*(2*channels), data, frame*2*channels)
        return group[:channels],group[channels:]
    options = []
    for left in range(32):
        start = margin*left//32
        a,b = boundary(head,start)
        for right in range(32):
            trim = margin*right//32
            c,d = boundary(tail,margin-trim)
            jump = sum(abs(x-y) for x,y in zip(a,d))
            slope = sum(abs((x-y)-(z-w)) for x,y,z,w in zip(b,a,d,c))
            options.append((jump+slope/2, start, end-trim))
    return [{"start_frame": a, "end_frame": b} for _,a,b in sorted(options)[:3]]
