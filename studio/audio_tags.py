"""Embed allowlisted display metadata in a new WAV or MP3 download."""
from io import BytesIO
import math
from pathlib import Path
from struct import pack
import subprocess
from tempfile import TemporaryDirectory
import wave

from .master_files import MAX_MASTER_SECONDS


def _chunk(kind, data):
    return kind + pack("<I",len(data)) + data + bytes(len(data) % 2)


def tagged_wav(source, meta, *, sample_bytes=2):
    """Rebuild a PCM WAV so untrusted metadata from the source cannot escape."""
    fields = ((b"INAM",meta["title"]), (b"IART",meta["artist"]), (b"ICRD",meta["year"]))
    try:
        with wave.open(BytesIO(source),"rb") as original:
            count = original.getnframes()
            pcm = original.readframes(count)
            if (original.getsampwidth() != sample_bytes or original.getnchannels() not in (1,2)
                    or not count or len(pcm) != count * original.getnchannels() * sample_bytes):
                raise ValueError("Invalid PCM samples")
            channels, rate = original.getnchannels(), original.getframerate()
            alignment = channels * sample_bytes
            fmt = _chunk(b"fmt ",pack("<HHIIHH",1,channels,rate,rate*alignment,alignment,sample_bytes*8))
    except (wave.Error, EOFError) as exc:
        raise ValueError("Invalid WAV") from exc
    info = _chunk(b"LIST", b"INFO"+b"".join(
        _chunk(key,str(value).encode("utf-8")+bytes(1)) for key,value in fields if value))
    # Put INFO before PCM so streaming decoders can read tags before the samples.
    return _chunk(b"RIFF",b"WAVE"+fmt+info+_chunk(b"data",pcm))


def has_mp3(encoder):
    try:
        result = subprocess.run([encoder,"-hide_banner","-encoders"], timeout=3, check=True,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        return any(len(parts)>1 and parts[1]==b"libmp3lame"
                   for parts in (line.split() for line in result.stdout.splitlines()))
    except (OSError,subprocess.SubprocessError):
        return False


class Mp3EncodingTimeout(ValueError):
    """A valid local MP3 conversion exceeded its duration-specific budget."""


def _mp3_budget(clean_wav):
    with wave.open(BytesIO(clean_wav),"rb") as source:
        rate, frames = source.getframerate(), source.getnframes()
        if (not 1 <= rate <= 48_000 or not 1 <= frames <= MAX_MASTER_SECONDS*rate
                or source.getnchannels() not in (1,2) or source.getsampwidth() != 2):
            raise ValueError("Unexpected MP3 input format or duration")
        return max(4, 4+math.ceil(frames/rate/20))


def encode_mp3(encoder, clean_wav):
    # Input stays a clean pipe. The app owns both the directory and filename;
    # a seekable muxer output can write the Xing header for duration/seeking.
    try:
        budget = _mp3_budget(clean_wav)
        with TemporaryDirectory(prefix="studio-mp3.") as folder:
            target = Path(folder) / "encoded.mp3"
            subprocess.run(
                [encoder,"-nostdin","-hide_banner","-loglevel","error","-threads","1",
                 "-protocol_whitelist","pipe","-f","wav","-i","pipe:0","-map","0:a:0",
                 "-map_metadata","0","-threads","1","-c:a","libmp3lame","-q:a","3",
                 "-id3v2_version","3","-write_xing","1","-f","mp3",str(target)],
                input=clean_wav, check=True, timeout=budget, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE)
            size = target.stat().st_size
            if not 3 <= size <= len(clean_wav)+65536:
                raise ValueError("Unexpected MP3 result")
            payload = target.read_bytes()
    except subprocess.TimeoutExpired as exc:
        raise Mp3EncodingTimeout("Local MP3 encoder timed out") from exc
    except (OSError,subprocess.SubprocessError,wave.Error,EOFError) as exc:
        raise ValueError("MP3 encoder failed") from exc
    if not payload.startswith(b"ID3") or len(payload) != size:
        raise ValueError("Unexpected MP3 result")
    return payload
