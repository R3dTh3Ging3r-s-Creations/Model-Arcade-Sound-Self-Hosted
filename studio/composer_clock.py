"""Bar numbers start at one. Ticks and seconds start at zero."""

from bisect import bisect_right
from math import expm1, log1p

PPQ = 480
MAX_SECONDS = 480
MAPS = ("conductor", "sections", "keys")


def validate_maps(score):
    from .composer import SCORE, fields, number, require, title

    for key, names in (
        ("conductor", ("bpm", "beats", "unit", "ramp")),
        ("sections", ("name",)),
        ("keys", ("tonic", "mode")),
    ):
        points = score.get(key, [])
        require(isinstance(points, list) and len(points) <= 128, f"Use at most 128 {key} entries.")
        last = 1 if key == "conductor" else 0
        for p in points:
            fields(p, ("bar", *names))
            require(number(p["bar"], last + 1, score["bars"]), f"Choose distinct, increasing bars for {key}.")
            last = p["bar"]
            if key == "conductor":
                require(
                    all(number(p[k], *SCORE[k]) for k in ("bpm", "beats", "unit"))
                    and p["unit"] in (2, 4, 8, 16)
                    and type(p["ramp"]) is bool,
                    "Check tempo, meter and ramp.",
                )
            elif key == "keys":
                require(
                    number(p["tonic"], 0, 11) and p["mode"] in ("major", "minor"),
                    "Choose a major or minor key.",
                )
            else:
                p["name"] = title(p["name"])


class Clock:
    """A ramp varies BPM linearly with score position. Its integral gives elapsed time."""

    def __init__(self, score):
        self.points = [
            dict(bar=1, bpm=score["bpm"], beats=score["beats"], unit=score["unit"], ramp=False),
            *score.get("conductor", []),
        ]
        self.bars = [p["bar"] for p in self.points]
        self.widths = [p["beats"] * 4 * PPQ // p["unit"] for p in self.points]
        self.starts = [0]
        self.times = [0.0]
        self.slopes = []
        for i, point in enumerate(self.points[1:]):
            n = (point["bar"] - self.bars[i]) * self.widths[i]
            self.slopes.append((point["bpm"] - self.points[i]["bpm"]) / n if point["ramp"] else 0.0)
            end = self.starts[i] + n
            self.times.append(self.seconds(end))
            self.starts.append(end)
        self.slopes.append(0.0)
        self.length = self.bar_start(score.get("bars", 1) + 1)
        self.duration = self.seconds(self.length)

    def bar_start(self, bar):
        i = max(0, bisect_right(self.bars, bar) - 1)
        return self.starts[i] + (bar - self.bars[i]) * self.widths[i]

    def bar_at(self, tick):
        i = max(0, bisect_right(self.starts, tick) - 1)
        return self.bars[i] + int((tick - self.starts[i]) // self.widths[i])

    def at(self, tick):
        i = max(0, bisect_right(self.starts, tick) - 1)
        return dict(
            self.points[i],
            bar=self.bar_at(tick),
            bpm=self.points[i]["bpm"] + (tick - self.starts[i]) * self.slopes[i],
        )

    def seconds(self, tick):
        i = max(0, bisect_right(self.starts, tick) - 1)
        dt = tick - self.starts[i]
        bpm, k = self.points[i]["bpm"], self.slopes[i]
        return self.times[i] + (60 / PPQ) * (log1p(k * dt / bpm) / k if k else dt / bpm)

    def tick(self, seconds):
        i = max(0, bisect_right(self.times, seconds) - 1)
        dt = (seconds - self.times[i]) * PPQ / 60
        k = self.slopes[i]
        return self.starts[i] + self.points[i]["bpm"] * (expm1(k * dt) / k if k else dt)

    def ticks_for_audio(self, seconds):
        import numpy as np

        out = np.empty_like(seconds, dtype=float)
        lo = max(0, bisect_right(self.times, float(seconds[0])) - 1)
        start = 0
        for i in range(lo, len(self.points)):
            stop = len(out) if i + 1 == len(self.points) else np.searchsorted(seconds, self.times[i + 1])
            dt = (seconds[start:stop] - self.times[i]) * PPQ / 60
            k = self.slopes[i]
            out[start:stop] = self.starts[i] + self.points[i]["bpm"] * (np.expm1(k * dt) / k if k else dt)
            if stop == len(out):
                break
            start = stop
        return out
