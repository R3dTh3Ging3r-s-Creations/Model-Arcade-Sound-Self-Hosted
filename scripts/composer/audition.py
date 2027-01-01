"""Cut a short local listening copy or matched A/B from Composer WAV renders."""

import argparse
import base64
import io
import json
import math
import os
import re
import stat
import wave
from array import array
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

MAX_BYTES = 192 * 1024 * 1024
PEAK = math.floor(32768 * 10 ** (-1 / 20))


def seconds(value):
    if not re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,9})?", value):
        raise argparse.ArgumentTypeError(
            "Use nonnegative decimal seconds, for example 14.125."
        )
    return Decimal(value)


def frames(duration, rate):
    return int((duration * rate).to_integral_value(rounding=ROUND_HALF_UP))


def cut(path, start, length, mono):
    # Reject pipes and devices before touching a WAV header. Only read the selected frames.
    if not path.is_file():
        raise ValueError("Choose a regular local WAV file.")
    with path.open("rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("Choose a local Composer WAV up to 192 MiB.")
        with wave.open(source, "rb") as wav:
            rate = wav.getframerate()
            if (
                wav.getnchannels() != 2
                or wav.getsampwidth() != 2
                or not 8000 <= rate <= 48000
            ):
                raise ValueError("Expected a stereo PCM16 WAV at 8–48 kHz.")
            first, size = frames(start, rate), frames(length, rate)
            if first + size > wav.getnframes():
                raise ValueError(
                    "The excerpt runs past the end of a render. Shorten it or start earlier."
                )
            wav.setpos(first)
            samples = array("h", wav.readframes(size))
    if len(samples) != size * 2:
        raise ValueError("Incomplete WAV data.")
    # wave returns native-endian PCM. Keep stereo linked through the fades and gain changes.
    if mono:
        samples = array(
            "h",
            (
                round((l + r) / 2)
                for l, r in zip(samples[::2], samples[1::2], strict=True)
            ),
        )
    channels = 1 if mono else 2
    fade = round(rate * 0.008)
    for i in range(fade * channels):
        gain = (i // channels) / fade
        samples[i] = round(samples[i] * gain)
        samples[-1 - i] = round(samples[-1 - i] * gain)
    return rate, samples


def audition(args):
    rate, first = cut(args.wav, args.start, args.length, args.mono)
    parts = [first]
    gains = [1.0]
    if args.compare:
        other_rate, second = cut(args.compare, args.start, args.length, args.mono)
        if rate != other_rate:
            raise ValueError("A/B renders must have the same sample rate.")
        parts.append(second)
        gains.append(1.0)
        if not args.raw_levels:
            # Equal sample counts cancel from the RMS ratio. Attenuate only.
            levels = [math.sqrt(sum(v * v for v in part)) for part in parts]
            if min(levels) > 0:
                gains = [min(levels) / level for level in levels]

    peak = max(
        max(map(abs, part)) * gain for part, gain in zip(parts, gains, strict=True)
    )
    guard = min(1, PEAK / peak) if peak else 1
    channels = 1 if args.mono else 2
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((channels, 2, rate, 0, "NONE", ""))
        for i, part in enumerate(parts):
            if i:
                wav.writeframesraw(bytes((rate // 2) * channels * 2))
            gain = gains[i] * guard
            if gain != 1:
                part = array("h", (round(v * gain) for v in part))
            wav.writeframesraw(part.tobytes())
    return output.getvalue()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", type=Path, help="local WAV returned by composer_render")
    parser.add_argument(
        "--start",
        required=True,
        type=seconds,
        help="seconds from the start of the render",
    )
    parser.add_argument(
        "--length",
        required=True,
        type=seconds,
        help="seconds per excerpt, from 1 to 15",
    )
    parser.add_argument(
        "--compare", type=Path, metavar="B.wav", help="play B after A at matched RMS"
    )
    parser.add_argument(
        "--raw-levels", action="store_true", help="preserve relative A/B levels"
    )
    parser.add_argument(
        "--mono", action="store_true", help="average left and right before comparison"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--json", action="store_true", help="emit one MCP audio content block to stdout"
    )
    mode.add_argument("-o", "--output", type=Path, help="write a new local WAV")
    args = parser.parse_args(argv)
    if not 1 <= args.length <= 15:
        parser.error("Length must be between 1 and 15 seconds.")
    if args.raw_levels and not args.compare:
        parser.error("--raw-levels requires --compare.")
    try:
        raw = audition(args)
        if args.json:
            block = {
                "type": "audio",
                "mimeType": "audio/wav",
                "data": base64.b64encode(raw).decode("ascii"),
            }
            print(json.dumps(block, separators=(",", ":")))
        else:
            with open(
                args.output,
                "xb",
                opener=lambda path, flags: os.open(path, flags, 0o600),
            ) as target:
                target.write(raw)
    except (OSError, ValueError, EOFError, wave.Error) as exc:
        parser.error(str(exc) or "Incomplete WAV header.")


if __name__ == "__main__":
    main()
