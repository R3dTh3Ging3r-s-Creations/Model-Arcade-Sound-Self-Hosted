"""Local sampled playback, MIDI interchange and stereo print for Composer."""

import json
import math
import os
import struct
import subprocess
import threading
import time
import wave
from collections import OrderedDict
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from . import composer_performance as performance
from .composer import PPQ, ScoreError, require, ticks
from .composer import program as program_for
from .composer_catalog import DRUM_KITS, SURGE
from .composer_clock import Clock
from .composer_offers import OFFERS
from .composer_sfz import PATCHES
from .library import Library
from .media_guard import hold_media

RATE = 44100
TAIL = 2
_slot = threading.BoundedSemaphore(1)
_cache = OrderedDict()
_CACHE_BYTES = 192 * 1024**2


def _variable(value):
    encoded = [value & 127]
    while value > 127:
        value >>= 7
        encoded.append((value & 127) | 128)
    return bytes(reversed(encoded))


def _chunk(events, end):
    raw = bytearray()
    last = 0
    for at, order, message in sorted(events):
        raw.extend(_variable(at - last))
        raw.extend(message)
        last = at
    raw.extend(_variable(max(0, end - last)) + b"\xff\x2f\0")
    return b"MTrk" + struct.pack(">I", len(raw)) + raw


def _timing(score):
    tempo = round(60_000_000 / score["bpm"])
    return [
        (0, 0, b"\xff\x51\x03" + tempo.to_bytes(3, "big")),
        (0, 0, bytes([255, 88, 4, score["beats"], score["unit"].bit_length() - 1, 24, 8])),
    ]


def _events(part, index, end, *, export=False):

    patch = performance.patch_for(part["instrument"], part["articulation"]) if export else part["instrument"]
    entry = program_for(patch, export=export)
    require(
        entry,
        "Install the saved instrument before rendering.",
        503,
    )
    program = entry[1]
    if part["articulation"] == "pizzicato":
        program = 45
    channel = 9 if program is None else index % 15 + int(index % 15 >= 9)
    name = part["name"].encode()
    events = [
        (0, 1, b"\xff\x03" + _variable(len(name)) + name),
        (0, 2, bytes([255, 33, 1, index // 15])),
    ]
    if export or part["instrument"] not in SURGE:
        # Forward pitch events to Surge without loading a GM preset.
        events.append((0, 3, bytes([192 + channel, DRUM_KITS.get(part["instrument"], program or 0)])))
    if (
        not export
        and part["instrument"] == "bigcat_cello"
        and (part["articulation"] == "staccato" or part.get("short_bow"))
    ):
        events.append((0, 4, bytes([176 + channel, 107, 75])))
    if not export and part.get("native_legato"):
        # Bigcat's solo sustain uses separate first/legato triggers. A short
        # release and a small interval glide leave room for the next bow.
        for cc, value in ((107, 20), (104, 15), (109, 10)):
            events.append((0, 4, bytes([176 + channel, cc, value])))
    if not export and part.get("marcato_bow"):
        # Bigcat's polyphonic marcato combines a recorded short bow with
        # a long sustain. Keep the attack below the level of the main bow.
        for cc, value in ((107, 30), (110, 48)):
            events.append((0, 4, bytes([176 + channel, cc, value])))
    if export:
        events.extend(
            [
                (0, 4, bytes([176 + channel, 10, round((part["pan"] + 100) * 127 / 200)])),
                (0, 4, bytes([176 + channel, 7, min(127, round(100 * 10 ** (part["gain_db"] / 20)))])),
            ]
        )
        for lane, controller in (("expression", 11), ("modulation", 1)):
            for point in part.get(lane, []):
                events.append((point["tick"], 4, bytes([176 + channel, controller, point["value"]])))
        for point in part.get("pitch_bend", []):
            value = performance.wheel(point["value"])
            events.append((point["tick"], 4, bytes([224 + channel, value & 127, value >> 7])))
    # Reattack the same pitch without leaving a previous note-off after the new onset.
    following = {}
    for note in sorted(part["notes"], key=lambda n: n["start"], reverse=True):
        pitch, start = note["pitch"], note["start"]
        length, velocity = performance.played(note, note.get("articulation", part["articulation"]))
        stop = min(end, start + length, following.get(pitch, end))
        if stop <= start:
            continue
        following[pitch] = start
        events.append((start, 6, bytes([144 + channel, pitch, velocity])))
        events.append((stop, 5, bytes([128 + channel, pitch, 0])))
    if not export or not part.get("pitch_bend"):
        events.append((end, 7, bytes([224 + channel, 0, 64])))
    return events


def midi(score):
    end = ticks(score)
    from .composer_midi import timing_events

    chunks = [_chunk(timing_events(score), end)]
    for index, track in enumerate(score["tracks"]):
        if track["instrument"] != "audio":
            chunks.append(_chunk(_events(track, index, end, export=True), end))
    require(len(chunks) > 1, "Choose a MIDI instrument for export.")
    return b"MThd" + struct.pack(">IHHH", 6, 1, len(chunks), PPQ) + b"".join(chunks)


def _synth(score, part, frames, *, monitor=False, clock=None):
    import numpy as np

    end = round(clock.tick(frames / RATE)) if clock else round(frames / RATE * score["bpm"] * PPQ / 60)
    events = _events(part, 0, end)
    if part.get("pitch_bend") or part.get("modulation"):
        channel = 9 if program_for(part["instrument"])[1] is None else 0
        events.extend(performance.pitch_events(part, channel, end, score["bpm"], clock))
    if monitor:
        # Cut the previous sample release before playing the next monitor root.
        channel = 9 if part["instrument"] not in OFFERS and program_for(part["instrument"])[1] is None else 0
        events.extend(
            (note["start"] - 12, 0, bytes([176 + channel, 120, 0])) for note in part["notes"] if note["start"]
        )
    # A constant microsecond grid keeps every engine in sync, including engines
    # that ignore MIDI tempo changes. The editable export retains musical ticks.
    if clock:
        division = 10000
        events = [(round(clock.seconds(t) * division), order, msg) for t, order, msg in events]
        end = math.ceil(frames * division / RATE) + 1
        events += _timing(dict(bpm=60, beats=4, unit=4))
    else:
        division = PPQ
        events += _timing(score)
    data = b"MThd" + struct.pack(">IHHH", 6, 0, 1, division) + _chunk(events, end)
    synth = Path(os.environ.get("SOUND_COMPOSER_FLUID", "/usr/bin/fluidsynth"))
    bank_file = Path(os.environ.get("SOUND_COMPOSER_BANK", "/usr/share/sounds/sf2/FluidR3_GM.sf2"))
    instrument = part["instrument"]
    key = (instrument, sha256(data).digest(), frames, str(bank_file), str(synth))
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key].copy()
    if instrument in PATCHES or instrument in OFFERS:
        from .composer_sfz import render as sfz_render

        try:
            out = sfz_render(instrument, data, frames, notes=part["notes"])
            # The pinned sfizz writer encodes digital silence as -1 on both
            # channels. Do not accumulate it across orchestral desks. Keep
            # pre-conductor scores byte-compatible with their saved prints.
            if instrument not in SURGE and (clock or frames > 246 * RATE):
                for start in range(0, frames, 65536):
                    block = out[start : start + 65536]
                    silent = (block[:, 0] == -1 / 32768) & (block[:, 1] == -1 / 32768)
                    block[silent] = 0
        except RuntimeError:
            raise ScoreError("SFZ instrument unavailable.", 503) from None
    else:
        require(
            synth.is_absolute() and synth.is_file() and bank_file.is_absolute() and bank_file.is_file(),
            "Install FluidSynth and a General MIDI SoundFont to play this part.",
            503,
        )
        with TemporaryDirectory(prefix="sound-score-") as directory:
            mid, raw = Path(directory) / "part.mid", Path(directory) / "part.raw"
            mid.write_bytes(data)
            env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "OMP_NUM_THREADS": "1", "HOME": directory}
            if os.environ.get("SOUND_COMPOSER_LIB"):
                env["LD_LIBRARY_PATH"] = os.environ["SOUND_COMPOSER_LIB"]
            try:
                subprocess.run(
                    [
                        synth,
                        "-niq",
                        "-R",
                        "0",
                        "-C",
                        "0",
                        "-r",
                        str(RATE),
                        "-g",
                        "0.65",
                        "-T",
                        "raw",
                        "-O",
                        "float",
                        "-F",
                        raw,
                        bank_file,
                        mid,
                    ],
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=20,
                    check=True,
                )
            except subprocess.SubprocessError:
                raise ScoreError("FluidSynth could not play this part.", 503) from None
            require(raw.stat().st_size >= frames * 8, "Incomplete instrument audio.", 503)
            out = np.fromfile(raw, "<f4", frames * 2).reshape(-1, 2)
    require(out.shape == (frames, 2) and np.isfinite(out).all(), "Invalid instrument audio.", 503)
    # Dry instruments only. Never cache a member's voice or library audio.
    while _cache and sum(item.nbytes for item in _cache.values()) + out.nbytes > _CACHE_BYTES:
        _cache.popitem(last=False)
    _cache[key] = out.copy()
    return out


def _wav(signal, rate=RATE):
    import numpy as np

    require(np.isfinite(signal).all(), "Nonfinite mix.")
    buf = BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((signal.shape[1], 2, rate, 0, "NONE", ""))
        wav.writeframes(np.rint(np.clip(signal, -1, 1) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def bank(instrument, *, compact=False, samples=None):
    """One native attack per two-second slot, in request order."""
    from .composer import new_track

    entry = program_for(instrument)
    require(entry, "Install the instrument before playing.", 409)
    if samples is None:
        # Preserve the single-layer strip for existing MIDI and MCP clients.
        pitches = range(35, 82) if entry[1] is None else range(24, 97, 4)
        samples = [dict(pitch=p, velocity=96) for p in pitches]
    track = new_track("monitor", instrument, instrument)
    track["notes"] = [
        dict(pitch=s["pitch"], start=i * PPQ * 4, length=PPQ * 3, velocity=s["velocity"])
        for i, s in enumerate(samples)
    ]
    require(_slot.acquire(timeout=5), "Another render is in progress.", 429)
    try:
        audio = _synth(dict(bpm=120, beats=4, unit=4), track, len(samples) * RATE * 2, monitor=True)
        if compact:
            from scipy.signal import resample_poly

            return _wav(resample_poly(audio.mean(axis=1, keepdims=True), 1, 2, axis=0), RATE // 2)
        return _wav(audio)
    finally:
        _slot.release()


def source_audio(store, owner, take_id):
    with hold_media(store.master_root):
        source = Library(store.path).export_source(owner, take_id)
        require(source, "Library audio unavailable.", 404)
        return source[0]


def _clip(library, owner, clip):
    import numpy as np
    from scipy.signal import resample_poly

    source = library.export_source(owner, clip["take_id"])
    require(source, "Library audio unavailable.", 404)
    with wave.open(BytesIO(source[0]), "rb") as wav:
        channels, rate = wav.getnchannels(), wav.getframerate()
        require(
            channels in (1, 2) and wav.getsampwidth() == 2 and 8000 <= rate <= 48000,
            "Expected a Studio playback WAV.",
        )
        start = round(clip["offset_ms"] * rate / 1000)
        length = round((clip["offset_ms"] + clip["duration_ms"]) * rate / 1000) - start
        require(start + length <= wav.getnframes(), "Clip exceeds the retained audio.")
        wav.setpos(start)
        data = np.frombuffer(wav.readframes(length), "<i2").reshape((-1, channels)).astype("f") / 32768
    if rate != RATE:
        factor = math.gcd(RATE, rate)
        data = resample_poly(data, RATE // factor, rate // factor, axis=0)
    if clip.get("processing"):
        from .composer_processing import process

        data = process(data, RATE, clip)
    fade = min(len(data) // 2, round(RATE * 0.004))
    if fade:
        ramp = np.linspace(0, 1, fade)[:, None]
        data[:fade] *= ramp
        data[-fade:] *= ramp[::-1]
    return data * 10 ** (clip["gain_db"] / 20)


def preview_clip(store, owner, clip):
    import numpy as np

    require(_slot.acquire(timeout=5), "Another render is in progress.", 429)
    try:
        with hold_media(store.master_root):
            data = _clip(Library(store.path), owner, clip)
        if data.shape[1] == 1:
            data = np.repeat(data, 2, axis=1)
        return _wav(data)
    finally:
        _slot.release()


class _Passage:
    """Local sampler ticks with the original conductor's tempo integral."""

    def __init__(self, score, start, end):
        self.source = Clock(score)
        self.end = end
        # Let releases and room tails ring through the cut. Include all
        # four taps of a dotted-eighth delay, even at slow tempi.
        delayed = any(t["delay"] for t in (*score["tracks"], *score.get("buses", [])))
        lead = max(3, 1 + 180 / score["bpm"]) if delayed else 3
        begin = self.source.seconds(start)
        self.origin = math.floor(self.source.tick(max(0, begin - lead)))
        self.offset = round(self.source.seconds(self.origin) * RATE)
        self.time = self.offset / RATE
        self.first = round(begin * RATE) - self.offset
        self.frames = round(self.source.seconds(end) * RATE) - self.offset

    def seconds(self, tick):
        return self.source.seconds(tick + self.origin) - self.time

    def tick(self, seconds):
        return self.source.tick(seconds + self.time) - self.origin

    def ticks_for_audio(self, seconds):
        return self.source.ticks_for_audio(seconds + self.time) - self.origin

    def voice(self, part):
        # Resolve gestures and reattacks *before* trimming. Notes held since
        # before the preroll have to restart at local sampler time zero.
        notes = []
        for note in part["notes"]:
            end = note["start"] + note["length"]
            if end > self.origin:
                start = max(note["start"], self.origin)
                notes.append(dict(note, start=start - self.origin, length=end - start))
        if not notes:
            return None
        voice = dict(part, notes=notes)
        for lane in ("pitch_bend", "modulation"):
            points = part.get(lane)
            if points:
                # Preserve endpoint values without emitting out-of-range MIDI.
                lo, hi = performance.interpolate([self.origin, self.end], points, 0)
                voice[lane] = [
                    dict(tick=0, value=lo),
                    *(
                        dict(p, tick=p["tick"] - self.origin)
                        for p in points if self.origin < p["tick"] < self.end
                    ),
                    dict(tick=self.end - self.origin, value=hi),
                ]
        return voice


def _effects(signal, track, samples_per_tick, clock=None):
    import numpy as np

    if any(track[key] for key in ("low_db", "mid_db", "high_db")):
        from scipy.signal import butter, sosfilt

        low = sosfilt(butter(2, 180, fs=RATE, output="sos").astype("f"), signal, axis=0)
        high = sosfilt(butter(2, 5000, fs=RATE, btype="highpass", output="sos").astype("f"), signal, axis=0)
        mid = signal - low - high
        signal[:] = (
            low * 10 ** (track["low_db"] / 20)
            + mid * 10 ** (track["mid_db"] / 20)
            + high * 10 ** (track["high_db"] / 20)
        )
    direct = signal.copy() if track.get("wet_only") else None
    if track["delay"]:
        step = round(PPQ * 0.75 * samples_per_tick)
        dry = signal.copy()
        for n in range(1, 5):
            at = n * step
            signal[at:] += dry[:-at] * ((0.53**n) * track["delay"] / 100)
    if track["reverb"]:
        from scipy.signal import oaconvolve

        # Short, decorrelated stereo room with exponential decay.
        noise = np.random.default_rng(1701).standard_normal((RATE, 2)).astype("f")
        noise *= np.exp(-np.arange(RATE)[:, None] * 7 / RATE)
        noise[:560] = 0
        noise /= np.sqrt((noise**2).sum(axis=0))
        signal += oaconvolve(signal, noise, axes=0)[: len(signal)] * (track["reverb"] * 0.008)
    if direct is not None:
        signal -= direct
    points = track.get("automation", [])
    if points:
        offset = clock.origin if isinstance(clock, _Passage) else 0
        xp = [p["tick"] - offset for p in points] if clock else [p["tick"] * samples_per_tick for p in points]
        yp = [p["db"] for p in points]
        for start in range(0, len(signal), RATE):
            block = signal[start : start + RATE]
            pos = np.arange(start, start + len(block))
            db = np.interp(clock.ticks_for_audio(pos / RATE) if clock else pos, xp, yp)
            block *= 10 ** (db[:, None] / 20)
    pan = track["pan"] / 100
    if pan or track["gain_db"]:
        signal *= np.array([min(1, 1 - pan), min(1, 1 + pan)]) * 10 ** (track["gain_db"] / 20)


def _perform(score, track, frames, step, deadline, clock):
    # One dry print per sampled color. Apply performance controls and the track mix once.
    signal = None
    window = clock if isinstance(clock, _Passage) else None
    end = window.end if window else round(clock.tick(frames / RATE) if clock else frames / step)
    for part in performance.voices(track, end):
        if window:
            part = window.voice(part)
            if part is None:
                continue
        require(time.monotonic() < deadline, "Render took too long. Export fewer parts.", 503)
        if signal is None:
            signal = _synth(score, part, frames, clock=clock)
        else:
            # sfizz writes digital silence as -1 LSB. Do not add another patch's
            # silent pre-roll to notes that precede its first attack.
            tick = part["notes"][0]["start"]
            offset = round(clock.seconds(tick) * RATE if clock else tick * step)
            layer = _synth(score, part, frames, clock=clock)
            signal[offset:] += layer[offset:]
            del layer
    if signal is None:
        return None
    expression = track.get("expression")
    if window and expression:
        expression = [dict(p, tick=p["tick"] - window.origin) for p in expression]
    performance.apply_expression(signal, expression, step, clock, RATE)
    return signal


def render(store, owner, score, *, stem=False, bus_id=None, window=None):
    import numpy as np

    step = RATE * 60 / (score["bpm"] * PPQ)
    # Keep stems aligned even when the delay lasts over two seconds.
    if window:
        clock = _Passage(score, *window)
        frames = clock.frames
    else:
        clock = Clock(score) if score.get("conductor") else None
        frames = round(clock.duration * RATE if clock else step * ticks(score)) + round(
            RATE * max(TAIL, 180 / score["bpm"])
        )
    solo = any(t["solo"] for t in score["tracks"])
    buses = {b["id"]: b for b in score.get("buses", [])}
    bus_solo = any(b["solo"] for b in buses.values())

    def routed(key):
        if bus_id:
            return key == bus_id
        if key == "master":
            return not bus_solo
        b = buses[key]
        return not b["mute"] and (not bus_solo or b["solo"])

    groups = {}
    require(_slot.acquire(timeout=5), "Composer is rendering another part. Try again shortly.", 429)
    try:
        # A cold five-minute orchestral print can spend over four minutes
        # on its individual voices. Reserve another minute for the master
        # and transfer within the client timeout. Keep short previews bounded.
        deadline = time.monotonic() + (360 if frames > RATE * 240 else 60)
        result = np.zeros((frames, 2), dtype="f")
        library = None
        for track in score["tracks"]:
            if not stem and (track["mute"] or (solo and not track["solo"])):
                continue
            destinations = (
                [("master", 100)]
                if stem
                else [(track.get("output", "master"), 100)]
                + [(s["bus_id"], s["level"]) for s in track.get("sends", [])]
            )
            routes = [(key, level) for key, level in destinations if level and (stem or routed(key))]
            if not routes:
                continue
            require(time.monotonic() < deadline, "Render took too long. Export fewer parts.", 503)
            signal = (
                _perform(score, track, frames, step, deadline, clock)
                if track["notes"]
                else None
            )
            for clip in track["clips"]:
                if window:
                    start = round(clock.source.seconds(clip["start"]) * RATE) - clock.offset
                    if start >= frames or start + math.ceil(clip["duration_ms"] * RATE / 1000) + 2 <= 0:
                        continue
                else:
                    start = round(clock.seconds(clip["start"]) * RATE if clock else clip["start"] * step)
                library = library or Library(store.path)
                with hold_media(store.master_root):
                    data = _clip(library, owner, clip)
                if signal is None:
                    signal = np.zeros_like(result)
                # Preserve clip processing, fades and the resampling phase.
                lo, hi = max(0, start), min(frames, start + len(data))
                if hi > lo:
                    signal[lo:hi] += data[lo - start : hi - start]
            if signal is None:
                continue
            _effects(signal, track, step, clock)
            for key, level in routes:
                if key == "master":
                    result += signal
                else:
                    if key not in groups:
                        groups[key] = np.zeros_like(result)
                    groups[key] += signal * (level / 100)
            del signal
        for key in buses:
            if key in groups:
                channel = groups.pop(key)
                _effects(channel, buses[key], step, clock)
                result += channel
                del channel
        if not window:
            # Stop sustained releases cleanly, including on long samples.
            result[-2205:] *= np.linspace(1, 0, 2205)[:, None]
        peak = float(np.max(np.abs(result[clock.first:] if window else result)))
        if stem or bus_id:
            require(peak <= 1, "Stem overload. Lower the track gain.")
        elif score.get("mastering", {}).get("enabled"):
            from .composer_master import master

            result = master(result, score, RATE)
        elif peak:
            result *= min(10 ** (score["master_db"] / 20), 10 ** (score["ceiling_db"] / 20) / peak)
        if window:
            # Let the optional master hear the preroll. Only the requested
            # frames leave the renderer, with a short fade to avoid clicks.
            result = result[clock.first:].copy()
            size = min(round(RATE * 0.003), len(result) // 4)
            ramp = np.linspace(0, 1, size)[:, None]
            result[:size] *= ramp
            result[-size:] *= ramp[::-1]
        return _wav(result)
    finally:
        _slot.release()


def transcribe(store, owner, take_id, bpm):
    executable = Path(os.environ.get("SOUND_COMPOSER_PITCH_PYTHON", ""))
    require(executable.is_absolute() and executable.is_file(), "Basic Pitch unavailable.", 503)
    require(_slot.acquire(timeout=5), "Another render is in progress.", 429)
    try:
        with hold_media(store.master_root):
            source = Library(store.path).export_source(owner, take_id)
            require(source, "Library audio unavailable.", 404)
        worker = Path(__file__).resolve().parents[1] / "scripts" / "composer" / "transcribe.py"
        try:
            result = subprocess.run(
                [executable, "-IB", worker, str(bpm)],
                input=source[0],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=65,
                check=True,
            )
            notes = json.loads(result.stdout)
            require(isinstance(notes, list) and len(notes) <= 8192, "Invalid transcription.", 422)
            return {"notes": notes}
        except (subprocess.SubprocessError, json.JSONDecodeError):
            raise ScoreError("Could not transcribe this take.", 422) from None
    finally:
        _slot.release()


def levels(raw):
    """Sample peak and RMS of the actual stereo PCM16 export, after mastering."""
    import numpy as np

    with wave.open(BytesIO(raw), "rb") as wav:
        frames, rate = wav.getnframes(), wav.getframerate()
        peak = power = 0
        while data := wav.readframes(rate):
            values = np.frombuffer(data, "<i2").astype("f") / 32768
            peak = max(peak, float(np.max(np.abs(values))))
            power += float(np.sum(values * values, dtype="float64"))
    headers = dict(X_Audio_Frames=str(frames), X_Audio_Sample_Rate=str(rate))
    if peak:
        headers.update(
            X_Audio_Peak_dBFS=f"{20 * math.log10(peak):.2f}",
            X_Audio_RMS_dBFS=f"{10 * math.log10(power / (frames * 2)):.2f}",
        )
    return headers
