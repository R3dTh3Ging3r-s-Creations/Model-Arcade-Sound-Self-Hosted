"""The exact export is measured. Processing never reaches stems, buses or stored takes."""

import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from studio.composer import ScoreError, command
from studio.composer_audio import RATE, _wav
from studio.composer_master import analyze, master, validate_master
from studio.library import Library


def settings(**changes):
    return {"enabled": True, "target_lufs": -14, "compression": 30} | changes


def score(**changes):
    return {"master_db": 0, "ceiling_db": -1, "mastering": settings(**changes)}


class MasteringCommands(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Library(Path(tmp.name) / "studio.sqlite")
        project = command(
            self.store, "artist", "Studio", {"action": "create", "template": "empty", "title": "Pier"}
        )
        self.project = project["project_id"]

    def call(self, action, *, owner="artist", author="MCP", **args):
        return command(self.store, owner, author, dict(action=action, project_id=self.project, **args))

    def test_strict_settings_and_revision_guards(self):
        validate_master({})
        for db in [-30, -9]:
            for amount in [0, 100]:
                validate_master(score(target_lufs=db, compression=amount))
        for bad in [
            None,
            [],
            {},
            {"enabled": True},
            settings(enabled=1),
            settings(target_lufs=-31),
            settings(target_lufs=-8),
            settings(target_lufs=-14.0),
            settings(compression=-1),
            settings(compression=True),
            settings(compression=101),
            settings(extra=0),
        ]:
            with self.subTest(bad=bad), self.assertRaises(ScoreError):
                self.call("edit", settings={"mastering": bad}, revision=1)
        self.assertEqual(self.call("get")["revision"], 1)
        self.assertNotIn("mastering", self.call("get"))
        saved = self.call("edit", revision=1, settings=score())
        self.assertEqual(saved["mastering"], settings())
        self.assertEqual(self.call("get", author="Studio"), saved)
        with self.assertRaises(ScoreError) as cm:
            self.call("edit", revision=1, settings=score(enabled=False))
        self.assertEqual(cm.exception.status, 409)
        self.assertNotIn("mastering", self.call("undo", revision=2))
        self.assertEqual(self.call("restore", revision=3, source_revision=2), dict(saved, revision=4))

    def test_bypass_is_for_mix_only_and_measurement_is_owner_scoped(self):
        for action, extra in [
            ("render", {"track_id": "a", "bypass_master": True}),
            ("render", {"bus_id": "b", "bypass_master": False}),
            ("analyze", {"track_id": "a"}),
            ("analyze", {"bypass_master": 1}),
        ]:
            with self.assertRaises(ScoreError) as cm:
                self.call(action, revision=1, **extra)
            self.assertEqual(cm.exception.status, 400)
        with self.assertRaises(ScoreError) as cm:
            self.call("analyze", revision=1, owner="stranger")
        self.assertEqual(cm.exception.status, 404)

    @unittest.skipUnless(
        find_spec("numpy") and find_spec("scipy") and Path("/usr/bin/ffmpeg").is_file(),
        "Composer audio dependencies",
    )
    def test_master_bypass_history_stems_and_unchanged_original(self):
        import numpy as np

        raw = _wav(np.tile(0.1 * np.sin(np.arange(RATE) * (440 * 2 * np.pi / RATE)), (2, 1)).T)
        job = self.store.submit(
            "artist",
            "tone",
            {"kind": "music", "model": "fixture", "mode": "instrumental", "duration": 1, "prompt": "tone"},
        )
        claim = self.store.claim()
        self.assertTrue(self.store.complete(job["id"], claim["attempt"], raw))
        _, take = self.store.keep("artist", job["id"], {"title": "Tone"})
        self.call("bus", revision=1, bus_id="grp", bus={"name": "Group"})
        self.call(
            "edit",
            revision=2,
            track_id="track",
            settings={"master_db": 0, "bars": 1, "bpm": 120},
            track={
                "instrument": "audio",
                "output": "grp",
                "clips": [
                    {"take_id": take["id"], "start": 0, "offset_ms": 0, "duration_ms": 1000, "gain_db": 0}
                ],
            },
        )
        before = self.call("render", revision=3)
        self.call("edit", author="Studio", revision=3, settings=score())
        after = self.call("render", revision=4)
        self.assertNotEqual(before, after)
        self.assertEqual(self.call("render", revision=4, bypass_master=True), before)
        for target in [{"track_id": "track"}, {"bus_id": "grp"}]:
            self.assertEqual(
                self.call("render", revision=3, **target), self.call("render", revision=4, **target)
            )
        self.assertEqual(self.call("analyze", revision=4), analyze(after))
        self.assertEqual(self.call("analyze", revision=4, bypass_master=True), analyze(before))
        self.assertEqual(self.call("get")["revision"], 4)
        self.assertEqual(self.store.export_source("artist", take["id"])[0], raw)
        self.call("edit", revision=4, settings=score(enabled=False))
        self.assertEqual(self.call("render", revision=5), before)
        self.call("undo", revision=5)
        self.assertEqual(self.call("render", revision=6), after)


@unittest.skipUnless(
    find_spec("numpy") and Path("/usr/bin/ffmpeg").is_file(), "Stereo processing needs FFmpeg"
)
class MasteringAudio(unittest.TestCase):
    def test_silence_and_gated_material_produce_no_fictitious_loudness(self):
        import numpy as np

        silence = np.zeros((RATE, 2), "f")
        measured = analyze(_wav(master(silence, score(), RATE)))
        self.assertEqual(
            measured,
            {
                "duration_s": 1.0,
                "integrated_lufs": None,
                "loudness_range_lu": None,
                "true_peak_dbtp": None,
                "peak_dbfs": None,
            },
        )
        ticks = silence + 1 / 32768
        data = master(ticks, score(), RATE)
        self.assertEqual(analyze(_wav(data))["integrated_lufs"], None)
        self.assertAlmostEqual(float(data.max()), 1 / 32768, places=6)

    def test_short_high_frequency_phrase_limits_between_samples(self):
        import numpy as np

        # A quarter-rate sinusoid with both extrema halfway between the sampled points.
        x = 0.6 * np.cos(np.pi / 4 + np.arange(RATE // 10) * np.pi / 2)
        source = np.column_stack((x, x))
        original = analyze(_wav(source))
        self.assertIsNone(original["integrated_lufs"])
        self.assertGreater(original["true_peak_dbtp"], original["peak_dbfs"] + 2)
        printed = master(source, score(compression=0) | {"ceiling_db": -7}, RATE)
        self.assertEqual(printed.shape, source.shape)
        result = analyze(_wav(printed))
        self.assertLessEqual(result["true_peak_dbtp"], -7)
        self.assertIsNone(result["loudness_range_lu"])

    def test_linked_compression_preserves_stereo_and_reduces_range(self):
        import numpy as np

        t = np.arange(RATE * 10)
        mono = np.where(t < 5 * RATE, 0.05, 0.7) * np.sin(t * (2 * np.pi * 440 / RATE))
        source = np.column_stack((mono, mono / 3))
        saved = source.copy()
        dry = master(source, score(compression=0), RATE)
        wet = master(source, score(compression=100), RATE)
        np.testing.assert_array_equal(source, saved)
        np.testing.assert_allclose(wet[:, 0], wet[:, 1] * 3, atol=1e-6)
        self.assertEqual(dry.shape, wet.shape)
        a, b = analyze(_wav(dry)), analyze(_wav(wet))
        self.assertAlmostEqual(b["integrated_lufs"], -14, delta=0.5)
        self.assertLess(b["loudness_range_lu"], a["loudness_range_lu"] - 5)

    def test_limiter_holds_ceiling_keeps_transient_alignment_and_frame_count(self):
        import numpy as np

        data = np.zeros((RATE * 2 + 17, 2), "f")
        data[12337, 0] = 1
        data[34567, 1] = -1
        out = master(data, score(compression=0, target_lufs=-9) | {"ceiling_db": -3}, RATE)
        self.assertEqual(out.shape, data.shape)
        self.assertEqual(tuple(np.abs(out).argmax(axis=0)), (12337, 34567))
        self.assertLessEqual(analyze(_wav(out))["true_peak_dbtp"], -3)
        self.assertGreater(float(np.abs(out).max()), 0.4)
        self.assertEqual(
            _wav(out), _wav(master(data, score(compression=0, target_lufs=-9) | {"ceiling_db": -3}, RATE))
        )

    def test_bad_audio_and_missing_meter_fail_cleanly(self):
        import numpy as np

        duration = np.full((RATE, 2), 0.1, "f")
        wav = _wav(duration)
        for broken in [b"garbage", wav[:-1], _wav(duration, rate=8000)]:
            with self.assertRaises(ScoreError):
                analyze(broken)
        with self.assertRaises(ScoreError):
            master(duration * np.nan, score(), RATE)
        with patch("studio.composer_master.subprocess.run", side_effect=FileNotFoundError):
            for fn in (lambda: master(duration, score(), RATE), lambda: analyze(wav)):
                with self.assertRaises(ScoreError) as cm:
                    fn()
                self.assertEqual(cm.exception.status, 503)
        self.assertEqual(analyze(wav)["duration_s"], 1.0)
