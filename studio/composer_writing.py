"""Musical edits shared by the browser and MCP.

These operations materialize ordinary score events. A musician can change any
generated note, mute a hit or edit an automation point without a second pattern
or playback engine. The caller owns the revision check, validation and commit.
"""

from bisect import bisect_left
from random import Random

from .composer_catalog import DRUM_KITS

_VERSION = ("project_id", "revision")
_PART = (*_VERSION, "track_id")
ACTIONS = {
    "chords": ((*_PART, "bar", "chords"), ("repeats", "replace")),
    "drums": ((*_PART, "bar", "steps", "rows"), ("repeats", "replace", "swing", "fill")),
    "humanize": ((*_PART, "first", "last", "timing", "velocity", "seed"), ()),
    "repeat_section": ((*_VERSION, "bar", "destination"), ("name",)),
}

_SCALES = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10)}
_QUALITIES = {
    "major": (0, 4, 7),
    "minor": (0, 3, 7),
    "diminished": (0, 3, 6),
    "augmented": (0, 4, 8),
    "sus2": (0, 2, 7),
    "sus4": (0, 5, 7),
    "7": (0, 4, 7, 10),
    "maj7": (0, 4, 7, 11),
    "min7": (0, 3, 7, 10),
}


def _place(track, start, end, notes, replace, affected):
    from .composer import require

    kept = [n for n in track["notes"] if not (replace and start <= n["start"] < end and affected(n))]
    require(notes or len(kept) != len(track["notes"]), "Add a hit or choose existing hits to clear.", 422)
    occupied = {(n["start"], n["pitch"]) for n in kept}
    require(
        not any((n["start"], n["pitch"]) in occupied for n in notes),
        "An attack already exists at this pitch and tick. Choose Replace or move the pattern.",
        422,
    )
    track["notes"] = kept + notes


def _voicing(chord, key):
    from .composer import fields, number, require

    fields(chord, ("degree",), ("quality", "octave", "inversion", "velocity"))
    degree, quality = chord["degree"], chord.get("quality", "diatonic")
    octave, velocity = chord.get("octave", 4), chord.get("velocity", 84)
    require(number(degree, 1, 7) and number(octave, 2, 6), "Choose degree 1–7 and octave 2–6.")
    require(number(velocity, 1, 127), "Choose a chord velocity from 1 to 127.")
    scale = _SCALES[key["mode"]]
    base = (octave + 1) * 12 + key["tonic"]

    def pitch(step):
        return base + 12 * (step // 7) + scale[step % 7]

    if quality == "diatonic":
        tones = [pitch(degree - 1 + step) for step in (0, 2, 4)]
    else:
        require(isinstance(quality, str) and quality in _QUALITIES, "Choose a chord quality.")
        tones = [pitch(degree - 1) + interval for interval in _QUALITIES[quality]]
    inversion = chord.get("inversion", 0)
    require(number(inversion, 0, len(tones) - 1), "Choose an inversion available on this chord.")
    return tones[inversion:] + [p + 12 for p in tones[:inversion]], velocity


def _chords(score, clock, track, body):
    from .composer import number, require

    require(track["instrument"] not in DRUM_KITS, "Choose a pitched instrument.")
    progression = body["chords"]
    require(isinstance(progression, list) and 1 <= len(progression) <= 32, "Write 1–32 chords.")
    first, repeats = body["bar"], body.get("repeats", 1)
    require(number(repeats, 1, 16), "Repeat the progression 1–16 times.")
    stop = first + repeats * len(progression)
    require(stop <= score["bars"] + 1, "Extend the score to fit the progression.")
    notes = []
    for bar in range(first, stop):
        key = next(
            (k for k in reversed(score.get("keys", [])) if k["bar"] <= bar), {"tonic": 0, "mode": "major"}
        )
        pitches, velocity = _voicing(progression[(bar - first) % len(progression)], key)
        start, end = clock.bar_start(bar), clock.bar_start(bar + 1)
        notes.extend(dict(start=start, pitch=p, length=end - start, velocity=velocity) for p in pitches)
    _place(track, clock.bar_start(first), clock.bar_start(stop), notes, body.get("replace"), lambda _: True)
    return f"Wrote {stop - first} chords on " + track["name"]


def _drums(score, clock, track, body):
    from .composer import fields, number, require

    require(track["instrument"] in DRUM_KITS, "Choose a drum kit.")
    first, repeats = body["bar"], body.get("repeats", 1)
    require(number(repeats, 1, 64) and first + repeats <= score["bars"] + 1, "Fit 1–64 bars in the score.")
    steps, rows = body["steps"], body["rows"]
    swing, fill = body.get("swing", 0), body.get("fill", False)
    require(number(steps, 4, 32) and number(swing, 0, 75), "Choose 4–32 steps and 0–75% swing.")
    require(
        isinstance(rows, list) and 1 <= len(rows) <= 32 and type(fill) is bool, "Check drum rows and fill."
    )
    lanes = {}
    for row in rows:
        fields(row, ("pitch", "hits"))
        pitch, hits = row["pitch"], row["hits"]
        require(number(pitch, 35, 81) and pitch not in lanes, "Use distinct drum pitches from 35 to 81.")
        require(
            isinstance(hits, list) and len(hits) == steps and all(number(v, 0, 127) for v in hits),
            "Set one hit per step on every row. Use 0 for a rest or 1–127 for velocity.",
        )
        lanes[pitch] = hits

    notes, toms = [], (50, 47, 45)
    fills = {}
    for bar in range(first, first + repeats):
        start = clock.bar_start(bar)
        length = clock.bar_start(bar + 1) - start
        for index in range(steps):
            left = start + index * length // steps
            right = start + (index + 1) * length // steps
            tick = left + (right - left) * swing // 100 if index % 2 else left
            attacks = {p: hits[index] for p, hits in lanes.items() if hits[index]}
            if fill and bar == first + repeats - 1 and index >= steps - 3:
                i = index - (steps - 3)
                fills[toms[i]] = (left, right)
                attacks[toms[i]] = max(88 + 12 * i, attacks.get(toms[i], 0))
            require(len(notes) + len(attacks) <= 8192, "Use fewer drum hits or repeats.")
            notes.extend(
                dict(start=tick, pitch=p, velocity=v, length=min(120, right - tick))
                for p, v in attacks.items()
            )

    def affected(note):
        lo, hi = fills.get(note["pitch"], (0, 0))
        return note["pitch"] in lanes or lo <= note["start"] < hi

    _place(
        track, clock.bar_start(first), clock.bar_start(first + repeats), notes, body.get("replace"), affected
    )
    return f"Wrote {len(notes)} hits over {repeats} bars on " + track["name"]


def _humanize(score, clock, track, body):
    from .composer import number, require

    first, last = body["first"], body["last"]
    timing, velocity, seed = body["timing"], body["velocity"], body["seed"]
    require(number(first, 1, score["bars"]) and number(last, first, score["bars"]), "Check the bar range.")
    require(
        number(timing, 0, 120) and number(velocity, 0, 32) and (timing or velocity),
        "Choose timing up to 120 ticks or velocity up to 32.",
    )
    require(number(seed, 0, 2**31 - 1), "Choose a non-negative 31-bit seed.")
    start, end = clock.bar_start(first), clock.bar_start(last + 1)
    groups = {}
    for note in track["notes"]:
        if start <= note["start"] < end:
            groups.setdefault(note["start"], []).append(note)
    require(groups, "No attacks in this bar range.", 422)
    rng = Random(seed)
    # Split the space between attacks at each midpoint. Even extreme settings
    # keep chords together and leave fast ornaments in the original order.
    ticks = sorted(groups)
    for i, tick in enumerate(ticks):
        lo = (ticks[i - 1] + tick) // 2 + 1 if i else start
        hi = (tick + ticks[i + 1]) // 2 if i + 1 < len(ticks) else end - 1
        # Avoid extending the phrase past the boundary. Tied notes retain their
        # original release so the portion after the selection sounds unchanged.
        hi = min(hi, max(tick, end - max(n["length"] for n in groups[tick])))
        moved = rng.randint(max(lo, tick - timing), min(hi, tick + timing))
        for note in groups[tick]:
            if tick + note["length"] > end:
                note["length"] += tick - moved
            note["start"] = moved
            value = note["velocity"] + rng.randint(-velocity, velocity)
            note["velocity"] = max(1, min(127, value))
    return f"Humanized bars {first}–{last} on " + track["name"]


def _copy_curve(points, field, start, stop, target, limit):
    """Anchor both sides of a pasted span to keep interpolation local."""
    ticks = [p["tick"] for p in points]

    def value(tick):
        index = bisect_left(ticks, tick)
        if not index:
            return points[0][field]
        if index == len(points):
            return points[-1][field]
        left, right = points[index - 1], points[index]
        ratio = (tick - left["tick"]) / (right["tick"] - left["tick"])
        return round(left[field] + ratio * (right[field] - left[field]))

    end = target + stop - start
    curve = {p["tick"]: p[field] for p in points if not target <= p["tick"] < end}
    if target > 0:
        curve[target - 1] = value(target - 1)
    if end < limit:
        curve[end] = value(end)
    elif end not in curve:
        curve[end] = value(stop)
    curve[target] = value(start)
    curve[end - 1] = value(stop - 1)
    for point in points:
        if start < point["tick"] < stop:
            curve[target + point["tick"] - start] = point[field]
    return [{"tick": t, field: curve[t]} for t in sorted(curve)]


def _repeat(score, clock, body):
    from .composer import number, require, title
    from .composer_clock import Clock
    from .composer_performance import CONTROLLERS

    first, target = body["bar"], body["destination"]
    sections = score.get("sections", [])
    section = next((s for s in sections if s["bar"] == first), None)
    require(number(first, 1, score["bars"]) and section, "Choose the starting bar of a named section.")
    name = title(body.get("name", section["name"]))
    stop = next((s["bar"] for s in sections if s["bar"] > first), score["bars"] + 1)
    count = stop - first
    require(number(target, 1, 513 - count), "The repeat must fit within 512 bars.")
    require(target >= stop or target + count <= first, "Choose a destination outside the source section.")
    require(
        not any(target <= s["bar"] < target + count for s in sections), "Destination already has a section."
    )
    score["bars"] = max(score["bars"], target + count - 1)
    extended = Clock(score)
    for i in range(count):
        before = clock.at(clock.bar_start(first + i))
        after = extended.at(extended.bar_start(target + i))
        require(
            all(before[k] == after[k] for k in ("beats", "unit")), "Match the meter across the destination."
        )

    start, end = clock.bar_start(first), clock.bar_start(stop)
    dest, finish = extended.bar_start(target), extended.bar_start(target + count)
    any_music = False
    for track in score["tracks"]:
        played = False
        for lane in ("notes", "regions"):
            copied = []
            for event in track.get(lane, []):
                a, b = event["start"], event["start"] + event["length"]
                require(b <= dest or a >= finish, "Choose empty bars for the repeat.", 422)
                if a < end and b > start:
                    copied.append(
                        dict(event, start=dest + max(a, start) - start, length=min(b, end) - max(a, start))
                    )
            if copied:
                track[lane].extend(copied)
                if lane == "regions":
                    track[lane].sort(key=lambda e: e["start"])
                else:
                    played = True
        clips = []
        for clip in track["clips"]:
            tick = clip["start"]
            seconds = clip["duration_ms"] / 1000
            require(
                tick >= finish or clock.seconds(tick) + seconds <= extended.seconds(dest) + 1e-9,
                "Audio already occupies the destination.",
                422,
            )
            if tick < end and clock.seconds(tick) + seconds > clock.seconds(start) + 1e-9:
                require(
                    tick >= start and clock.seconds(tick) + seconds <= clock.seconds(end) + 1e-9,
                    "Split audio at the section boundaries before repeating it.",
                    422,
                )
                moved = dest + tick - start
                require(
                    extended.seconds(moved) + seconds <= extended.seconds(finish) + 1e-9,
                    "The destination tempo leaves too little room for the audio.",
                    422,
                )
                clips.append(dict(clip, start=moved))
        if not played and not clips:
            continue
        any_music = True
        track["clips"].extend(clips)
        for lane in ("automation", *CONTROLLERS):
            points = track.get(lane)
            if points:
                require(
                    not any(dest <= p["tick"] < min(finish, clock.length) for p in points),
                    "Automation already occupies the destination.",
                    422,
                )
                field = "db" if lane == "automation" else "value"
                track[lane] = _copy_curve(points, field, start, end, dest, extended.length)
    require(any_music, "No music in the selected section.", 422)
    sections.append(dict(bar=target, name=name))
    sections.sort(key=lambda marker: marker["bar"])
    return f"Repeated {section['name']} at bar {target}"


def apply(score, body):
    from .composer import find_track, number, require
    from .composer_clock import Clock

    action = body["action"]
    clock = Clock(score)
    if action == "repeat_section":
        return _repeat(score, clock, body)
    track = find_track(score, body["track_id"])
    require(track["instrument"] != "audio", "Choose an instrument track.")
    if action == "humanize":
        return _humanize(score, clock, track, body)
    require(number(body["bar"], 1, score["bars"]), "Choose a bar in this score.")
    require(type(body.get("replace", False)) is bool, "Check the replacement option.")
    write = _drums if action == "drums" else _chords
    return write(score, clock, track, body)
