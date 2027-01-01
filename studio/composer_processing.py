"""Deterministic clip operations shared by the editor's audition and mix renderer."""

import subprocess

from .composer import ScoreError, fields, number, require

LIMITS = {
    "fade_in_ms": (0, 240000),
    "fade_out_ms": (0, 240000),
    "pitch_cents": (-1200, 1200),
    "highpass_hz": (0, 300),
    "gate_db": (-80, -20),
    "hum_hz": (0, 60),
}


def validate_processing(clip):
    settings = clip.get("processing", {})
    fields(settings, (), LIMITS)
    for key, value in settings.items():
        require(number(value, *LIMITS[key]), "Check the audio repair, pitch and fade settings.")
    require(settings.get("hum_hz", 0) in (0, 50, 60), "Choose a 50 or 60 Hz hum filter.")


def _shift(data, rate, cents):
    """Use raw PCM on both pipes. The score can supply only the bounded pitch shift."""
    import numpy as np

    channels = data.shape[1]
    # Rubber Band's real-time API has pitch-dependent latency. Measure it on a
    # separated preroll pulse, then crop the padded signal to the original length.
    marker = 8192
    start = 3 * marker
    padded = np.zeros((start + len(data) + marker, channels), dtype="<f4")
    padded[marker] = 1
    padded[start : start + len(data)] = data
    command = [
        "/usr/bin/ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-threads",
        "1",
        "-filter_threads",
        "1",
        "-f",
        "f32le",
        "-ar",
        str(rate),
        "-ac",
        str(channels),
        "-i",
        "pipe:0",
        "-af",
        f"rubberband=pitch={2 ** (cents / 1200):.12f}:pitchq=quality:channels=together:transients=smooth",
        "-f",
        "f32le",
        "pipe:1",
    ]
    try:
        raw = subprocess.run(
            command,
            input=memoryview(padded).cast("B"),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "OMP_NUM_THREADS": "1"},
            check=True,
            timeout=30,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise ScoreError("Pitch processing needs FFmpeg with the Rubber Band filter.", 503) from None
    require(
        len(raw) >= len(data) * channels * 4 and len(raw) % (channels * 4) == 0,
        "Pitch processor returned incomplete audio.",
        503,
    )
    output = np.frombuffer(raw, "<f4").reshape(-1, channels)
    pulse = abs(output[: 2 * marker, 0])
    pos = int(pulse.argmax())
    begin = start + pos - marker
    require(
        abs(pos - marker) < marker // 2 and pulse[pos] > 0.001 and begin + len(data) <= len(output),
        "Could not align pitch processing to the clip.",
        503,
    )
    return output[begin : begin + len(data)].copy()


def _gate(data, rate, threshold):
    """Stereo-linked expander with a short lookahead and a gradual release."""
    import numpy as np

    block = round(rate / 200)
    n = (len(data) + block - 1) // block
    levels = np.empty(n, dtype="f")
    for i in range(0, n, 2048):
        batch = data[i * block : (i + 2048) * block]
        if len(batch) % block:
            batch = np.pad(batch, ((0, block - len(batch) % block), (0, 0)))
        peaks = np.abs(batch).reshape(-1, block * data.shape[1]).max(axis=1)
        levels[i : i + len(peaks)] = np.minimum(1, peaks / (10 ** (threshold / 20))) ** 2
    # Open before the first transient. Fade closed over roughly 80 ms.
    levels[:-1] = np.maximum(levels[:-1], levels[1:])
    levels[1:] = np.maximum(levels[1:], levels[:-1])
    for i in range(1, n):
        levels[i] = max(levels[i], float(levels[i - 1]) - 1 / 16)
    for i in range(0, n, 2048):
        batch = data[i * block : (i + 2048) * block]
        curve = levels[i : i + 2049]
        gains = np.interp(np.arange(len(batch)), np.arange(len(curve)) * block, curve)
        batch *= gains[:, None]


def process(data, rate, clip):
    """Process a mono or stereo float array. Caller handles clip gain and safety ramps."""
    validate_processing(clip)
    p = clip.get("processing", {})
    if not p:
        return data

    import numpy as np

    require(
        data.ndim == 2 and data.shape[1] in (1, 2) and 8000 <= rate <= 48000 and 0 < len(data) <= 240 * rate,
        "Unsupported clip format.",
    )
    data = data.astype("f", copy=True)
    highpass = p.get("highpass_hz", 0)
    hum = p.get("hum_hz", 0)
    if highpass or hum:
        from scipy.signal import butter, iirnotch, sosfilt

        sections = []
        if highpass:
            sections.extend(butter(2, highpass, btype="highpass", fs=rate, output="sos"))
        if hum:
            for harmonic in (1, 2, 3):
                b, a = iirnotch(hum * harmonic, 30, fs=rate)
                sections.append(np.concatenate((b, a)))
        data = sosfilt(np.asarray(sections), data, axis=0).astype("f")
    gate = p.get("gate_db", -80)
    if gate > -80:
        _gate(data, rate, gate)
    cents = p.get("pitch_cents", 0)
    if cents:
        data = _shift(data, rate, cents)
    # Fades remain anchored to the edges after a timeline split or trim.
    for name, samples in (("fade_in_ms", data), ("fade_out_ms", data[::-1])):
        count = min(len(data), round(p.get(name, 0) * rate / 1000))
        if count:
            samples[:count] *= np.linspace(0, 1, count, dtype="f")[:, None]
    require(np.isfinite(data).all(), "Audio processing failed.", 503)
    return data
