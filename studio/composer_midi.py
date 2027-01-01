"""Bounded Standard MIDI note import. Exported scores remain the mix authority."""

import struct

from .composer import PPQ, PROGRAMS, ScoreError, require
from .composer_catalog import DRUM_KITS
from .composer_clock import MAX_SECONDS, Clock, validate_maps
from .composer_sfz import PATCHES

# Zero-based GM programs. Prefer an exact core voice over optional SFZ patches.
_FAMILIES = (
    "piano",
    "marimba",
    "organ",
    "guitar",
    "electric_bass",
    "strings",
    "strings",
    "trumpet",
    "sax",
    "flute",
    "lead",
    "pad",
    "pad",
    "nylon",
    "timpani",
)
_VOICES = {p: key for key, (_, p) in PROGRAMS.items() if p is not None and key not in PATCHES}


class _Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def read(self, count):
        end = self.pos + count
        require(end <= len(self.data), "Truncated MIDI file.")
        value = self.data[self.pos : end]
        self.pos = end
        return value

    def integer(self, count):
        return int.from_bytes(self.read(count), "big")

    def variable(self):
        value = 0
        for _ in range(4):
            byte = self.integer(1)
            value = (value << 7) | (byte & 127)
            if byte < 128:
                return value
        raise ScoreError("Invalid MIDI variable-length value.")

    @property
    def done(self):
        return self.pos == len(self.data)


def _instrument(channel, program):
    if channel == 9:
        kits = {0: "drums", **{v: k for k, v in DRUM_KITS.items()}}
        require(program in kits, "Choose a supported GM drum kit.")
        return kits[program]
    require(program < 120, "GM sound effects cannot be imported as instrument parts.")
    return _VOICES.get(program, _FAMILIES[program // 8])


# Non-commercial sequencer metadata preserves the continuous curve. Standard
# tempo events convey the same elapsed time to ordinary MIDI players.
_RAMP = b"\x7dMASR1"


def _tempos(tick, stop, bpm, target):
    from math import log1p

    slope = (target - bpm) / (stop - tick)
    for t in range(tick, stop, 60):
        n = min(60, stop - t)
        v = bpm + slope * (t - tick)
        yield t, round(60_000_000 * (log1p(n * slope / v) / (n * slope) if slope else 1 / v))


def timing_events(score):
    clock = Clock(score)
    for i, p in enumerate(clock.points):
        t = clock.starts[i]
        yield t, 0, bytes([255, 88, 4, p["beats"], p["unit"].bit_length() - 1, 24, 8])
        if i + 1 < len(clock.points) and clock.points[i + 1]["ramp"]:
            stop = clock.starts[i + 1]
            target = clock.points[i + 1]["bpm"]
            data = _RAMP + struct.pack(">IBB", stop, p["bpm"], target)
            yield t, 0, bytes([255, 127, len(data)]) + data
            samples = _tempos(t, stop, p["bpm"], target)
        else:
            samples = [(t, round(60_000_000 / p["bpm"]))]
        for tick, microseconds in samples:
            yield tick, 0, b"\xff\x51\x03" + microseconds.to_bytes(3, "big")
    for p in score.get("sections", []):
        data = p["name"].encode()
        n = len(data)
        size = bytes([n]) if n < 128 else bytes([128 + (n >> 7), n & 127])
        yield clock.bar_start(p["bar"]), 1, b"\xff\x06" + size + data
    for p in score.get("keys", []):
        minor = int(p["mode"] == "minor")
        sharps = ((p["tonic"] + 3 * minor) * 7 + 5) % 12 - 5
        yield clock.bar_start(p["bar"]), 1, bytes([255, 89, 2, sharps % 256, minor])


def _metadata(kind, payload, tick, timing):
    def add(name, value):
        entries = timing.setdefault(name, {})
        require(tick not in entries or entries[tick] == value, "Conflicting MIDI events.")
        entries[tick] = value

    if kind == 0x51:
        require(len(payload) == 3, "Invalid MIDI tempo.")
        tempo = int.from_bytes(payload, "big")
        require(250000 <= tempo <= 2000000, "Use 30–240 BPM.")
        add("tempos", tempo)
    elif kind == 0x58:
        require(
            len(payload) == 4 and 1 <= payload[0] <= 12 and 1 <= payload[1] <= 4 and payload[3] == 8,
            "Unsupported MIDI meter.",
        )
        add("meters", (payload[0], 1 << payload[1]))
    elif kind == 0x7F and payload.startswith(_RAMP):
        require(len(payload) == len(_RAMP) + 6, "Invalid MIDI ramp.")
        add("ramps", struct.unpack(">IBB", payload[len(_RAMP) :]))
    elif kind == 6:
        label = "".join(c for c in payload.decode("utf8", "replace") if c.isprintable()).strip()[:80]
        if label:
            add("markers", label)
    elif kind == 0x59:
        require(
            len(payload) == 2 and payload[1] < 2 and (payload[0] <= 7 or payload[0] >= 249),
            "Invalid MIDI key.",
        )
        sf = int.from_bytes(payload[:1], "big", signed=True)
        add("keys", dict(tonic=(7 * sf - 3 * payload[1]) % 12, mode="minor" if payload[1] else "major"))
    elif kind in (0x20, 0x21):
        require(tick == 0 and len(payload) == 1, "Unsupported MIDI routing change.")
    elif kind not in range(10) and kind != 0x59:
        raise ScoreError("Unsupported MIDI metadata.")


def _track(reader, division, timing, tracks):
    def scale(tick):
        return (tick * PPQ + division // 2) // division

    tick = 0
    running = None
    name = ""
    programs, active, parts, controllers = {}, {}, {}, {}

    def control(key, value):
        lane = controllers.setdefault(channel, {}).setdefault(key, [])
        at = scale(tick)
        if lane and lane[-1]["tick"] == at:
            lane[-1]["value"] = value
        else:
            require(len(lane) < 1024, "Use up to 1024 MIDI points per controller per part.")
            lane.append(dict(tick=at, value=value))

    while not reader.done:
        tick += reader.variable()
        timing["events"] += 1
        require(timing["events"] <= 65536, "Too many MIDI events.")
        status = reader.integer(1)
        if status < 128:
            require(running is not None, "Missing MIDI status.")
            reader.pos -= 1
            status = running
        if status == 0xFF:
            running = None
            kind = reader.integer(1)
            payload = reader.read(reader.variable())
            if kind == 0x2F:
                require(not payload and reader.done and not active, "Invalid track end or missing note-off.")
                for channel, part in parts.items():
                    if name:
                        part["name"] = name if len(parts) == 1 else f"{name[:76]} {channel + 1}"
                    part["notes"].sort(key=lambda n: (n["start"], n["pitch"]))
                    for lane, points in controllers.get(channel, {}).items():
                        # Older exports end each track with a neutral reset.
                        if lane != "pitch_bend" or points != [dict(tick=scale(tick), value=0)]:
                            part[lane] = points
                return scale(tick)
            if kind == 3:
                try:
                    label = payload.decode("utf-8")
                except UnicodeDecodeError:
                    label = payload.decode("latin-1")
                name = "".join(c for c in label if c.isprintable()).strip()[:80]
            else:
                _metadata(kind, payload, scale(tick), timing)
            continue

        require(status < 0xF0, "System and SysEx messages are not supported.")
        running = status
        channel, kind = status & 15, status >> 4
        data = reader.read(1 if kind in (0xC, 0xD) else 2)
        require(max(data) < 128, "Invalid MIDI data byte.")
        if kind == 0xC:
            require(
                channel not in parts or data[0] == programs.get(channel, 0),
                "Program changes within a part are not supported.",
            )
            programs[channel] = data[0]
        elif kind == 0xE:
            control("pitch_bend", round(((data[1] << 7) + data[0] - 8192) * 200 / 8192))
        elif kind == 0xB and data[0] in (1, 11):
            control("expression" if data[0] == 11 else "modulation", data[1])
        elif kind == 0xB:
            require(
                tick == 0 and (data[0] in (7, 10) or (data[0] in (0, 32) and data[1] == 0)),
                "Use expression, modulation or pitch bend. Other controller events are unsupported.",
            )
        elif kind in (8, 9):
            pitch, velocity = data
            key = channel, pitch
            if kind == 9 and velocity:
                require(key not in active, "Overlapping notes on one pitch are ambiguous.")
                timing["notes"] += 1
                require(timing["notes"] <= 8192, "Up to 8192 MIDI notes.")
                if channel not in parts:
                    require(len(tracks) < 64, "Up to 64 MIDI parts.")
                    voice = _instrument(channel, programs.get(channel, 0))
                    part = dict(
                        id=f"midi_{len(tracks) + 1}", name=PROGRAMS[voice][0], instrument=voice, notes=[]
                    )
                    tracks.append(part)
                    parts[channel] = part
                active[key] = (scale(tick), velocity)
            else:
                require(key in active, "MIDI note-off without a matching note-on.")
                start, velocity = active.pop(key)
                length = scale(tick) - start
                require(length > 0, "Note shorter than a Composer tick.")
                parts[channel]["notes"].append(
                    dict(start=start, length=length, pitch=pitch, velocity=velocity)
                )
        else:
            raise ScoreError("Aftertouch cannot be imported.")
    raise ScoreError("MIDI track has no end marker.")


def parse_midi(data: bytes) -> dict:
    """Import one bar-aligned type 0 or 1 note sequence, split by track and channel.

    Round positions to 480 PPQ and tempo to whole BPM. GM patches use the closest
    available core voice. Initial mix controllers and release velocities are
    intentionally outside the note import contract.
    """
    require(type(data) is bytes and 26 <= len(data) <= 375000, "Expected MIDI up to 375000 bytes.")
    reader = _Reader(data)
    require(reader.read(8) == b"MThd\0\0\0\x06", "Expected a Standard MIDI file.")
    fmt, count, division = (reader.integer(2) for _ in range(3))
    require(
        (fmt == 0 and count == 1) or (fmt == 1 and 1 <= count <= 65),
        "Use type 0 or 1 MIDI with at most 65 source tracks.",
    )
    require(0 < division < 32768, "Use ticks per quarter instead of SMPTE timing.")
    timing = {"notes": 0, "events": 0}
    tracks, end = [], 0
    for _ in range(count):
        require(reader.read(4) == b"MTrk", "Expected a MIDI track.")
        track = _Reader(reader.read(reader.integer(4)))
        end = max(end, _track(track, division, timing, tracks))
    require(reader.done and tracks, "Expected MIDI notes and no trailing data.")
    return dict(_read_clock(timing, end), tracks=tracks)


def _read_clock(timing, end):
    tempos = timing.get("tempos", {})
    meters = timing.get("meters", {})
    ramps = {}
    targets = set()
    prior = -1
    require(len(timing.get("ramps", {})) <= 128, "Too many ramps.")
    for t, (stop, bpm, target) in sorted(timing.get("ramps", {}).items()):
        require(
            prior <= t < stop < end
            and stop <= 512 * 12 * PPQ * 2
            and 30 <= bpm <= 240
            and 30 <= target <= 240,
            "Invalid MIDI ramp.",
        )
        for at, value in _tempos(t, stop, bpm, target):
            require(tempos.pop(at, None) == value, "Ramp and tempo events disagree.")
        ramps[t] = bpm
        targets.add(stop)
        prior = stop
    speeds = {t: round(60_000_000 / us) for t, us in tempos.items()}
    speeds.update(ramps)
    for t, (_, _, target) in timing.get("ramps", {}).items():
        require(speeds.get(timing["ramps"][t][0]) == target, "Missing ramp destination.")
    bpm = speeds.get(0, 120)
    beats, unit = meters.get(0, (4, 4))
    score = dict(bpm=bpm, beats=beats, unit=unit)
    changes = set(speeds) | set(meters)
    at = 0
    bars = 0
    while at < end:
        bars += 1
        require(bars <= 512, "Keep MIDI within 512 bars.")
        if at in changes:
            changes.remove(at)
            bpm = speeds.get(at, bpm)
            beats, unit = meters.get(at, (beats, unit))
            if bars > 1:
                score.setdefault("conductor", []).append(
                    dict(bar=bars, bpm=bpm, beats=beats, unit=unit, ramp=at in targets)
                )
        if at in timing.get("markers", {}):
            score.setdefault("sections", []).append(dict(bar=bars, name=timing["markers"][at]))
        if at in timing.get("keys", {}):
            score.setdefault("keys", []).append(dict(bar=bars, **timing["keys"][at]))
        at += beats * PPQ * 4 // unit
    require(not changes, "Place tempo and meter changes on bar boundaries within the score.")
    require(len(score.get("keys", [])) == len(timing.get("keys", {})), "Place key changes on bar boundaries.")
    score["bars"] = bars
    validate_maps(score)
    require(Clock(score).duration <= MAX_SECONDS + 1e-9, "Keep MIDI within eight minutes.")
    return score
