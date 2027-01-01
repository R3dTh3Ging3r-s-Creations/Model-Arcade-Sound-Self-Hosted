"""One bounded Library WAV on stdin, Composer note proposals on stdout."""

from contextlib import redirect_stdout
from io import BytesIO
import json
import math
import os
import sys
import tempfile
import wave

PPQ = 480
MAX_SECONDS = 60
MAX_BYTES = MAX_SECONDS * 48000 * 2 * 2 + 65536
MIN_NOTE_MS = 127.7  # Basic Pitch 0.4.0 default


def predict(source):
    # Basic Pitch logs progress to stdout. Keep the worker's JSON channel clean.
    with redirect_stdout(None):
        from basic_pitch import FilenameSuffix, build_icassp_2022_model_path
        from basic_pitch.inference import predict as infer

        model = build_icassp_2022_model_path(FilenameSuffix.onnx)
        # 0.45 reduced false octaves in the triad probe without losing piano attacks.
        return infer(
            f"/proc/self/fd/{source.fileno()}", model, frame_threshold=0.45, minimum_note_length=MIN_NOTE_MS
        )[2]


def score_notes(events, bpm, seconds):
    if len(events) > 8192:
        raise ValueError("Too many notes")
    ticks_per_second = bpm * PPQ / 60
    limit = round(seconds * ticks_per_second)
    notes = []
    for onset, end, pitch, amplitude, _bends in events:
        if not (
            0 <= onset < end
            and math.isfinite(end)
            and 0 <= pitch <= 127
            and pitch == int(pitch)
            and 0 <= amplitude <= 1
        ):
            raise ValueError("Invalid transcription")
        start = round(float(onset) * ticks_per_second)
        if start >= limit:
            continue
        stop = min(limit, round(float(end) * ticks_per_second))
        notes.append(
            dict(
                pitch=int(pitch),
                start=start,
                length=max(1, stop - start),
                velocity=max(1, round(float(amplitude) * 127)),
            )
        )
    return sorted(notes, key=lambda note: (note["start"], note["pitch"]))


def transcribe(raw, bpm):
    if (
        type(bpm) is not int
        or not 30 <= bpm <= 240
        or not 44 <= len(raw) <= MAX_BYTES
        or int.from_bytes(raw[4:8], "little") + 8 != len(raw)
    ):
        raise ValueError("Invalid input")
    with wave.open(BytesIO(raw), "rb") as wav:
        rate, channels, frames = wav.getframerate(), wav.getnchannels(), wav.getnframes()
        if (
            channels not in (1, 2)
            or wav.getsampwidth() != 2
            or not 8000 <= rate <= 48000
            or not 0 < frames <= MAX_SECONDS * rate
        ):
            raise ValueError("Unsupported WAV")
        pcm = wav.readframes(frames + 1)
        if len(pcm) != frames * channels * 2:
            raise ValueError("Incomplete WAV")
    if frames * 1000 < rate * MIN_NOTE_MS or not any(pcm):
        return []

    # The decoder wants a file. Rebuild only the validated PCM, strip tags, and
    # use an anonymous descriptor so even termination leaves no named recording.
    with tempfile.TemporaryFile() as source:
        with wave.open(source, "wb") as output:
            output.setparams((channels, 2, rate, frames, "NONE", ""))
            output.writeframes(pcm)
        source.seek(0)
        return score_notes(predict(source), bpm, frames / rate)


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].isascii() or not sys.argv[1].isdigit() or len(sys.argv[1]) > 3:
        sys.exit("Expected BPM")
    for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
        os.environ[name] = "1"
    try:
        result = transcribe(sys.stdin.buffer.read(MAX_BYTES + 1), int(sys.argv[1]))
    except (ValueError, wave.Error, EOFError, OSError, ImportError):
        sys.exit("Could not transcribe this WAV")
    print(json.dumps(result, separators=(",", ":")))
