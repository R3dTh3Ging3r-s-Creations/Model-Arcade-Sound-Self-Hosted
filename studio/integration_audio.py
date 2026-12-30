"""Non-destructive Studio integration exports using the canonical media renderers."""
from collections import OrderedDict
import math
import re
import subprocess
import threading
import struct

from .media_guard import hold_media

from io import BytesIO
import wave

from .audio_tags import encode_mp3, tagged_wav
from .master_files import MAX_MASTER_BYTES, MasterStore
from .sfx_edits import (Edit, MAX_AUDITION_BYTES, RepeatedLoopTooLarge,
                        RIFF_HEADER_BYTES, audition_frames, loop_tile_frames,
                        render_edit, render_repeated_loop_wav, repeated_loop_frames)
from .sfx_master import SfxMasterStore


class AudioUnavailable(ValueError):
    """The owned source is no longer available."""


def parse_loop(body):
    fields = {"mode", "start_frame", "end_frame", "overlap_frames"}
    if not isinstance(body, dict) or not fields <= body.keys():
        raise ValueError("Invalid loop settings")
    mode = body["mode"]
    if mode == "preview":
        permitted = (fields | {"repeats"},)
    elif mode == "tile":
        permitted = (fields,)
    elif mode == "repeat":
        permitted = (fields | {"count"}, fields | {"target_frames"})
    else:
        raise ValueError("Unknown loop output")
    if body.keys() not in permitted or any(type(v) is not int for k, v in body.items() if k != "mode"):
        raise ValueError("Expected integer loop geometry")
    return (mode, {k: body[k] for k in ("start_frame", "end_frame")}, body["overlap_frames"],
            body.get("repeats", 1), {key: body[key] for key in ("count", "target_frames") if key in body})


def playback_shape(raw):
    with wave.open(BytesIO(raw), "rb") as wav:
        return wav.getnframes(), wav.getframerate(), wav.getnchannels()


def render_loop(store, owner, job, params):
    mode, positions, overlap, passes, repeat = params
    master = store.job_master(owner, job)
    source = None
    if master is None:
        source = store.audio(owner, job)
        if source is None:
            raise AudioUnavailable
        frames, rate, channels = playback_shape(source)
    else:
        frames, rate, channels = master.frames, master.sample_rate, master.channels
    edit = Edit.parse(positions, frames)
    selection = edit.end_frame - edit.start_frame
    count = (audition_frames(selection, rate, passes, overlap) if mode == "preview"
             else loop_tile_frames(selection, rate, overlap))
    if mode == "repeat":
        repeated_loop_frames(count, rate, channels, **repeat)
    elif mode == "preview" and count * channels * 2 + RIFF_HEADER_BYTES > MAX_AUDITION_BYTES:
        raise RepeatedLoopTooLarge
    opts = {"overlap_frames": overlap, "repeats": passes, "loop_tile": mode != "preview"}
    if master is not None:
        preview = SfxMasterStore(MasterStore(store.master_root)).edit(master, positions, **opts)
    else:
        preview = render_edit(source, positions, **opts)
    return render_repeated_loop_wav(preview, **repeat) if mode == "repeat" else preview


def render_mp3(store, owner, job, encoder):
    master = store.job_master(owner, job)
    if master is not None:
        with MasterStore(store.master_root).open(master) as source:
            clean = source.read(MAX_MASTER_BYTES + 1)
        if len(clean) != master.size:
            raise AudioUnavailable
    else:
        clean = store.audio(owner, job)
        if clean is None:
            raise AudioUnavailable
    if len(clean) > MAX_MASTER_BYTES:
        raise ValueError("Source exceeds Studio's standard PCM limit")
    # Strip incoming tags before calling the same pinned FFmpeg encoder used
    # by the normal browser export. This encodes playback PCM, not a 24-bit master.
    return encode_mp3(encoder, tagged_wav(clean, {"title": "", "artist": "", "year": None}))


# Meter the immutable playback PCM only. Keep the worker, publication and
# database transactions independent of the analysis process.
_meter_lock = threading.Lock()
_meter_cache = OrderedDict()
_METER_FILTER = ("silencedetect=n=-55dB:d=0.01,"
                 "astats=metadata=0:measure_perchannel=RMS_level:measure_overall=Peak_level+RMS_level,"
                 "ebur128=peak=true:framelog=verbose")


def _clipped_run(pcm, channels):
    # Three consecutive samples on the same channel at the same rail.
    for rail in (b"\xff\x7f", b"\x00\x80"):
        start = 0
        while (pos := pcm.find(rail, start)) != -1:
            step = 2 * channels
            if not pos % 2 and pcm[pos+step:pos+step+2] == pcm[pos+2*step:pos+2*step+2] == rail:
                return True
            start = pos + 1
    return False


def measure_audio(source, recipe, encoder):
    """Measure without changing export gain. Null dB means no measurable level."""
    with wave.open(source, "rb") as wav:
        frames, rate, channels = wav.getnframes(), wav.getframerate(), wav.getnchannels()
        if (channels not in (1, 2) or not 8000 <= rate <= 48000 or wav.getsampwidth() != 2
                or not 0 < frames <= rate * 240):
            raise AudioUnavailable
        pcm = wav.readframes(frames)
        if len(pcm) != frames * channels * 2:
            raise AudioUnavailable
    if not pcm.strip(b"\0"):
        return {"verdict": "unusable", "flags": ["digital_silence"], "peak_dbfs": None,
                "rms_dbfs": None, "true_peak_dbtp": None, "lufs": None, "balance_db": None,
                "leading_ms": round(frames*1000/rate), "trailing_ms": round(frames*1000/rate),
                "join_dbfs": None, "clipping": False}
    if not encoder:
        raise AudioUnavailable
    log = subprocess.run(
        [encoder, "-nostdin", "-hide_banner", "-nostats", "-filter_threads", "1",
         "-f", "s16le", "-ar", str(rate), "-ac", str(channels), "-i", "pipe:0",
         "-af", _METER_FILTER, "-f", "null", "-"], input=pcm, stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE, timeout=25, check=True, env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"}
    ).stderr.decode("ascii", "replace")

    def levels(label):
        values = re.findall(label + r"\s+(-?(?:inf|\d+(?:\.\d+)?))", log)
        if not values:
            raise AudioUnavailable
        return [round(float(v), 6 if label.startswith("silence") else 2) if math.isfinite(float(v)) else None for v in values]

    peak, true_peak, loudness = (levels(label)[-1] for label in ("Peak level dB:", "Peak:", "I:"))
    rms = levels("RMS level dB:")
    if peak is None or rms[-1] is None or len(rms) != channels + 1:
        raise AudioUnavailable
    leading = trailing = 0
    starts = levels("silence_start:") if "silence_start:" in log else []
    ends = levels("silence_end:") if "silence_end:" in log else []
    if starts and ends:
        if starts[0] == 0:
            leading = round(ends[0] * 1000)
        if ends[-1] >= frames/rate - .005:
            trailing = max(0, round((frames/rate - starts[-1]) * 1000))
    edges = [struct.unpack_from("<"+"h"*channels, pcm, i) for i in (0, -2*channels)]
    jump = max(abs(a-b) for a, b in zip(*edges))
    balance = None
    flags = []
    clipped = peak >= -.01 and _clipped_run(pcm, channels)
    if clipped:
        flags.append("sustained_clipping")
    if true_peak is not None and true_peak > 0:
        flags.append("over_true_peak")
    if channels == 2:
        if None not in rms[:2]:
            balance = round(rms[1] - rms[0], 2)
        if balance is None or abs(balance) >= 12:
            flags.append("channel_imbalance")
    hit = recipe.get("kind") == "sfx" and recipe.get("mode") != "ambience"
    if peak < -45 or (not hit and rms[-1] < -55):
        flags.append("near_silence")
    if hit and leading >= 250:
        flags.append("late_attack")
    if not hit and leading + trailing > 350 * frames/rate:
        flags.append("long_quiet_edges")
    if recipe.get("mode") == "ambience" and jump > 3277:
        flags.append("check_loop_join")
    return {"verdict": "review" if flags else "clear", "flags": flags, "clipping": clipped,
            "peak_dbfs": peak, "rms_dbfs": rms[-1], "true_peak_dbtp": true_peak,
            "lufs": loudness if loudness is not None and loudness > -70 else None,
            "balance_db": balance, "leading_ms": leading, "trailing_ms": trailing,
            "join_dbfs": round(20 * math.log10(jump/32768), 2) if jump else None}


def audio_quality(store, owner, job_id, encoder):
    """Reauthorize before any cache hit. Serialize analysis across web and API."""
    if not _meter_lock.acquire(timeout=4):
        return {"verdict": "pending"}
    try:
        with hold_media(store.master_root):
            job = store.get(owner, job_id)
            if not job or job["status"] != "ready" or store.dedicated_origin(job_id):
                return None
            st = store.path.stat()
            key = (st.st_dev, st.st_ino, owner, job_id, job["attempt"])
            if key in _meter_cache:
                _meter_cache.move_to_end(key)
                return _meter_cache[key]
            master = store.job_master(owner, job_id)
            if master:
                with MasterStore(store.master_root).open(master) as source:
                    result = measure_audio(source, job["recipe"], encoder)
            else:
                raw = store.audio(owner, job_id)
                if not raw:
                    raise AudioUnavailable
                result = measure_audio(BytesIO(raw), job["recipe"], encoder)
            _meter_cache[key] = result
            if len(_meter_cache) > 512:
                _meter_cache.popitem(last=False)
            return result
    except (ValueError, OSError, EOFError, wave.Error, subprocess.SubprocessError):
        return {"verdict": "unavailable"}
    finally:
        _meter_lock.release()
