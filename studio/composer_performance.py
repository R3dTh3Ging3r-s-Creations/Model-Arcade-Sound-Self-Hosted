"""Score gestures use stable IDs. Sampler paths stay server-owned."""

from collections import defaultdict
from itertools import pairwise

CONTROLLERS = {"expression": (0, 127), "pitch_bend": (-200, 200), "modulation": (0, 127)}
GESTURES = ("natural", "legato", "staccato", "tenuto", "accent", "marcato")
# Existing staccato is a shortened note. Short selects a separately played attack.
_FAMILIES = (
    dict(bowed="bigcat_cello", pizzicato="bigcat_plucked"),
    dict(fingered="fp_finger", picked="fp_picked"),
    dict(
        bowed="vsco_celli", pizzicato="vsco_celli_pizz", spiccato="vsco_celli_spic", tremolo="vsco_celli_trem"
    ),
    dict(
        bowed="vsco_violas",
        pizzicato="vsco_violas_pizz",
        spiccato="vsco_violas_spic",
        tremolo="vsco_violas_trem",
    ),
    dict(
        bowed="vsco_violins",
        pizzicato="vsco_pizzicato",
        spiccato="vsco_violins_spic",
        tremolo="vsco_violins_trem",
    ),
    dict(
        vibrato="vsco_violin_vib",
        pizzicato="vsco_violin_pizz",
        spiccato="vsco_violin_spic",
        tremolo="vsco_violin_trem",
    ),
    dict(
        bowed="vsco_bass",
        vibrato="vsco_bass_vib",
        pizzicato="vsco_bass_pizz",
        spiccato="vsco_bass_spic",
        tremolo="vsco_bass_trem",
    ),
    dict(strike="vsco_timpani", roll="vsco_timpani_roll"),
    dict(sustain="vsco_horn", short="vsco_horn_stac", muted="vsco_horn_mute"),
    dict(
        sustain="vsco_trumpet",
        short="vsco_trumpet_stac",
        vibrato="vsco_trumpet_vib",
        straight_mute="vsco_trumpet_mute",
        harmon_mute="vsco_trumpet_harmon",
    ),
    dict(
        sustain="vsco_flute", short="vsco_flute_stac", vibrato="vsco_flute_vib", expressive="vsco_flute_exp"
    ),
    *(
        dict(sustain="vsco_" + name, short="vsco_" + name + "_stac", vibrato="vsco_" + name + "_vib")
        for name in ("bassoon", "oboe", "trombone")
    ),
    *(
        dict(sustain="vsco_" + name, short="vsco_" + name + "_stac")
        for name in ("clarinet", "piccolo", "tuba")
    ),
    dict(sustain="vcsl_alto_recorder", vibrato="vcsl_alto_recorder_vib", short="vcsl_alto_recorder_stac"),
    dict(plucked="vcsl_psaltery", bowed="vcsl_psaltery_bowed", spiccato="vcsl_psaltery_spic"),
    dict(bowed="erhu_bowed", short="erhu_stac", sul_tasto="erhu_sul_tasto"),
    dict(plucked="cithara_barbarica", muted="cithara_muted", nail="cithara_nail"),
    dict(plucked="vcsl_dan_tranh", tremolo="vcsl_dan_tranh_trem", vibrato="vcsl_dan_tranh_vib"),
    dict(sustain="vcsl_blues_harp", vibrato="vcsl_blues_harp_vib"),
    dict(sustain="vcsl_tenor_sax", vibrato="vcsl_tenor_sax_vib", short="vcsl_tenor_sax_stac"),
    dict(soft="vcsl_vibes_soft", hard="vcsl_vibes_hard", bowed="vcsl_vibes_bowed"),
    dict(plucked="vcsl_harpsichord", lute="vcsl_harpsichord_lute"),
)
FAMILY = {key: group for group in _FAMILIES for key in group.values()}
for _key in ("cello", "violin", "viola", "bass", "strings"):
    FAMILY[_key] = {"pizzicato": "pizzicato"}


BIGCAT = {"bigcat_cello", "bigcat_plucked"}
_BOWED = {
    "iowa_violin",
    "iowa_cello",
    "cello",
    "violin",
    "viola",
    "bass",
    "strings",
    "bigcat_cello",
    "vsco_celli",
    "vsco_violas",
    "vsco_violins",
    "vsco_violin_vib",
    "vsco_bass",
    "vsco_bass_vib",
    "erhu_bowed",
}
_WIND = {
    "iowa_horn",
    "iowa_oboe",
    "oboe",
    "horn",
    "trumpet",
    "trombone",
    "tuba",
    "flute",
    "piccolo",
    "clarinet",
    "bassoon",
    "sax",
    "vcsl_tenor_sax",
    "vcsl_tenor_sax_vib",
    "vcsl_alto_recorder",
    "vcsl_alto_recorder_vib",
}


def phrasings(key):
    if key in _BOWED:
        return ["connect", "bow"]
    if key in _WIND or (
        key.startswith("vsco_") and key[5:].split("_")[0] in _WIND and not key.endswith("_stac")
    ):
        return ["connect", "breath"]
    return []


def _expression(part, spans, peak, clock):
    """Write editable CC11 swells. Anchor the existing curve outside each sounding span."""
    from .composer import require

    original = part.get("expression", [])
    # Blend into and out of the existing lane. In particular a one-tick
    # jump back to full volume at note-off would amplify the sample tail.
    anchors = sorted({t for first, _, end in spans for t in (first, end)})
    curve = dict(zip(anchors, map(round, interpolate(anchors, original, 127))))
    i = 0
    for p in original:
        tick = p["tick"]
        while i < len(spans) and tick >= spans[i][2]:
            i += 1
        if i == len(spans) or tick <= spans[i][0]:
            curve[tick] = p["value"]
    for first, stop, end in spans:
        onset = clock.seconds(first)
        duration = clock.seconds(stop) - onset
        fade = min(0.04, duration * 0.12)
        crest = onset + duration * 0.56
        release = min(onset + duration, clock.seconds(end) - fade)
        for at, level in (
            (onset + fade, 0.73),
            (onset + 0.26 * duration, 0.93),
            (crest, 1),
            (onset + 0.82 * duration, 0.89),
            (release, 0.55),
        ):
            tick = round(clock.tick(at))
            if first < tick < end:
                curve[tick] = round(peak * level)
    require(len(curve) <= 1024, "Expression lane full. Try a shorter phrase.", 422)
    part["expression"] = [{"tick": tick, "value": value} for tick, value in sorted(curve.items())]


def _shape_line(part, notes, body, clock):
    """Phrase one melodic line in real time, writing editable note ends into the score."""
    from .composer import require

    style = body["phrasing"]
    require(
        isinstance(style, str) and style in phrasings(part["instrument"]),
        "Choose phrasing for this instrument.",
    )
    require("pitch" not in body, "Choose all pitches to phrase a melody.")
    notes = sorted(notes, key=lambda n: n["start"])
    seconds = clock.seconds
    # A line may already have legato overlap. Never turn a chord or a held
    # pedal tone into a succession of short notes.
    require(
        all(
            seconds(a["start"] + a["length"]) - seconds(b["start"]) <= 0.10 and a["start"] < b["start"]
            for a, b in pairwise(notes)
        ),
        "Select one melody without chords or overlapping voices.",
        422,
    )
    for note in notes:
        gesture = note.get("articulation", part["articulation"])
        require(
            gesture in ("natural", "legato", "slur", "vibrato", "expressive", "sustain", "bowed"),
            "Choose a sustained articulation for this phrase.",
            422,
        )
        require(patch_for(part["instrument"], gesture), "Unsupported articulation for this instrument.")
        if part["instrument"] == "bigcat_cello":
            note["articulation"] = "slur"
        elif gesture == "legato":
            # These new overlaps are already in the note lengths.
            note["articulation"] = "natural"

    spans = []
    first = notes[0]["start"]
    for i, note in enumerate(notes):
        start = note["start"]
        stop = start + note["length"]
        nxt = notes[i + 1] if i + 1 < len(notes) else None
        edge = nxt["start"] if nxt else body["end"]
        interval = abs(note["pitch"] - nxt["pitch"]) if nxt else 0
        gap = seconds(edge) - seconds(stop)
        elapsed = seconds(edge) - seconds(first)
        new_stroke = (style == "bow" and (interval >= 7 or elapsed >= 2.6)) or (
            style == "breath" and elapsed >= 4.8
        )
        boundary = not nxt or gap > 0.18 or new_stroke
        # Leave written rests and notes held across the selection alone.
        if gap <= 0.18 and (nxt or (gap >= 0 and style != "connect")):
            if boundary:
                offset = -0.145 if style == "breath" else -0.054
            elif interval == 0:
                offset = -0.035
            elif part["instrument"] == "bigcat_cello":
                offset = 0.032
            elif style == "breath":
                offset = 0.009 if interval <= 4 else -0.016
            else:
                offset = 0.028 if interval <= 4 else 0.012
            # Short notes still speak. An overlap cannot cover the next onset.
            offset = max(offset, -0.35 * (seconds(edge) - seconds(start)))
            if offset > 0:
                offset = min(offset, 0.25 * (seconds(nxt["start"] + nxt["length"]) - seconds(edge)))
            target = round(clock.tick(seconds(edge) + offset))
            if boundary:
                target = min(stop, target)
            stop = min(body["end"], max(start + 1, target))
            note["length"] = stop - start
        if boundary:
            # Use up to 90 ms of the available rest for a smooth release.
            recovery = min(edge, round(clock.tick(seconds(stop) + 0.09)))
            spans.append((first, min(stop, edge), recovery))
            first = edge
    if "expression_peak" in body:
        _expression(part, spans, body["expression_peak"], clock)


def choices(key, installed, ranges):
    if key == "audio":
        return []
    rows = [dict(id=g, instrument=key) for g in GESTURES]
    if key == "bigcat_cello":
        rows.append({"id": "slur", "instrument": key})
        rows.append({"id": "marcato_bow", "instrument": key})
    for technique, target in FAMILY.get(key, {}).items():
        if target != key and target in ranges:
            low, high = ranges[target]
            rows.append(
                dict(id=technique, instrument=target, installed=target in installed, low=low, high=high)
            )
    return rows


def patch_for(key, gesture):
    if key == "bigcat_cello" and gesture in ("slur", "marcato_bow"):
        return key
    return key if gesture in GESTURES else FAMILY.get(key, {}).get(gesture)


def patches(track):
    key = track["instrument"]
    gestures = {track["articulation"]}
    for notes in [track["notes"], *(take["notes"] for take in track.get("takes", []))]:
        gestures.update(n["articulation"] for n in notes if "articulation" in n)
    return {key} | {patch_for(key, gesture) for gesture in gestures}


def phrase(part, body, clock):
    """Edit attacks in [start, end). Chords share a velocity at the same onset."""
    from .composer import number, require

    start, end, limit = body["start"], body["end"], clock.length
    require(number(start, 0, limit - 1) and number(end, start + 1, limit), "Check the phrase bounds.")
    require("pitch" not in body or number(body["pitch"], 0, 127), "Invalid pitch.")
    gesture = body.get("articulation")
    require("articulation" not in body or isinstance(gesture, str), "Choose an articulation.")
    ramp = "velocity_start" in body or "velocity_end" in body
    require(gesture or ramp or "phrasing" in body, "Choose a technique, phrasing or a velocity range.")
    if "expression_peak" in body:
        require(
            "phrasing" in body and number(body["expression_peak"], 1, 127),
            "Choose a phrase and a peak expression from 1 to 127.",
        )
    if ramp:
        first, last = body.get("velocity_start"), body.get("velocity_end")
        require(number(first, 1, 127) and number(last, 1, 127), "Set both velocities from 1 to 127.")
    notes = [
        n
        for n in part["notes"]
        if start <= n["start"] < end and ("pitch" not in body or body["pitch"] == n["pitch"])
    ]
    require(notes, "No notes start in this phrase.", 422)
    lo = min(n["start"] for n in notes)
    span = max(1, max(n["start"] for n in notes) - lo)
    for n in notes:
        if gesture == "inherit":
            n.pop("articulation", None)
        elif gesture is not None:
            n["articulation"] = gesture
        if ramp:
            n["velocity"] = round(first + (last - first) * (n["start"] - lo) / span)
    if "phrasing" in body:
        _shape_line(part, notes, body, clock)
        return f"{body['phrasing'].capitalize()} · {len(notes)} notes on " + part["name"]
    return f"Shaped {len(notes)} notes on " + part["name"]


def played(note, gesture):
    """Apply timing and attack to a performance copy. The piano roll stays intact."""
    length, velocity = note["length"], note["velocity"]
    if gesture == "staccato":
        length = max(1, round(length * 0.42))
    elif gesture == "legato":
        length += 35
    elif gesture == "tenuto":
        length = max(1, round(length * 0.96))
        velocity += 6
    elif gesture in ("accent", "marcato"):
        velocity += 18 if gesture == "accent" else 26
        if gesture == "marcato":
            length = max(1, round(length * 0.68))
    return length, min(127, velocity)


def voices(track, end):
    """Resolve reattacks once before separating simultaneous sampled techniques."""
    groups = defaultdict(list)
    following = {}
    for n in sorted(track["notes"], key=lambda n: n["start"], reverse=True):
        gesture = n.get("articulation", track["articulation"])
        target = patch_for(track["instrument"], gesture)
        length, velocity = played(n, gesture)
        pitch, start = n["pitch"], n["start"]
        stop = min(end, start + length, following.get(pitch, end))
        if stop > start:
            following[pitch] = start
            # The Bigcat patch uses CC107 for the short bow.
            short = target == "bigcat_cello" and gesture == "staccato"
            groups[target, short, gesture == "slur", gesture == "marcato_bow"].append(
                dict(start=start, pitch=pitch, velocity=velocity, length=stop - start)
            )
    # Print the earliest layer first to retain its original silent lead-in.
    for (instrument, short, slur, marcato), notes in sorted(
        groups.items(), key=lambda pair: pair[1][-1]["start"]
    ):
        yield dict(
            track,
            instrument=instrument,
            articulation="natural",
            notes=notes[::-1],
            short_bow=short,
            native_legato=slur,
            marcato_bow=marcato,
        )


def wheel(cents):
    return max(0, min(16383, 8192 + round(cents * 8192 / 200)))


def pitch_events(part, channel, end, bpm, clock=None):
    """Drive native bends for both samplers. Modulation adds up to 35 cents at 5.5 Hz."""
    import numpy as np

    bend, mod = part.get("pitch_bend", []), part.get("modulation", [])
    if not bend and not mod:
        return
    seconds_per_tick = 60 / (480 * bpm)
    step = max(1, round(0.01 / seconds_per_tick))
    times = np.unique(np.concatenate((np.arange(0, end, step), [p["tick"] for p in bend + mod]))).astype(int)
    if clock:
        regular = np.rint(clock.ticks_for_audio(np.arange(0, clock.seconds(end), 0.01))).astype(int)
        times = np.unique(np.concatenate((regular, [p["tick"] for p in bend + mod]))).astype(int)
    cents = interpolate(times, bend, 0)
    if mod:
        cents += (
            (35 / 127)
            * interpolate(times, mod, 0)
            * np.sin(
                2
                * np.pi
                * 5.5
                * (np.array([clock.seconds(int(t)) for t in times]) if clock else seconds_per_tick * times)
            )
        )
    # Bigcat uses a 12-semitone wheel. Old projects manually compensated
    # for it, so they retain their original scale until the user opts in.
    scale = 1 / 6 if part["instrument"] in BIGCAT and part.get("pitch_mode") == "cents" else 1
    last = 8192
    for tick, value in zip(times, cents):
        current = wheel(value * scale)
        if current != last:
            yield int(tick), 4, bytes([224 + channel, current & 127, current >> 7])
            last = current


def interpolate(ticks, points, default):
    import numpy as np

    if not points:
        return np.full(len(ticks), default, dtype=float)
    return np.interp(ticks, [p["tick"] for p in points], [p["value"] for p in points])


def apply_expression(signal, points, tick_frames, clock=None, rate=44100):
    """CC11 changes the dry instrument before linked audio, FX, fader and sends."""
    import numpy as np

    if points:
        for start in range(0, len(signal), 65536):
            block = signal[start : start + 65536]
            positions = np.arange(start, start + len(block))
            positions = clock.ticks_for_audio(positions / rate) if clock else positions / tick_frames
            block *= (interpolate(positions, points, 127) / 127)[:, None]
