"""Optional offline instrument bank. Only an operator can choose a runtime path."""

import hashlib
import os
import re
import subprocess
import tempfile
import wave
from pathlib import Path

from .composer_catalog import PACK_PATCHES, SURGE, SURGE_BINARY_SHA256

# Values are the display name, nearest GM export program and installed patch.
# MIDI program numbers are zero-based. None selects the percussion channel.
PATCHES = {
    "vsco_piano": ("VSCO upright piano", 0, "VSCO-2-CE/UprightPiano.sfz"),
    "vsco_violins": ("VSCO violins", 40, "VSCO-2-CE/ViolinEnsSusVib.sfz"),
    "vsco_violas": ("VSCO violas", 41, "VSCO-2-CE/ViolaEnsSusVib.sfz"),
    "vsco_celli": ("VSCO cellos", 42, "VSCO-2-CE/CelloEnsSusVib.sfz"),
    "vsco_pizzicato": ("VSCO pizzicato violins", 45, "VSCO-2-CE/ViolinEnsPizz.sfz"),
    "vsco_perc": ("VSCO orchestral percussion", None, "VSCO-2-CE/GM-StylePerc.sfz"),
    "bigcat_cello": (
        "Bigcat bowed cello",
        42,
        "karoryfer-bigcat.cello/Programs/01- Bowed (velocity layer).sfz",
    ),
    "bigcat_plucked": ("Bigcat plucked cello", 45, "karoryfer-bigcat.cello/Programs/03- Plucked.sfz"),
    "fp_piano": ("FreePats upright KW", 0, "upright-piano-KW/UprightPianoKW-20220221.sfz"),
    "fp_guitar": (
        "FreePats clean guitar",
        27,
        "electric-guitar-FSBS-clean/EGuitarFSBS-clean bridge 20260807.sfz",
    ),
    "fp_finger": ("FreePats finger bass", 33, "electric-bass-YR/FingerBassYR 20190930.sfz"),
    "fp_picked": ("FreePats picked bass", 34, "electric-bass-YR/PickedBassYR 20190930.sfz"),
    "fp_timpani": ("FreePats timpani", 47, "timpani/Timpani 20240809.sfz"),
    "fp_world": ("FreePats world percussion", None, "world-percussion/WorldPercussion 20200905.sfz"),
}
PATCHES.update(PACK_PATCHES)
BIN = "bin/sfizz_render"


def _root():
    root = Path(os.environ.get("SOUND_COMPOSER_SFZ", ""))
    if root.is_absolute() and (root / BIN).is_file() and os.access(root / BIN, os.X_OK):
        return root


def _patch_path(key):
    if key not in PATCHES:
        return None
    if key in PACK_PATCHES:
        base = Path(os.environ.get("SOUND_COMPOSER_PACKS", ""))
        if not base.is_absolute():
            return None
    else:
        base = _root()
    if base is None:
        return None
    return base / PATCHES[key][2]


def is_available(key: str) -> bool:
    patch = _patch_path(key)
    if not patch or not patch.is_file():
        return False
    if key in SURGE:
        python = patch.parents[3] / "env/bin/python"
        return python.is_file() and os.access(python, os.X_OK)
    return _root() is not None


def available() -> dict[str, tuple[str, int | None]]:
    return {key: (name, program) for key, (name, program, _) in PATCHES.items() if is_available(key)}


def _piano_map(folder, patch, notes):
    """Preload only active note regions in the pinned Salamander map.

    Keep both tunings, key switches, hammer and resonance layers. SFZ paths and
    include contents come exclusively from the operator's installed package.
    """
    data = patch.parent / "Data"
    notes_by_layer = {}
    for note in notes:
        notes_by_layer.setdefault(note["velocity"], set()).add(note["pitch"])
    regions = []

    def bounds(pattern, line):
        match = re.search(pattern, line)
        if not match:
            raise RuntimeError("Unexpected Salamander mapping")
        return map(int, match.groups())

    for line in (data / "region.txt").read_text().splitlines():
        if line.startswith("<region>"):
            low, high = bounds(r"lokey=(\d+) hikey=(\d+)", line)
            regions.append((low, high, line))
    groups = []
    for line in (data / "notes.txt").read_text().splitlines():
        if not line.startswith("<group>"):
            continue
        low, high = bounds(r"lovel=(\d+) hivel=(\d+)", line)
        pitches = set().union(*(p for v, p in notes_by_layer.items() if low <= v <= high))
        if pitches:
            groups.append(line.split('#include "Data/region.txt"')[0])
            groups += [text for lo, hi, text in regions if any(lo <= p <= hi for p in pitches)]
    for name in ("Data", "Samples"):
        (folder / name).symlink_to(patch.parent / name, target_is_directory=True)
    trimmed = folder / "active.sfz"
    trimmed.write_text(patch.read_text().replace('#include "Data/notes.txt"', "\n".join(groups)))
    return trimmed


def _surge_render(instrument, patch, path, frames):
    import numpy as np

    with patch.open("rb") as plugin:
        if hashlib.file_digest(plugin, "sha256").hexdigest() != SURGE_BINARY_SHA256:
            raise RuntimeError("Unexpected Surge instrument")
    python = patch.parents[3] / "env/bin/python"
    worker = Path(__file__).resolve().parents[1] / "scripts/composer/surge.py"
    subprocess.run(
        [python, "-IB", worker, instrument, str(frames)],
        cwd=path,
        check=True,
        timeout=30,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={
            "HOME": str(path),
            "TMPDIR": str(path),
            "PATH": "/usr/bin:/bin",
            "LC_ALL": "C",
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
        },
    )
    raw = path / "part.f32"
    if raw.stat().st_size != frames * 8:
        raise RuntimeError("Incomplete Surge render")
    audio = np.fromfile(raw, dtype="<f4").reshape(-1, 2)
    if not np.isfinite(audio).all():
        raise RuntimeError("Invalid Surge render")
    return audio


def render(instrument: str, midi: bytes, frames: int, *, notes=None):
    """Render server-encoded MIDI with the corresponding local instrument."""
    from .composer_offers import OFFERS

    if instrument in OFFERS:
        from .composer_market import verified_patch

        return render_patch(instrument, verified_patch(instrument), midi, frames)
    return render_patch(instrument, _patch_path(instrument), midi, frames, notes=notes)


def render_patch(instrument, patch, midi, frames, *, notes=None):
    """Internal playback shared by provisioned instruments and verified staged maps."""
    root = _root()
    if not patch or not patch.is_file() or (instrument not in SURGE and not root):
        raise RuntimeError("Instrument unavailable")
    if not 0 < frames <= 44100 * 486 or len(midi) > 1024 * 1024:
        raise RuntimeError("Invalid instrument render length")
    import numpy as np

    try:
        with tempfile.TemporaryDirectory(prefix="composer-sfz-") as folder:
            path = Path(folder)
            (path / "part.mid").write_bytes(midi)
            if instrument in SURGE:
                return _surge_render(instrument, patch, path, frames)
            if instrument == "salamander" and notes:
                patch = _piano_map(path, patch, notes)
            result = subprocess.run(
                [
                    root / BIN,
                    "--sfz",
                    patch,
                    "--midi",
                    "part.mid",
                    "--wav",
                    "part.wav",
                    "--samplerate",
                    "44100",
                    "--blocksize",
                    "256",
                    "--use-eot",
                ],
                cwd=path,
                env={"HOME": folder, "LC_ALL": "C", "PATH": "/usr/bin:/bin"},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=30,
                check=True,
            )
            # sfizz can return success after discarding missing sample regions.
            if b"File not found" in result.stdout or b"Removing the region" in result.stdout:
                raise RuntimeError("SFZ instrument is missing samples")
            with wave.open(str(path / "part.wav"), "rb") as wav:
                if wav.getparams()[:3] != (2, 2, 44100):
                    raise RuntimeError("Unexpected SFZ audio format")
                data = wav.readframes(frames)
                if not data or len(data) != min(frames, wav.getnframes()) * 4:
                    raise RuntimeError("Incomplete SFZ audio")
    except (OSError, EOFError, subprocess.SubprocessError, wave.Error, ValueError) as exc:
        raise RuntimeError("SFZ render failed") from exc
    output = np.zeros((frames, 2), dtype=np.float32)
    output[: len(data) // 4] = np.frombuffer(data, dtype="<i2").reshape(-1, 2) / np.float32(32768)
    return output
