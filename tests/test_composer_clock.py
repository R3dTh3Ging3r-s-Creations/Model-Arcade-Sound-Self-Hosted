"""Conductor timing and the full-length built-in work."""

import tempfile
import unittest
from math import log
from pathlib import Path
from unittest.mock import patch

from studio.composer import ScoreError, command, new_track
from studio.composer_audio import midi
from studio.composer_clock import Clock
from studio.composer_light import REQUIRED, settings, tracks
from studio.composer_midi import parse_midi
from studio.composer_performance import patches
from studio.queue import Store


def point(bar, bpm=120, beats=3, unit=4, ramp=False):
    return dict(bar=bar, bpm=bpm, beats=beats, unit=unit, ramp=ramp)


class ClockTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Store(Path(directory.name) / "scores.sqlite")
        self.score = command(
            self.db, "member", "Studio", dict(action="create", title="Times", template="empty")
        )
        self.cfg = dict(
            bars=6,
            bpm=60,
            beats=4,
            unit=4,
            conductor=[point(3, ramp=True), point(4, 80, 7, 8), point(6, 60, 6, 8, True)],
            sections=[dict(bar=1, name="Overture"), dict(bar=3, name="夜" * 80)],
            keys=[dict(bar=1, tonic=6, mode="minor"), dict(bar=4, tonic=3, mode="major")],
        )

    def edit(self, **data):
        return command(
            self.db,
            "member",
            "MCP",
            dict(
                action="edit",
                project_id=self.score["project_id"],
                revision=self.score["revision"],
                settings=data,
            ),
        )

    def test_clock(self):
        c = Clock(self.cfg)
        self.assertEqual([c.bar_start(n) for n in range(1, 8)], [0, 1920, 3840, 5280, 6960, 8640, 10080])
        self.assertAlmostEqual(c.seconds(3840), 8 * log(2))
        self.assertAlmostEqual(c.seconds(5280), 8 * log(2) + 1.5)
        self.assertEqual(c.at(1920)["bpm"], 90)
        self.assertEqual(c.at(5280)["unit"], 8)
        self.assertEqual(c.bar_at(5279), 3)
        for t in [*range(0, c.length, 13), c.length, c.length + 1000]:
            self.assertAlmostEqual(c.tick(c.seconds(t)), t, places=7)

    def test_render_clock_across_ramp_boundaries(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("NumPy required")
        c = Clock(self.cfg)
        ts = np.arange(0, c.duration + 2, 0.001)
        np.testing.assert_allclose(c.ticks_for_audio(ts), [c.tick(t) for t in ts], atol=1e-8)

    def test_invalid_changes_atomic(self):
        for invalid in [
            dict(conductor=[point(1)]),
            dict(conductor=[point(7)]),
            dict(conductor=[point(4), point(3)]),
            dict(conductor=[point(4, ramp=1)]),
            dict(conductor=[point(4, unit=3)]),
            dict(conductor=[point(4, bpm=0)]),
            dict(keys=[dict(bar=True, tonic=0, mode="minor")]),
            dict(keys=[dict(bar=3, tonic=12, mode="major")]),
            dict(sections=[dict(bar=2, name=" ")]),
            dict(sections=[dict(bar=2, name="A")] * 2),
            dict(sections=42),
            dict(conductor=[None]),
            dict(bars=120, bpm=60, conductor=[point(2, 30, 4)]),
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ScoreError):
                self.edit(**(self.cfg | invalid))
        self.assertEqual(self.edit(**self.cfg)["revision"], 2)

    def test_standard_timing_and_exact_roundtrip(self):
        t = new_track("flute", "Flute", "flute")
        t["notes"] = [dict(start=6959, length=400, pitch=63, velocity=60)]
        source = self.cfg | dict(tracks=[t])
        raw = midi(source)
        self.assertGreater(raw.count(bytes([255, 81, 3])), 40)
        result = parse_midi(raw)
        for k, v in self.cfg.items():
            self.assertEqual(result[k], v)
        self.assertEqual(result["tracks"][0]["notes"], t["notes"])
        with self.assertRaises(ScoreError):
            parse_midi(raw.replace(b"MASR1", b"NOSR1", 1))
        # Ordinary MIDI players also see stepped bar changes without any private event.
        plain = self.cfg | dict(conductor=[point(2, 111, 5, 8), point(4, 60, 3, 2)])
        self.assertEqual(parse_midi(midi(plain | dict(tracks=[t])))["conductor"], plain["conductor"])

    def test_light_is_editable_and_exactly_five_minutes(self):
        with patch.dict("studio.composer.PROGRAMS", {i: (i, 0) for i in REQUIRED}):
            s = command(self.db, "member", "MCP", dict(action="create", title="Concert", template="light"))
            self.assertEqual(s["tracks"], tracks())
            self.assertEqual(set.union(*(patches(t) for t in s["tracks"])), REQUIRED)
        self.assertEqual(len(s["tracks"]), 15)
        self.assertEqual(sum(len(t["notes"]) for t in s["tracks"]), 2946)
        c = Clock(settings())
        self.assertEqual(round(44100 * c.duration) + round(44100 * 2.5), 44100 * 300)
        for p in c.points:
            self.assertEqual(c.bar_at(c.bar_start(p["bar"])), p["bar"])

    def test_missing_pack_does_not_create_an_unplayable_project(self):
        with patch.dict("studio.composer.PROGRAMS", {}, clear=True), self.assertRaises(ScoreError):
            command(self.db, "member", "Studio", dict(action="create", title="Concert", template="light"))
