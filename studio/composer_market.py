"""Downloadable, reviewed recordings. One private market root per shared Sound catalog."""

from contextlib import closing, contextmanager
import fcntl
from functools import lru_cache
import hashlib
from http.client import HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import stat
from tempfile import TemporaryDirectory
import threading
from time import monotonic
from urllib.parse import quote

from .composer import PROGRAMS, ScoreError, instruments, new_track, number, require, fields
from .composer_offers import OFFERS, Scale, ScaleOffer
from .composer_sfz import _root as sfizz_root, render_patch

MIB = 1024**2
MAX_LIMIT_MB = 1024**2
DEFAULT_POLICY = dict(
    limit_mb=16 * 1024, allow_mcp=False, folder="", locations=[], revision=0, reserve_mb=0, upload_mb=44
)
_LOCATION = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}")
_preview_slot = threading.BoundedSemaphore(1)


def _root():
    path = Path(os.environ.get("SOUND_COMPOSER_MARKET", ""))
    if not path.is_absolute():
        return None
    try:
        info = path.lstat()
        if (
            path.resolve(strict=True) == path
            and stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.geteuid()
            and not info.st_mode & 0o077
        ):
            return path
    except (OSError, RuntimeError):
        pass
    return None


def _manager(root, owner):
    if not root or not owner:
        return False
    trusted = os.environ.get("SOUND_COMPOSER_MANAGER")
    if trusted is None:
        path = root / "manager"
        try:
            info = path.lstat()
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or info.st_mode & 0o077
                or info.st_size > 256
            ):
                return False
            trusted = path.read_text().strip()
        except (OSError, UnicodeError):
            return False
    return owner == trusted


def _read(path, default):
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ScoreError("Invalid instrument storage.", 503)
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default
    except (ValueError, OSError):
        raise ScoreError("Cannot read instrument settings.", 503) from None


def _save(path, data):
    import tempfile

    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as tmp:
        temp = Path(tmp.name)
        try:
            json.dump(data, tmp)
            tmp.flush()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def _valid_settings(settings):
    return (
        type(settings.get("allow_mcp")) is bool
        and number(settings.get("limit_mb"), 1, MAX_LIMIT_MB)
        and number(settings.get("reserve_mb"), 0, MAX_LIMIT_MB)
        and number(settings.get("upload_mb"), 1, 44)
        and isinstance(settings.get("folder"), str)
        and (not settings["folder"] or _LOCATION.fullmatch(settings["folder"]))
    )


def _policy(root):
    if not root:
        return DEFAULT_POLICY
    saved = _read(root / "policy.json", DEFAULT_POLICY)
    error = "Invalid instrument storage policy."
    require(isinstance(saved, dict) and saved.keys() >= {"limit_mb", "allow_mcp"}, error, 503)
    settings = DEFAULT_POLICY | saved
    locations = settings["locations"]
    require(
        _valid_settings(settings)
        and number(settings["revision"], 0, 2**53 - 1)
        and isinstance(locations, list)
        and len(locations) <= 32
        and all(isinstance(n, str) and _LOCATION.fullmatch(n) for n in locations)
        and len(set(locations)) == len(locations)
        and (not settings["folder"] or settings["folder"] in locations),
        error,
        503,
    )
    return settings


def _location(root, name, *, create=False):
    """Each registered directory is dedicated to this catalog. Never follow a link."""
    if not name:
        return root
    require(isinstance(name, str) and _LOCATION.fullmatch(name), "Choose a simple folder name.")
    path = root
    for component in ("locations", name):
        path = path / component
        if create:
            path.mkdir(mode=0o700, exist_ok=True)
        try:
            info = path.lstat()
        except OSError:
            raise ScoreError("An instrument location is missing. Check the storage mount.", 503) from None
        require(
            stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o077,
            "Use a private, service-owned instrument directory without symbolic links.",
            503,
        )
    # A detached mount can leave an empty, otherwise valid service directory.
    marker = path / ".sound-location"
    if create and not any(path.iterdir()):
        with marker.open("x") as f:
            f.write(name)
    if create:
        require(set(path.iterdir()) == {marker}, "Choose an empty folder for new instruments.", 409)
    try:
        valid = _stamp(marker)[-1] == len(name) and marker.read_bytes() == name.encode()
    except (OSError, RuntimeError):
        valid = False
    require(valid, "Instrument location changed. Check the storage mount.", 503)
    return path


def _bases(root, settings):
    return {"": root, **{n: _location(root, n) for n in settings["locations"]}}


def _destination(root, key=None):
    settings = _policy(root)
    if key is not None:
        found = [base for base in _bases(root, settings).values() if (base / key).exists()]
        require(len(found) <= 1, "Duplicate instrument folders. Check storage.", 409)
        if found:
            return found[0]
    return _location(root, settings["folder"])


def upload_limit():
    from .composer_assets import MAX_FILE

    return min(MAX_FILE, _policy(_root())["upload_mb"] * MIB)


def _stamp(path):
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
        raise RuntimeError("Invalid instrument file.")
    return s.st_dev, s.st_ino, s.st_ctime_ns, s.st_size


def _sample_name(index, sample):
    suffix = ".wav" if isinstance(sample, Scale) else Path(sample.path).suffix.lower()
    require(suffix in (".flac", ".wav", ".ogg"), "Unsupported sample format.", 503)
    return f"note{index:03}{suffix}"


def _scale_regions(index, sample, preview):
    # Overlapping velocity crossfades blend adjacent recordings. Alternate
    # strings only where the same key has two independent performances.
    dynamic = {
        "pp": "xfout_lovel=47 xfout_hivel=70",
        "mf": "xfin_lovel=47 xfin_hivel=70 xfout_lovel=84 xfout_hivel=106",
        "ff": "xfin_lovel=84 xfin_hivel=106",
    }[sample.dynamic]
    for cut in sample.cuts:
        # Each preview loads just one scale, with no missing alternates.
        if preview and not cut.low <= sample.pitch <= cut.high:
            continue
        length = cut.end - cut.offset
        cycle = ""
        if cut.alternate and not preview:
            cycle = f" seq_length=2 seq_position={cut.alternate}"
        yield (
            f"<region> sample={_sample_name(index, sample)} pitch_keycenter={cut.pitch} "
            f"lokey={cut.low} hikey={cut.high} offset={cut.offset} end={cut.end} "
            f"tune={cut.tune} volume={cut.gain_db} ampeg_attack=0.009 amp_veltrack=74 "
            f"loop_mode=loop_continuous loop_start={cut.offset + length // 3} "
            f"loop_end={cut.end - length // 5} loop_crossfade=0.08"
            + ("" if preview else " " + dynamic + cycle)
        )


def _map(offer, samples):
    lines = ["<control>", "hint_ram_based=1", f"<group> ampeg_release={offer.release_ms / 1000:.3f}"]
    for i, sample in enumerate(samples):
        if isinstance(sample, Scale):
            lines.extend(_scale_regions(i, sample, len(samples) == 1))
            continue
        lines.append(
            f"<region> sample={_sample_name(i, sample)} pitch_keycenter={sample.pitch} "
            f"lokey={sample.low} hikey={sample.high} tune={sample.tune} volume={sample.gain_db}"
            + (f" offset={sample.offset} ampeg_attack=0.012" if sample.offset else "")
        )
    return ("\n".join(lines) + "\n").encode()


def _source(offer):
    if isinstance(offer, ScaleOffer):
        return offer.source
    return f"https://github.com/{offer.repo}/tree/{offer.commit}"


def _recording(sample):
    if isinstance(sample, Scale):
        return {**sample._asdict(), "cuts": [c._asdict() for c in sample.cuts]}
    # Preserve receipts from before leading silence was trimmed.
    return {k: v for k, v in sample._asdict().items() if k != "offset" or v}


def _receipt(key):
    offer = OFFERS[key]
    return (
        json.dumps(
            dict(
                instrument=key,
                source=_source(offer),
                attribution=offer.attribution,
                license=offer.license if isinstance(offer, ScaleOffer) else "CC0-1.0",
                samples=[_recording(s) for s in offer.samples],
            ),
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    ).encode()


@lru_cache(maxsize=128)
def _verified(folder, key, stamps):
    offer = OFFERS[key]
    if (folder / "instrument.sfz").read_bytes() != _map(offer, offer.samples) or (
        folder / "receipt.json"
    ).read_bytes() != _receipt(key):
        return False
    for i, sample in enumerate(offer.samples):
        with (folder / _sample_name(i, sample)).open("rb") as f:
            expected = sample.wav_sha256 if isinstance(sample, Scale) else sample.sha256
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                return False
    return True


def verified_patch(key):
    root = _root()
    if root is None or key not in OFFERS:
        raise RuntimeError("Instrument storage unavailable.")
    folder = _destination(root, key) / key
    names = ["instrument.sfz", "receipt.json"] + [
        _sample_name(i, s) for i, s in enumerate(OFFERS[key].samples)
    ]
    try:
        if (
            stat.S_ISDIR(folder.lstat().st_mode)
            and set(os.listdir(folder)) == set(names)
            and _verified(folder, key, tuple(_stamp(folder / name) for name in names))
        ):
            return folder / "instrument.sfz"
    except OSError:
        pass
    raise RuntimeError("Instrument failed verification.")


def installed(key):
    try:
        return bool(sfizz_root() and verified_patch(key))
    except (RuntimeError, ScoreError, OSError):
        return False


def _middle(offer):
    return offer.samples[len(offer.samples) // 2]


def voice(key, ready):
    offer = OFFERS[key]
    return dict(
        id=key,
        name=offer.name,
        category=offer.category,
        tags=offer.tone.split(),
        description=offer.tone.capitalize(),
        pack="Iowa MIS" if isinstance(offer, ScaleOffer) else offer.repo.split("/")[0],
        engine="sfizz",
        license=offer.license if isinstance(offer, ScaleOffer) else "CC0 1.0",
        attribution=offer.attribution,
        source=_source(offer),
        installed=ready,
        low=min(s.low for s in offer.samples),
        high=max(s.high for s in offer.samples),
        preview_pitch=_middle(offer).pitch,
        pizzicato=False,
        percussion=False,
    )


def _bytes(key):
    return sum(s.size for s in OFFERS[key].samples)


def _installed_bytes(key):
    offer = OFFERS[key]
    size = sum(s.wav_bytes if isinstance(s, Scale) else s.size for s in offer.samples)
    return size + len(_map(offer, offer.samples)) + len(_receipt(key))


def _folder_size(root):
    if not root:
        return 0
    total = 0
    for key in OFFERS:
        folder = root / key
        if folder.is_symlink():
            raise ScoreError("Invalid instrument storage.", 503)
        if folder.is_dir():
            try:
                total += sum(f.lstat().st_size for f in folder.iterdir())
            except FileNotFoundError:
                # Removal atomically moved the pack during a catalog read.
                continue
    return total


def _used(root):
    return sum(_folder_size(folder) for folder in _bases(root, _policy(root)).values()) if root else 0


def _disk_budget(root, base=None):
    if not root:
        return 0, 0
    policy = _policy(root)
    disk = shutil.disk_usage(base or _location(root, policy["folder"]))
    reserve = max(256 * MIB, min(disk.total // 50, 12 * 1024 * MIB), policy["reserve_mb"] * MIB)
    return disk.free, reserve


def _usage(root):
    used = _used(root)
    policy = _policy(root)
    free, reserve = _disk_budget(root)
    available = max(0, min(free - reserve, MIB * policy["limit_mb"] - used))
    return dict(
        limit_mb=policy["limit_mb"],
        allow_mcp=policy["allow_mcp"],
        revision=policy["revision"],
        used_bytes=used,
        available_bytes=available,
        max_limit_mb=MAX_LIMIT_MB,
        reserve_bytes=reserve,
    )


def status(owner, author, access):
    from importlib.util import find_spec
    from .composer_assets import BLOCK
    from .composer_clock import MAX_SECONDS

    root = _root()
    storage = _usage(root)
    storage.update(enabled=bool(root and sfizz_root()), can_manage=_allowed(root, owner, author, access))
    from .composer_catalog import metadata

    return dict(
        storage=storage,
        engines=dict(
            sfizz=bool(sfizz_root()),
            fluidsynth=metadata("piano")["installed"],
            numpy=find_spec("numpy") is not None,
            scipy=find_spec("scipy") is not None,
            transcription=bool(os.environ.get("SOUND_COMPOSER_PITCH_PYTHON")),
        ),
        limits=dict(
            upload_bytes=upload_limit(),
            block_bytes=BLOCK,
            score_seconds=MAX_SECONDS,
            passage_seconds=30,
            listen_seconds=8,
        ),
    )


def _storage(store, root, owner, author, body, access):
    def check():
        require(
            author == "Studio" and _manager(root, owner) and access(),
            "Storage setup requires the Library manager in Studio.",
            403,
        )

    check()
    if "settings" in body:
        changes = body["settings"]
        fields(changes, ("expected_revision", "limit_mb", "allow_mcp", "folder", "reserve_mb", "upload_mb"))
        require(
            _valid_settings(changes) and number(changes["expected_revision"], 0, 2**53 - 1),
            "Check the location, instrument budget, reserve and import limit.",
        )
        with _exclusive(root, "transfer"), _exclusive(root, "settings"):
            check()
            saved = _policy(root)
            require(
                saved["revision"] == changes["expected_revision"],
                "Storage settings changed elsewhere. Refresh before saving.",
                409,
            )
            require(changes["limit_mb"] * MIB >= _used(root), "This limit is below installed storage.", 422)
            name = changes["folder"]
            if name and name not in saved["locations"]:
                require(len(saved["locations"]) < 32, "Use one of the 32 existing locations.", 422)
                _location(root, name, create=True)
                saved["locations"] = [*saved["locations"], name]
            saved.update({k: v for k, v in changes.items() if k != "expected_revision"})
            saved["revision"] += 1
            check()
            _save(root / "policy.json", saved)

    settings = _policy(root)
    locations = []
    for name, base in _bases(root, settings).items():
        disk = shutil.disk_usage(base)
        locations.append(
            dict(
                folder=name,
                path=str(base),
                used_bytes=_folder_size(base),
                free_bytes=disk.free,
                total_bytes=disk.total,
            )
        )
    result = status(owner, author, access)
    result["policy"] = result.pop("storage") | {k: settings[k] for k in ("folder", "reserve_mb", "upload_mb")}
    check()
    result.update(
        locations=locations,
        catalog=str(store.path),
        masters=str(store.master_root),
        active=_transfer(root).get("instrument"),
    )
    return result


def _lock(root, name="transfer"):
    handle = os.fdopen(
        os.open(root / (name + ".lock"), os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600), "a"
    )
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


@contextmanager
def _exclusive(root, name):
    handle = _lock(root, name)
    require(handle, "Another instrument operation is underway.", 409)
    with handle:
        yield


def _progress(root, key, state, received=0, error=""):
    data = dict(instrument=key, state=state, received_bytes=received, error=error)
    _save(root / "transfer.json", data)


def _transfer(root):
    if not root:
        return {}
    state = _read(root / "transfer.json", {})
    if state.get("state") in ("downloading", "checking"):
        lock = _lock(root)
        if lock:
            with lock:
                # A server restart releases the OS lock, leaving an interrupted receipt.
                state = _read(root / "transfer.json", {})
                if state.get("state") in ("downloading", "checking"):
                    state.update(state="failed", error="Interrupted download. Try installing again.")
    return state


def _in_use(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='composer_v1'").fetchone():
        return set()
    from .composer_performance import FAMILY, patches

    # Any prior version, including an archived performance, can still be restored.
    used = set()
    for key, data in db.execute("""SELECT json_extract(t.value,'$.instrument'), t.value
                  FROM composer_v1 AS v,json_each(v.score,'$.tracks') AS t"""):
        used.add(key)
        if key in OFFERS and key in FAMILY:
            used.update(patches(json.loads(data)))
    return used


def _allowed(root, owner, author, access):
    return bool(_manager(root, owner) and (author == "Studio" or _policy(root)["allow_mcp"]) and access())


def _row(instrument, ready, enabled, state, protected):
    key = instrument["id"]
    managed = key in OFFERS
    partial = managed and state.get("instrument") == key and not ready
    name = "installed" if ready else "available" if managed and enabled else "unavailable"
    error = ""
    received = _bytes(key) if managed and ready else 0
    if partial:
        name = state["state"]
        received = state["received_bytes"]
        error = state["error"]
    return dict(
        **instrument,
        managed=managed,
        state=name,
        error=error,
        preview=bool(ready or managed and enabled),
        protected=not managed or key in protected,
        download_bytes=_bytes(key) if managed else 0,
        preview_bytes=_middle(OFFERS[key]).size if managed and not ready else 0,
        received_bytes=received,
        storage_bytes=_installed_bytes(key) if managed else 0,
    )


def _catalog(store, owner, author, access, body):
    root = _root()
    enabled = bool(root and sfizz_root())
    policy = dict(**_usage(root), enabled=enabled, can_manage=_allowed(root, owner, author, access))
    state = _transfer(root)
    active = state.get("instrument") if state.get("state") in ("checking", "downloading") else None
    info = dict(policy=policy, active=active)
    key = body.get("instrument")
    voices = {i["id"]: i for i in instruments(downloadable=True) if i["id"] != "audio"}
    protected = set()
    if any(voices[k]["installed"] for k in OFFERS):
        with closing(store._connect()) as db:
            protected = _in_use(db)

    def row(i):
        data = _row(i, i["installed"], enabled, state, protected)
        if (
            root
            and data["state"] not in ("downloading", "checking")
            and data["managed"]
            and not data["installed"]
            and (_destination(root, i["id"]) / i["id"]).exists()
        ):
            data.update(
                state="failed", error="Local samples failed integrity verification. Reinstall to repair."
            )
        return data

    if key:
        require(key in voices, "Unknown instrument.", 404)
        return dict(instrument=row(voices[key]), **info)
    query = body.get("query", "")
    category = body.get("category", "")
    availability = body.get("availability", "all")
    require(
        all(isinstance(v, str) and len(v) <= 100 for v in (query, category))
        and availability in ("all", "installed", "downloadable")
    )
    matches = []
    for i in voices.values():
        terms = " ".join(
            [
                i[k]
                for k in ("id", "name", "category", "pack", "description", "engine", "license", "attribution")
            ]
            + i["tags"]
        ).casefold()
        if (
            all(term in terms for term in query.casefold().split())
            and (not category or category.casefold() == i["category"].casefold())
            and (
                availability == "all"
                or (availability == "installed" and i["installed"])
                or (availability == "downloadable" and i["id"] in OFFERS and not i["installed"])
            )
        ):
            matches.append(row(i))
    return dict(instruments=matches, **info)


def _convert_scale(sample, target):
    """Rewrap only digest-verified mono PCM from the reviewed Iowa AIFF files."""
    from array import array
    import sys
    import wave

    data = target.read_bytes()
    offset = data.find(b"SSND") + 16
    frames = int.from_bytes(data[22:26], "big")
    require(
        data[:4] == b"FORM"
        and data[8:16] == b"AIFFCOMM"
        and data[20:22] == b"\0\1"
        and data[26:36] == bytes.fromhex("0010400eac4400000000")
        and offset in (54, 106)
        and data[offset - 8 : offset] == bytes(8)
        and offset + 2 * frames <= len(data)
        and 2 * frames + 44 == sample.wav_bytes,
        "Unexpected orchestral recording format.",
        503,
    )
    pcm = array("h", data[offset : offset + 2 * frames])
    if sys.byteorder == "little":
        pcm.byteswap()
    with wave.open(str(target), "wb") as wav:
        wav.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
        wav.writeframes(pcm)
    with target.open("rb") as stream:
        require(
            hashlib.file_digest(stream, "sha256").hexdigest() == sample.wav_sha256,
            "Recording conversion failed integrity verification.",
            503,
        )


def _download(offer, sample, target, deadline):
    """Only pinned audio from the two reviewed hosts. No redirects or remote maps."""
    require(0 < sample.size <= 32 * MIB, "Invalid recording size.", 503)
    if isinstance(offer, ScaleOffer):
        require(
            isinstance(sample, Scale)
            and re.fullmatch(
                r"sound files/MIS/(?:Strings/(?:violin|cello)|Woodwinds/oboe|Brass/frenchhorn)/[A-Za-z0-9.]+\.aiff",
                sample.path,
            ),
            "Invalid scale manifest.",
            503,
        )
        host, url = "theremin.music.uiowa.edu", "/" + quote(sample.path)
    else:
        require(
            re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+", offer.repo)
            and re.fullmatch("[a-f0-9]{40}", offer.commit),
            "Invalid recording manifest.",
            503,
        )
        host, url = "raw.githubusercontent.com", f"/{offer.repo}/{offer.commit}/{quote(sample.path)}"
    conn = HTTPSConnection(host, timeout=12)
    try:
        conn.request("GET", url, headers={"User-Agent": "Model-Arcade-Sound/7"})
        response = conn.getresponse()
        require(
            response.status == 200
            and response.getheader("Content-Encoding") in (None, "identity")
            and response.getheader("Content-Length") in (None, str(sample.size)),
            "Sample download unavailable. Try again.",
            503,
        )
        digest = hashlib.sha256()
        size = 0
        with target.open("xb") as dest:
            while size <= sample.size:
                require(monotonic() < deadline, "Sample download timed out.", 503)
                block = response.read(min(65536, sample.size + 1 - size))
                if not block:
                    break
                digest.update(block)
                dest.write(block)
                size += len(block)
        require(
            size == sample.size and digest.hexdigest() == sample.sha256,
            "Recording failed integrity verification.",
            503,
        )
    finally:
        conn.close()
    if isinstance(sample, Scale):
        _convert_scale(sample, target)


def _audition(key, pitch, patch=None):
    from . import composer_audio as audio
    import numpy as np

    track = new_track("preview", "Preview", "piano" if patch else key)
    track["notes"] = [dict(pitch=pitch, start=0, length=1440, velocity=96)]
    timing = dict(bpm=120, beats=4, unit=4)
    frames = audio.RATE * 3
    require(audio._slot.acquire(timeout=5), "Composer is rendering. Try again shortly.", 429)
    try:
        if patch:
            score = dict(**timing, bars=1, tracks=[track])
            data = render_patch(key, patch, audio.midi(score), frames)
        else:
            data = audio._synth(timing, track, frames)
        peak = float(np.max(np.abs(data)))
        require(np.isfinite(peak) and peak > 0.0001, "This note could not be played.", 503)
        # Normalize audition level only. The score and keyboard bank retain
        # the instrument gain chosen for layering in a full arrangement.
        return audio._wav(data * min(10, 0.45 / peak))
    finally:
        audio._slot.release()


def _preview(key):
    if key not in OFFERS:
        item = next((i for i in instruments() if i["id"] == key), None)
        require(item and item["installed"], "Preview unavailable.", 404)
        return _audition(key, item["preview_pitch"])
    offer = OFFERS[key]
    sample = _middle(offer)
    if installed(key):
        try:
            return _audition(key, sample.pitch, verified_patch(key))
        except RuntimeError as exc:
            raise ScoreError("The installed sample is unavailable.", 503) from exc
    require(_root() and sfizz_root(), "Instrument previews are unavailable.", 503)
    require(_preview_slot.acquire(blocking=False), "Another preview is loading.", 429)
    try:
        with TemporaryDirectory(prefix="composer-preview-") as d:
            folder = Path(d)
            _download(offer, sample, folder / _sample_name(0, sample), monotonic() + 30)
            patch = folder / "preview.sfz"
            patch.write_bytes(_map(offer, (sample,)))
            return _audition(key, sample.pitch, patch)
    except (RuntimeError, HTTPException, OSError) as exc:
        raise ScoreError("Could not load this sample preview.", 503) from exc
    finally:
        _preview_slot.release()


def _check_capacity(root, key, *, staged=False):
    size = _installed_bytes(key)
    require(
        _used(root) + size <= _policy(root)["limit_mb"] * MIB,
        "Instrument storage limit reached. Free space or increase the limit.",
        422,
    )
    free, reserve = _disk_budget(root, _destination(root, key))
    require(free >= reserve + (0 if staged else size), "Insufficient disk space.", 422)


def _install(root, key, handle, authorized):
    """A single OS lock covers staging through publication, including across processes."""
    offer = OFFERS[key]
    received = 0
    stage = None
    try:
        base = _destination(root, key)
        stage = base / ".partial"
        for scratch in (stage, base / ".removed"):
            if scratch.exists():
                shutil.rmtree(scratch)
        stage.mkdir(mode=0o700)
        deadline = monotonic() + 240
        for index, sample in enumerate(offer.samples):
            require(authorized(), "Installation permission changed.", 403)
            free, reserve = _disk_budget(root, base)
            require(free >= reserve + sample.size, "Insufficient disk space.", 422)
            _download(offer, sample, stage / _sample_name(index, sample), deadline)
            received += sample.size
            _progress(root, key, "downloading", received)
        _progress(root, key, "checking", received)
        patch = stage / "instrument.sfz"
        patch.write_bytes(_map(offer, offer.samples))
        (stage / "receipt.json").write_bytes(_receipt(key))
        _audition(key, _middle(offer).pitch, patch)
        with _exclusive(root, "settings"):
            _check_capacity(root, key, staged=True)
            require(authorized(), "Installation permission changed.", 403)
            if (base / key).exists():
                # Only reached when a damaged pack needs repair.
                _retire(base, key)
            stage.rename(base / key)
            _save(root / "transfer.json", {})
    except Exception as exc:
        message = (
            str(exc)
            if isinstance(exc, ScoreError)
            else "Download or playback check failed. Retry installation."
        )
        _progress(root, key, "failed", received, message)
    finally:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
        handle.close()


def _begin(root, key, authorized):
    if installed(key):
        return
    handle = _lock(root)
    if handle is None:
        require(_transfer(root).get("instrument") == key, "Another download is underway.", 409)
        return
    try:
        if installed(key):
            handle.close()
            return
        _check_capacity(root, key)
        _progress(root, key, "downloading")
        threading.Thread(
            target=_install, args=(root, key, handle, authorized), name="sound-instrument", daemon=True
        ).start()
    except BaseException:
        handle.close()
        raise


def _retire(root, key):
    folder = root / key
    require(not folder.is_symlink() and folder.is_dir(), "Invalid instrument storage.", 503)
    expected = {"receipt.json", "instrument.sfz"} | {
        _sample_name(i, s) for i, s in enumerate(OFFERS[key].samples)
    }
    require(
        set(os.listdir(folder)) <= expected
        and all(stat.S_ISREG(p.lstat().st_mode) for p in folder.iterdir()),
        "Unexpected files. Ask the server operator to review this instrument.",
        409,
    )
    trash = root / ".removed"
    if trash.exists():
        shutil.rmtree(trash)
    folder.rename(trash)
    shutil.rmtree(trash)


def _remove(store, root, key, authorized):
    with _exclusive(root, "transfer"), _exclusive(root, "settings"):
        with store._write() as db:
            require(key not in _in_use(db), "This instrument belongs to a saved project or version.", 409)
            require(authorized(), "Instrument permission changed.", 403)
            base = _destination(root, key)
            if (base / key).exists():
                _retire(base, key)
            if _read(root / "transfer.json", {}).get("instrument") == key:
                _save(root / "transfer.json", {})


def marketplace(store, owner, author, body, access):
    action = body["action"]
    root = _root()
    key = body.get("instrument")
    if action == "instrument_storage":
        return _storage(store, root, owner, author, body, access)
    if action not in ("instrument_search", "instrument_policy"):
        require(
            isinstance(key, str) and key != "audio" and (key in OFFERS or key in PROGRAMS),
            "Unknown instrument.",
            404,
        )
    if action == "instrument_preview":
        return _preview(key)

    def authorized():
        return _allowed(root, owner, author, access)

    if action == "instrument_policy":
        require(author == "Studio" and authorized(), "Only the browser Library manager can set policy.", 403)
        settings = dict(limit_mb=body["limit_mb"], allow_mcp=body["allow_mcp"])
        require(
            number(settings["limit_mb"], 1, MAX_LIMIT_MB) and type(settings["allow_mcp"]) is bool,
            f"Choose a limit of 1 to {MAX_LIMIT_MB:,} MiB.",
        )
        with _exclusive(root, "settings"):
            require(settings["limit_mb"] * MIB >= _used(root), "This limit is below installed storage.", 422)
            require(authorized(), "Instrument permission changed.", 403)
            prior = _policy(root)
            if "expected_revision" in body:
                require(
                    number(body["expected_revision"], 0, 2**53 - 1)
                    and body["expected_revision"] == prior["revision"],
                    "Storage settings changed elsewhere. Refresh before saving.",
                    409,
                )
            _save(root / "policy.json", prior | settings | {"revision": prior["revision"] + 1})
    if action in ("instrument_install", "instrument_remove"):
        require(authorized(), "Instrument management requires the Library manager's permission.", 403)
        require(key in OFFERS, "Operator instruments are managed separately.", 422)
        if action == "instrument_install":
            require(sfizz_root(), "Install sfizz before downloading instruments.", 503)
            _begin(root, key, authorized)
        else:
            _remove(store, root, key, authorized)
    return _catalog(store, owner, author, access, body)
