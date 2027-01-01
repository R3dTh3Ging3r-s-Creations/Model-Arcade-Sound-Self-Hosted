"""Stereo print processing and measurement, independent of playback and stems."""

import math
import re
import subprocess
import threading
import wave
from io import BytesIO

from .composer import ScoreError, fields, number, require

# A final transport release can extend six seconds beyond an eight-minute score.
_MAX_SECONDS = 486
_METER = "ebur128=peak=true:framelog=verbose"
_FFMPEG = "/usr/bin/ffmpeg"
_analysis_slot = threading.BoundedSemaphore(1)


def validate_master(score):
    if "mastering" not in score:
        return
    settings = score["mastering"]
    fields(settings, ("enabled", "target_lufs", "compression"))
    require(type(settings["enabled"]) is bool, "Choose whether to master the mix.")
    require(number(settings["target_lufs"], -30, -9), "Choose a loudness target between −30 and −9 LUFS.")
    require(number(settings["compression"], 0, 100), "Compression must be between 0 and 100%.")


def _db(value):
    return 20 * math.log10(value) if value > 0 else None


def _amplitude(db):
    return 10 ** (db / 20)


def _measurement(log, label):
    values = re.findall(r"^\s*" + label + r":\s+(-?(?:inf|\d+(?:\.\d+)?))", log, flags=re.MULTILINE)
    require(values, "FFmpeg did not return the expected loudness measurements.", 503)
    value = float(values[-1])
    return value if math.isfinite(value) else None


def _pass(signal, rate, processing=""):
    """Feed raw stereo frames only. Keep audio local and never run a shell or open a user path."""
    import numpy as np

    frames = len(signal)
    # Give the oversampler enough input even for an isolated short transient.
    if frames < 128:
        signal = np.pad(signal, ((0, 128 - frames), (0, 0)))
    sample_format = "s16le" if signal.dtype == np.dtype("<i2") else "f32le"
    cmd = [
        _FFMPEG,
        "-nostdin",
        "-hide_banner",
        "-nostats",
        "-filter_threads",
        "1",
        "-f",
        sample_format,
        "-ar",
        str(rate),
        "-ac",
        "2",
        "-i",
        "pipe:0",
        "-af",
        (processing + "," if processing else "") + _METER,
        "-f",
        "f32le" if processing else "null",
        "pipe:1",
    ]
    try:
        result = subprocess.run(
            cmd,
            input=memoryview(signal).cast("B"),
            stdout=subprocess.PIPE if processing else subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"},
            timeout=45,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise ScoreError(
            "Loudness processing unavailable. Check the local FFmpeg installation.", 503
        ) from None
    if processing:
        require(len(result.stdout) == signal.nbytes, "Mastering changed the print duration.", 503)
        signal = np.frombuffer(result.stdout, "<f4").reshape(-1, 2)
        require(np.isfinite(signal).all(), "Invalid master audio.", 503)
    signal = signal[:frames]
    log = result.stderr.decode("ascii", "replace")
    loudness = _measurement(log, "I")
    true_peak = _measurement(log, "Peak")
    spread = _measurement(log, "LRA")
    peak = max(float(signal.max()), -float(signal.min()))
    sample_peak = _db(peak / 32768 if sample_format == "s16le" else peak)
    # The meter prints its gate floor even when no blocks qualify.
    if loudness is None or loudness <= -70 or frames * 10 < rate * 4:
        loudness = None
    if loudness is None or frames < rate * 3:
        spread = None
    if sample_peak is not None:
        sample_peak = round(sample_peak, 3)
        true_peak = max(sample_peak, true_peak) if true_peak is not None else sample_peak
    return signal, {
        "integrated_lufs": loudness,
        "loudness_range_lu": spread,
        "true_peak_dbtp": true_peak,
        "peak_dbfs": sample_peak,
        "duration_s": round(frames / rate, 6),
    }


def master(signal, score, rate):
    """Print a master from the unclipped sum. Compression and limiting share both channels."""
    import numpy as np

    validate_master(score)
    settings = score["mastering"]
    require(settings["enabled"], "Enable mastering for this print.")
    require(
        rate == 44100
        and signal.ndim == 2
        and signal.shape[1] == 2
        and 0 < len(signal) <= rate * _MAX_SECONDS
        and np.isfinite(signal).all(),
        "Expected a finite stereo mix at 44.1 kHz.",
    )
    if not np.any(signal):
        return signal
    data = np.array(signal, dtype="<f4", order="C", copy=True)
    data *= _amplitude(score["master_db"])
    ratio = 1 + settings["compression"] * 0.03
    compressor = (
        f"acompressor=threshold=0.125:ratio={ratio:.2f}:attack=18:release=180:detection=rms:link=maximum"
        if ratio > 1
        else ""
    )
    data, stats = _pass(data, rate, compressor)
    loudness = stats["integrated_lufs"]
    peak = stats["true_peak_dbtp"]
    if peak is None:
        return data
    # Leave margin for 0.1 dB meter precision and rounding the final print to PCM16.
    ceiling = score["ceiling_db"] - 0.15
    if loudness is None:
        return data * _amplitude(min(0.0, ceiling - peak))
    # Limit the boost of near-silent sources and the drive into the limiter.
    gain = min(settings["target_lufs"] - loudness, 24.0, ceiling + 9.0 - peak)
    if gain + peak <= ceiling:
        return data * _amplitude(gain)
    limiter = (
        f"volume={_amplitude(gain):.10f},aresample={rate * 4},"
        f"alimiter=limit={_amplitude(ceiling):.10f}:attack=5:release=90:level=0:latency=1,"
        f"aresample={rate}"
    )
    result, printed = _pass(data, rate, limiter)
    # Resampling can reintroduce peaks. Preserve the ceiling over the target if they conflict.
    output_peak = printed["true_peak_dbtp"]
    if output_peak is not None and output_peak > ceiling:
        result = result * _amplitude(ceiling - output_peak)
    return result


def analyze(wav):
    """Analyze the actual PCM16 print including any limiter action and quantization."""
    import numpy as np

    require(_analysis_slot.acquire(timeout=5), "Another print is being measured. Try again shortly.", 429)
    try:
        try:
            with wave.open(BytesIO(wav), "rb") as audio:
                rate = audio.getframerate()
                frames = audio.getnframes()
                require(
                    audio.getnchannels() == 2
                    and audio.getsampwidth() == 2
                    and rate == 44100
                    and 0 < frames <= rate * _MAX_SECONDS,
                    "Expected a Composer stereo WAV.",
                )
                pcm = audio.readframes(frames)
        except (EOFError, wave.Error):
            raise ScoreError("Invalid Composer WAV.") from None
        require(len(pcm) == frames * 4, "Truncated Composer WAV.")
        return _pass(np.frombuffer(pcm, "<i2").reshape(-1, 2), rate)[1]
    finally:
        _analysis_slot.release()
