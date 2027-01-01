"""Account-owned scores. A single transaction checks and appends each revision."""

import base64
import binascii
import json
import os
import re
import wave
from copy import deepcopy
from io import BytesIO
from time import time
from uuid import uuid4

from . import composer_light, composer_writing
from . import composer_performance as performance
from .composer_catalog import EXTRA_GM, metadata
from .composer_clock import MAPS, MAX_SECONDS, PPQ, Clock, validate_maps
from .composer_offers import OFFERS
from .composer_sfz import PATCHES, available
from .job_origin import has_browser_origin, has_dedicated_origin

SCORE = {
    "bpm": (30, 240),
    "beats": (1, 12),
    "unit": (2, 16),
    "bars": (1, 512),
    "master_db": (-24, 24),
    "ceiling_db": (-12, 0),
}
MIX = {
    "gain_db": (-60, 12),
    "pan": (-100, 100),
    "low_db": (-12, 12),
    "mid_db": (-12, 12),
    "high_db": (-12, 12),
    "delay": (0, 100),
    "reverb": (0, 100),
}
# GM program numbers are zero based. None selects the percussion channel.
PROGRAMS = {
    "piano": ("Grand piano", 0),
    "cello": ("Cello", 42),
    "strings": ("Chamber strings", 48),
    "drums": ("Studio drums", None),
    "violin": ("Violin", 40),
    "viola": ("Viola", 41),
    "bass": ("Contrabass", 43),
    "harp": ("Orchestral harp", 46),
    "timpani": ("Timpani", 47),
    "flute": ("Flute", 73),
    "piccolo": ("Piccolo", 72),
    "oboe": ("Oboe", 68),
    "clarinet": ("Clarinet", 71),
    "bassoon": ("Bassoon", 70),
    "horn": ("French horn", 60),
    "trumpet": ("Trumpet", 56),
    "trombone": ("Trombone", 57),
    "tuba": ("Tuba", 58),
    "choir": ("Choir", 52),
    "marimba": ("Marimba", 12),
    "vibes": ("Vibraphone", 11),
    "bells": ("Tubular bells", 14),
    "epiano": ("Electric piano", 4),
    "organ": ("Church organ", 19),
    "guitar": ("Clean guitar", 27),
    "nylon": ("Nylon guitar", 24),
    "electric_bass": ("Finger bass", 33),
    "sax": ("Tenor sax", 66),
    "pad": ("Warm pad", 89),
    "lead": ("Saw lead", 81),
    "audio": ("Library audio", None),
}
PROGRAMS.update(EXTRA_GM)
PROGRAMS.update(available())
STRINGS = {"cello", "violin", "viola", "bass", "strings"}
SCHEMA = """CREATE TABLE IF NOT EXISTS composer_v1(
    owner TEXT NOT NULL, project TEXT NOT NULL, revision INTEGER NOT NULL,
    parent INTEGER, created INTEGER NOT NULL, author TEXT NOT NULL, summary TEXT NOT NULL,
    score TEXT NOT NULL, PRIMARY KEY(owner,project,revision))"""
ACTIONS = {
    **composer_writing.ACTIONS,
    "import_midi": (("title", "midi_base64"), ()),
    "transcribe": (("take_id", "bpm"), ()),
    "list": ((), ()),
    "instrument_search": ((), ("query", "availability", "category")),
    "instrument_details": (("instrument",), ()),
    "instrument_status": (("instrument",), ()),
    "instrument_preview": (("instrument",), ()),
    "instrument_install": (("instrument",), ()),
    "instrument_remove": (("instrument",), ()),
    "instrument_policy": (("limit_mb", "allow_mcp"), ("expected_revision",)),
    "instrument_storage": ((), ("settings",)),
    "status": ((), ()),
    "create": (("title", "template"), ()),
    "get": (("project_id",), ("revision",)),
    "history": (("project_id",), ()),
    "edit": (("project_id", "revision"), ("settings", "track_id", "track", "remove_id")),
    "perform": (
        ("project_id", "revision", "track_id", "start", "end"),
        ("articulation", "velocity_start", "velocity_end", "pitch", "phrasing", "expression_peak"),
    ),
    "undo": (("project_id", "revision"), ()),
    "restore": (("project_id", "revision", "source_revision"), ("track_id",)),
    "render": (
        ("project_id", "revision"),
        ("track_id", "source_revision", "bus_id", "bypass_master", "start_tick", "end_tick", "solo"),
    ),
    "midi": (("project_id", "revision"), ("track_id",)),
    "bank": (("instrument",), ("compact", "samples")),
    "source": (("take_id",), ()),
    "preview_clip": (("clip",), ()),
    "analyze": (("project_id", "revision"), ("bypass_master",)),
    "keep_mix": (("project_id", "revision"), ()),
    "preset": (("name",), ("project_id", "revision", "track_id", "remove")),
    "add_audio": (("project_id", "revision", "track_id", "take_id"), ("start", "duration_ms")),
    "import_audio": (
        ("title", "kind", "upload_id", "offset_bytes", "audio_base64", "final"),
        ("project_id", "revision", "track_id"),
    ),
    "favorite": (("instrument", "favorite"), ()),
    "bus": (("project_id", "revision", "bus_id"), ("bus", "remove")),
}


class ScoreError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def require(ok, message="Invalid score", status=400):
    if not ok:
        raise ScoreError(message, status)


def number(value, lo, hi):
    return type(value) is int and lo <= value <= hi


def title(value):
    require(
        type(value) is str and value.isprintable() and value.strip() and len(value) <= 80,
        "Choose a name of 1–80 characters.",
    )
    return value.strip()


def fields(data, required, optional=()):
    require(
        isinstance(data, dict) and set(required) <= data.keys() <= set(required) | set(optional),
        "Missing or unsupported Composer fields.",
    )


def validate_command(body):
    require(
        isinstance(body, dict) and isinstance(body.get("action"), str) and body["action"] in ACTIONS,
        "Unknown Composer action.",
    )
    required, optional = ACTIONS[body["action"]]
    fields(body, ("action", *required), optional)
    if body["action"] == "render":
        require(("start_tick" in body) == ("end_tick" in body), "Set both passage bounds.")
        if "solo" in body:
            require(
                type(body["solo"]) is bool and "track_id" in body and "start_tick" in body,
                "Solo requires a passage and a track.",
            )
    if "bypass_master" in body:
        require(
            type(body["bypass_master"]) is bool and not ({"track_id", "bus_id"} & body.keys()),
            "Only a full mix can bypass mastering.",
        )
    for key in ("project_id", "remove_id", "track_id", "bus_id"):
        if key in body:
            pattern = r"[a-f0-9]{32}" if key == "project_id" else r"[a-z][a-z0-9_-]{0,31}"
            require(isinstance(body[key], str) and re.fullmatch(pattern, body[key]), "Invalid identifier.")
    for key in ("revision", "source_revision"):
        if key in body:
            require(number(body[key], 1, 2**31 - 1), "Invalid revision.")


def new_track(track_id, name, instrument):
    return dict(
        id=track_id,
        name=name,
        instrument=instrument,
        notes=[],
        clips=[],
        automation=[],
        articulation="natural",
        **({"pitch_mode": "cents"} if instrument in performance.BIGCAT else {}),
        mute=False,
        solo=False,
        **dict.fromkeys(MIX, 0),
    )


def quartet():
    """Lanterns at Low Tide, eight bars in D minor."""
    piano, cello, strings, kit = tracks = [
        new_track(key, PROGRAMS[key][0], key) for key in ("piano", "cello", "strings", "drums")
    ]
    piano.update(pan=-12, reverb=18, gain_db=2)
    cello.update(pan=15, reverb=17, gain_db=-1)
    strings.update(
        pan=-6,
        reverb=23,
        gain_db=-3,
        automation=[{"tick": 0, "db": -5}, {"tick": 12480, "db": 1}, {"tick": 15360, "db": -5}],
    )
    kit.update(gain_db=1)
    chords = [
        (50, 57, 62, 65),
        (46, 53, 57, 62),
        (41, 53, 57, 60),
        (48, 55, 60, 64),
        (43, 55, 58, 62),
        (46, 53, 57, 62),
        (45, 52, 57, 61),
        (38, 53, 57, 62),
    ]
    leads = [
        (74, 77, 76, 69),
        (70, 74, 72, 69),
        (69, 72, 76, 77),
        (79, 76, 72, 67),
        (70, 74, 77, 81),
        (82, 81, 77, 74),
        (76, 73, 69, 64),
        (65, 69, 74, 74),
    ]
    for bar, ((root, a, b, c), melody) in enumerate(zip(chords, leads)):

        def add(track, at, pitch, length, velocity):
            track["notes"].append(dict(start=bar * 1920 + at, pitch=pitch, length=length, velocity=velocity))

        end = bar == 7
        for at, pitch, length, vel in [
            (0, a, 695, 63),
            (239, b, 426, 52),
            (484, c, 390, 49),
            (966, b, 640, 55),
            (1210, c, 490, 47),
        ]:
            add(piano, at, pitch, length, vel)
        for n, at in enumerate((8, 716, 969, 1444)):
            if not end or n != 3:
                add(piano, at, melody[n], (660, 210, 910 if end else 426, 440)[n], (87, 75, 80, 68)[n])
        add(cello, 0, root, 1870 if end else 1280, 76 if end else 81)
        if not end:
            add(cello, 1420, root + 7, 448, 60)
        for pitch in (a, b, c):
            add(strings, 12, pitch, 1870, 52 + bar % 3 * 4)
        if bar:
            add(kit, 0, 36, 160, 88)
            if not end:
                add(kit, 1195, 36, 130, 63)
                for at in (489, 1450):
                    add(kit, at, 37, 140, 79)
                for i in range(8):
                    add(kit, 240 * i + (13 if i % 2 else 0), 42, 85, 50 if i % 2 else 64)
    return tracks


SFZ_QUARTET = ("fp_piano", "bigcat_cello", "vsco_violas", "vsco_perc")


def chamber_quartet():
    require(all(inst in PROGRAMS for inst in SFZ_QUARTET), "Install the CC0 instrument bank first.", 503)
    parts = quartet()
    for part, inst, gain in zip(parts, SFZ_QUARTET, (4, -2, 1, -4), strict=True):
        part.update(name=PROGRAMS[inst][0], instrument=inst, gain_db=gain)
    for note in parts[-1]["notes"]:
        if note["pitch"] == 42:
            # VSCO maps 42 to a gong scrape and 59 to a cymbal stick.
            note.update(pitch=59, velocity=note["velocity"] - 11)
    return parts


def orchestra():
    """An orchestration of the quartet. Winds answer the piano before a brass entrance."""
    piano, cello, strings, kit = quartet()
    piano.update(gain_db=-1)
    strings.update(gain_db=-10)
    parts = [piano, cello, strings, kit]

    def add(key, pan, gain, art="natural"):
        track = new_track(key, PROGRAMS[key][0], key)
        track.update(pan=pan, gain_db=gain, reverb=22, articulation=art)
        parts.append(track)
        return track["notes"]

    violin = add("violin", -47, -6, "legato")
    viola = add("viola", -27, -6, "pizzicato")
    bass = add("bass", 31, -5)
    harp = add("harp", -57, -4)
    flute = add("flute", 22, -7)
    clarinet = add("clarinet", -17, -6)
    oboe = add("oboe", 32, -9)
    bassoon = add("bassoon", -28, -6)
    horn = add("horn", 45, -7)
    trumpet = add("trumpet", -36, -12)
    trombone = add("trombone", 20, -11)
    tuba = add("tuba", 11, -12)
    drums = add("timpani", 6, -6)
    bells = add("bells", 50, -9)
    for bar in range(8):
        start = bar * 1920

        def play(lane, at, pitch, duration, velocity):
            lane.append(dict(start=start + at, pitch=pitch, length=duration, velocity=velocity))

        a, b, c = [n["pitch"] for n in strings["notes"][bar * 3 : bar * 3 + 3]]
        root = cello["notes"][bar * 2]["pitch"]
        if bar in (0, 3, 7):
            play(bells, 0, c + 12, 1600, 65)
        for i, pitch in enumerate((a, b, c, a + 12, b + 12, c + 12)):
            play(harp, 240 * i, pitch, 365, 65 - i * 3)
        if bar < 4:
            play(clarinet, 480, c, 1300, 68)
            play(bassoon, 0, root, 1380, 64)
        if bar in (1, 3, 5):
            for i, pitch in enumerate((a + 12, c + 12, b + 12)):
                play(flute, 960 + i * 300, pitch, 270, 78 - i * 6)
        if bar >= 2:
            for i in range(3):
                play(viola, 240 + 480 * i, (a, c, b)[i], 190, 75)
            play(violin, 24, c + 12, 1420, 64 + bar * 3)
            play(bass, 0, root - 12, 1750, 72)
        if bar >= 4:
            play(oboe, 0, b + 12, 930, 65)
            play(horn, 510, b, 1370, 72)
            play(trombone, 0, a, 1250, 67)
            play(tuba, 0, root, 920, 64)
        if bar >= 5:
            play(trumpet, 0, c + 12, 760 if bar < 7 else 1550, 66)
            play(drums, 0, root, 480, 90)
            if bar == 6:
                for i in range(4):
                    play(drums, 960 + 240 * i, root, 222, 60 + 8 * i)
    return parts


SESSION = (
    "salamander",
    "bigcat_cello",
    "vsco_violas",
    "room_kit",
    "fp_guitar",
    "fp_finger",
    "surge_pad",
    "fp_world",
    "vsco_flute",
)


def studio_session():
    """A band arrangement demonstrating independent groups and a shared stereo return."""
    require(all(inst in PROGRAMS for inst in SESSION), "Install all session instruments first.", 503)
    tracks = quartet()
    for name, inst in zip(("guitar", "bass", "pad", "percussion", "flute"), SESSION[4:], strict=True):
        tracks.append(new_track(name, PROGRAMS[inst][0], inst))
    piano, cello, strings, kit, guitar, bass, pad, perc, flute = tracks
    for track, inst, gain, pan in zip(
        tracks,
        SESSION,
        (4, -2, -1, -1, -1, -3, -15, 10, 10),
        (-9, 16, -23, 0, 38, 0, -12, -43, 25),
        strict=True,
    ):
        track.update(
            instrument=inst,
            name=PROGRAMS[inst][0],
            gain_db=gain,
            pan=pan,
            reverb=0,
            output="rhythm" if track in (bass, kit, guitar, perc) else "ensemble",
        )
        if track not in (bass, kit):
            track.update(sends=[dict(bus_id="room", level=20 if track is not flute else 34)])
    for bar in range(8):
        root = cello["notes"][bar * 2]["pitch"]
        a, b, c = [n["pitch"] for n in strings["notes"][bar * 3 : bar * 3 + 3]]

        def add(track, t, p, d, v):
            track["notes"].append(dict(start=bar * 1920 + t, pitch=p, length=d, velocity=v))

        if 1 <= bar < 7:
            for at in [228, 718, 1200, 1688]:
                add(perc, at, 54, 152, 70 if at < 960 else 80)
            for at, n in enumerate([a, b, c, b]):
                add(guitar, 245 + at * 480, n, 338, 62 - at * 3)
        if bar >= 2:
            add(bass, 0, root - 12 if root > 45 else root, 1560 if bar == 7 else 820, 76)
            if bar != 7:
                add(bass, 970, root - 5 if root > 33 else root + 7, 750, 64)
        if bar >= 3:
            for n in [a, b, c]:
                add(pad, 10, n, 1810, 53)
        if bar in (1, 3, 5, 6):
            for j, n in enumerate((c + 12, b + 12, a + 12)):
                add(flute, 976 + 312 * j, n, 288, 84 - 5 * j)
    for track in tracks:
        track["regions"] = [
            dict(name=title, start=i * 7680, length=7680) for i, title in enumerate(("Theme", "Answer"))
        ]
    pad["automation"] = [dict(tick=5760, db=-20), dict(tick=12480, db=0), dict(tick=15360, db=-8)]
    return tracks


TEMPLATES = {
    "empty": list,
    "quartet": quartet,
    "chamber": chamber_quartet,
    "orchestra": orchestra,
    "session": studio_session,
    "light": composer_light.tracks,
    "light_chamber": composer_light.chamber_tracks,
    "light_rephrased": composer_light.rephrased,
    "light_at_the_door": lambda: composer_light.rephrased(soloists=True),
}


def ticks(score):
    return Clock(score).length


def _asset(db, owner, take_id):
    require(type(take_id) is str and re.fullmatch("[a-f0-9]{32}", take_id), "Invalid Library take.")
    row = db.execute(
        """SELECT t.job_id, m.frames, m.sample_rate, substr(t.audio,1,65536) AS header
                        FROM kept_takes t LEFT JOIN audio_masters m ON t.master_hash=m.sha256
                        WHERE t.owner=? AND t.id=?""",
        (owner, take_id),
    ).fetchone()
    require(
        row and not has_dedicated_origin(db, row[0]) and not has_browser_origin(db, row[0]),
        "Library audio unavailable.",
        404,
    )
    if row["header"] is None:
        return row["frames"], row["sample_rate"]
    try:
        with wave.open(BytesIO(row["header"]), "rb") as wav:
            return wav.getnframes(), wav.getframerate()
    except (wave.Error, EOFError):
        raise ScoreError("Invalid Library audio.", 422) from None


def _check_notes(notes, limit):
    for note in notes:
        fields(note, ("start", "length", "pitch", "velocity"), ("articulation",))
        require(
            "articulation" not in note or isinstance(note["articulation"], str), "Invalid note articulation."
        )
        require(
            number(note["pitch"], 0, 127)
            and number(note["velocity"], 1, 127)
            and number(note["start"], 0, limit - 1)
            and number(note["length"], 1, limit - note["start"]),
            "Check pitch, velocity and note bounds. Extend the arrangement if needed.",
        )


def _track_extras(part, limit, buses):
    sends = part.get("sends", [])
    output = part.get("output", "master")
    require(isinstance(output, str) and (output == "master" or output in buses), "Select an existing output.")
    require(isinstance(sends, list) and len(sends) <= len(buses), "Choose one send per bus.")
    used = set()
    for send in sends:
        fields(send, ("bus_id", "level"))
        key = send["bus_id"]
        require(
            isinstance(key, str)
            and key in buses
            and key not in used
            and key != output
            and number(send["level"], 0, 100),
            "Invalid send destination or level.",
        )
        used.add(key)
    regions, takes = part.get("regions", []), part.get("takes", [])
    require(
        isinstance(regions, list) and len(regions) <= 256 and isinstance(takes, list) and len(takes) <= 32,
        "Up to 256 regions and 32 recorded takes per track.",
    )
    previous = 0
    for region in regions:
        fields(region, ("name", "start", "length"))
        region["name"] = title(region["name"])
        require(
            number(region["start"], previous, limit - 1)
            and number(region["length"], 1, limit - region["start"]),
            "Use ordered, non-overlapping regions inside this score.",
        )
        previous = region["start"] + region["length"]
    count = 0
    for take in takes:
        fields(take, ("name", "start", "length", "notes"))
        take["name"] = title(take["name"])
        require(
            number(take["start"], 0, limit - 1)
            and number(take["length"], 1, limit - take["start"])
            and isinstance(take["notes"], list)
            and 1 <= len(take["notes"]) <= 8192,
            "Invalid recorded take.",
        )
        _check_notes(take["notes"], take["start"] + take["length"])
        require(all(n["start"] >= take["start"] for n in take["notes"]), "Note starts before the take.")
        count += len(take["notes"])
    return count


def _check_clip(db, owner, clip, clock=None):
    from .composer_processing import validate_processing

    fields(clip, ("take_id", "start", "offset_ms", "duration_ms", "gain_db"), ("processing",))
    validate_processing(clip)
    require(
        isinstance(clip["take_id"], str)
        and re.fullmatch("[0-9a-f]{32}", clip["take_id"])
        and number(clip["offset_ms"], 0, 240000)
        and number(clip["duration_ms"], 1, 240000)
        and number(clip["gain_db"], *MIX["gain_db"])
        and number(clip["start"], 0, 2**31 - 1)
        and (not clock or clock.seconds(clip["start"]) + clip["duration_ms"] / 1000 <= clock.duration + 1e-9),
        "Check clip timing. Extend the arrangement if needed.",
    )
    frames, rate = _asset(db, owner, clip["take_id"])
    require(
        round((clip["offset_ms"] + clip["duration_ms"]) * rate / 1000) <= frames,
        "Clip exceeds the retained audio.",
    )


def program(key, *, export=False):
    """MIDI import remains fixed. Playback resolves new sample packs on demand."""
    if key in OFFERS:
        from .composer_market import installed

        if export or installed(key):
            return OFFERS[key].name, OFFERS[key].program
        return None
    return PROGRAMS.get(key) or (PATCHES.get(key) if export else None)


def _check_score(db, owner, score):
    from .composer_master import validate_master

    validate_master(score)
    score["title"] = title(score["title"])
    for key, bounds in SCORE.items():
        require(number(score[key], *bounds), f"Invalid {key}.")
    require(score["unit"] in (2, 4, 8, 16), "Invalid beat unit.")
    validate_maps(score)
    clock = Clock(score)
    limit = clock.length
    require(clock.duration <= MAX_SECONDS + 1e-9, "Keep the arrangement within eight minutes.")
    require(len(score["tracks"]) <= 64, "Up to 64 tracks.")
    buses = {bus["id"] for bus in score.get("buses", [])}
    require(len(buses) <= 8, "Use up to eight group buses.")
    archived = notes = clips = 0
    for part in score["tracks"]:
        archived += _track_extras(part, limit, buses)
        require(archived <= 8192, "Up to 8192 notes in stored takes.")
        part["name"] = title(part["name"])
        inst = part["instrument"]
        require(
            type(inst) is str and (inst in PROGRAMS or inst in PATCHES or inst in OFFERS),
            "Unknown instrument.",
        )
        if "pitch_mode" in part:
            require(
                inst in performance.BIGCAT and part["pitch_mode"] in ("cents", "legacy"),
                "Choose cents or legacy scaling for Bigcat cello.",
            )
        art = part["articulation"]
        require(
            isinstance(art, str) and performance.patch_for(inst, art),
            "Unsupported articulation.",
        )
        for key, bounds in MIX.items():
            require(number(part[key], *bounds), f"Invalid {key}.")
        require(type(part["mute"]) is bool and type(part["solo"]) is bool)
        for key in ("notes", "clips", "automation"):
            require(type(part[key]) is list, "Expected a list of events.")
        notes += len(part["notes"])
        clips += len(part["clips"])
        require(notes <= 8192 and clips <= 64 and len(part["automation"]) <= 256, "Too many score events.")
        require(not part["notes"] or inst != "audio", "Choose a sampled instrument to play notes.")
        _check_notes(part["notes"], limit)
        require(None not in performance.patches(part), "Unsupported note articulation for this instrument.")
        for lane, bounds in performance.CONTROLLERS.items():
            points = part.get(lane, [])
            require(isinstance(points, list) and len(points) <= 1024, "Use up to 1024 points per controller.")
            require(not points or inst != "audio", "Controllers require an instrument.")
            previous = -1
            for point in points:
                fields(point, ("tick", "value"))
                require(
                    number(point["tick"], previous + 1, limit) and number(point["value"], *bounds),
                    f"Check {lane} values and use strictly increasing ticks.",
                )
                previous = point["tick"]
        for clip in part["clips"]:
            _check_clip(db, owner, clip, clock)
        previous = -1
        for point in part["automation"]:
            fields(point, ("tick", "db"))
            require(
                number(point["tick"], previous + 1, limit) and number(point["db"], *MIX["gain_db"]),
                "Use increasing automation ticks and gain from -60 to +12 dB.",
            )
            previous = point["tick"]


def _row(db, owner, project, revision=None):
    row = db.execute(
        """SELECT * FROM composer_v1 WHERE owner=? AND project=?
                        AND (? IS NULL OR revision=?) ORDER BY revision DESC LIMIT 1""",
        (owner, project, revision, revision),
    ).fetchone()
    require(row, "Project or version unavailable.", 404)
    return row


def _snapshot(row):
    return dict(json.loads(row["score"]), project_id=row["project"], revision=row["revision"])


def find_track(score, key):
    track = next((t for t in score["tracks"] if t["id"] == key), None)
    require(track, "Part unavailable in this revision.", 404)
    return track


def _replace(score, old, key):
    part = find_track(old, key)
    for i, current in enumerate(score["tracks"]):
        if current["id"] == key:
            score["tracks"][i] = part
            return
    score["tracks"].append(part)


def _bus(score, body):
    key = body["bus_id"]
    require(key != "master", "Choose a different bus ID.")
    buses = score.setdefault("buses", [])
    current = next((b for b in buses if b["id"] == key), None)
    if "remove" in body:
        require(body["remove"] is True and "bus" not in body, "Choose a bus update or removal.")
        require(current, "Bus unavailable.", 404)
        buses.remove(current)
        for track in score["tracks"]:
            if track.get("output") == key:
                track.pop("output")
            if "sends" in track:
                track["sends"] = [s for s in track["sends"] if s["bus_id"] != key]
        return "Removed bus " + current["name"]
    patch = body.get("bus")
    fields(patch, (), (*MIX, "name", "mute", "solo", "wet_only"))
    require(patch, "Choose a bus edit.")
    if current is None:
        current = dict(id=key, name=key, mute=False, solo=False, wet_only=False, **dict.fromkeys(MIX, 0))
        buses.append(current)
    current.update(patch)
    current["name"] = title(current["name"])
    require(
        all(type(current[k]) is bool for k in ("mute", "solo", "wet_only"))
        and all(number(current[k], *bounds) for k, bounds in MIX.items()),
        "Invalid bus settings.",
    )
    return "Mixed bus " + current["name"]


def _edit(score, body):
    changes = body.get("settings", {})
    fields(changes, (), (*SCORE, *MAPS, "title", "mastering"))
    key = body.get("track_id")
    require(bool(changes) or key or "remove_id" in body, "Choose an edit.")
    require(("track" in body) == bool(key) and not (key and "remove_id" in body))
    score.update(changes)
    if "remove_id" in body:
        part = find_track(score, body["remove_id"])
        score["tracks"].remove(part)
        return "Removed " + part["name"]
    if key:
        patch = body["track"]
        fields(
            patch,
            (),
            (
                *MIX,
                "name",
                "instrument",
                "articulation",
                "pitch_mode",
                *performance.CONTROLLERS,
                "notes",
                "clips",
                "automation",
                "mute",
                "solo",
                "regions",
                "takes",
                "output",
                "sends",
            ),
        )
        require(patch, "Choose an edit.")
        part = next((p for p in score["tracks"] if p["id"] == key), None)
        # Keep saved parts editable after an optional sampler has been removed.
        # Only a new instrument selection needs the corresponding bank installed.
        if "instrument" in patch and (not part or part["instrument"] != patch["instrument"]):
            require(
                isinstance(patch["instrument"], str) and program(patch["instrument"]),
                "Choose an installed instrument.",
            )
        if part is None:
            require("instrument" in patch, "Choose an instrument for the new part.")
            part = new_track(key, key, patch["instrument"])
            score["tracks"].append(part)
        if "instrument" in patch and part["instrument"] != patch["instrument"]:
            if patch["instrument"] not in performance.BIGCAT:
                part.pop("pitch_mode", None)
            elif part["instrument"] not in performance.BIGCAT:
                part["pitch_mode"] = "cents"
        part.update(patch)
        return "Edited " + title(part["name"])
    return "Project settings"


def _save(db, owner, author, body, imported=None):
    action = body["action"]
    previous_patches = set()
    if action in ("create", "import_midi"):
        template = body.get("template", "empty")
        require(type(template) is str and template in TEMPLATES, "Unknown template.")
        require(
            db.execute("SELECT count(*) FROM composer_v1 WHERE owner=? AND revision=1", (owner,)).fetchone()[
                0
            ]
            < 64,
            "Project limit reached.",
            429,
        )
        project, revision, parent = uuid4().hex, 1, None
        score = dict(
            title=body["title"],
            bpm=96,
            beats=4,
            unit=4,
            bars=8,
            master_db=8,
            ceiling_db=-1,
            tracks=TEMPLATES[template](),
        )
        if template == "session":
            for key, label in [("ensemble", "Ensemble"), ("rhythm", "Rhythm"), ("room", "Studio room")]:
                _bus(
                    score,
                    dict(
                        bus_id=key,
                        bus=dict(name=label, reverb=80 if key == "room" else 0, wet_only=key == "room"),
                    ),
                )
        if template in ("light", "light_chamber", "light_rephrased", "light_at_the_door"):
            score.update(composer_light.settings())
        if template == "chamber":
            score["master_db"] = 12
        if imported:
            score.update({k: imported[k] for k in ("bpm", "beats", "unit", "bars", *MAPS) if k in imported})
            for part in imported["tracks"]:
                track = new_track(part["id"], part["name"], part["instrument"])
                track["notes"] = part["notes"]
                track.update({k: part[k] for k in performance.CONTROLLERS if k in part})
                score["tracks"].append(track)
        summary = "Imported MIDI" if imported else "Created"
    else:
        project = body["project_id"]
        current = _row(db, owner, project)
        require(current["revision"] == body["revision"], "Newer version saved. Reload before editing.", 409)
        parent = current["revision"]
        revision = parent + 1
        score = json.loads(current["score"])
        if action in ("perform", "edit") and "track_id" in body:
            old = next((t for t in score["tracks"] if t["id"] == body["track_id"]), None)
            if old:
                previous_patches = performance.patches(old)
        if action in composer_writing.ACTIONS:
            summary = composer_writing.apply(score, body)
        elif action == "perform":
            summary = performance.phrase(find_track(score, body["track_id"]), body, Clock(score))
        elif action == "edit":
            summary = _edit(score, body)
        elif action == "bus":
            summary = _bus(score, body)
        elif action == "undo":
            require(current["parent"] is not None, "Already at the first version.", 422)
            prior = _row(db, owner, project, current["parent"])
            score = json.loads(prior["score"])
            parent = prior["parent"]
            summary = f"Undo to v{prior['revision']}"
        else:
            old = json.loads(_row(db, owner, project, body["source_revision"])["score"])
            if "track_id" in body:
                _replace(score, old, body["track_id"])
            else:
                score = old
            summary = f"Restored {body.get('track_id', 'project')} from v{body['source_revision']}"
    _check_score(db, owner, score)
    if action in ("perform", "edit") and "track_id" in body:
        changed = find_track(score, body["track_id"])
        for target in performance.patches(changed) - previous_patches:
            require(program(target), f"Install {target} before using this articulation.", 422)
    payload = json.dumps(score, separators=(",", ":"))
    require(len(payload) <= 1500000, "Project is too large.")
    used = db.execute("SELECT sum(length(score)) FROM composer_v1 WHERE owner=?", (owner,)).fetchone()[0] or 0
    require(used + len(payload) <= 128 * 1024**2, "Composer history storage is full.", 429)
    db.execute(
        "INSERT INTO composer_v1 VALUES(?,?,?,?,?,?,?,?)",
        (owner, project, revision, parent, int(time()), author, summary, payload),
    )
    return dict(score, project_id=project, revision=revision)


def _favorites(db, owner, body=None):
    db.execute("""CREATE TABLE IF NOT EXISTS composer_favorites(
       owner TEXT NOT NULL, instrument TEXT NOT NULL, PRIMARY KEY(owner,instrument))""")
    if body:
        key = body["instrument"]
        require(
            type(body["favorite"]) is bool
            and isinstance(key, str)
            and key != "audio"
            and (program(key) or key in PATCHES or (key in OFFERS and not body["favorite"])),
            "Unknown instrument.",
        )
        if body["favorite"]:
            db.execute("INSERT OR IGNORE INTO composer_favorites VALUES(?,?)", (owner, key))
        else:
            db.execute("DELETE FROM composer_favorites WHERE owner=? AND instrument=?", (owner, key))
    return [
        r[0]
        for r in db.execute(
            "SELECT instrument FROM composer_favorites WHERE owner=? ORDER BY instrument", (owner,)
        )
    ]


def instruments(*, downloadable=False):
    from .composer_market import installed, voice

    catalog = {
        key: dict(
            id=key,
            name=value[0],
            pizzicato=key in STRINGS,
            percussion=value[1] is None and key != "audio",
            **(metadata(key) if key != "audio" else {}),
        )
        for key, value in PROGRAMS.items()
    }
    for key in OFFERS:
        catalog[key] = voice(key, installed(key))
    ready = {k for k, item in catalog.items() if item.get("installed", True)}
    ranges = {k: (i["low"], i["high"]) for k, i in catalog.items() if k != "audio"}
    for key, item in catalog.items():
        if downloadable or key in ready:
            item["articulations"] = performance.choices(key, ready, ranges)
            item["phrasings"] = performance.phrasings(key)
            yield item


def _list(db, owner):
    from .composer_assets import presets

    projects = [
        dict(row)
        for row in db.execute(
            """
        SELECT project AS project_id, max(revision) AS revision, json_extract(score,'$.title') AS title
        FROM composer_v1 WHERE owner=? GROUP BY project ORDER BY created DESC, rowid DESC""",
            (owner,),
        )
    ]
    assets = []
    for row in db.execute(
        """SELECT id,job_id,metadata,recipe FROM kept_takes WHERE owner=?
                             ORDER BY position DESC""",
        (owner,),
    ):
        meta = json.loads(row["metadata"])
        if (
            not meta.get("archived")
            and not has_dedicated_origin(db, row["job_id"])
            and not has_browser_origin(db, row["job_id"])
        ):
            frames, rate = _asset(db, owner, row["id"])
            recipe = json.loads(row["recipe"])
            assets.append(
                dict(
                    take_id=row["id"],
                    title=meta["title"],
                    duration=(frames * 1000 // rate) / 1000,
                    kind=recipe.get("mode")
                    if row["job_id"].startswith("composer:")
                    else recipe.get("kind", "music"),
                    **{k: recipe[k] for k in ("source_project", "source_revision") if k in recipe},
                )
            )
    voices = list(instruments())
    chamber_ready = composer_light.CHAMBER_REQUIRED <= PROGRAMS.keys()
    return dict(
        projects=projects,
        favorites=_favorites(db, owner),
        assets=assets,
        presets=presets(db, owner),
        ppq=PPQ,
        chamber=all(i in PROGRAMS for i in SFZ_QUARTET),
        session=all(i in PROGRAMS for i in SESSION),
        light=composer_light.REQUIRED <= PROGRAMS.keys(),
        light_chamber=chamber_ready,
        light_rephrased=chamber_ready,
        light_at_the_door=chamber_ready and set(composer_light.IOWA_SOLOISTS) <= {i["id"] for i in voices},
        transcription=bool(os.environ.get("SOUND_COMPOSER_PITCH_PYTHON")),
        instruments=voices,
    )


def command(store, owner, author, body, *, authorized=lambda: True, instrument_access=None):
    from . import composer_assets

    validate_command(body)
    action = body["action"]
    if action == "status":
        from .composer_market import status

        return status(owner, author, instrument_access or (authorized if author == "Studio" else lambda: False))
    if action.startswith("instrument_"):
        from .composer_market import marketplace

        return marketplace(
            store,
            owner,
            author,
            body,
            instrument_access or (authorized if author == "Studio" else lambda: False),
        )
    imported = None
    if action == "import_midi":
        from .composer_midi import parse_midi

        encoded = body["midi_base64"]
        require(isinstance(encoded, str) and 1 <= len(encoded) <= 500000, "MIDI file exceeds the size limit.")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise ScoreError("Expected base64 MIDI data.") from None
        imported = parse_midi(raw)
    with store._write() as db:
        db.execute(SCHEMA)
        if action in composer_writing.ACTIONS or action in (
            "create",
            "edit",
            "perform",
            "undo",
            "restore",
            "import_midi",
            "bus",
        ):
            return _save(db, owner, author, deepcopy(body), imported)
        if action == "import_audio":
            return composer_assets.import_audio(db, store, owner, author, body, authorized)
        if action == "add_audio":
            return composer_assets.add_audio(db, owner, author, body)
        if action == "preset":
            return dict(presets=composer_assets.presets(db, owner, body))
        if action == "list":
            return _list(db, owner)
        if action == "favorite":
            return dict(favorites=_favorites(db, owner, body))
        if action == "preview_clip":
            _check_clip(db, owner, body["clip"])
        elif action == "source":
            _asset(db, owner, body["take_id"])
        elif action == "transcribe":
            require(number(body["bpm"], *SCORE["bpm"]), "Invalid tempo.")
            frames, rate = _asset(db, owner, body["take_id"])
            require(frames <= 60 * rate, "Choose a take of up to 60 seconds.")
        elif action != "bank":
            project = body["project_id"]
            score = _snapshot(_row(db, owner, project, body.get("revision")))
            if action == "get":
                return score
            if action == "history":
                return {
                    "versions": [
                        dict(row)
                        for row in db.execute(
                            """
                    SELECT revision, parent, created, author, summary FROM composer_v1
                    WHERE owner=? AND project=? ORDER BY revision DESC LIMIT 1024""",
                            (owner, project),
                        )
                    ]
                }
            key = body.get("track_id")
            stem = bool(key and body.get("solo", "source_revision" not in body))
            render_options = {}
            if "start_tick" in body:
                start, end = body["start_tick"], body["end_tick"]
                clock = Clock(score)
                require(
                    number(start, 0, clock.length - 1) and number(end, start + 1, clock.length),
                    "Choose a passage inside this score.",
                )
                require(clock.seconds(end) - clock.seconds(start) <= 30 + 1e-9, "Choose at most 30 seconds.")
                render_options["window"] = (start, end)
            if "bus_id" in body:
                require(not key and "source_revision" not in body, "Choose a bus or track for export.")
                require(
                    any(b["id"] == body["bus_id"] for b in score.get("buses", [])), "Bus unavailable.", 404
                )
            if "source_revision" in body:
                require(key, "Choose a part to audition.")
                old = _snapshot(_row(db, owner, project, body["source_revision"]))
                if "window" in render_options and not stem:
                    # A historical solo button would silence the other players.
                    # Keep listening switches with the current arrangement.
                    current = find_track(score, key)
                    find_track(old, key).update(solo=current["solo"], mute=current["mute"])
                _replace(score, old, key)
                _check_score(db, owner, score)
            if key:
                selected = find_track(score, key)
                if stem:
                    score["tracks"] = [selected]
            for track in score["tracks"]:
                for clip in track["clips"]:
                    _asset(db, owner, clip["take_id"])
    # External renderers and file I/O never run under the SQLite write lock.
    from . import composer_audio

    if action == "preview_clip":
        return composer_audio.preview_clip(store, owner, body["clip"])
    if action == "source":
        return composer_audio.source_audio(store, owner, body["take_id"])
    if action == "transcribe":
        return composer_audio.transcribe(store, owner, body["take_id"], body["bpm"])
    if action == "bank":
        instrument = body["instrument"]
        require(isinstance(instrument, str) and program(instrument) and instrument != "audio")
        compact = body.get("compact", False)
        require(type(compact) is bool)
        if "samples" in body:
            samples = body["samples"]
            # Three keyboard layers for all 47 General MIDI percussion keys.
            require(isinstance(samples, list) and 1 <= len(samples) <= 141, "Choose 1–141 keyboard samples.")
            for sample in samples:
                fields(sample, ("pitch", "velocity"))
                require(
                    number(sample["pitch"], 0, 127) and number(sample["velocity"], 1, 127),
                    "Choose MIDI pitch 0–127 and velocity 1–127.",
                )
        return composer_audio.bank(instrument, compact=compact, samples=body.get("samples"))
    if action == "midi":
        return composer_audio.midi(score)
    if "bus_id" in body:
        return composer_audio.render(store, owner, score, bus_id=body["bus_id"], **render_options)
    if body.get("bypass_master"):
        score.pop("mastering", None)
    wav = composer_audio.render(store, owner, score, stem=stem, **render_options)
    if action == "analyze":
        from .composer_master import analyze

        return analyze(wav)
    if action == "keep_mix":
        return composer_assets.keep_mix(store, owner, score, wav, authorized)
    return wav
