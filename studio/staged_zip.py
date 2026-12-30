"""Bounded disk staging for an already authorized, stable WAV export snapshot."""

from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from itertools import islice
import json
import re
import unicodedata
from os import PathLike
from tempfile import TemporaryFile
from typing import BinaryIO
from zipfile import ZIP_STORED, ZipFile, ZipInfo

MAX_BYTES = 128 * 1024 * 1024
MAX_TRACKS = 48
CHUNK_BYTES = 256 * 1024


class ExportCancelled(ValueError):
    """The caller asked to abandon the export before staging completed."""


class ExportTooLarge(ValueError):
    """The staged result exceeds its configured request bounds."""


@dataclass(frozen=True)
class StagedTrack:
    """An immutable manifest projection and opener supplied by a trusted caller."""

    size: int
    open_audio: Callable[[], AbstractContextManager[BinaryIO]]
    take_id: str
    kind: str
    title: str
    artist: str = ""
    year: int | None = None
    tags: tuple[str, ...] = ()
    version_id: str | None = None
    saved_revision: int | None = None
    version_kind: str | None = None


def _manifest(collection, records):
    return json.dumps({"schema": 1, "collection": collection, "tracks": records},
                      ensure_ascii=False, indent=2).encode("utf-8")


def project_wav_name(index, track):
    """Portable, ordered ASCII basename; no directory components or device names."""
    text = unicodedata.normalize("NFKD", track.title or "").encode("ascii", "ignore").decode()
    safe = re.sub(r"[^A-Za-z0-9 -]+", " ", text)
    safe = " ".join(safe.split()).strip(" -")[:88].rstrip(" -") or "Untitled"
    variant = (" - loop" if track.version_kind == "loop_tile_v1"
               else " - edit" if track.version_id else "")
    return f"{index:03d} - {safe}{variant}.wav"


@contextmanager
def stage_wav_zip(
    directory: str | PathLike[str],
    collection: str,
    tracks: Iterable[StagedTrack],
    *,
    max_bytes: int = MAX_BYTES,
    named_tracks: bool = False,
    cancelled: Callable[[], bool] = lambda: False,
):
    """Yield a completed, seekable archive; close/delete it at context exit.

    Authorization and snapshot consistency belong to the caller. This function
    accepts no request paths and does not create a persistent artifact. Its
    archive budget includes source bytes, metadata and ZIP framing.
    """
    def check_cancelled():
        if cancelled():
            raise ExportCancelled("Export cancelled")

    check_cancelled()
    if type(max_bytes) is not int or not 1 <= max_bytes <= MAX_BYTES:
        raise ValueError("Invalid staged ZIP byte budget")
    captured = tuple(islice(tracks, MAX_TRACKS + 1))
    if not captured:
        raise ValueError("ZIP export requires tracks")
    if len(captured) > MAX_TRACKS:
        raise ExportTooLarge("Too many tracks")

    records = []
    for number, track in enumerate(captured, 1):
        if type(track.size) is not int or track.size <= 0:
            raise ValueError("Invalid audio source size")
        records.append({
            "file": project_wav_name(number, track) if named_tracks else f"{number:03d}.wav",
            "take_id": track.take_id, "kind": track.kind,
            "title": track.title, "artist": track.artist, "year": track.year,
            "tags": list(track.tags), "version_id": track.version_id,
            "saved_revision": track.saved_revision, "sha256": "0" * 64,
        })

    # ZIP_STORED on a seekable file, with ASCII names, no comments, extra
    # fields, or ZIP64. Digest replacement is fixed-length.
    names = [row["file"] for row in records] + ["manifest.json"]
    framing = 22 + sum(30 + 46 + 2 * len(name) for name in names)
    budget = sum(track.size for track in captured) + len(_manifest(collection, records)) + framing
    if budget > max_bytes:
        raise ExportTooLarge("Collection exceeds the staged ZIP budget")

    with TemporaryFile(mode="w+b", dir=directory) as staged:
        with ZipFile(staged, "w", compression=ZIP_STORED, allowZip64=False) as archive:
            for track, row in zip(captured, records, strict=True):
                check_cancelled()
                digest = sha256()
                entry = ZipInfo(row["file"])
                entry.file_size = track.size
                with track.open_audio() as source, archive.open(entry, "w") as output:
                    remaining = track.size
                    while remaining:
                        check_cancelled()
                        wanted = min(CHUNK_BYTES, remaining)
                        chunk = source.read(wanted)
                        if not 0 < len(chunk) <= wanted:
                            raise ValueError("Audio source size changed during export")
                        output.write(chunk)
                        digest.update(chunk)
                        remaining -= len(chunk)
                    if source.read(1):
                        raise ValueError("Audio source size changed during export")
                row["sha256"] = digest.hexdigest()
            check_cancelled()
            archive.writestr("manifest.json", _manifest(collection, records))
        staged.flush()
        if staged.tell() != budget:
            raise ValueError("Staged ZIP size did not match its budget")
        check_cancelled()
        staged.seek(0)
        yield staged
