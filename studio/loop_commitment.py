"""Internal commitment to one baked PCM16 loop tile."""

from dataclasses import asdict, dataclass
from hashlib import sha256
from io import BytesIO
import json

from .master_files import MAX_MASTER_BYTES, Master, _wav_shape
from .sfx_edits import Edit, RIFF_HEADER_BYTES, loop_tile_frames, render_edit


@dataclass(frozen=True)
class TileCommitmentV1:
    """Verified source, immutable seam recipe, and baked WAV identity."""

    source: Master
    start_frame: int
    end_frame: int
    overlap_frames: int
    baked: Master

    def canonical_bytes(self) -> bytes:
        return json.dumps({
            "algorithm": "studio-linear-loop-tile-v1",
            **asdict(self),
        }, sort_keys=True, separators=(",", ":")).encode("ascii")

    def digest(self) -> str:
        return sha256(self.canonical_bytes()).hexdigest()


def _descriptor(payload: bytes) -> Master:
    if type(payload) is not bytes or not RIFF_HEADER_BYTES <= len(payload) <= MAX_MASTER_BYTES:
        raise ValueError("Expected a bounded immutable WAV")
    channels, rate, frames = _wav_shape(BytesIO(payload), len(payload))
    return Master(sha256(payload).hexdigest(), len(payload), channels, rate, frames)


def bake_loop_tile_v1(source: bytes, verified_source: Master, *, start_frame: int,
                      end_frame: int, overlap_frames: int) -> tuple[TileCommitmentV1, bytes]:
    """Bake an owned snapshot using a descriptor from trusted internal state.

    This compares the descriptor to the bytes actually rendered. It does not
    authenticate ownership or verify provenance of a caller-crafted descriptor.
    Future entry points must resolve ownership, take one bounded snapshot and
    fence publication; do not pass user-supplied descriptors to this helper.
    """
    if type(verified_source) is not Master or _descriptor(source) != verified_source:
        raise ValueError("Source does not match the verified master")
    edit = Edit.parse({"start_frame": start_frame, "end_frame": end_frame},
                      verified_source.frames)
    frames = loop_tile_frames(edit.end_frame - edit.start_frame,
                              verified_source.sample_rate, overlap_frames)
    tile = render_edit(source, asdict(edit), overlap_frames=overlap_frames, loop_tile=True)
    baked = _descriptor(tile)
    if (baked.frames, baked.channels, baked.sample_rate, baked.size) != (
            frames, verified_source.channels, verified_source.sample_rate,
            RIFF_HEADER_BYTES + frames * verified_source.channels * 2):
        raise ValueError("Baked loop output geometry mismatch")
    return TileCommitmentV1(verified_source, start_frame, end_frame, overlap_frames, baked), tile
