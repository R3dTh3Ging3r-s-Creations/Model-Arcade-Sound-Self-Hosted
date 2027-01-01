"""Recordings and printed mixes are retained takes, independent of generation jobs."""

import base64
import binascii
import hashlib
import json
import re
import wave
from io import BytesIO
from struct import unpack_from
from time import time
from uuid import uuid4

from .composer import (
    MIX,
    ScoreError,
    _asset,
    _row,
    _save,
    _snapshot,
    find_track,
    number,
    require,
    title,
)
from .composer_clock import Clock
from .library import DEFAULTS

BLOCK = 900_000
MAX_FILE = 44 + 240 * 48_000 * 4
MIB = 1024**2


def _pcm(data):
    """Rebuild the container with only complete PCM frames and a canonical header."""
    # wave.open reports rounded bytes per sample and silently ignores a partial
    # last frame. Check the actual format and chunk lengths before retaining PCM.
    error = "Expected a complete PCM16 WAV."
    require(
        len(data) >= 44
        and data[:4] == b"RIFF"
        and data[8:12] == b"WAVE"
        and unpack_from("<I", data, 4)[0] == len(data) - 8,
        error,
        422,
    )
    pos = 12
    fmt = None
    pcm = None
    while pos + 8 <= len(data):
        key, size = unpack_from("<4sI", data, pos)
        pos += 8
        require(pos + size <= len(data), error, 422)
        if key == b"fmt ":
            require(fmt is None and size >= 16, error, 422)
            fmt, channels, rate, byte_rate, stride, bits = unpack_from("<HHIIHH", data, pos)
            if fmt == 0xFFFE:
                require(
                    size >= 40
                    and unpack_from("<HH", data, pos + 16) == (22, 16)
                    and data[pos + 24 : pos + 40] == bytes.fromhex("0100000000001000800000aa00389b71"),
                    error,
                    422,
                )
            else:
                require(fmt == 1, error, 422)
            require(
                channels in (1, 2)
                and bits == 16
                and 8000 <= rate <= 48000
                and stride == channels * 2
                and byte_rate == rate * stride,
                error,
                422,
            )
        elif key == b"data":
            require(fmt is not None and pcm is None and size % stride == 0, error, 422)
            frames = size // stride
            require(
                frames * 100 >= rate and frames <= rate * 240,
                "Use a mono or stereo PCM16 WAV from 10 ms to four minutes at 8–48 kHz.",
                422,
            )
            pcm = memoryview(data)[pos : pos + size]
        pos += size + (size % 2)
    require(pos == len(data) and pcm is not None, error, 422)
    out = BytesIO()
    with wave.open(out, "wb") as target:
        target.setparams((channels, 2, rate, 0, "NONE", ""))
        target.writeframes(pcm)
    return out.getvalue(), (frames * 1000 // rate) / 1000


def _identity(owner, token):
    return (
        "composer:" + hashlib.sha256(json.dumps([owner, token], separators=(",", ":")).encode()).hexdigest()
    )


def _retain(db, store, owner, identity, label, kind, wav, duration, **origin):
    require(
        db.execute("SELECT count(*) FROM kept_takes WHERE owner=?", (owner,)).fetchone()[0]
        < store.stored_limit,
        "Library take limit reached.",
        429,
    )
    used, total = db.execute(
        """SELECT coalesce(sum(CASE WHEN owner=? THEN length(audio) END),0),
                        coalesce(sum(length(audio)),0) FROM kept_takes WHERE job_id LIKE 'composer:%'""",
        (owner,),
    ).fetchone()
    require(
        used + len(wav) <= min(store.retained_bytes, 512 * MIB) and total + len(wav) <= 4 * 1024 * MIB,
        "Recording and mix storage is full.",
        429,
    )
    take = uuid4().hex
    recipe = dict(kind="music", mode=kind, model="composer", duration=duration, **origin)
    meta = {**DEFAULTS, "title": title(label), "tags": [kind]}
    db.execute(
        """INSERT INTO kept_takes (id,job_id,owner,recipe,metadata,audio)
        VALUES(?,?,?,?,?,?)""",
        (take, identity, owner, json.dumps(recipe), json.dumps(meta), wav),
    )
    return dict(take_id=take, title=meta["title"], duration=duration, kind=kind)


def add_audio(db, owner, author, body):
    """Place a recording on a new part and extend the song in a single revision."""
    row = _row(db, owner, body["project_id"])
    require(row["revision"] == body["revision"], "Newer version saved. Reload before editing.", 409)
    score = _snapshot(row)
    frames, rate = _asset(db, owner, body["take_id"])
    meta = json.loads(
        db.execute(
            "SELECT metadata FROM kept_takes WHERE id=? AND owner=?", (body["take_id"], owner)
        ).fetchone()[0]
    )
    part_id = body["track_id"]
    require(all(t["id"] != part_id for t in score["tracks"]), "Choose a new track ID.", 409)
    start = body.get("start", 0)
    duration = body.get("duration_ms", frames * 1000 // rate)
    require(
        number(start, 0, 2**31 - 1) and number(duration, 1, 240000),
        "Choose a clip up to four minutes, or shorten it first.",
    )
    clock = Clock(score)
    needed = clock.tick(clock.seconds(start) + duration / 1000)
    bars = max(score["bars"], clock.bar_at(needed - 1e-7))
    clip = dict(take_id=body["take_id"], start=start, offset_ms=0, duration_ms=duration, gain_db=0)
    return _save(
        db,
        owner,
        author,
        dict(
            action="edit",
            project_id=body["project_id"],
            revision=body["revision"],
            settings={"bars": bars},
            track_id=part_id,
            track={"name": meta["title"][:80], "instrument": "audio", "clips": [clip]},
        ),
    )


def import_audio(db, store, owner, author, body, authorized):
    key = body["upload_id"]
    offset = body["offset_bytes"]
    final = body["final"]
    label = title(body["title"])
    kind = body["kind"]
    require(
        isinstance(key, str)
        and re.fullmatch("[a-f0-9]{32}", key)
        and kind in ("sample", "recording")
        and number(offset, 0, MAX_FILE)
        and type(final) is bool,
        "Invalid upload.",
    )
    link = {"project_id", "revision", "track_id"} & body.keys()
    require(not link or (len(link) == 3 and final), "Provide the complete destination on the final block.")
    encoded = body["audio_base64"]
    require(
        isinstance(encoded, str) and 1 <= len(encoded) <= BLOCK * 4 // 3,
        "Use at most 900000 bytes per block.",
    )
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise ScoreError("Invalid base64 audio.") from None
    end = offset + len(data)
    from .composer_market import upload_limit

    require(0 < len(data) <= BLOCK and end <= upload_limit(), "Audio exceeds the Studio import limit.", 413)
    identity = _identity(owner, ["import", key])
    require(
        not db.execute("SELECT 1 FROM kept_takes WHERE owner=? AND job_id=?", (owner, identity)).fetchone(),
        "Already saved. Reload the Library.",
        409,
    )
    db.execute("""CREATE TABLE IF NOT EXISTS composer_uploads(
            owner TEXT, upload TEXT, offset INTEGER, label TEXT, kind TEXT, touched INTEGER, payload BLOB,
            PRIMARY KEY(owner,upload,offset))""")
    now = int(time())
    db.execute("DELETE FROM composer_uploads WHERE touched<?", (now - 3600,))
    last = db.execute(
        """SELECT offset+length(payload),label,kind FROM composer_uploads
                   WHERE owner=? AND upload=? ORDER BY offset DESC LIMIT 1""",
        (owner, key),
    ).fetchone()
    require(
        (last is None and offset == 0) or (last is not None and tuple(last) == (offset, label, kind)),
        "Upload position or name changed. Restart the upload.",
        409,
    )
    if not final:
        own, total, count = db.execute(
            """SELECT coalesce(sum(CASE WHEN owner=? THEN length(payload) END),0),
                coalesce(sum(length(payload)),0),count(*) FROM composer_uploads""",
            (owner,),
        ).fetchone()
        require(
            own + len(data) <= 96 * MIB and total + len(data) <= 512 * MIB and count < 4096,
            "Upload storage is busy.",
            429,
        )
        require(len(data) >= 16384, "Send at least 16 KiB per non-final block.")
        require(authorized(), "Library access changed.", 403)
        db.execute(
            "INSERT INTO composer_uploads VALUES(?,?,?,?,?,?,?)", (owner, key, offset, label, kind, now, data)
        )
        return {"upload_id": key, "offset_bytes": end}
    if offset:
        blocks = db.execute(
            "SELECT payload FROM composer_uploads WHERE owner=? AND upload=? ORDER BY offset", (owner, key)
        )
        data = b"".join(b[0] for b in blocks) + data
        require(len(data) == end, "Incomplete upload. Restart with a new ID.", 409)
        db.execute("DELETE FROM composer_uploads WHERE owner=? AND upload=?", (owner, key))
    wav, duration = _pcm(data)
    asset = _retain(db, store, owner, identity, label, kind, wav, duration)
    response = {"asset": asset}
    if link:
        response["project"] = add_audio(db, owner, author, {**body, "take_id": asset["take_id"]})
    require(authorized(), "Library access changed.", 403)
    return response


def keep_mix(store, owner, score, wav, authorized):
    project, revision = score["project_id"], score["revision"]
    identity = _identity(owner, ["mix", project, revision])
    with wave.open(BytesIO(wav), "rb") as source:
        duration = (source.getnframes() * 1000 // source.getframerate()) / 1000
    with store._write() as db:
        require(authorized(), "Library access changed.", 403)
        _row(db, owner, project, revision)
        existing = db.execute(
            "SELECT id,metadata,recipe FROM kept_takes WHERE owner=? AND job_id=?", (owner, identity)
        ).fetchone()
        if existing:
            return dict(
                take_id=existing[0],
                title=json.loads(existing[1])["title"],
                duration=json.loads(existing[2])["duration"],
                kind="master",
                existing=True,
            )
        suffix = f" · Mix v{revision}"
        result = _retain(
            db,
            store,
            owner,
            identity,
            score["title"][: 80 - len(suffix)] + suffix,
            "master",
            wav,
            duration,
            source_project=project,
            source_revision=revision,
        )
        require(authorized(), "Library access changed.", 403)
        return result


def presets(db, owner, body=None):
    db.execute("""CREATE TABLE IF NOT EXISTS composer_presets(
            owner TEXT, name TEXT, kind TEXT, settings TEXT, PRIMARY KEY(owner,name))""")
    if body:
        name = title(body["name"])
        if body.get("remove") is True:
            require(set(body) == {"action", "name", "remove"})
            require(
                db.execute("DELETE FROM composer_presets WHERE owner=? AND name=?", (owner, name)).rowcount,
                "Preset unavailable.",
                404,
            )
        else:
            require("remove" not in body and "project_id" in body and "revision" in body)
            score = _snapshot(_row(db, owner, body["project_id"], body["revision"]))
            if "track_id" in body:
                part = find_track(score, body["track_id"])
                kind = "channel"
                data = {key: part[key] for key in MIX}
            else:
                kind = "master"
                data = {key: score[key] for key in ["master_db", "ceiling_db"]}
                data["mastering"] = score.get(
                    "mastering", dict(enabled=False, target_lufs=-14, compression=30)
                )
            require(
                db.execute(
                    "SELECT count(*) FROM composer_presets WHERE owner=? AND name<>?", (owner, name)
                ).fetchone()[0]
                < 128,
                "Preset limit reached.",
                429,
            )
            db.execute(
                "INSERT OR REPLACE INTO composer_presets VALUES(?,?,?,?)",
                (owner, name, kind, json.dumps(data)),
            )
    return [
        dict(name=name, kind=kind, settings=json.loads(data))
        for name, kind, data in db.execute(
            "SELECT name,kind,settings FROM composer_presets WHERE owner=? ORDER BY name COLLATE NOCASE",
            (owner,),
        )
    ]
